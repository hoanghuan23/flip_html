"""Pixel-level checks for arms passing in front of the torso and each other."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from pydantic import ValidationError

from .models import ChatPlan
from .pipeline import SLOTS, assemble, png_bytes
from .test_chat import new_plan


class LayerOrderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.preset = {'parts': {slot: slot + '.png' for slot in SLOTS}}
        self.layout = {'canvas': [4, 4], 'parts': {slot + '.png': {'canvas_offset': [0, 0]} for slot in SLOTS}}
        pixels = {'arm_L': ((1, 1), 'green'), 'arm_R': ((2, 2), 'red'),
                  'suit': ((1, 1), 'blue'), 'head': ((0, 0), 'yellow'), 'legs_pair': ((0, 3), 'black')}
        for slot, (point, color) in pixels.items():
            image = Image.new('RGBA', (4, 4))
            image.putpixel(point, Image.new('RGBA', (1, 1), color).getpixel((0, 0)))
            (self.root / (slot + '.png')).write_bytes(png_bytes(image))

    def test_legacy_order_is_preserved_for_old_presets(self):
        image = assemble(self.root, self.preset, self.layout)
        self.assertEqual(image.getpixel((1, 1)), (0, 0, 255, 255))

    def test_crossed_arms_are_painted_in_front_of_the_torso(self):
        self.preset['layer_order'] = ['legs_pair', 'suit', 'arm_R', 'arm_L', 'head']
        image = assemble(self.root, self.preset, self.layout)
        self.assertEqual(image.getpixel((1, 1)), (0, 128, 0, 255))
        self.assertEqual(image.getpixel((2, 2)), (255, 0, 0, 255))

    def test_each_preset_can_choose_which_forearm_is_in_front(self):
        with Image.open(self.root / 'arm_R.png') as source:
            image = source.convert('RGBA')
        image.putpixel((1, 1), (255, 0, 0, 255))
        (self.root / 'arm_R.png').write_bytes(png_bytes(image))
        self.preset['layer_order'] = ['legs_pair', 'suit', 'arm_R', 'arm_L', 'head']
        self.assertEqual(assemble(self.root, self.preset, self.layout).getpixel((1, 1)), (0, 128, 0, 255))
        self.preset['layer_order'] = ['legs_pair', 'suit', 'arm_L', 'arm_R', 'head']
        self.assertEqual(assemble(self.root, self.preset, self.layout).getpixel((1, 1)), (255, 0, 0, 255))

    def test_missing_or_duplicate_layers_are_rejected(self):
        self.preset['layer_order'] = ['arm_L'] * 5
        with self.assertRaises(ValueError):
            assemble(self.root, self.preset, self.layout)
        with self.assertRaises(ValidationError):
            ChatPlan.model_validate(new_plan(layer_order=['arm_L'] * 5))


if __name__ == '__main__':
    unittest.main()
