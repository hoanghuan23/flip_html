"""Offline checks for complete-image edits and the three-call sprite workflow."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pydantic import ValidationError

from .catalog import read_json
from .chat import run_chat
from .models import ChatPlan
from .pipeline import CANVAS, assemble, png_bytes, run
from .test_pipeline import FixtureService, fixture_image


def new_plan(**overrides):
    return {'operation': 'create', 'assistant_message': 'Mình sẽ tạo nhân vật vui vẻ và vẫy chào.',
            'name': 'Vui vẻ, vẫy chào', 'description': 'Mặt cười, tay phải vẫy chào, chân đứng thẳng.',
            'mode': 'new_pose', 'base_preset_id': None, 'pose_instruction': 'Smiling, waving right arm.',
            'changes': [], **overrides}


class ChatFixtureService(FixtureService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = None
        self.requests = {}

    def vision(self, label, prompt, references, schema):
        self.calls.append((label, len(references)))
        self.requests[label] = (prompt, list(references))
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        if label == 'chat_plan':
            context = json.loads(prompt.split('\nCONTEXT:\n')[1])
            value = self.plan or (new_plan(mode='replace_parts', name='Buồn hơn', description='Buồn hơn, giữ nguyên tư thế.',
                    base_preset_id=context['selected_preset_id'], pose_instruction='',
                    changes=[{'slot': 'head', 'instruction': 'Sadder face; keep the pose.'}])
                    if context['available'] else new_plan())
        else:
            value = self.review
        return schema.model_validate(value).model_dump()

    def image(self, label, prompt, references, canvas):
        self.calls.append((label, len(references)))
        self.requests[label] = (prompt, list(references))
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        assert label == 'chat_pose', 'Single poses must never generate body parts'
        image = Image.open(io.BytesIO(fixture_image('master'))).convert('RGBA')
        ImageDraw.Draw(image).rectangle((370, 170, 400, 195), fill='#cc00ee')
        return png_bytes(image)


def run_plan():
    phases = ['Chân trái tiếp đất', 'Chân trái chịu lực', 'Bay, chân phải vươn',
              'Chân phải tiếp đất', 'Chân phải chịu lực', 'Bay, chân trái vươn']
    return new_plan(name='Chu kỳ chạy', description='Một chu kỳ chạy tại chỗ.',
                    pose_instruction='One in-place loop, fixed scale and baseline.',
                    pose_set=[{'name': name, 'description': name,
                               'pose_instruction': f'Phase {i}/6: {name}. Opposite arm advances.'}
                              for i, name in enumerate(phases)])


class CycleFixtureService(ChatFixtureService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = run_plan()
        self.repeat = False
        self.empty = False

    def image(self, label, prompt, references, canvas):
        self.calls.append((label, len(references)))
        self.requests[label] = (prompt, list(references))
        assert label == 'chat_cycle_sheet', 'A cycle must generate only one complete sheet'
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        image = Image.new('RGBA', canvas)
        source = Image.open(io.BytesIO(fixture_image('master'))).convert('RGBA')
        for i in range(len(self.plan['pose_set'])):
            if self.empty and i == 2:
                continue
            cell = source.copy()
            ImageDraw.Draw(cell).rectangle((370, 170, 400, 195), fill=(0 if self.repeat else 30 * i, 100, 200, 255))
            image.alpha_composite(cell, (i % 3 * cell.width, i // 3 * cell.height))
        return png_bytes(image)


def offline_cycle_chat(*args, **kwargs):
    return run_chat(*args, **kwargs, service_factory=CycleFixtureService)


def offline_chat(*args, **kwargs):
    return run_chat(*args, **kwargs, service_factory=ChatFixtureService)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'input.png'
        self.source.write_bytes(fixture_image('master'))
        self.kit = self.root / 'kit'
        run(self.source, self.kit, service_factory=FixtureService, emit=lambda message: None)
        self.service = ChatFixtureService(self.kit)

    def chat(self, number=1, text='Cho nhân vật vui vẻ, vẫy chào.', **kwargs):
        request = {'id': f'{number:032x}', 'text': text, 'basePresetId': None,
                   'history': [], 'createdAt': '2026-12-11T10:00:00+00:00', **kwargs}
        return run_chat(self.kit, request, service_factory=lambda *a, **kw: self.service, emit=lambda message: None)

    def test_single_pose_is_one_complete_image_with_three_calls(self):
        result = self.chat()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_pose', 'chat_review'])
        self.assertEqual(result['parts'], {})
        self.assertEqual(result['preset']['kind'], 'image')
        self.assertFalse((self.kit / 'parts').exists())
        self.assertFalse((self.kit / '_internal/layers').exists())
        config = read_json(self.kit / 'character_presets.json')
        self.assertIn(result['presetId'], config['presets'])
        image = assemble(self.kit, result['preset'], read_json(self.kit / 'layout.json'))
        self.assertEqual(image.getpixel((384, 180)), (204, 0, 238, 255))

    def test_followup_edits_the_selected_complete_image(self):
        first = self.chat()
        before = (self.kit / first['image']).read_bytes()
        self.service.calls.clear()
        second = self.chat(number=2, text='Buồn hơn.', basePresetId=first['presetId'])
        self.assertEqual(second['preset']['kind'], 'image')
        self.assertEqual(self.service.calls, [('chat_plan', 3), ('chat_pose', 3), ('chat_review', 3)])
        self.assertEqual((self.kit / first['image']).read_bytes(), before)
        self.assertEqual(len(read_json(self.kit / 'character_presets.json')['presets']), 2)

    def test_props_and_clothing_request_reaches_image_and_review_even_if_plan_omits_details(self):
        # The raw request must survive a planner that only summarizes the pose.
        self.service.plan = new_plan()
        text = 'Nhân vật mặt cười, mặc áo blouse trắng, tay trái cầm sách, tay phải cầm kính lúp.'
        result = self.chat(text=text)
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_pose', 'chat_review'])
        for label in ('chat_pose', 'chat_review'):
            prompt, _ = self.service.requests[label]
            self.assertIn('\nUSER REQUEST:\n' + text, prompt)
        review_prompt, _ = self.service.requests['chat_review']
        plan = json.loads(review_prompt.split('\nPLAN:\n')[1].split('\nUSER REQUEST:\n')[0])
        self.assertEqual(plan['pose_instruction'], self.service.plan['pose_instruction'])

    def test_followup_prop_removal_and_outfit_edit_use_same_base_for_generation_and_review(self):
        first = self.chat(text='Mặc áo blouse trắng, tay trái cầm sách, tay phải cầm kính lúp.')
        before = (self.kit / first['image']).read_bytes()
        self.service.calls.clear()
        text = 'Bỏ kính lúp, đổi áo sang màu đỏ; giữ sách và tư thế.'
        self.chat(number=2, text=text, basePresetId=first['presetId'])
        image_prompt, image_refs = self.service.requests['chat_pose']
        review_prompt, review_refs = self.service.requests['chat_review']
        self.assertEqual(image_refs[2], review_refs[2])
        self.assertEqual(review_refs[2].read_bytes(), before)
        self.assertIn('Reference 3 is the selected previous pose', review_prompt)
        self.assertIn(text, image_prompt)
        self.assertIn(text, review_prompt)
        self.assertEqual((self.kit / first['image']).read_bytes(), before)

    def test_question_returns_a_reply_without_creating_images(self):
        self.service.plan = new_plan(operation='reply', name='', description='', pose_instruction='', assistant_message='Đây là ảnh tư thế.')
        result = self.chat(text='Preset là gì?')
        self.assertEqual(result['operation'], 'reply')
        self.assertEqual(self.service.calls, [('chat_plan', 2)])
        self.assertFalse((self.kit / 'character_presets.json').exists())

    def test_review_failure_can_resume_without_regenerating_the_image(self):
        self.service.fail_at = 'chat_review'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'):
            self.chat()
        self.assertFalse((self.kit / 'character_presets.json').exists())
        self.service.fail_at = None
        self.service.calls.clear()
        self.assertEqual(self.chat()['status'], 'review_passed')
        self.assertEqual(self.service.calls, [('chat_review', 2)])
        self.service.calls.clear()
        self.chat()
        self.assertEqual(self.service.calls, [])

    def test_failed_image_never_publishes_a_partial_preset(self):
        self.service.fail_at = 'chat_pose'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'):
            self.chat()
        self.assertFalse((self.kit / 'character_presets.json').exists())

    def test_visual_errors_override_passed_true(self):
        self.service.review = {'passed': True, 'summary': 'Thiếu tay.', 'issues': [
            {'target': 'pose', 'severity': 'error', 'detail': 'Missing arm.'}]}
        self.assertEqual(self.chat()['status'], 'needs_revision')


class RunCycleTests(unittest.TestCase):
    # Reuse setup, but test the cycle workflow separately below.
    def setUp(self):
        ChatTests.setUp(self)
        self.service = CycleFixtureService(self.kit)

    chat = ChatTests.chat

    def cycle(self):
        return self.chat(text='Tạo dáng chạy cho nhân vật.')

    def test_cycle_crops_the_authored_sheet_in_exact_order_with_three_calls(self):
        result = self.cycle()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_cycle_sheet', 'chat_set_review'])
        animation = result['animation']
        self.assertEqual(animation['frameCount'], 6)
        self.assertEqual(animation['workflow'], 'sprite_sheet')
        self.assertFalse((self.kit / 'parts').exists())
        with Image.open(self.kit / animation['sprite']) as sprite:
            for i, frame in enumerate(animation['frames']):
                self.assertEqual(frame['phase'], i / 6)
                with Image.open(self.kit / frame['image']) as image:
                    x, y, w, h = frame['rect']
                    self.assertEqual(sprite.crop((x, y, x + w, y + h)).tobytes(), image.tobytes())
                    self.assertEqual(image.getpixel((384, 180)), (30 * i, 100, 200, 255))
        self.assertEqual(len(read_json(self.kit / 'character_presets.json')['presets']), 6)
        self.service.calls.clear()
        self.assertEqual(self.cycle()['animation'], animation)
        self.assertEqual(self.service.calls, [])

    def test_resume_reuses_sheet_and_plan_after_review_failure(self):
        self.service.fail_at = 'chat_set_review'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'):
            self.cycle()
        author = self.kit / '_internal/chat' / f'{1:032x}' / 'run_cycle_sheet.png'
        before = author.read_bytes()
        self.service.calls.clear()
        self.service.fail_at = None
        result = self.cycle()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(self.service.calls, [('chat_set_review', 3)])
        self.assertEqual(author.read_bytes(), before)

    def test_duplicate_frames_cannot_pass_even_if_review_says_passed(self):
        self.service.repeat = True
        result = self.cycle()
        self.assertEqual(result['status'], 'needs_revision')
        self.assertFalse(result['report']['technical_passed'])
        self.assertEqual(len(result['report']['cycle_checks']), 5)

    def test_empty_cell_is_flagged_and_cannot_pass(self):
        self.service.empty = True
        result = self.cycle()
        self.assertEqual(result['status'], 'needs_revision')
        self.assertTrue(any(issue['target'] == '3' for issue in result['report']['cycle_checks']))

    def test_rejected_loop_review_flags_all_frames(self):
        self.service.review = {'passed': True, 'summary': 'Vòng lặp giật.', 'issues': [
            {'target': '6 -> 1', 'severity': 'error', 'detail': 'Loop jumps.'}]}
        result = self.cycle()
        self.assertEqual(result['status'], 'needs_revision')
        self.assertTrue(all(frame['status'] == 'needs_revision' for frame in result['animation']['frames']))

    def test_selected_cycle_frame_can_be_edited_as_one_complete_image(self):
        cycle = self.cycle()
        preset = cycle['poses'][3]['presetId']
        self.service = ChatFixtureService(self.kit)
        edited = self.chat(number=2, text='Giữ dáng này, cười hơn.', basePresetId=preset)
        self.assertEqual(edited['preset']['kind'], 'image')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_pose', 'chat_review'])

    def test_cycle_passes_selected_appearance_and_alternate_view_to_generation_and_review(self):
        self.service = ChatFixtureService(self.kit)
        first = self.chat(text='Mặc áo đỏ, tay trái cầm sách.')
        before = (self.kit / first['image']).read_bytes()
        alternate = self.kit / '_internal/references/left.png'
        alternate.parent.mkdir(parents=True, exist_ok=True)
        alternate.write_bytes(fixture_image('master'))
        self.service = CycleFixtureService(self.kit)
        text = 'Cho nhân vật chạy, giữ áo đỏ và sách ở tay trái.'
        result = self.chat(number=2, text=text, basePresetId=first['presetId'])
        self.assertEqual(result['animation']['frameCount'], 6)
        self.assertEqual(self.service.calls, [('chat_plan', 4), ('chat_cycle_sheet', 4), ('chat_set_review', 5)])
        image_prompt, image_refs = self.service.requests['chat_cycle_sheet']
        review_prompt, review_refs = self.service.requests['chat_set_review']
        self.assertEqual(image_refs[2], review_refs[3])
        self.assertEqual(review_refs[3].read_bytes(), before)
        self.assertEqual(image_refs[-1], alternate)
        self.assertEqual(review_refs[-1], alternate)
        self.assertIn('Reference 3 is the selected previous pose', image_prompt)
        self.assertIn('Reference 4 is the selected previous pose', review_prompt)
        self.assertIn('\nUSER REQUEST:\n' + text, image_prompt)
        self.assertIn('\nUSER REQUEST:\n' + text, review_prompt)
        self.assertEqual((self.kit / first['image']).read_bytes(), before)

    def test_plan_rejects_incomplete_or_duplicate_cycles(self):
        plan = run_plan()
        ChatPlan.model_validate(plan)
        for changed in ({'pose_set': plan['pose_set'][:3]}, {'pose_set': [plan['pose_set'][0]] * 6}):
            with self.assertRaises(ValidationError): ChatPlan.model_validate({**plan, **changed})


if __name__ == '__main__':
    unittest.main()
