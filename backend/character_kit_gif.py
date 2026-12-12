"""Encode reviewed character frames for the main app, without another AI call."""
import io
from pathlib import Path

from PIL import Image

from experiments.character_kit_lab.catalog import safe_file
from experiments.character_kit_lab.pipeline import write_bytes


def export_motion_gif(root, animation):
    relative = (Path(animation['manifest']).parent / 'animation.gif').as_posix()
    target = safe_file(root, relative)
    if target.is_file():
        return relative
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
    encoded[0].save(output, format='GIF', save_all=True, append_images=encoded[1:],
                    duration=durations, disposal=2, transparency=255, background=255,
                    optimize=False, **({'loop': 0} if animation.get('loop', True) else {}))
    write_bytes(target, output.getvalue())
    return relative
