"""Measure separate kit/support layers and verify their contact after compositing."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Annotated

from PIL import Image, ImageChops, ImageDraw, ImageOps
from pydantic import Field, model_validator

from backend.character_kit.models import Review, StrictModel
from image_asset_generator import atomic_write
from plant_kurzge import extract_json
from scene_design import actor_occlusions


class Anchor(StrictModel):
    contact: str = Field(min_length=1, max_length=180)
    # Relative to the complete actor image, including transparent margins.
    actor: list[Annotated[float, Field(ge=0, le=1000)]] = Field(min_length=2, max_length=2)
    target: list[float] = Field(min_length=2, max_length=2)

    @model_validator(mode='after')
    def on_canvas(self):
        if not (0 <= self.target[0] <= 1920 and 0 <= self.target[1] <= 1080):
            raise ValueError('Điểm tựa phải nằm trong khung hình 1920×1080.')
        return self


class Occlusion(StrictModel):
    image: str = Field(min_length=1)
    polygon: list[Annotated[list[Annotated[float, Field(ge=0, le=1000)]],
                            Field(min_length=2, max_length=2)]] = Field(min_length=3, max_length=64)

    @model_validator(mode='after')
    def nonempty(self):
        points = self.polygon
        if abs(sum(x*v-y*u for (x, y), (u, v) in zip(points, points[1:] + points[:1]))) < 1:
            raise ValueError('Đường bao che khuất không có diện tích.')
        return self


class Alignment(StrictModel):
    anchors: list[Anchor] = Field(max_length=12)
    guidance: str = Field(min_length=1, max_length=1500)
    occlusions: list[Occlusion] = Field(default_factory=list, max_length=16)


Unit = Annotated[float, Field(ge=0, le=1000)]
Point = Annotated[list[Unit], Field(min_length=2, max_length=2)]


class FurnitureContact(StrictModel):
    image: str
    contact: str = Field(min_length=1, max_length=180)
    actor: Point
    surface: Point
    baseY: Unit
    floorY: float = Field(gt=0, le=1080)
    exposed: bool = True


class SeatedAlignment(StrictModel):
    centerX: float = Field(ge=0, le=1920)
    bottomY: float = Field(gt=0, le=1080)
    visibleHeight: float = Field(ge=20, le=1080)
    soles: list[Point] = Field(min_length=1, max_length=8)
    furniture: list[FurnitureContact] = Field(min_length=1, max_length=12)
    guidance: str = Field(min_length=1, max_length=1500)
    occlusions: list[Occlusion] = Field(default_factory=list, max_length=16)


def _leg_overlaps(layers, top, bottom):
    """Flag merged silhouettes in the shin band for layout repair, allowing perspective."""
    warnings = []
    masks = {}
    for name, image, x, y, scale in layers:
        # Sample a common canvas strip. Avoid the seat, apron and ground shadows.
        band = image.getchannel('A').transform(
            (1920, bottom-top), Image.Transform.AFFINE,
            (1/scale, 0, -x/scale, 0, 1/scale, (top-y)/scale))
        mask = band.point(lambda a: 255 if a >= 192 else 0)
        for other, previous in masks.items():
            overlap = ImageChops.multiply(previous, mask)
            box = overlap.getbbox()
            if box and overlap.histogram()[255] >= 4*(bottom-top):
                warnings.append({'layers': [other, name], 'region': [box[0], top+box[1], box[2], top+box[3]]})
        masks[name] = mask
    return warnings


def _seat_fit(result, actor, furniture):
    """Project a whole pose first, then fit each support between its contact and floor."""
    if sorted(c.image for c in result.furniture) != sorted(furniture):
        raise ValueError('Cần một điểm tựa chính cho mỗi ảnh đồ nội thất tách riêng.')
    w, h = actor.size
    alpha = actor.getchannel('A')
    left, top, right, bottom = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox() or alpha.getbbox()
    scale = result.visibleHeight / (bottom - top)
    x = result.centerX - (left + right) / 2 * scale
    y = result.bottomY - bottom * scale
    if x + left*scale < 0 or x + right*scale > 1920 or y + top*scale < 0:
        raise ValueError('Điều chỉnh khung để thấy toàn bộ nhân vật.')

    def painted(image, point):
        u, v = (round(n * length / 1000) for n, length in zip(point, image.size))
        tol = max(2, round(max(image.size)*.015))
        if image.getchannel('A').crop((u-tol, v-tol, u+tol+1, v+tol+1)).getextrema()[1] < 8:
            raise ValueError(f'Điểm {point} nằm trong vùng trong suốt. Đo lại trên toàn ảnh.')

    anchors, placements = [], []
    layers = [('actor', actor, x, y, scale)]

    def project(point, contact):
        painted(actor, point)
        u, v = x + point[0]*w*scale/1000, y + point[1]*h*scale/1000
        anchors.append(dict(contact=contact, actor=point, target=[round(u, 1), round(v, 1)]))
        return u, v

    for point in result.soles:
        project(point, 'sole on floor')
    for c in result.furniture:
        image = furniture[c.image]
        painted(image, c.surface)
        u, v = project(c.actor, c.contact)
        if c.exposed:
            for mask in result.occlusions:
                if mask.image == c.image:
                    region = Image.new('1', (1001, 1001))
                    ImageDraw.Draw(region).polygon([tuple(p) for p in mask.polygon], fill=1)
                    if region.getpixel(tuple(map(round, c.surface))):
                        raise ValueError(f'{c.image}: mặt nạ che điểm tựa cần thấy {c.surface}. '
                                         'Sửa đường bao để lộ chi đang tỳ lên bề mặt.')
        if c.baseY <= c.surface[1] or c.floorY <= v:
            raise ValueError(f'{c.image}: chân đồ vật phải thấp hơn điểm tựa.')
        height = (c.floorY - v) * 1000 / (c.baseY - c.surface[1])
        width = height * image.width / image.height
        if not (20 <= height <= 4320 and 20 <= width <= 7680):
            raise ValueError(f'{c.image}: kiểm tra lại mặt tựa và đáy chân.')
        layers.append((c.image, image, u-c.surface[0]*width/1000,
                       v-c.surface[1]*height/1000, height/image.height))
        placements.append(dict(image=c.image, width=round(width, 1), height=round(height, 1),
                               position=[round(u + (.5-c.surface[0]/1000)*width - 960, 1),
                                         round(v + (.5-c.surface[1]/1000)*height - 540, 1)]))
    low = max(a['target'][1] for a in anchors[len(result.soles):])
    span = result.bottomY - low
    if span <= 0:
        raise ValueError('Điểm tựa của người ngồi phải cao hơn đế chân.')
    warnings = _leg_overlaps(layers, int(low + .60*span), round(low + .74*span)) if span >= 8 else []
    return {'anchors': anchors, 'placements': placements, 'legOverlaps': warnings,
            'fit': {'height': round(h*scale, 1),
                    'position': [round(x+w*scale/2-960, 1), round(y+h*scale/2-540, 1)]}}


class ContactMismatch(ValueError):
    def __init__(self, detail, board):
        super().__init__('Tiếp xúc trong cảnh ghép chưa đạt. ' + detail)
        self.preview = _uri(board)


def _inspect(request, prompt, images, schema, validate=None, *, references=()):
    references = [*map(_uri, images), *references]
    feedback = ''
    for attempt in range(2):
        raw = request(prompt + feedback, reference_images=references)
        try:
            result = schema.model_validate(extract_json(raw))
            if validate:
                validate(result)
            return result
        except ValueError as error:
            if attempt:
                raise ValueError('Kết quả kiểm tra tiếp xúc không hợp lệ. ' + str(error)) from error
            feedback = '\nReturn corrected JSON. Validation error: ' + str(error)[:1500]


def enabled():
    # The kit pipeline already requires a vision adapter. Respect explicit opt-outs.
    return all(os.getenv(k, '1').lower() in ('1', 'true') for k in
               ('MOTION_CANVAS_REFERENCE_IMAGES', 'CODEX_SUPPORTS_REFERENCE_IMAGES'))


def _png(image):
    buf = io.BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()


def _uri(data):
    return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')


def _board(tiles, columns, size):
    width, height = size
    board = Image.new('RGB', (width * columns, (height + 26) * ((len(tiles)+columns-1)//columns)), '#dce5ef')
    draw = ImageDraw.Draw(board)
    for i, (label, image) in enumerate(tiles):
        x, y = i % columns * width, i // columns * (height + 26)
        tile = ImageOps.contain(image.convert('RGBA'), size)
        x += (width - tile.width)//2
        draw.text((x + 4, y + 4), label, fill='black')
        board.paste(tile, (x, y + 26), tile)
        draw.rectangle((x, y + 26, x + tile.width - 1, y + 25 + tile.height), outline='#6383ab')
    return _png(board)


def _read(output, row):
    path = (output / row['file']).resolve()
    if not path.is_relative_to(output.resolve() / 'assets'):
        raise ValueError('Ảnh tiếp xúc nằm ngoài thư mục assets.')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row['sha256']:
        raise ValueError('Ảnh tiếp xúc đã thay đổi.')
    return Image.open(io.BytesIO(data))


def _fit(anchors, size):
    """Fit a single positive uniform scale and translation. Never warp the actor."""
    if not anchors:
        return None
    pairs = [(a.actor[0]*size[0]/1000, a.actor[1]*size[1]/1000, *a.target) for a in anchors]
    x, y, u, v = [sum(col)/len(col) for col in zip(*pairs)]
    variance = sum((a-x)**2 + (b-y)**2 for a,b,_,_ in pairs)
    if variance < (.08 * size[1])**2:
        return None
    scale = sum((a-x)*(c-u) + (b-y)*(d-v) for a,b,c,d in pairs) / variance
    if not 20 <= size[1]*scale <= 4320:
        return None
    return {'height': round(size[1]*scale, 1),
            'position': [round(u+(size[0]/2-x)*scale-960, 1), round(v+(size[1]/2-y)*scale-540, 1)],
            'residual_px': [round(((u+(a-x)*scale-c)**2+(v+(b-y)*scale-d)**2)**.5, 1)
                            for a,b,c,d in pairs]}


MEASURE = """Measure actual visible contacts for compositing a separately rendered actor and scene.
These are original images, NOT the final composite. Identify real body contact landmarks on
the first actor tile and corresponding usable support surfaces in the scenery. Include every
distinct required support (e.g. bottom of elbow, underside of seated hips, sole of each foot).
For an upper-body shot, preserve the crop and measure the visible contacts.
Do not force the feet into the frame when the desk or framing should hide them.
Use the visible artwork, not screenplay guesses. Each blue outline bounds one complete image.
actor=[x,y] in 0..1000 relative to that actor tile INCLUDING transparent margins, top left origin.
target=[x,y] in 1920x1080 top-left scene pixels on the actual painted surface, not the front fascia.
For a separate movable prop explain where it must be placed. For travel use one representative
instant and explain trajectory. Choose plausible targets consistent with ONE uniform actor scale,
keeping the actor in the frame. Maintain plausible scale relative to furniture. Place soles
on exposed floor clear of wheels. Use [] for anchors only if there is no physical support.
"""

MEASURE_SEATED = """Measure a separately painted seated actor and free-standing furniture.
Each blue outline encloses a COMPLETE PNG, transparent margins included. Measure all
actor points, soles, furniture surface points and baseY in 0..1000 relative to their
own tile, top-left origin. Use actual paint, never infer joints from script coordinates.
In 1920x1080 scene pixels choose centerX of the visible actor, bottomY at the soles,
and visibleHeight from head to feet, preserving the intended framing and floor.
List both soles. For each physical image in fitToPose give ONE primary contact:
actor = underside of hip or resting elbow, surface = matching usable point INSIDE
seat cushion or desktop, baseY = lowest load-bearing foot of that furniture in
its own tile excluding shadow, floorY = projected floor for that foot in SCENE pixels.
Set exposed=true when that contact must be visible (e.g. elbow on desk). Its surface
point must be outside that object's mask. Shape the mask around resting limbs.
Choose a surface point that leaves space for other contacts, knees, shins and feet.
Keep furniture legs clear of each other. Fit neighboring props such as the laptop to
the resulting surface. Explain secondary contacts and depth in guidance. The renderer
solves all sizes and positions. Script joint coordinates and prop bounds are estimates.
"""

MEASURE_DEPTH = """Inspect depth even in legacy merged scenery. For each foreground object partially covering
the actor, return occlusions with the EXACT physical PNG image ID and a simple polygon
outlining only its near surfaces. Polygon points are [x,y] in 0..1000 relative to that
PNG tile INCLUDING margins, top left origin, independent of its placement. The mask uses
actual PNG alpha. Trace opaque merged scenery precisely. For a desk trace the near rim,
apron and near leg covering thighs and shins. Keep the resting forearm/elbow in front
of the tabletop and the chair behind. Never mask the whole bounding box of an opaque
scene. Use multiple polygons as needed. Use [] when nothing crosses in front.
No stretching. Report guidance in Vietnamese. Return JSON only.
"""


def _measure(output, folder, phase, cue, frames, supports, request, rules, fit_ids=()):
    count = len(frames)
    tiles = []
    for n in sorted({0, count//2, count-1}):
        with _read(output, frames[n]) as image:
            size = image.size
            frame = image.convert('RGBA')
            if cue.get('registration'):
                scale, x, y = cue['registration']
                w, h = size
                frame = frame.transform(size, Image.Transform.AFFINE,
                    (1/scale, 0, w/2 - (w/2 + x*h)/scale, 0, 1/scale, h/2 - (h/2 + y*h)/scale),
                    Image.Resampling.BICUBIC)
            tiles.append((f"Actor {cue['assetId']} frame {n+1}/{count}", frame))
    actor_image = _board(tiles, len(tiles), (432, 576))
    pose = tiles[0][1]
    tiles = []
    for row in supports:
        with _read(output, row) as image:
            tiles.append((row['id'], image.convert('RGBA')))
    scene_image = _board(tiles, min(len(tiles), 2), (960, 540))
    images = [actor_image, scene_image]
    context = {'actor': cue['assetId'], 'sourceSize': size, 'cue': cue['description'],
               'cueSeconds': [cue['start'], cue['end']], 'interactionsInCueFractions': cue['interactions'],
               'layout': phase.get('scene_design', {}).get('layout', ''),
               'depthRules': rules,
               'contacts': phase.get('scene_design', {}).get('contacts', []),
               'supports': [{'image': r['id'], 'members': r.get('asset_ids') or [r['assetId']]}
                            for r in supports]}
    schema = Alignment
    if fit_ids:
        furniture = {name: tile for (name, tile), row in zip(tiles, supports) if row['assetId'] in fit_ids}
        if len(furniture) != len(fit_ids):
            raise ValueError('Thiếu ảnh vật đỡ độc lập để căn theo tư thế.')
        context['fitToPose'] = list(furniture)
        schema = SeatedAlignment
    prompt = ((MEASURE_SEATED if fit_ids else MEASURE) + MEASURE_DEPTH
              + json.dumps(context, ensure_ascii=False) + '\n' + json.dumps(schema.model_json_schema()))
    key = hashlib.sha256(prompt.encode()+actor_image+scene_image).hexdigest()
    path = folder / f'anchors_{key}.json'
    sources = {r['image']: r['members'] for r in context['supports']}

    solved = {}
    def check(result):
        if fit_ids:
            solved.update(_seat_fit(result, pose, furniture))
        elif not result.anchors and any(i['relation'] == 'support' and i['owner'] == 'scene'
                                      for i in cue['interactions']):
            raise ValueError('Thiếu điểm tiếp xúc với vật đỡ.')
        covered = set()
        for mask in result.occlusions:
            if mask.image not in sources:
                raise ValueError(f'{mask.image} không phải ID ảnh PNG của cảnh này.')
            covered.update(sources[mask.image])
        missing = {r['occluder'] for r in rules} - covered
        if missing:
            raise ValueError('Thiếu mặt nạ cho lớp tiền cảnh ' + ', '.join(sorted(missing)))

    if path.is_file():
        result = schema.model_validate_json(path.read_bytes())
        check(result)
    else:
        result = _inspect(request, prompt, images, schema, check)
        atomic_write(path, result.model_dump_json(indent=2).encode())
    if not fit_ids:
        solved['fit'] = _fit(result.anchors, size)
    return {**context, **result.model_dump(), **solved}, images


def prepare(output, phase, index, assets, media, request):
    """Only separately rendered kit cues with scene supports need alignment."""
    if not enabled():
        return None
    folder = Path(output) / 'checks' / f'phase_{index}' / 'contacts'
    rows = [r for r in assets if not r.get('phase_ids') or phase['id'] in r['phase_ids']]
    by_id = {r['id']: r for r in rows}
    measurements, attachments, times = [], [], set()
    for cue in phase.get('character_media', []):
        saved = media.get(cue['assetId'], {}).get('cues', {}).get(cue.get('media_id'), {})
        composition = saved.get('composition', {})
        if composition.get('fixed_layer') or composition.get('static_composite'):
            continue
        scene = [i for i in cue.get('interactions', []) if i['owner'] == 'scene']
        rules = [r for r in actor_occlusions(phase, cue['assetId'])
                 if any(i['assetId'] == r['occluder'] for i in scene)]
        foreground = {r['occluder'] for r in rules}
        interactions = [i for i in scene if i['relation'] == 'support' or i['assetId'] in foreground]
        ids = {i['assetId'] for i in interactions}
        if not ids:
            continue
        supports = [r for r in rows if not r.get('role') and
                    ids.intersection(r.get('asset_ids') or [r['assetId']])]
        missing = foreground - {aid for r in supports for aid in (r.get('asset_ids') or [r['assetId']])}
        if missing:
            raise ValueError('Thiếu ảnh PNG tiền cảnh ' + ', '.join(sorted(missing)))
        if not supports:
            continue
        frames = [by_id[frame_id] for frame_id in saved['frames']]
        if 'registration' in saved:
            cue = {**cue, 'registration': saved['registration']}
        result, images = _measure(Path(output), folder, phase, cue, frames, supports, request, rules,
                                  composition.get('shot', {}).get('fit_to_pose', []))
        measurements.append(dict(result, cueId=cue['media_id']))
        if len(attachments) < 4:
            attachments.extend(images)
        for interaction in interactions:
            duration = cue['end'] - cue['start']
            start = cue['start'] + duration * interaction['start']
            end = cue['start'] + duration * interaction['end']
            for fraction in (.15, .5, .85):
                times.add(round(start + (end-start)*fraction, 6))
            # A nod or bend can break contact only at the extreme of the motion.
            for action in phase.get('actions', []):
                if action['target'] != cue['assetId'] or not action.get('via'):
                    continue
                steps = len(action['via']) + 1
                for step in range(1, steps):
                    t = action['start'] + (action['end'] - action['start']) * step / steps
                    if start < t < end:
                        times.add(round(t, 6))
    if not measurements:
        return None
    # Limit attachments on the TSX call; every cue still gets its own measurements.
    return {'measurements': measurements, 'images': list(map(_uri, attachments)), 'times': sorted(times)}


def instructions(plan):
    if not plan:
        return ''
    masks = [dict(mask, cue=m['cueId']) for m in plan['measurements'] for mask in m['occlusions']]
    depth = ('\nIf a near surface cuts across a body, KitMedia supports an occlusions prop '
             'containing entries {cue: cueId, image: physicalPngId, polygon: [[x,y], ...]}. '
             'Use 3–64 points in 0..1000 relative to the PNG and place that Img as a sibling '
             'immediately before KitMedia. Only use masks for actual foreground coverage.\n')
    if masks:
        depth = ('\nDEPTH: For each KitMedia supply the following occlusions prop entries for its cues. '
                 'Place the exact PNG once as a sibling Img BEFORE KitMedia in the same parent. '
                 'The runtime masks only the actor using that Img transform and alpha. Polygon points '
                 'are relative to the complete PNG in 0..1000. Refine the near edges if needed. '
                 'Keep the KitMedia layer intact. Use the measured occlusions={'
                 + json.dumps(masks) + '}\n')
    if any(m.get('placements') for m in plan['measurements']):
        depth += ('\nFor fitToPose, use fit.height and fit.position on KitMedia and the computed '
                  'placements on the corresponding full Img nodes. These are already Motion Canvas '
                  'sizes and centered positions. They supersede screenplay coordinates. '
                  'Keep the actor intact, align secondary props to the resulting surfaces. '
                  'To repair a contact, adjust the furniture surface or uniform scale about its '
                  'floor contact. legOverlaps flags shared opaque pixels in the shin area, in '
                  'top-left scene pixels. Resolve distracting overlaps by choosing a different '
                  'point on the same support surface or refining the furniture floor depth '
                  'while preserving contact. Keep furniture legs distinct from knees and soles.\n')
    return (depth + '\nCONTACT ALIGNMENT: The attached actor and support image pairs follow cue order '
            '(first two cues). Use actual painted geometry over approximate screenplay positions. '
            'actor coordinates are normalized 0..1000 including margins, target coordinates are '
            '1920x1080 top left. fit supplies KitMedia height and centered '
            'Motion Canvas position. Do not subtract the screen center from fit.position again. '
            'If fit is null use the anchor and an appropriate height to solve for the position. '
            'Inspect residual_px when present and refine against real surfaces. Preserve '
            'motion, use a uniform scale and respect contact intervals. Never warp the actor or '
            'move the entire scene to fake alignment.\n' + json.dumps(plan['measurements'], ensure_ascii=False))


def review(output, folder, plan, report, request, *, visual=None):
    """Check rendered pixels, independently of isolated kit review and motion checks."""
    for m in plan['measurements']:
        expected = {row['image'] for row in m['occlusions']}
        if not expected:
            continue
        seen = [s.get('media', {}).get('subject:' + m['actor'], {}) for s in report.get('samples', [])
                if m['cueSeconds'][0] <= s['t'] < m['cueSeconds'][1]]
        active = [s for s in seen if s.get('cue') == m['cueId']]
        if not active or any(not expected.issubset(s.get('occluders', [])) for s in active):
            raise ValueError(f"KitMedia {m['actor']} cue {m['cueId']} requires occlusions for {sorted(expected)}")
    results = []
    contact_times = set(plan['times'])
    remaining = (-len(contact_times)) % 6
    visual_times = (visual or {}).get('times', [])
    extra_times = [time for time in visual_times if time not in contact_times][:remaining]
    times = sorted(contact_times.union(extra_times))
    for i in range(0, len(times), 6):
        name = 'contacts' if i == 0 else f'contacts_{1+i//6}'
        results.append(_review_frames(output, folder, plan, report, request, times[i:i+6], name,
                                      visual=visual))
    report['contactReviews'] = results
    report['visualReview'] = 'contacts_passed'


def review_board(output, folder, report, times, name):
    root = Path(output).resolve()
    frames = report.get('reviewFrames', [])
    tiles = []
    for time in times:
        frame = next((f for f in frames if abs(f['t']-time) < 1e-6), None)
        if not frame:
            raise ValueError(f'Thiếu khung kiểm tra tiếp xúc tại {time:g}s.')
        path = (root / frame['file']).resolve()
        if not path.is_relative_to(folder.resolve()):
            raise ValueError('Khung kiểm tra tiếp xúc nằm ngoài thư mục kiểm tra.')
        with Image.open(path) as image:
            tiles.append((f'{time:g}s', image.convert('RGB')))
    board = _board(tiles, min(2, len(tiles)), (960, 540))
    atomic_write(folder / f'{name}.png', board)
    return board


def _review_frames(output, folder, plan, report, request, times, name, *, visual=None):
    board = review_board(output, folder, report, times, name)
    prompt = ('Inspect the actual rendered composite at every labeled time. Judge each required '
              'contact visually, not numerical differences from the plan. Check that elbows rest '
              'on top of desks rather than below the edge, seated hips rest on cushions, feet '
              'meet exposed floor clear of chair wheels, props touch the correct hand, and scale '
              'is plausible relative to furniture. Check depthRules and sight lines. Near table '
              'legs and aprons must cover the correct parts of the seated body. Reject reversed '
              'depth between furniture legs, merged leg silhouettes that look like a single '
              'support, detached or displaced shins and implausible hip-to-knee alignment. '
              'Check separate secondary props rest on actual surfaces. Reject reversed '
              'depth, clipped visible limbs, cutout seams and feet resting on casters '
              'where applicable. Only judge contacts active and expected to be visible at that time. '
              'For an upper-body shot the desk and framing can hide the legs; do not treat a fully '
              'hidden contact as floating. Check that the actor face and acting hands stay readable '
              'and that a separate monitor does not block them. For a complete kit character give only '
              'whole-node placement, uniform scale, framing or mask corrections; do not suggest '
              'moving or extending individual painted limbs. Allow intentional motion, '
              'perspective, and foot lift during a gait. '
              'Reject visible gaps, penetration, sliding or cropped required subjects. For errors '
              'give the timestamp, contact and concrete correction (direction, approximate pixel '
              'offset or uniform scale in 1920x1080, or revised occlusion polygon in PNG coordinates '
              '0..1000). Report in Vietnamese. Return JSON only.\n'
              + json.dumps(plan['measurements'], ensure_ascii=False))
    if visual:
        prompt += '\n' + visual['instructions'] + '\nPrefix visual-only issue targets with visual:.'
    prompt += '\n' + json.dumps(Review.model_json_schema())
    result = _inspect(request, prompt, [board], Review,
                      **({'references': visual['references']} if visual and visual.get('references') else {}))
    atomic_write(folder / f'{name}.json', result.model_dump_json(indent=2).encode())
    errors = [f'{i.target}: {i.detail}' for i in result.issues
              if i.severity == 'error' and not (visual and i.target.startswith('visual:'))]
    if visual and not errors:
        from cartoon_review import check_verdict
        check_verdict(result, board, only_visual=True)
    if not result.passed or errors:
        raise ContactMismatch(' '.join([result.summary, *errors]), board)
    return {'times': times, **result.model_dump()}
