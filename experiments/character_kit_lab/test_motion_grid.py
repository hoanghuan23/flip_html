"""Wrong model-authored grids must never become multi-character animation frames."""
import unittest

from PIL import Image, ImageDraw

from .motion_grid import align_grounded_frames, slice_motion_sheet


class MotionGridTests(unittest.TestCase):
    def sheet(self, columns, rows):
        image = Image.new('RGBA', (columns * 80, rows * 100))
        draw = ImageDraw.Draw(image)
        for index in range(columns * rows):
            x, y = index % columns * 80, index // columns * 100
            draw.rectangle((x + 20, y + 10, x + 59, y + 89), fill=(20 * index, 80, 100, 255))
        return image

    def test_correct_grid_keeps_reviewed_pixels(self):
        sheet = self.sheet(3, 2)
        images, grid = slice_motion_sheet(sheet, 6, 3, 2, (80, 100), loop=True)
        self.assertFalse(grid['adjusted'])
        for index, image in enumerate(images):
            x, y = index % 3 * 80, index // 3 * 100
            self.assertEqual(image.tobytes(), sheet.crop((x, y, x + 80, y + 100)).tobytes())

    def test_four_by_three_sheet_is_sampled_into_six_clean_frames(self):
        sheet = self.sheet(4, 3).resize((240, 200), Image.Resampling.NEAREST)
        for loop, expected in ((True, [0, 2, 4, 6, 8, 10]), (False, [0, 2, 4, 7, 9, 11])):
            images, grid = slice_motion_sheet(sheet, 6, 3, 2, (80, 100), loop=loop)
            self.assertEqual((grid['columns'], grid['rows']), (4, 3))
            self.assertEqual(grid['sourceIndices'], expected)
            for image, index in zip(images, expected):
                self.assertEqual(image.getpixel((40, 50))[:3], (20 * index, 80, 100))
                box = image.getchannel('A').getbbox()
                self.assertGreater(box[0], 0)
                self.assertLess(box[2], 80)
                self.assertGreater(box[1], 0)
                self.assertLess(box[3], 100)

    def test_unclear_grid_fails_instead_of_exporting_broken_crops(self):
        sheet = Image.new('RGBA', (240, 200), 'red')
        with self.assertRaisesRegex(ValueError, 'không theo đúng lưới'):
            slice_motion_sheet(sheet, 6, 3, 2, (80, 100), loop=True)

    def test_grounded_frame_shifted_within_sheet_is_aligned_without_resizing(self):
        frames = []
        for top in (20, 20, 20, 0):
            image = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(image).rectangle((20, top, 60, top + 70), fill='red')
            frames.append(image)
        aligned, offsets = align_grounded_frames(frames)
        self.assertEqual(offsets, [0, 0, 0, 20])
        self.assertEqual([frame.getchannel('A').getbbox() for frame in aligned], [(20, 20, 61, 91)] * 4)
        self.assertEqual(frames[3].getchannel('A').getbbox(), (20, 0, 61, 71))
