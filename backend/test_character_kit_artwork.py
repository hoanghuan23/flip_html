"""Frame visible content consistently while preserving the GIF's original pixels."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw

from backend.character_kit_artwork import artwork_framing, align_seated_media


class ArtworkFramingTests(unittest.TestCase):
    def test_seated_pose_keeps_foot_contact_without_stretching_a_nod(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cues, saved, rows = [], {}, []
            for i, (x, y, width, top) in enumerate([(90, 190, 40, 30), (100, 180, 44, 80)]):
                name = str(i)
                image = Image.new('RGBA', (200, 200))
                ImageDraw.Draw(image).rectangle((x-width//2, top, x+width//2-1, y-1), fill='blue')
                image.save(root / (name + '.png'))
                rows.append(dict(id=name, file=name+'.png'))
                saved[name] = dict(frames=[name])
                cues.append(dict(assetId='actor', media_id=name, start=i, view='front',
                                 continuity=dict(start='sitting', end='sitting'),
                                 interactions=[dict(assetId='chair', owner='scene', relation='support',
                                                    start=0, end=1)]))
            script = dict(phases=[dict(id=1, camera=dict(motion='static'), character_media=cues)])
            align_seated_media(script, {1: 'shot'}, {'actor': dict(cues=saved)}, rows, root)
            scale, dx, dy = saved['1']['registration']
            self.assertAlmostEqual(scale*44, 40)
            self.assertAlmostEqual(100+dx*200, 90)
            self.assertAlmostEqual(100+dy*200+80*scale, 190)

    def test_static_bounds_ignore_transparent_margins(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'static.png'
            image = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(image).rectangle((20, 10, 59, 89), fill='blue')
            image.save(path)
            original = path.read_bytes()
            self.assertEqual(artwork_framing(path), {'width': 80, 'height': 100, 'bounds': [20, 10, 40, 80]})
            self.assertEqual(path.read_bytes(), original)

    def test_gif_uses_union_of_every_frame_and_refreshes_after_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'animation.gif'
            frames = []
            for box in ((10, 40, 29, 69), (40, 10, 59, 79)):
                image = Image.new('RGBA', (80, 100))
                ImageDraw.Draw(image).rectangle(box, fill='blue')
                frames.append(image)
            frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0, disposal=2)
            original = path.read_bytes()
            self.assertEqual(artwork_framing(path), {'width': 80, 'height': 100, 'bounds': [10, 10, 50, 70]})
            self.assertEqual(path.read_bytes(), original)
            image = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(image).rectangle((30, 30, 49, 49), fill='red')
            image.save(path)
            self.assertEqual(artwork_framing(path)['bounds'], [30, 30, 20, 20])
