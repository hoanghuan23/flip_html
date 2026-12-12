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
