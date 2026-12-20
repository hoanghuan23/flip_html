"""Content bounds for consistently framed library thumbnails."""
from functools import lru_cache
from pathlib import Path

from PIL import Image


def artwork_framing(path):
    path = Path(path)
    stat = path.stat()
    return _framing(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _framing(path, modified, size):
    bounds = None
    with Image.open(path) as image:
        width, height = image.size
        # One union for the entire action keeps its scale and movement stable.
        for index in range(getattr(image, 'n_frames', 1)):
            image.seek(index)
            alpha = image.convert('RGBA').getchannel('A').point(lambda value: 255 if value >= 128 else 0)
            box = alpha.getbbox()
            if box:
                bounds = box if bounds is None else (min(bounds[0], box[0]), min(bounds[1], box[1]),
                                                     max(bounds[2], box[2]), max(bounds[3], box[3]))
    x, y, right, bottom = bounds or (0, 0, width, height)
    return {'width': width, 'height': height, 'bounds': [x, y, right - x, bottom - y]}


def _footprint(image):
    """Use the feet of a full-body seated drawing, never its changing head height."""
    alpha = image.convert('RGBA').getchannel('A').point(lambda a: 255 if a >= 128 else 0)
    box = alpha.getbbox()
    if not box or box[3] - box[1] < image.height * .45:
        return None
    bottom = box[3]
    band = alpha.crop((0, bottom - round(image.height * .045), image.width, bottom))
    left, _, right, _ = band.getbbox()
    span = right - left
    if not image.width * .08 < span < image.width * .60:
        return None
    return (left + right) / 2, bottom, span


def align_seated_media(script, shots, definitions, rows, output):
    """Register comparable seated drawings once per cue, leaving the source GIF intact."""
    paths = {r['id']: output / r['file'] for r in rows}
    anchors = {}
    for phase in script['phases']:
        if phase.get('branch_from') or phase.get('camera', {}).get('motion') != 'static':
            anchors.clear()
            continue
        for cue in sorted(phase.get('character_media', []), key=lambda c: c['start']):
            continuity = cue.get('continuity', {})
            if continuity.get('start') != 'sitting' or continuity.get('end') != 'sitting':
                continue
            supports = frozenset(i['assetId'] for i in cue.get('interactions', [])
                                 if i['owner'] == 'scene' and i['relation'] == 'support'
                                 and i['start'] == 0 and i['end'] == 1)
            saved = definitions[cue['assetId']]['cues'][cue['media_id']]
            if not supports or saved.get('composition', {}).get('fixed_layer'):
                continue
            path = paths[saved.get('gif') or saved['frames'][0]]
            with Image.open(path) as image:
                w, h = image.size
                if h < 100:
                    continue
                feet = _footprint(image)
                if not feet:
                    continue
                x, y, span = feet
                bounds = []
                stable = True
                for index in range(getattr(image, 'n_frames', 1)):
                    image.seek(index)
                    current = _footprint(image)
                    if (not current or abs(current[0] - x) > .03*w
                            or abs(current[1] - y) > .025*h or abs(current[2] - span) > .18*span):
                        stable = False
                        break
                    bounds.append(image.convert('RGBA').getchannel('A')
                                  .point(lambda value: 255 if value >= 128 else 0).getbbox())
                if not stable:
                    continue
            key = (shots[phase['id']], cue['assetId'], cue['view'], w, h)
            if key not in anchors:
                anchors[key] = (supports, feet)
                continue
            first, (tx, ty, width) = anchors[key]
            scale = width / span
            if (not first.intersection(supports) or not .65 <= scale <= 1.5
                    or abs(x - tx) > .15*w or abs(y - ty) > .1*h):
                continue
            shift_x, shift_y = tx - x*scale, ty - y*scale
            if any(left*scale + shift_x < 0 or top*scale + shift_y < 0
                   or right*scale + shift_x > w or bottom*scale + shift_y > h
                   for left, top, right, bottom in bounds):
                continue
            # Offsets are in fractions of the display height around the image center.
            saved['registration'] = [scale, (tx - w/2 - (x - w/2)*scale)/h,
                                     (ty - h/2 - (y - h/2)*scale)/h]
