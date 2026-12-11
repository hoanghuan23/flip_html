"""Regression: an enlarged tunic must not cover the reference trousers."""
import copy
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw

from .part_alignment import fit_part
from .pipeline import assemble, extract_layer, png_bytes

CANVAS = (200, 240)


def geometry(anchor, end, left, right):
    return {key: [point[i] / (CANVAS[i] - 1) for i in (0, 1)]
            for key, point in zip(('anchor', 'axis_end', 'span_start', 'span_end'),
                                  (anchor, end, left, right))}


class PartAlignmentTests(unittest.TestCase):
    def fixture(self):
        # Reference tunic ends at y=130. Generated tunic extends to y=185.
        reference = geometry((100, 50), (100, 130), (80, 60), (120, 60))
        generated = geometry((100, 65), (100, 185), (70, 80), (130, 80))
        image = Image.new('RGBA', CANVAS)
        ImageDraw.Draw(image).rectangle((70, 65, 130, 185), fill='#eeeedd')
        return png_bytes(image), {'reference': reference, 'generated': generated,
                                  'comparable': True, 'reason': 'Same tunic, enlarged 1.5x.'}

    def test_fitted_tunic_reveals_trousers_after_crop_and_assembly(self):
        raw, measurement = self.fixture()
        fitted, audit, issues = fit_part(raw, measurement, CANVAS)
        self.assertEqual(issues, [])
        self.assertTrue(audit['applied'])
        self.assertAlmostEqual(audit['scale'], 2 / 3)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            preset, layout = {'parts': {}}, {'canvas': list(CANVAS), 'parts': {}}
            landmarks = {'neck': [100 / 199, 50 / 239], 'hip': [.5, .54],
                         'shoulder_L': [.6, .25], 'shoulder_R': [.4, .25]}
            for slot in ('suit', 'legs_pair', 'head', 'arm_L', 'arm_R'):
                layer = Image.new('RGBA', CANVAS)
                ImageDraw.Draw(layer).rectangle((85, 125, 115, 220), fill='navy')
                data = fitted if slot == 'suit' else png_bytes(layer)
                cropped, metadata = extract_layer(data, slot, landmarks, CANVAS)
                filename = slot + '.png'
                (root / filename).write_bytes(cropped)
                preset['parts'][slot] = filename
                layout['parts'][filename] = metadata
            # Use transparent placeholders for slots not involved in this seam.
            for slot in ('head', 'arm_L', 'arm_R'):
                (root / preset['parts'][slot]).write_bytes(png_bytes(Image.new('RGBA', (1, 1))))
            assembled = assemble(root, preset, layout)
            self.assertEqual(assembled.getpixel((100, 100))[:3], (238, 238, 221))
            self.assertEqual(assembled.getpixel((100, 150))[:3], (0, 0, 128))
            self.assertEqual(assembled.getpixel((82, 60))[:3], (238, 238, 221))

    def test_wrong_width_is_an_error_even_if_length_can_be_fixed(self):
        raw, measurement = self.fixture()
        measurement['generated']['span_end'][0] = 190 / 199
        _, audit, issues = fit_part(raw, measurement, CANVAS)
        self.assertTrue(audit['applied'])
        self.assertGreater(audit['span_ratio'], 1.2)
        self.assertEqual(issues[0]['severity'], 'error')

    def test_hidden_or_invalid_geometry_cannot_claim_a_successful_fit(self):
        raw, measurement = self.fixture()
        for change in ({'comparable': False},
                       {'generated': {**measurement['generated'], 'axis_end': measurement['generated']['anchor']}}):
            value = {**copy.deepcopy(measurement), **change}
            fitted, audit, issues = fit_part(raw, value, CANVAS)
            self.assertEqual(fitted, raw)
            self.assertFalse(audit['applied'])
            self.assertEqual(issues[0]['severity'], 'error')

    def test_clipping_is_rejected_and_transparency_is_preserved(self):
        raw, measurement = self.fixture()
        fitted, _, _ = fit_part(raw, measurement, CANVAS)
        with Image.open(io.BytesIO(fitted)) as image:
            self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 0))
        measurement['reference']['anchor'][0] = .99
        fitted, audit, issues = fit_part(raw, measurement, CANVAS)
        self.assertEqual(fitted, raw)
        self.assertFalse(audit['applied'])
        self.assertEqual(issues[0]['severity'], 'error')


if __name__ == '__main__':
    unittest.main()
