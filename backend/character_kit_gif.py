"""Encode reviewed character frames for the main app, without another AI call."""
import io
from pathlib import Path

from PIL import Image

from experiments.character_kit_lab.catalog import safe_file
from experiments.character_kit_lab.pipeline import write_bytes


def validate_motion_gif(data):
    """Read actual GIF timing and bounds before snapshotting it for rendering."""
    from image_asset_generator import MAX_BYTES
    if len(data) > MAX_BYTES or data[:6] not in (b'GIF87a', b'GIF89a'):
        raise ValueError('Chuyển động phải là GIF hợp lệ, tối đa 20 MiB.')
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != 'GIF' or not all(1 <= n <= 8192 for n in image.size):
                raise ValueError('Kích thước GIF không hợp lệ.')
            durations, bounds = [], None
            for index in range(image.n_frames):
                image.seek(index)
                alpha = image.convert('RGBA').getchannel('A')
                box = alpha.getbbox()
                if box:
                    bounds = box if bounds is None else (
                        min(bounds[0], box[0]), min(bounds[1], box[1]),
                        max(bounds[2], box[2]), max(bounds[3], box[3]))
                durations.append(max(10, image.info.get('duration', 100)))
            if bounds is None:
                raise ValueError('GIF hoàn toàn trong suốt, không có nội dung.')
            return {'size': list(image.size), 'durations': durations,
                    'content_bbox': list(bounds), 'visible_bbox': list(bounds)}
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f'GIF không giải mã được: {error}') from error


def _repeat_existing_gif(data):
    """Add an infinite loop extension without changing the encoded frames."""
    if len(data) < 13 or data[:6] not in (b'GIF87a', b'GIF89a'):
        raise ValueError('GIF chuyển động không hợp lệ.')
    palette_bytes = 3 * (1 << ((data[10] & 7) + 1)) if data[10] & 0x80 else 0
    offset = 13 + palette_bytes
    if offset > len(data):
        raise ValueError('GIF chuyển động không hợp lệ.')
    extension = b'\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00'
    return b'GIF89a' + data[6:offset] + extension + data[offset:]


def export_motion_gif(root, animation):
    relative = (Path(animation['manifest']).parent / 'animation.gif').as_posix()
    target = safe_file(root, relative)
    if target.is_file():
        try:
            with Image.open(target) as existing:
                current_loop = existing.info.get('loop')
            if current_loop == 0:
                return relative
            if current_loop is None:
                write_bytes(target, _repeat_existing_gif(target.read_bytes()))
                return relative
        except (OSError, ValueError):
            pass  # Rebuild an invalid GIF from the reviewed frames below.
    frames = []
    for frame in animation['frames']:
        with Image.open(safe_file(root, frame['image'])) as source:
            frames.append(source.convert('RGBA'))
    if not frames:
        raise ValueError('Chuyển động chưa có khung hình để tạo GIF.')
    if any(frame.size != frames[0].size for frame in frames):
        raise ValueError('Các khung chuyển động phải cùng kích thước.')

    # Share 255 colors across the action, reserving index 255 for transparency.
    samples = Image.new('RGB', (128 * len(frames), 128), 'white')
    rgb_frames = []
    for index, frame in enumerate(frames):
        matte = Image.new('RGBA', frame.size, 'white')
        rgb = Image.alpha_composite(matte, frame).convert('RGB')
        rgb_frames.append(rgb)
        sample = rgb.copy()
        sample.thumbnail((128, 128))
        samples.paste(sample, (index * 128, 0))
    palette = samples.quantize(colors=255)
    colors = palette.getpalette()
    colors[765:768] = colors[:3]
    palette.putpalette(colors)
    encoded = []
    for frame, rgb in zip(frames, rgb_frames):
        image = rgb.quantize(palette=palette, dither=Image.Dither.NONE)
        image = image.point([*range(255), 0])
        transparent = frame.getchannel('A').point(lambda alpha: 255 if alpha < 128 else 0)
        image.paste(255, mask=transparent)
        encoded.append(image)
    durations = [max(10, round(frame.get('durationMs', 100) / 10) * 10)
                 for frame in animation['frames']]
    output = io.BytesIO()
    # The GIF is a looping preview; animation['loop'] still describes the action.
    encoded[0].save(output, format='GIF', save_all=True, append_images=encoded[1:],
                    duration=durations, disposal=2, transparency=255, background=255,
                    optimize=False, loop=0)
    write_bytes(target, output.getvalue())
    return relative
