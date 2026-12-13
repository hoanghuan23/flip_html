"""GIF playback timing, transparency and disposal use the reviewed frames."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw

from backend.character_kit_gif import export_motion_gif


class CharacterKitGifTests(unittest.TestCase):
    def test_moving_black_shape_clears_old_pixels_and_preserves_timing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            frames = []
            for index, duration in enumerate((80, 120, 200)):
                image = Image.new('RGBA', (32, 32))
                ImageDraw.Draw(image).rectangle((2 + 8 * index, 10, 7 + 8 * index, 20), fill='black')
                image.save(root / f'{index}.png')
                frames.append({'image': f'{index}.png', 'durationMs': duration})
            for loop in (True, False):
                animation = {'manifest': f'{loop}/animation.json', 'loop': loop, 'frames': frames}
                relative = export_motion_gif(root, animation)
                with Image.open(root / relative) as gif:
                    self.assertEqual(gif.n_frames, 3)
                    self.assertEqual(gif.info.get('loop'), 0)
                    for index, duration in enumerate((80, 120, 200)):
                        gif.seek(index)
                        self.assertEqual(gif.info['duration'], duration)
                        frame = gif.convert('RGBA')
                        self.assertEqual(frame.getpixel((3 + 8 * index, 15)), (0, 0, 0, 255))
                        self.assertEqual(frame.getchannel('A').getbbox(), (2 + 8 * index, 10, 8 + 8 * index, 21))
                if not loop:
                    target = root / relative
                    extension = b'\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00'
                    legacy = target.read_bytes().replace(extension, b'', 1)
                    self.assertIn(extension, target.read_bytes())
                    target.write_bytes(legacy)
                    with Image.open(target) as gif:
                        self.assertIsNone(gif.info.get('loop'))
                    export_motion_gif(root, animation)
                    migrated = target.read_bytes()
                    with Image.open(target) as gif:
                        self.assertEqual(gif.info.get('loop'), 0)
                        self.assertEqual(gif.n_frames, 3)
                    self.assertEqual(migrated.replace(extension, b'', 1), legacy)


if __name__ == '__main__':
    unittest.main()
