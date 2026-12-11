"""Pixel-level checks for measured shoulder fitting and anatomy rejection."""
import io
import unittest

from PIL import Image, ImageDraw

from .arm_alignment import fit_arm
from .pipeline import extract_layer, png_bytes

CANVAS = (200, 240)


def geometry(shoulder, elbow, wrist, palm):
    return {**{key: [point[i] / (CANVAS[i] - 1) for i in (0, 1)]
               for key, point in zip(('shoulder', 'elbow', 'wrist'), (shoulder, elbow, wrist))},
            'palm_width': palm / CANVAS[0]}


class ArmAlignmentTests(unittest.TestCase):
    def fixture(self):
        reference = geometry((120, 60), (125, 100), (130, 140), 12)
        # Same anatomy enlarged 1.5x, with its shoulder displaced to (110, 45).
        generated = geometry((110, 45), (117.5, 105), (125, 165), 18)
        image = Image.new('RGBA', CANVAS)
        draw = ImageDraw.Draw(image)
        draw.line([(110, 45), (117.5, 105), (125, 165)], fill='#cc4433', width=18)
        draw.ellipse((101, 36, 119, 54), fill='#cc4433')
        draw.ellipse((116, 156, 134, 174), fill='#ffd6ab')
        measure = {'reference': reference, 'generated': generated,
                   'comparable': True, 'reason': 'Visible joints in the same plane.'}
        return png_bytes(image), measure

    def test_oversized_displaced_arm_fits_shoulder_and_preserves_proportions(self):
        raw, measurement = self.fixture()
        aligned, audit, issues = fit_arm(raw, measurement, [120 / 199, 60 / 239], CANVAS)
        self.assertEqual(issues, [])
        self.assertTrue(audit['applied'])
        self.assertAlmostEqual(audit['scale'], 2 / 3)
        self.assertAlmostEqual(audit['palm_ratio'], 1)
        with Image.open(io.BytesIO(aligned)) as image:
            self.assertEqual(image.size, CANVAS)
            self.assertGreater(image.getpixel((120, 60))[3], 200)
            self.assertEqual(image.getpixel((130, 140))[:3], (255, 214, 171))
            self.assertEqual(image.getpixel((125, 165))[3], 0)

    def test_large_hand_is_an_error_even_after_arm_length_is_corrected(self):
        raw, measurement = self.fixture()
        measurement['generated']['palm_width'] *= 1.6
        _, audit, issues = fit_arm(raw, measurement, [.6, .25], CANVAS)
        self.assertTrue(audit['applied'])
        self.assertEqual(issues[0]['severity'], 'error')
        self.assertGreater(audit['palm_ratio'], 1.25)

    def test_inconsistent_bone_lengths_cannot_be_hidden_by_uniform_scale(self):
        raw, measurement = self.fixture()
        measurement['generated']['elbow'] = [112 / 199, 65 / 239]
        _, _, issues = fit_arm(raw, measurement, [.6, .25], CANVAS)
        self.assertEqual(issues[0]['severity'], 'error')

    def test_uncertain_measurement_keeps_original_pixels_and_requires_review(self):
        raw, measurement = self.fixture()
        measurement.update(comparable=False, reason='The tucked hand is hidden.')
        aligned, audit, issues = fit_arm(raw, measurement, [.6, .25], CANVAS)
        self.assertEqual(aligned, raw)
        self.assertFalse(audit['applied'])
        self.assertEqual(issues[0]['severity'], 'warning')

    def test_clipping_or_extreme_scale_is_rejected_without_changing_pixels(self):
        raw, measurement = self.fixture()
        aligned, audit, issues = fit_arm(raw, measurement, [.98, .25], CANVAS)
        self.assertEqual(aligned, raw)
        self.assertFalse(audit['applied'])
        self.assertEqual(issues[0]['severity'], 'error')
        measurement['generated']['wrist'] = [111 / 199, 50 / 239]
        measurement['generated']['elbow'] = [110 / 199, 47 / 239]
        aligned, audit, issues = fit_arm(raw, measurement, [.6, .25], CANVAS)
        self.assertEqual(aligned, raw)
        self.assertFalse(audit['applied'])
        self.assertEqual(issues[0]['severity'], 'error')

    def test_faint_noise_or_one_opaque_pixel_cannot_pass_joint_check(self):
        image = Image.new('RGBA', CANVAS)
        draw = ImageDraw.Draw(image)
        draw.rectangle((140, 120, 160, 200), fill='#cc4433')
        draw.rectangle((115, 55, 125, 65), fill=(255, 0, 0, 64))
        draw.point((120, 60), fill=(255, 0, 0, 255))
        _, metadata = extract_layer(png_bytes(image), 'arm_L',
                                    {'shoulder_L': [120 / 199, 60 / 239]}, CANVAS)
        self.assertEqual(metadata['checks'][0]['severity'], 'error')


if __name__ == '__main__':
    unittest.main()
