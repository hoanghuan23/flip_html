"""The lesson is authored in board coordinates. The renderer owns the stage."""
from hashlib import sha256
import io
import re

LAYOUT = 'xeko_whiteboard_v1'
HOST = 'XekoPresenter'
SCENERY = 'XekoScenery_'
BOARD = [384, 108, 1498, 864]
ILLUSTRATION = [1084, 192, 680, 696]

BACKDROP_RULES = """
Generate one opaque 16:9 illustration containing the themed setting AND exactly one
large whiteboard mounted in it. Leave the left side free of characters for Xeko.
The board is front-facing with straight horizontal and vertical edges. Its blank
white writing surface should be large and clearly visible. Target x=384 to 1882
and y=108 to 972 on the 1920×1080 canvas when practical. Keep its face evenly near-white
with no glare, text, drawings, logos or objects over it. Put all themed details
(such as festive lights, metal trim or hazard stripes) on the frame and around it.
Use a visible contrasting frame. Keep a clear, level floor on the lower left.
"""

EDIT_RULES = """
Xeko is a runtime-owned presenter with a fixed identity, stance and pointing gesture.
Keep the stage, presenter asset, character_media, framing and scenery layers intact.
Only edit the requested outfit/background fields in phase.whiteboard for a local change.
Use script.whiteboard for global defaults. All other visual edits occur inside the board.
Do not duplicate the presenter, backdrop or board in the scene source or lesson assets.
"""


def enabled(context):
    return bool(context and context.get('id') == 'character-cartoon'
                and context.get('preset', {}).get('presentation') == LAYOUT)


def active(phase):
    stage = phase.get('stage')
    return isinstance(stage, dict) and stage.get('layout') == LAYOUT


def lesson_text(text, context):
    # Keep the original user input for narration and visual direction. The host
    # is bound independently of @ mentions of characters inside the lesson.
    return re.sub(r'(?i)(?<![\w@])@xeko\b', 'Xeko', text) if enabled(context) else text


def layout_issue(text):
    """Only explicit presenter/stage directions conflict. Narrated action is lesson content."""
    from character_media import plain
    from script_analysis import split_visual_source
    visual, _ = split_visual_source(text)
    for clause in re.split(r'[.;!?\n]', visual):
        instruction = plain(clause)
        if re.search(r'\b(?:an|bo|xoa|tat|khong hien|khong co) (?:nhan vat )?xeko\b|'
                     r'\bxeko (?:dung|ngoi|o) (?:ben |phia |goc |sat )?phai(?: khung hinh| man hinh| bang|$)|'
                     r'\b(?:an|bo|xoa|tat|khong dung|khong co) bang trang\b', instruction):
            return ('Character Cartoon giữ Xeko bên trái và bảng trắng bên phải. '
                    'Bạn có thể đưa nhân vật hoặc hành động khác vào hình minh họa trên bảng.')
    return ''


def presenter():
    from character_media import TEMPLATES, catalog, plain
    from character_library import kit_path, library_root
    rows = [row for row in catalog('character-cartoon') if plain(row['name']) == 'xeko']
    if len(rows) != 1:
        raise ValueError('Character Cartoon cần đúng một kit tên Xeko trong thư viện nhân vật dùng chung.')
    row = rows[0]
    folder = kit_path(library_root(TEMPLATES), row['id']) / 'kit'
    if not (folder / 'source.png').is_file() or not (folder / 'character_presets.json').is_file():
        raise ValueError('Kit Xeko thiếu ảnh gốc hoặc cấu hình. Hãy cập nhật kit trong thư viện nhân vật.')
    return {'id': HOST, 'name': 'Xeko', 'category': 'character', 'kit_id': row['id'],
            'render_mode': 'png', 'animation_mode': 'kit_media',
            'description': 'Xeko giữ nguyên gương mặt, mái tóc và tỷ lệ từ ảnh gốc. Mặc đúng bộ đồ trong cue.'}


def design(script, phase):
    defaults = script.get('whiteboard')
    local = phase.get('whiteboard', {})
    if not isinstance(defaults, dict) or not isinstance(local, dict):
        raise ValueError('Character Cartoon cần whiteboard gồm outfit và background theo chủ đề.')
    if not {'outfit', 'background'} <= defaults.keys():
        raise ValueError('Thiếu trang phục hoặc bối cảnh chung ở script.whiteboard.')
    if (local.keys() | defaults.keys()) - {'outfit', 'background'}:
        raise ValueError('Tùy chỉnh whiteboard theo cảnh chỉ gồm outfit và background.')
    result = {**defaults, **local}
    for key in ('outfit', 'background'):
        if not isinstance(result.get(key), str) or not 1 <= len(result[key].strip()) <= 1000:
            raise ValueError(f'Cần mô tả whiteboard.{key} cụ thể cho Xeko và bối cảnh.')
        result[key] = result[key].strip()
    return result


def validate_plan(script, host):
    if any(a['id'] == HOST or a['id'].startswith(SCENERY) or a.get('kit_id') == host['kit_id']
           or str(a.get('name', '')).strip().casefold() == 'xeko' for a in script['assets']):
        raise ValueError('Hệ thống tự đặt Xeko. Chỉ lập kịch bản cho minh họa trên bảng.')
    for phase in script['phases']:
        design(script, phase)


def presenter_speaks(phase):
    return bool((phase.get('voiceover') or '').strip())


def presenter_cue(phase, outfit):
    identity = (f'Xeko giữ đúng tóc, khuôn mặt và tỷ lệ trong ảnh kit. Mặc {outfit}. Thay trang phục gốc theo mô tả này. Toàn thân, nhìn thẳng, '
                'miệng khép và luôn nhìn rõ. Hai chân đứng yên, đầu, mắt, thân và tay bên trái ảnh '
                'giữ nguyên. Chỉ cẳng tay bên phải ảnh đưa nhẹ về phía bảng bên phải khung hình. '
                'Không vẽ bảng, chữ, nền hoặc đạo cụ rời.')
    poses = [('Giới thiệu', 'Khuỷu tay sát thân, bàn tay mở hướng sang phải.'),
             ('Chỉ bảng', 'Giơ cẳng tay, ngón trỏ chỉ sang phải ngang vai.'),
             ('Hạ tay', 'Hạ cẳng tay, ngón trỏ chỉ sang phải ngang eo.')]
    return {'assetId': HOST, 'kind': 'motion', 'description': identity, 'view': 'front',
            'start': 0, 'end': phase['duration'], 'interactions': [],
            'continuity': {'start': 'standing', 'end': 'standing', 'instruction': 'Giữ cố định hai chân.'},
            'motion_plan': {'loop': True, 'align_ground': True, 'lock_feet': True,
                            'frame_duration_ms': 900,
                            'pose_set': [{'name': name, 'description': instruction, 'grounded': True,
                                          'pose_instruction': identity + ' ' + instruction}
                                         for name, instruction in poses]},
            **({'speech': 'narration'} if presenter_speaks(phase) else {})}


def measure_board(data):
    """Find the blank, front-facing writing area in an opaque backdrop."""
    from PIL import Image, ImageChops

    with Image.open(io.BytesIO(data)) as source:
        if abs(source.width / source.height - 16 / 9) > .02:
            return None
        red, green, blue = source.convert('RGB').resize((960, 540), Image.Resampling.BOX).split()
    low = ImageChops.darker(ImageChops.darker(red, green), blue)
    high = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    bright = low.point([255 if i >= 215 else 0 for i in range(256)])
    neutral = ImageChops.difference(high, low).point([255 if i <= 30 else 0 for i in range(256)])
    mask = ImageChops.multiply(bright, neutral)

    def span(line):
        center = len(line) // 2
        if not line[center]:
            return None
        return line.rfind(b'\x00', 0, center) + 1, (line + b'\x00').index(b'\x00', center)

    sides = [span(mask.crop((0, y, 960, y + 1)).tobytes()) for y in (151, 210, 270, 330, 389)]
    if any(edge is None for edge in sides):
        return None
    if any(max(values) - min(values) > 12 for values in zip(*sides)):
        return None
    left = max(edge[0] for edge in sides)
    right = min(edge[1] for edge in sides)
    if right <= left:
        return None
    # Probe several points inside the detected writing area. Deriving these
    # positions from the area keeps validation independent of its width while
    # still rejecting text or objects that split the white surface vertically.
    probe_xs = sorted({left + (right - left) // 4,
                       left + (right - left) // 2,
                       left + (right - left) * 3 // 4})
    ends = [span(mask.crop((x, 0, x + 1, 540)).tobytes()) for x in probe_xs]
    if any(edge is None for edge in ends):
        return None
    if any(max(values) - min(values) > 12 for values in zip(*ends)):
        return None
    top = max(edge[0] for edge in ends)
    bottom = min(edge[1] for edge in ends)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    # Reject structures, writing and decoration invading the area used by the lesson.
    inner = mask.crop((left + width // 20, top + height // 20,
                       right - width // 20, bottom - height // 20))
    if inner.histogram()[0] > inner.width * inner.height * .005:
        return None
    return [2 * left, 2 * top, 2 * width, 2 * height]


def resources(phase, assets, definitions):
    """Fit the union of visible pixels once, including all pointing frames."""
    bg = phase['stage']['background']
    rows = {row['id']: row for row in assets}
    background = next((row for row in assets if bg in row.get('asset_ids', [row['id']])
                       and (not row.get('phase_ids') or phase['id'] in row['phase_ids'])), None)
    if not background or HOST not in definitions or len(definitions[HOST]['cues']) != 1:
        raise ValueError(f"Cảnh {phase['id']} cần một lớp Xeko và một nền.")
    cue_id, cue = next(iter(definitions[HOST]['cues'].items()))
    width, height = cue['size']
    boxes = [rows[frame]['visible_bbox'] for frame in cue['frames']]
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
    painted = background.get('board_bounds')
    if phase['stage'].get('board_in_background') and phase.get('background_image') is None and not painted:
        raise ValueError('Ảnh bối cảnh chưa có mặt bảng trắng hợp lệ. Hãy tạo lại ảnh.')
    board = painted or BOARD
    right_edge = board[0] - 12
    scale = min((right_edge - 12) / max(1, right - left), 820 / max(1, bottom - top))
    x = right_edge - (right - width / 2) * scale
    y = 1026 - (bottom - height / 2) * scale
    bx, by, bw, bh = board
    illustration = [bx + bw * .48, by + bh * .1, bw * .45, bh * .8]
    return {'background': background['id'], 'actor': HOST, 'cue': cue_id,
            'board': board, 'boardInBackground': bool(painted), 'illustration': illustration,
            'height': height * scale, 'position': [x - 960, y - 540]}


def lesson_phase(phase):
    hidden = {HOST, phase['stage']['background']}
    result = {**phase, 'scene_design': dict(phase['scene_design'])}
    for key in ('stage', 'background_image', 'whiteboard'):
        result.pop(key, None)
    result['character_media'] = [c for c in phase['character_media'] if c['assetId'] != HOST]
    for owner, field in ((result, 'render_plan'), (result['scene_design'], 'layers')):
        if field in owner:
            owner[field] = [row for row in owner[field] if not hidden.intersection(row['asset_ids'])]
    return result


DRAW_RULES = """
MANDATORY WHITEBOARD: your scene is exclusively the lesson INSIDE a whiteboard. The trusted
renderer supplies the board within the scenery, plus Xeko, speech and pointing. Never draw them.
The supplied view is a transparent 1920x1080 local canvas centered at [0,0], automatically
scaled into the board's inner 90% and clipped. Use view.add, leave the canvas transparent.
Keep all lettering and art within x=-925..925, y=-500..500. Use dark text (>=48px),
short Vietnamese headings, diagrams and illustrations timed to narration. Never print a
transcript. Keep camera still. For illustration events reserve the right half for uploaded
images and place explanatory content on the left. Use board subjects only, even when
the original production notes mention the presenter. Never redraw the stage or move the view.
"""


def restore_host(candidate, original):
    # The saved kit ID remains authoritative even after a library rename.
    source = next(asset for asset in original['assets'] if asset['id'] == HOST)
    host = next((asset for asset in candidate['assets'] if asset['id'] == HOST), None)
    if host != source:
        raise ValueError('Giữ nguyên kit Xeko. Đổi trang phục qua whiteboard.outfit.')
    stages = {p['id']: p['stage'] for p in original['phases'] if active(p)}
    for phase in candidate['phases']:
        if phase['id'] in stages:
            phase['stage'] = stages[phase['id']].copy()


def apply_stage(script, *, host=None, phases=None):
    """Install or rebuild managed layers without changing a shared kit or another phase."""
    from backend.illustrations import background_id
    from scene_design import phase_layers

    assets = {a['id']: a for a in script['assets']}
    if host is not None:
        validate_plan(script, host)
        script['assets'].append(host)
        assets[HOST] = host
    if HOST not in assets or not assets[HOST].get('kit_id'):
        raise ValueError('Thiếu kit Xeko của dự án.')
    for phase in (script['phases'] if phases is None else phases):
        look = design(script, phase)
        combined = host is not None or (phase.get('stage') or {}).get('board_in_background', False)
        if phase.get('background_image') is not None:
            bg = background_id(phase['background_image'])
            if bg not in assets:
                raise ValueError('Không tìm thấy nền tải lên của cảnh.')
        else:
            recipe = ('board-v1\n' if combined else '') + look['background']
            bg = SCENERY + sha256(recipe.encode()).hexdigest()[:16]
            if bg not in assets:
                scenery = {'id': bg, 'category': 'background', 'name': 'Bối cảnh thuyết trình',
                           'description': look['background'], 'render_mode': 'png', 'image_size': [1920, 1080]}
                if combined:
                    scenery.update(board_in_background=True, name='Bối cảnh và bảng trắng')
                else:
                    scenery['description'] += '. Toàn cảnh 2D 16:9, chỉ có bối cảnh.'
                script['assets'].append(scenery)
                assets[bg] = scenery
        phase['stage'] = {'layout': LAYOUT, 'background': bg}
        if combined:
            phase['stage']['board_in_background'] = True
        if any(a['target'] in (HOST, bg) for a in phase.get('actions', [])):
            raise ValueError('Xeko đứng cố định bên trái. Hãy chuyển hành động vào hình minh họa trên bảng.')
        phase.pop('png_speaker', None)
        if isinstance(phase.get('camera'), dict):
            phase['camera']['motion'] = 'static'
        cues = [cue for cue in phase.get('character_media', []) if cue['assetId'] != HOST]
        for cue in cues:
            cue.pop('speech', None)
        phase['character_media'] = [*cues, presenter_cue(phase, look['outfit'])]
        layers = phase.setdefault('scene_design', {}).get('layers') or phase_layers(script, phase)
        board = [row for row in layers if HOST not in row['asset_ids']
                 and not any(aid.startswith(SCENERY) or 'illustration_number' in assets[aid]
                             for aid in row['asset_ids'])]

        def layer(aid):
            return {'id': aid, 'asset_ids': [aid], 'render_mode': 'png',
                    'description': assets[aid]['description'], 'image_variant': aid}

        phase['scene_design']['layers'] = [layer(bg), *board, layer(HOST)]
        for event in phase.get('illustration_events', []):
            if event['operation'] != 'hide':
                event['bounds'] = ILLUSTRATION.copy()
        if 'render_plan' in phase:
            phase['render_plan'] = phase_layers(script, phase)
