"""Wrong model-authored grids must never become multi-character animation frames."""
import unittest

from PIL import Image, ImageDraw

from .motion_grid import (align_ground_contacts, align_grounded_frames, align_stationary_feet,
                          normalize_character_scale, slice_motion_sheet)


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

    def test_sparse_incorrect_grid_cannot_pass_just_because_cuts_are_clear(self):
        sheet = Image.new('RGBA', (240, 400))
        draw = ImageDraw.Draw(sheet)
        for row in range(2):
            for col in range(4):
                x, y = 20 + 60 * col, 142 + 42 * row
                draw.rectangle((x, y, x + 12, y + 25), fill='red')
        with self.assertRaises(ValueError):
            slice_motion_sheet(sheet, 10, 3, 4, (80, 100), loop=False)

    def packed_sheet(self, *, missing=None, extra=False, overlap=False):
        sheet = Image.new('RGBA', (240, 300))
        draw = ImageDraw.Draw(sheet)
        for index in range(9 if extra else 8):
            if index == missing:
                continue
            x, y = 80 + index % 3 * 40, index // 3 * 100
            # A small intentional root shift in one pose must survive slicing.
            if index == 3:
                x -= 2
            draw.rectangle((x, y + 10, x + (42 if overlap else 29), y + 89),
                           fill=(20 * index, 80, 100, 255))
        return sheet

    def test_packed_columns_in_large_outer_margins_keep_all_eight_phases(self):
        images, grid = slice_motion_sheet(self.packed_sheet(), 8, 3, 3, (80, 100), loop=False)
        self.assertTrue(grid['recoveredGutters'])
        self.assertEqual(grid['sourceIndices'], list(range(8)))
        self.assertEqual(len(images), 8)
        boxes = [image.getchannel('A').getbbox() for image in images]
        for i, (image, box) in enumerate(zip(images, boxes)):
            self.assertEqual(image.getpixel((40, 50))[:3], (20 * i, 80, 100))
            self.assertEqual((box[2] - box[0], box[3] - box[1]), (30, 80))
            self.assertTrue(0 < box[0] < box[2] < 80)
        self.assertEqual(boxes[3][0] - boxes[0][0], -2)
        self.assertEqual(grid['sourceRects'][0][:1], grid['sourceRects'][3][:1])

    def test_packed_grid_does_not_hide_missing_extra_or_overlapping_poses(self):
        for options in ({'missing': 4}, {'extra': True}, {'overlap': True}):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    slice_motion_sheet(self.packed_sheet(**options), 8, 3, 3, (80, 100), loop=False)

    def test_underfilled_frames_gain_one_shared_scale_without_losing_root_motion(self):
        frames = []
        for x, width in ((30, 24), (33, 26), (27, 22)):
            frame = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(frame).rectangle((x, 40, x + width - 1, 63), fill='red')
            frames.append(frame)
        resized, scale = normalize_character_scale(frames)
        self.assertGreater(scale, 1.25)
        boxes = [frame.getchannel('A').getbbox() for frame in resized]
        self.assertGreater(min(box[2] - box[0] for box in boxes), 40)
        self.assertAlmostEqual((boxes[1][0] - boxes[0][0]) / scale, 3, delta=1)
        self.assertTrue(all(box[2] <= 80 and box[3] <= 100 for box in boxes))
        self.assertEqual([frame.getchannel('A').getbbox() for frame in frames],
                         [(30, 40, 54, 64), (33, 40, 59, 64), (27, 40, 49, 64)])

    def test_well_framed_motion_is_not_resized(self):
        frame = Image.new('RGBA', (80, 100))
        ImageDraw.Draw(frame).rectangle((12, 12, 67, 88), fill='red')
        resized, scale = normalize_character_scale([frame])
        self.assertIsNone(scale)
        self.assertIs(resized[0], frame)

    def test_running_contact_frames_share_floor_without_flattening_flight(self):
        bottoms = [90, 87, 78, 75, 78, 75, 73, 77]
        grounded = [True, True, False, True, True, True, False, True]
        frames = []
        for bottom in bottoms:
            frame = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(frame).rectangle((20, bottom - 20, 60, bottom - 1), fill='red')
            frames.append(frame)
        aligned, offsets = align_ground_contacts(
            frames, [{'grounded': value} for value in grounded], loop=True)
        result_bottoms = [frame.getchannel('A').getbbox()[3] for frame in aligned]
        self.assertEqual([result_bottoms[index] for index, value in enumerate(grounded) if value],
                         [88] * sum(grounded))
        self.assertTrue(all(result_bottoms[index] < 88 for index, value in enumerate(grounded) if not value))
        self.assertEqual(result_bottoms[-1], result_bottoms[0])
        self.assertEqual(offsets[0], -2)

    def test_old_pose_labels_identify_ground_contacts(self):
        frames = []
        for bottom in (90, 78, 76, 74):
            frame = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(frame).rectangle((20, bottom - 20, 60, bottom - 1), fill='red')
            frames.append(frame)
        poses = [{'name': name} for name in
                 ('Nén chuẩn bị', 'Bay duỗi dài', 'Chạm đất bằng chân trước', 'Hạ xuống chuẩn bị lặp')]
        aligned, offsets = align_ground_contacts(frames, poses, loop=True)
        self.assertIsNotNone(offsets)
        self.assertEqual([aligned[index].getchannel('A').getbbox()[3] for index in (0, 2, 3)],
                         [88, 88, 88])

    def test_planned_flight_below_ground_is_lifted_before_loop_closure(self):
        bottoms = (90, 90, 90, 85, 90, 90, 90, 98)
        states = (True, True, True, False, True, True, True, False)
        frames = []
        for bottom in bottoms:
            frame = Image.new('RGBA', (80, 100))
            ImageDraw.Draw(frame).rectangle((20, bottom - 20, 60, bottom - 1), fill='red')
            frames.append(frame)
        aligned, offsets = align_ground_contacts(
            frames, [{'grounded': state} for state in states], loop=True)
        result = [frame.getchannel('A').getbbox()[3] for frame in aligned]
        self.assertEqual([result[index] for index, state in enumerate(states) if state], [88] * 6)
        self.assertLess(result[3], 88)
        self.assertLess(result[7], 88)
        self.assertLess(offsets[7], 0)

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

    def test_planted_feet_ignore_changing_head_and_arm_bounds(self):
        frames = []
        for drift, reach in ((0, 0), (-3, 8), (-6, -5)):
            image = Image.new('RGBA', (80, 100))
            draw = ImageDraw.Draw(image)
            draw.rectangle((25 + drift, 50, 54 + drift, 89), fill='red')
            draw.rectangle((20 + drift + reach, 10, 59 + drift + reach, 49), fill='blue')
            frames.append(image)
        originals = [frame.tobytes() for frame in frames]
        aligned, offsets = align_stationary_feet(frames)
        self.assertEqual(offsets, [0, 3, 6])
        for source, result, offset in zip(frames, aligned, offsets):
            self.assertEqual(result.crop((0, 78, 80, 90)).getchannel('A').getbbox(), (25, 0, 55, 12))
            self.assertEqual(result.crop((25 + offset, 10, 50 + offset, 40)).tobytes(),
                             source.crop((25, 10, 50, 40)).tobytes())
        self.assertEqual([frame.tobytes() for frame in frames], originals)

    def test_planted_feet_fail_instead_of_clipping_an_extended_arm(self):
        first, second = Image.new('RGBA', (80, 100)), Image.new('RGBA', (80, 100))
        ImageDraw.Draw(first).rectangle((40, 50, 60, 90), fill='red')
        draw = ImageDraw.Draw(second)
        draw.rectangle((20, 50, 40, 90), fill='red')
        draw.rectangle((40, 20, 75, 30), fill='blue')
        with self.assertRaisesRegex(ValueError, 'cắt mất nhân vật'):
            align_stationary_feet([first, second])
