"""Offline checks for complete-image edits and the three-call sprite workflow."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pydantic import ValidationError
from image_asset_generator import ImageServiceError

from .catalog import read_json
from .chat import explicitly_requests_motion, image_checks, prepare_context, run_chat, saved_plan
from .models import ChatPlan
from .pipeline import CANVAS, png_bytes, run
from .test_pipeline import FixtureService, fixture_image


def new_plan(**overrides):
    return {'operation': 'create', 'assistant_message': 'Mình sẽ tạo nhân vật vui vẻ và vẫy chào.',
            'name': 'Vui vẻ, vẫy chào', 'description': 'Mặt cười, tay phải vẫy chào, chân đứng thẳng.',
            'mode': 'new_pose', 'pose_instruction': 'Smiling, waving right arm.', **overrides}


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
            context = json.loads(prompt.split('\nCONTEXT:\n')[1]) if '\nCONTEXT:\n' in prompt else {}
            value = self.plan or (new_plan(name='Buồn hơn', description='Buồn hơn, giữ nguyên tư thế.',
                    pose_instruction='Sadder face; keep the pose.')
                    if context.get('selected_preset') else new_plan())
        else:
            value = self.review
        return schema.model_validate(value).model_dump()

    def image(self, label, prompt, references, canvas):
        self.calls.append((label, len(references)))
        self.requests[label] = (prompt, list(references))
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        assert label == 'chat_pose', 'Single poses generate one complete image'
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


def motion_plan(name, phases, *, loop=False):
    return new_plan(name=name, description=f'Chuyển động {name}.',
                    pose_instruction=f'{name}: ' + ' → '.join(phases), loop=loop,
                    pose_set=[{'name': phase, 'description': phase,
                               'pose_instruction': f'{name}, pha {i + 1}: {phase}.'}
                              for i, phase in enumerate(phases)])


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
            ImageDraw.Draw(cell).rectangle((370, 170, 400, 195), fill=(0 if self.repeat else 30 * i % 256, 100, 200, 255))
            image.alpha_composite(cell, (i % 3 * cell.width, i // 3 * cell.height))
        return png_bytes(image)


def offline_cycle_chat(*args, **kwargs):
    return run_chat(*args, **kwargs, service_factory=CycleFixtureService)


def offline_chat(*args, **kwargs):
    return run_chat(*args, **kwargs, service_factory=ChatFixtureService)


def offline_jump_chat(*args, **kwargs):
    def factory(*args, **kwargs):
        service = CycleFixtureService(*args, **kwargs)
        service.plan = motion_plan('Nhảy một lần', ['Chuẩn bị', 'Bật lên', 'Trên không', 'Tiếp đất'])
        return service
    return run_chat(*args, **kwargs, service_factory=factory)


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

    def test_saved_whole_image_plan_resumes(self):
        path = self.kit / 'plan.json'
        value = new_plan()
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        self.assertEqual(saved_plan(path)['mode'], 'new_pose')
        value['mode'] = 'invalid'
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        self.assertIsNone(saved_plan(path))

    def test_source_only_context_does_not_send_saved_presets_or_history(self):
        first = self.chat()
        config_path = self.kit / 'character_presets.json'
        config = read_json(config_path)
        for index in range(238):
            config['presets'][f'old_{index}'] = first['preset']
        config_path.write_text(json.dumps(config), encoding='utf-8')
        turn = self.kit / '_internal/chat' / ('f' * 32)
        request = {'text': 'Tạo chuyển động nâng tay.', 'sourceOnly': True,
                   'basePresetId': first['presetId'],
                   'history': [{'role': 'assistant', 'text': 'Old pose', 'presetId': first['presetId']}]}
        context = prepare_context(self.kit, request, turn, reference_only=True)
        self.assertEqual(context['history'], [])
        self.assertIsNone(context['selected_preset'])
        self.assertEqual(context['config'], {'presets': {}})
        saved = read_json(turn / 'context.json')
        self.assertNotIn('config', saved)
        self.assertIsNone(saved['selected_preset'])
        self.assertNotIn('available', saved)

    def test_large_kit_only_sends_the_selected_frame_metadata(self):
        from unittest.mock import patch

        result = self.chat(text='Tạo một dáng đang đứng.')
        config_path = self.kit / 'character_presets.json'
        config = read_json(config_path)
        preset_id = result['presetId']
        for index in range(10_000):
            config['presets'][f'other_{index}'] = {**result['preset'], 'description': 'Không gửi mô tả này.'}
        config['animations'] = {'motion': {'frames': [{'presetId': preset_id}]}}
        config_path.write_text(json.dumps(config), encoding='utf-8')
        turn = self.kit / '_internal/chat' / ('f' * 32)
        history = [{'role': 'assistant', 'text': 'Kết quả trước đó.', 'presetId': 'missing'},
                   {'role': 'assistant', 'text': 'Ảnh đang sửa.', 'presetId': preset_id}]
        request = {'text': 'Cười hơn.', 'history': history}
        from .catalog import safe_file
        with patch('backend.character_kit.chat.safe_file', wraps=safe_file) as checks:
            context = prepare_context(self.kit, request, turn)
        self.assertEqual(checks.call_count, 1)
        self.assertEqual(context['selected_preset']['id'], preset_id)
        saved = read_json(turn / 'context.json')
        self.assertEqual(saved, {'request': request['text'], 'history': history,
                                 'selected_preset': context['selected_preset']})

        self.service.plan = new_plan(operation='reply', assistant_message='Đã hiểu yêu cầu.')
        self.chat(number=2, text=request['text'], basePresetId=preset_id)
        prompt, references = self.service.requests['chat_plan']
        sent = json.loads(prompt.split('\nCONTEXT:\n')[1])
        self.assertEqual(sent['selected_preset'], context['selected_preset'])
        self.assertNotIn('Không gửi mô tả này.', prompt)
        self.assertEqual(sum(path.name == 'selected_reference.png' for path in references), 1)

    def test_complete_screenplay_pose_skips_planner_but_keeps_semantic_review(self):
        text = 'Đứng nhìn sang trái, mặc áo xanh và mỉm cười.'
        result = self.chat(text=text, sourceOnly=True,
                           screenplayCue={'kind': 'pose', 'view': 'side_left', 'description': text, 'direct': True})
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(result['preset']['view'], 'side_left')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_pose', 'chat_review'])
        self.assertIn(text, self.service.requests['chat_pose'][0])

    def test_appearance_reference_reaches_generator_and_reviewer_for_new_shot(self):
        import hashlib
        text = 'Ngồi xuống, giữ trang phục hiện tại.'
        reference = self.kit / 'source.png'
        result = self.chat(text=text, sourceOnly=True,
            screenplayCue={'kind': 'pose', 'view': 'front', 'description': text, 'direct': True},
            appearanceReference={'path': str(reference), 'sha256': hashlib.sha256(reference.read_bytes()).hexdigest()})
        self.assertEqual(result['status'], 'review_passed')
        for label in ('chat_pose', 'chat_review'):
            prompt, images = self.service.requests[label]
            self.assertIn('APPEARANCE REFERENCE', prompt)
            self.assertIn('current cue for posture, gesture', prompt)
            self.assertEqual(images[-1].name, 'appearance_reference.png')

    def test_technical_failure_does_not_call_semantic_reviewer(self):
        with patch('backend.character_kit.chat.image_checks', return_value=[
                {'severity': 'error', 'target': 'pose', 'detail': 'Invalid silhouette.'}]):
            result = self.chat()
        self.assertEqual(result['status'], 'needs_revision')
        self.assertNotIn('chat_review', self.service.requests)

    def test_source_only_generation_references_original_and_optional_last_frame(self):
        import hashlib
        first = self.chat()
        other_view = self.kit / '_internal/references/back.png'
        other_view.parent.mkdir(parents=True, exist_ok=True)
        other_view.write_bytes(fixture_image('master'))
        prior = self.kit / first['image']
        composition = {'version': 2, 'external_assets': [
            {'id': 'DISPLAY', 'name': 'Màn hình', 'category': 'object',
             'description': 'Unrelated display design ' * 200},
            {'id': 'TABLE', 'name': 'Bàn', 'category': 'object',
             'description': 'The surface supports the hand.'}],
            'included_assets': [], 'interactions': [
                {'assetId': 'TABLE', 'owner': 'scene', 'relation': 'support', 'start': 0, 'end': 1}],
            'continuity': {'start': 'standing', 'end': 'standing', 'instruction': 'Giữ nguyên chân.'}}
        self.service = CycleFixtureService(self.kit)
        self.service.plan = motion_plan('Nâng tay', ['Hạ tay', 'Nâng tay', 'Chỉ tay'])
        for number, continuity, support in ((2, False, False), (3, True, False), (4, True, True)):
            with self.subTest(continuity=continuity, support=support):
                request = {'id': f'{number:032x}', 'text': 'Tạo chuyển động nâng tay.',
                           'sourceOnly': True, 'basePresetId': first['presetId'],
                           'history': [{'role': 'assistant', 'text': 'OLD HISTORY', 'presetId': first['presetId']}],
                           'composition': composition, 'createdAt': '2026-12-11T10:00:00+00:00'}
                if continuity:
                    request['continuityReference'] = {'path': str(prior),
                        'sha256': hashlib.sha256(prior.read_bytes()).hexdigest()}
                if support:
                    request['sceneReferences'] = [{'path': str(prior),
                        'sha256': hashlib.sha256(prior.read_bytes()).hexdigest(), 'assetId': 'TABLE'}]
                result = run_chat(self.kit, request, reference_only=True,
                                  service_factory=lambda *a, **kw: self.service, emit=lambda _: None)
                expected = ['source.png'] + (['continuity_reference.png'] if continuity else [])
                for label in ('chat_plan', 'chat_cycle_sheet'):
                    prompt, refs = self.service.requests[label]
                    expected_refs = ([expected[0], 'scene_reference_0.png', *expected[1:]]
                                     if label == 'chat_plan' and support else expected)
                    self.assertEqual([p.name for p in refs], expected_refs)
                    self.assertNotIn('OLD HISTORY', prompt)
                    self.assertNotIn('Unrelated display design', prompt)
                    self.assertIn('The surface supports the hand.', prompt)
                    self.assertIn('Tạo chuyển động nâng tay.', prompt)
                self.assertEqual(result['animation']['composition'], composition)

    def test_single_pose_is_one_complete_image_with_three_calls(self):
        result = self.chat()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_pose', 'chat_review'])
        self.assertEqual(result['preset']['kind'], 'image')
        config = read_json(self.kit / 'character_presets.json')
        self.assertIn(result['presetId'], config['presets'])
        image = Image.open(self.kit / result['preset']['image']).convert('RGBA')
        self.assertEqual(image.getpixel((384, 180)), (204, 0, 238, 255))

    def test_static_composite_is_one_landscape_png_with_original_identity_review(self):
        from character_composition import STATIC_CANVAS
        composition = {'version': 2, 'included_assets': [{'id': 'HAMMOCK'}, {'id': 'TABLE'}],
            'external_assets': [{'id': 'BEACH'}], 'interactions': [],
            'static_composite': {'description': 'Nằm võng cạnh bàn.', 'canvas': list(STATIC_CANVAS)}}

        def landscape(label, prompt, references, canvas):
            self.service.calls.append((label, len(references)))
            self.service.requests[label] = (prompt, list(references))
            self.assertEqual(canvas, STATIC_CANVAS)
            image = Image.new('RGBA', canvas, (200, 0, 0, 0))
            image.alpha_composite(Image.open(io.BytesIO(fixture_image('master'))), (384, 0))
            return png_bytes(image)

        self.service.image = landscape
        for number, passed in enumerate((True, False), 1):
            self.service.calls.clear()
            self.service.review = {'passed': passed, 'summary': 'Đạt.' if passed else 'Sai nhận diện.',
                'issues': [] if passed else [{'target': 'identity', 'severity': 'error',
                                             'detail': 'Tự thêm áo và đổi hình dáng tay chân.'}]}
            result = self.chat(number=number, text='Tạo ảnh tư thế tĩnh nằm võng cạnh bàn.',
                               sourceOnly=True, composition=composition)
            self.assertEqual(result['status'], 'review_passed' if passed else 'needs_revision')
            self.assertNotIn('animation', result)
            with Image.open(self.kit / result['image']) as image:
                self.assertEqual(image.size, STATIC_CANVAS)
            self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_pose', 'chat_review'])
            for label in ('chat_plan', 'chat_pose', 'chat_review'):
                prompt, references = self.service.requests[label]
                self.assertEqual(references[0], self.kit / 'source.png')
                self.assertIn('ORIGINAL CHARACTER AUTHORITY', prompt)
                self.assertIn('Never invent a hat, shirt, shorts, shoes', prompt)
            self.assertIn('STATIC COMPOSITE REVIEW', self.service.requests['chat_review'][0])
            review_reference = self.service.requests['chat_review'][1][1]
            self.assertEqual(review_reference.name, 'pose_review.png')
            with Image.open(review_reference) as image:
                self.assertEqual(image.mode, 'RGB')
                self.assertEqual(image.getpixel((0, 0)), (242, 242, 242))
            self.assertEqual(read_json(self.kit / 'character_presets.json')['presets'][result['presetId']]['composition'],
                             composition)

    def test_static_composite_cannot_become_a_motion_sheet(self):
        self.service.plan = run_plan()
        self.service.image = lambda *args: self.fail('Static composites cannot generate motion')
        with self.assertRaisesRegex(ValueError, 'Cụm tĩnh'):
            self.chat(text='Tạo ảnh tư thế tĩnh.', composition={'static_composite': {'description': 'Nghỉ ngơi.'}})

    def test_only_planted_foot_gestures_correct_horizontal_drift(self):
        for number, locked in enumerate((False, True), 1):
            with self.subTest(lock_feet=locked):
                self.service = CycleFixtureService(self.kit)
                if locked:
                    self.service.plan = motion_plan('Xoay đầu', ['Nhìn trước', 'Bắt đầu trái', 'Nhìn trái',
                        'Về giữa', 'Bắt đầu phải', 'Nhìn phải'], loop=True)
                self.service.plan['lock_feet'] = locked
                original = self.service.image
                def shifted(label, prompt, references, canvas):
                    source = Image.open(io.BytesIO(original(label, prompt, references, canvas))).convert('RGBA')
                    result = Image.new('RGBA', source.size)
                    for i in range(6):
                        x, y = i % 3 * CANVAS[0], i // 3 * CANVAS[1]
                        cell = source.crop((x, y, x + CANVAS[0], y + CANVAS[1]))
                        moved = Image.new('RGBA', cell.size)
                        moved.paste(cell, (-20 * (i % 3), 0))
                        result.paste(moved, (x, y))
                    return png_bytes(result)
                self.service.image = shifted
                result = self.chat(number=number, text='Tạo GIF xoay đầu' if locked else 'Tạo GIF chạy tại chỗ')
                boxes = [Image.open(self.kit / frame['image']).getchannel('A').getbbox()
                         for frame in result['animation']['frames']]
                self.assertEqual([box[0] - boxes[0][0] for box in boxes],
                                 [0] * 6 if locked else [0, -20, -40, 0, -20, -40])
                grid = result['animation']['sourceGrid']
                self.assertEqual(grid.get('horizontalOffsets'), [0, 20, 40, 0, 20, 40] if locked else None)

    def test_foot_lock_rejects_airborne_or_changing_support(self):
        for settings in ({'airborne': True}, {'align_ground': False}):
            with self.subTest(settings=settings), self.assertRaises(ValidationError):
                ChatPlan.model_validate({**run_plan(), 'lock_feet': True, **settings})

    def test_alpha_residue_is_warning_but_real_edge_contact_still_blocks(self):
        source = Image.open(io.BytesIO(fixture_image('master'))).convert('RGBA')
        for alpha, severity in ((24, 'warning'), (32, 'error'), (255, 'error')):
            with self.subTest(alpha=alpha):
                image = source.copy()
                image.putpixel((0, 500), (255, 0, 0, alpha))
                checks = image_checks(png_bytes(image), '1')
                self.assertEqual([row['severity'] for row in checks], [severity])
        self.assertEqual(image_checks(png_bytes(Image.new('RGBA', CANVAS)), '1')[0]['severity'], 'error')

    def test_warning_only_sheet_is_usable_and_raw_pixels_remain_unchanged(self):
        self.service = CycleFixtureService(self.kit)
        original = self.service.image
        def residue(label, prompt, references, canvas):
            image = Image.open(io.BytesIO(original(label, prompt, references, canvas))).convert('RGBA')
            for i in range(6):
                image.putpixel((i % 3 * CANVAS[0], i // 3 * CANVAS[1] + 500), (255, 0, 0, 24))
            return png_bytes(image)
        self.service.image = residue
        self.service.review = {'passed': True, 'summary': 'Động tác đủ rõ, nhịp hơi nhỏ.',
            'issues': [{'target': '2→3', 'severity': 'warning', 'detail': 'Khoảng rút ngón hơi nhỏ.'}]}
        result = self.chat(text='Tạo GIF bấm điện thoại nhiều lần')
        self.assertEqual(result['status'], 'review_passed')
        self.assertTrue(result['report']['technical_passed'])
        self.assertEqual(len(result['report']['cycle_checks']), 6)
        for frame in result['animation']['frames']:
            with Image.open(self.kit / frame['image']) as image:
                self.assertEqual(image.getpixel((0, 500)), (255, 0, 0, 24))
        self.assertIn('PRACTICAL ACCEPTANCE', self.service.requests['chat_set_review'][0])

    def test_designed_shot_checks_support_in_plan_and_keeps_scenery_out_of_cutout(self):
        import hashlib
        from .chat import InvalidSupport
        scene = self.root / 'support.png'
        scene.write_bytes(fixture_image('master'))
        refs = [{'path': str(scene), 'sha256': hashlib.sha256(scene.read_bytes()).hexdigest(), 'assetId': 'BG'}]
        composition = {'version': 2, 'shot': {'camera': {'orientation': 'oblique'}},
                       'interactions': [], 'external_assets': [{'id': 'BG'}]}
        self.service.plan = {**new_plan(), 'invalid_support': 1}
        with self.assertRaises(InvalidSupport):
            self.chat(sceneReferences=refs, composition=composition)
        self.assertNotIn('chat_pose', self.service.requests)
        refs[0].update(layerId='STATIC_TABLEAU', assetIds=['BG', 'WORKSTATION'])
        composition['external_assets'].append({'id': 'WORKSTATION'})
        with self.assertRaisesRegex(InvalidSupport, r'STATIC_TABLEAU \(BG, WORKSTATION\)'):
            self.chat(number=2, sceneReferences=refs, composition=composition)
        self.assertNotIn('chat_pose', self.service.requests)
        self.service.plan = new_plan()
        self.chat(number=3, sceneReferences=refs, composition=composition)
        planning = self.service.requests['chat_plan'][0]
        self.assertIn('SCENE REFERENCE #1 is one combined layer STATIC_TABLEAU', planning)
        self.assertIn('members belong together in this PNG: BG, WORKSTATION', planning)
        for step in ('chat_plan', 'chat_pose', 'chat_review'):
            prompt, images = self.service.requests[step]
            self.assertIn('oblique', prompt)
            self.assertEqual(any(p.name.startswith('scene_reference_') for p in images), step == 'chat_plan')

    def test_seated_pose_is_judged_before_screen_coordinates(self):
        composition = {'version': 2, 'shot': {'camera': {'orientation': 'front'},
                       'contacts': ['Elbow (1005,640) rests on DESK.'], 'fit_to_pose': ['DESK']},
                       'external_assets': [{'id': 'DESK', 'category': 'object', 'name': 'Desk',
                                            'description': 'Top at y=615..760'}]}
        self.chat(text='Ngồi chống cằm', composition=composition, sourceOnly=True)
        for label in ('chat_plan', 'chat_pose', 'chat_review'):
            prompt, _ = self.service.requests[label]
            self.assertNotIn('1005,640', prompt)
            self.assertNotIn('615..760', prompt)
            self.assertIn('rests on DESK', prompt)
        self.assertIn('ISOLATED POSE REVIEW', self.service.requests['chat_review'][0])
        self.assertIn('1005,640', composition['shot']['contacts'][0])

    def test_supported_pose_repair_uses_layout_to_generate_the_cutout(self):
        from hashlib import sha256
        from backend.character_kit.models import ShotChatPlan

        scene = self.root / 'desk.png'
        scene.write_bytes(fixture_image('master'))
        reference = {'assetId': 'DESK', 'path': str(scene), 'sha256': sha256(scene.read_bytes()).hexdigest()}
        composition = {'version': 2, 'shot': {'camera': {'orientation': 'front'},
                       'contacts': ['Both hands rest on DESK.']}, 'external_assets': []}
        self.service.plan = ShotChatPlan.model_validate(new_plan()).model_dump()
        generate_pose = self.service.image

        def generate(label, prompt, references, canvas):
            if label == 'support_pose_layout':
                self.assertIn('Both hands rest on DESK.', prompt)
                self.assertEqual([p.name for p in references], ['source.png', 'scene_reference_0.png'])
                return fixture_image('master')
            return generate_pose(label, prompt, references, canvas)

        self.service.image = generate
        result = self.chat(text='Ngồi đặt hai tay lên bàn.', composition=composition,
                           sceneReferences=[reference], prepareSupportPose=True)
        self.assertEqual(result['status'], 'review_passed')
        prompt, references = self.service.requests['chat_pose']
        self.assertIn('POSE GEOMETRY OVERRIDE', prompt)
        self.assertIn('support_pose_layout.png', [p.name for p in references])
        self.assertNotIn('scene_reference_0.png', [p.name for p in references])
        self.assertNotIn('support_pose_layout.png', [p.name for p in self.service.requests['chat_review'][1]])

    def test_v2_held_phone_and_support_reference_reach_all_stages(self):
        import hashlib
        scene = self.root / 'room.png'
        scene.write_bytes(fixture_image('master'))
        composition = {'version': 2, 'external_assets': [{'id': 'BG_ROOM'}],
            'included_assets': [{'id': 'PHONE', 'description': 'Điện thoại đen.'}],
            'interactions': [{'assetId': 'PHONE', 'owner': 'actor', 'relation': 'held', 'start': 0, 'end': 1}],
            'continuity': {'start': 'sitting', 'end': 'sitting', 'instruction': 'Giữ ngồi trên giường.'}}
        self.service = CycleFixtureService(self.kit)
        result = self.chat(text='Tạo GIF ngồi gãi đầu và bấm điện thoại', composition=composition,
            sceneReferences=[{'path': str(scene), 'sha256': hashlib.sha256(scene.read_bytes()).hexdigest()}],
            continuityReference={'path': str(scene), 'sha256': hashlib.sha256(scene.read_bytes()).hexdigest()})
        for label in ('chat_plan', 'chat_cycle_sheet', 'chat_set_review'):
            prompt, refs = self.service.requests[label]
            self.assertIn('COMPLETE CHARACTER WITH its included_assets', prompt)
            self.assertIn('sitting', prompt)
            self.assertIn('CONTINUITY REFERENCE', prompt)
            self.assertIn('SCENE REFERENCE', prompt)
            self.assertTrue(any(path.name.startswith('scene_reference_') for path in refs))
        self.assertEqual(result['animation']['composition'], composition)

    def test_seven_frame_phone_handoff_is_identical_in_generation_and_review(self):
        from . import prompts
        composition = {'version': 2, 'external_assets': [], 'included_assets': [{'id': 'PHONE'}],
            'interactions': [
                {'assetId': 'PHONE', 'owner': 'hidden', 'relation': 'stored', 'start': 0, 'end': .5},
                {'assetId': 'PHONE', 'owner': 'actor', 'relation': 'held', 'start': .5, 'end': 1}]}
        self.service = CycleFixtureService(self.kit)
        self.service.plan = motion_plan('Ngồi rồi nhìn điện thoại', [f'Tư thế {i}' for i in range(7)])
        self.service.plan['pose_set'][3]['pose_instruction'] = 'Lower hips, no phone.'
        self.chat(text='Tạo GIF ngồi rồi nhìn điện thoại', composition=composition)
        image_prompt = self.service.requests['chat_cycle_sheet'][0]
        review_prompt = self.service.requests['chat_set_review'][0]
        grid = json.loads(image_prompt.split('\nGRID: ')[1].split('\nIDENTITY:\n')[0])
        self.assertEqual([frame['object_ownership']['PHONE'] for frame in grid['frames']],
                         ['hidden'] * 3 + ['actor'] * 4)
        states = prompts.motion_frame_states(7, False, composition)
        self.assertEqual(states[3]['phase'], .5)
        contract = prompts.motion_ownership_prompt(states)
        for prompt in (image_prompt, review_prompt):
            self.assertIn(contract, prompt)
            self.assertIn('authoritative over conflicting pose descriptions', prompt)
            self.assertIn('missing a required object is still an error', prompt)
        self.assertGreater(image_prompt.index(contract), image_prompt.index('Lower hips, no phone.'))
        loop_states = prompts.motion_frame_states(4, True, composition)
        self.assertEqual([row['phase'] for row in loop_states], [0, .25, .5, .75])
        self.assertEqual([row['object_ownership']['PHONE'] for row in loop_states],
                         ['hidden', 'hidden', 'actor', 'actor'])

    def test_composition_reaches_planning_generation_review_and_published_config(self):
        composition = {'version': 1, 'external_assets': [
            {'id': 'BG_BEDROOM', 'description': 'Giường và nệm được vẽ ở background.'}]}
        for number, motion in enumerate((False, True), 1):
            with self.subTest(motion=motion):
                if motion:
                    self.service = CycleFixtureService(self.kit)
                    self.service.plan['align_ground'] = False
                with patch('backend.character_kit.motion_grid.align_grounded_frames',
                           side_effect=AssertionError('Feet intentionally change elevation')):
                    result = self.chat(number=number, text='Tạo GIF ngồi dậy' if motion else 'Ngồi trên giường',
                                       composition=composition)
                labels = ('chat_plan', 'chat_cycle_sheet', 'chat_set_review') if motion else (
                    'chat_plan', 'chat_pose', 'chat_review')
                for label in labels:
                    prompt, _ = self.service.requests[label]
                    self.assertIn('SCENE COMPOSITION CONTRACT', prompt)
                    self.assertIn('absence of an external object is EXPECTED', prompt)
                    self.assertIn('BG_BEDROOM', prompt)
                config = read_json(self.kit / 'character_presets.json')
                self.assertEqual(config['presets'][result['presetId']]['composition'], composition)
                if motion:
                    self.assertEqual(config['animations'][result['turnId']]['composition'], composition)
                    self.assertEqual(read_json(self.kit / result['animation']['manifest'])['composition'], composition)

    def test_regeneration_uses_previous_motion_as_pose_reference_including_review(self):
        self.service = CycleFixtureService(self.kit)
        first = self.chat(text='Tạo GIF nằm ngửa rồi ngồi dậy')
        original = (self.kit / first['animation']['sprite']).read_bytes()
        self.service.calls.clear()
        second = self.chat(number=2, text='Giữ nằm ngửa và các pha cũ, bỏ giường.',
                           sourceOnly=True, motionReferenceId=first['turnId'],
                           composition={'version': 1, 'external_assets': [{'id': 'BG_BEDROOM'}]})
        for label in ('chat_plan', 'chat_cycle_sheet', 'chat_set_review'):
            prompt, refs = self.service.requests[label]
            motion = next(path for path in refs if path.name == 'motion_reference.png')
            self.assertEqual(motion.read_bytes(), original)
            self.assertIn('reject an unrequested change from supine to prone', prompt)
            index = refs.index(motion) + 1
            self.assertIn(f'MOTION REFERENCE: Image {index}', prompt)
        self.assertEqual(second['animation']['motion_reference_id'], first['turnId'])
        self.assertEqual((self.kit / first['animation']['sprite']).read_bytes(), original)

    def test_explicit_action_replans_static_result_as_motion(self):
        self.service = CycleFixtureService(self.kit)
        self.service.plan = motion_plan('Ngáp ngủ', ['Bắt đầu ngáp', 'Há miệng che tay', 'Khép miệng'], loop=False)
        original_vision = self.service.vision

        def first_plan_is_static(label, prompt, references, schema):
            if label == 'chat_plan':
                self.service.calls.append((label, len(references)))
                return ChatPlan.model_validate(new_plan(name='Ngáp ngủ', pose_instruction='Yawning pose.')).model_dump()
            if label == 'chat_plan_motion_retry':
                self.service.calls.append((label, len(references)))
                return ChatPlan.model_validate(self.service.plan).model_dump()
            return original_vision(label, prompt, references, schema)

        self.service.vision = first_plan_is_static
        result = self.chat(text='nhân vật hành động ngáp ngủ')
        self.assertEqual(result['animation']['frameCount'], 3)
        self.assertEqual([label for label, _ in self.service.calls],
                         ['chat_plan', 'chat_plan_motion_retry', 'chat_cycle_sheet', 'chat_set_review'])
        self.assertFalse((self.kit / '_internal/chat' / f'{1:032x}' / 'pose.png').exists())

    def test_explicit_static_request_takes_precedence(self):
        self.assertTrue(explicitly_requests_motion('nhân vật hành động ngáp ngủ'))
        self.assertTrue(explicitly_requests_motion('Tạo GIF vẫy tay'))
        self.assertFalse(explicitly_requests_motion('Tạo một ảnh tĩnh tư thế hành động ngáp ngủ'))
        self.assertFalse(explicitly_requests_motion('Ngáp ngủ, không cần GIF'))

    def test_transparent_sheet_rejection_retries_with_visible_alpha_prompt(self):
        self.service = CycleFixtureService(self.kit)
        original_image = self.service.image
        retries = []

        def rejected_once(label, prompt, references, canvas):
            if label == 'chat_cycle_sheet':
                raise ImageServiceError('/generate-image trả HTTP 502: Image must contain visible content and the requested transparent alpha',
                                        status=502, transient=True)
            retries.append((label, prompt))
            return original_image('chat_cycle_sheet', prompt, references, canvas)

        self.service.image = rejected_once
        result = self.chat(text='Tạo chuyển động chạy tại chỗ')
        self.assertEqual(result['animation']['frameCount'], 6)
        self.assertEqual(retries[0][0], 'chat_cycle_sheet_retry')
        self.assertIn('visible character artwork in every used grid cell', retries[0][1])
        self.assertTrue((self.kit / '_internal/chat' / f'{1:032x}' / 'motion_sheet_retry.json').exists())

    def test_resumed_sheet_skips_known_failed_primary_request(self):
        self.service = CycleFixtureService(self.kit)
        turn = self.kit / '_internal/chat' / f'{1:032x}'
        turn.mkdir(parents=True)
        (turn / 'motion_sheet_retry.json').write_text('{"reason":"upstream HTTP 502"}', encoding='utf-8')
        original_image = self.service.image
        labels = []

        def only_retry(label, prompt, references, canvas):
            labels.append(label)
            return original_image('chat_cycle_sheet', prompt, references, canvas)

        self.service.image = only_retry
        self.chat(text='Tạo chuyển động chạy tại chỗ')
        self.assertEqual(labels, ['chat_cycle_sheet_retry'])

    def test_followup_edits_the_selected_complete_image(self):
        first = self.chat()
        before = (self.kit / first['image']).read_bytes()
        self.service.calls.clear()
        second = self.chat(number=2, text='Buồn hơn.', basePresetId=first['presetId'])
        self.assertEqual(second['preset']['kind'], 'image')
        self.assertEqual(self.service.calls, [('chat_plan', 3), ('chat_pose', 3), ('chat_review', 3)])
        self.assertEqual((self.kit / first['image']).read_bytes(), before)
        self.assertEqual(len(read_json(self.kit / 'character_presets.json')['presets']), 2)

    def test_back_pose_is_exported_and_receives_optional_back_reference(self):
        self.service.plan = new_plan(view='back', name='Nhìn từ sau',
                                     pose_instruction='Full body, facing away from the viewer.')
        for number, with_back_reference in enumerate((False, True), 1):
            with self.subTest(with_back_reference=with_back_reference):
                alternate = self.kit / '_internal/references/back.png'
                if with_back_reference:
                    alternate.parent.mkdir(parents=True, exist_ok=True)
                    alternate.write_bytes(fixture_image('master'))
                self.service.calls.clear()
                result = self.chat(number=number, text='Nhân vật góc nhìn từ phía sau.')
                self.assertEqual(result['status'], 'review_passed')
                self.assertEqual(result['preset']['view'], 'back')
                config = read_json(self.kit / 'character_presets.json')
                self.assertEqual(config['presets'][result['presetId']]['view'], 'back')
                self.assertEqual([label for label, _ in self.service.calls],
                                 ['chat_plan', 'chat_pose', 'chat_review'])
                image_prompt, image_refs = self.service.requests['chat_pose']
                review_prompt, review_refs = self.service.requests['chat_review']
                self.assertIn('\nVIEW: back\n', image_prompt)
                reviewed = json.loads(review_prompt.split('\nPLAN:\n')[1].split('\nUSER REQUEST:\n')[0])
                self.assertEqual(reviewed['view'], 'back')
                if with_back_reference:
                    self.assertEqual(image_refs[-1], alternate)
                    self.assertEqual(review_refs[-1], alternate)

    def test_followup_preserves_back_view_unless_explicitly_changed(self):
        self.service.plan = new_plan(view='back')
        first = self.chat(text='Quay lưng lại.')
        before = (self.kit / first['image']).read_bytes()
        self.service.plan = new_plan(view=None, pose_instruction='Keep the pose; wear a red shirt.')
        second = self.chat(number=2, text='Đổi áo sang màu đỏ.', basePresetId=first['presetId'])
        self.assertEqual(second['preset']['view'], 'back')
        image_prompt, image_refs = self.service.requests['chat_pose']
        self.assertIn('\nVIEW: back\n', image_prompt)
        self.assertEqual(image_refs[2].read_bytes(), before)
        self.service.plan = new_plan(view='front')
        third = self.chat(number=3, text='Quay lại chính diện.', basePresetId=second['presetId'])
        self.assertEqual(third['preset']['view'], 'front')
        self.assertEqual((self.kit / first['image']).read_bytes(), before)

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
        self.assertEqual(plan['description'], self.service.plan['description'])
        self.assertEqual(plan['pose_instruction'], self.service.plan['pose_instruction'])
        self.assertNotIn('assistant_message', plan)

    def test_expression_in_description_survives_incomplete_pose_instruction(self):
        # Regression: the failed hammock plan specified the mouth only in description.
        expression = 'Mắt dịu, lông mày thả lỏng, miệng khép hoặc hé nhẹ tự nhiên.'
        self.service.plan = new_plan(view='side_right', name='Nằm ngửa thư giãn',
            description='Nằm ngửa, hai tay thả lỏng. ' + expression,
            pose_instruction='Nằm ngửa side_right, đầu xoay nhẹ về máy quay, biểu cảm thư giãn.')
        text = 'Nằm ngửa trên ghế võng, hai tay thả lỏng, biểu cảm thư giãn. Góc nhìn: side_right'
        self.chat(text=text)
        for label in ('chat_pose', 'chat_review'):
            with self.subTest(label=label):
                prompt, _ = self.service.requests[label]
                self.assertIn(expression, prompt)
                self.assertIn('\nUSER REQUEST:\n' + text, prompt)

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

    def test_long_authored_motion_keeps_all_frames_and_reviews_panel_join(self):
        plan = motion_plan('Nhảy múa', [f'Nhịp {i + 1}' for i in range(13)], loop=False)
        screenplay = {'kind': 'motion', 'description': plan['description'], 'view': 'front',
                      'motion_plan': {'loop': plan['loop'], 'pose_set': plan['pose_set'], 'align_ground': False}}
        painted, reviewed = [], []
        original_review = self.service.vision

        def paint(label, prompt, references, size):
            grid = json.loads(prompt.split('\nGRID: ')[1].split('\nIDENTITY:')[0])
            image = Image.new('RGBA', size)
            draw = ImageDraw.Draw(image)
            for i, frame in enumerate(grid['frames']):
                width, height = grid['cell_size']
                x, y = i % grid['columns'] * width, i // grid['columns'] * height
                shade = int(round(frame['phase'] * 200)) + 10
                draw.rectangle((x + 12, y + 10, x + 44, y + 56), fill=(shade, 80, 100, 255))
            painted.append((label, len(grid['frames']), [p.name for p in references]))
            return png_bytes(image)

        def review(label, prompt, references, schema):
            reviewed.append(prompt)
            return original_review(label, prompt, references, schema)

        with patch('backend.character_kit.chat.CANVAS', (64, 64)), \
                patch.object(self.service, 'image', side_effect=paint), patch.object(self.service, 'vision', side_effect=review):
            result = self.chat(text=screenplay['description'], sourceOnly=True, screenplayCue=screenplay)
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(result['animation']['frameCount'], 13)
        self.assertEqual([count for _, count, _ in painted], [7, 6])
        self.assertIn('continuity_reference.png', painted[1][2])
        self.assertEqual([name for name, _ in self.service.calls], ['chat_set_review', 'chat_set_review'])
        self.assertIn('global frames 7–13', reviewed[1])

    def test_cycle_crops_the_authored_sheet_in_exact_order_with_three_calls(self):
        result = self.cycle()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_cycle_sheet', 'chat_set_review'])
        animation = result['animation']
        self.assertEqual(animation['frameCount'], 6)
        self.assertEqual(animation['workflow'], 'sprite_sheet')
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

    def test_airborne_run_stabilizes_contact_frames_in_exported_gif_source(self):
        plan = run_plan()
        plan['name'] = 'Chu kỳ sáu pha'
        plan['airborne'] = True
        for pose, grounded in zip(plan['pose_set'], (True, True, False, True, True, False)):
            pose['grounded'] = grounded
        self.service.plan = plan
        bottoms = (900, 870, 790, 750, 770, 740)

        def image(label, prompt, references, size):
            self.service.calls.append((label, len(references)))
            sheet = Image.new('RGBA', size)
            draw = ImageDraw.Draw(sheet)
            for index, bottom in enumerate(bottoms):
                x, y = index % 3 * CANVAS[0], index // 3 * CANVAS[1]
                draw.rectangle((x + 200, y + bottom - 260, x + 499, y + bottom - 1),
                               fill=(30 * index, 100, 200, 255))
            return png_bytes(sheet)

        self.service.image = image
        result = self.chat(text='Tạo chuyển động sáu pha')
        self.assertEqual(result['status'], 'review_passed')
        self.assertIn('groundContactOffsets', result['animation']['sourceGrid'])
        frames = [Image.open(self.kit / row['image']).convert('RGBA')
                  for row in result['animation']['frames']]
        frame_bottoms = [frame.getchannel('A').getbbox()[3] for frame in frames]
        self.assertEqual([frame_bottoms[index] for index in (0, 1, 3, 4)], [frame_bottoms[0]] * 4)
        self.assertLess(frame_bottoms[2], frame_bottoms[0])
        self.assertLess(frame_bottoms[5], frame_bottoms[0])

    def test_walk_with_repeated_leg_shapes_is_regenerated_once(self):
        plan = motion_plan('Đi bộ', ['Trái trước', 'Phải sau', 'Phải trước', 'Trái sau'], loop=True)
        plan.update(gait_cycle=True, frame_duration_ms=200)
        for pose in plan['pose_set']:
            pose['grounded'] = True
        self.service.plan = plan

        def image(label, prompt, references, size):
            self.service.calls.append((label, len(references)))
            sheet = Image.new('RGBA', size)
            draw = ImageDraw.Draw(sheet)
            shifts = ((0, 0), (70, -45), (-40, 70), (40, -70))
            for index in range(4):
                x, y = index % 3 * CANVAS[0], index // 3 * CANVAS[1]
                front, hind = shifts[index] if label == 'chat_cycle_sheet_quality_retry' else (0, 0)
                draw.rectangle((x + 220, y + 280, x + 520, y + 550), fill='red')
                draw.rectangle((x + 240 + front, y + 540, x + 285 + front, y + 750), fill='red')
                draw.rectangle((x + 440 + hind, y + 540, x + 485 + hind, y + 750), fill='red')
            return png_bytes(sheet)

        self.service.image = image
        result = self.chat(text='Tạo GIF đi bộ')
        self.assertEqual(result['status'], 'review_passed')
        self.assertIn(('chat_cycle_sheet_quality_retry', 2), self.service.calls)
        self.assertTrue(result['report']['motion_shape_review']['passed'])
        self.assertEqual([frame['durationMs'] for frame in result['animation']['frames']], [200] * 4)
        self.assertEqual(result['animation']['fps'], 5)

    def test_walk_with_repeated_leg_shapes_after_retry_needs_revision(self):
        plan = motion_plan('Đi bộ', ['Bước 1', 'Bước 2', 'Bước 3', 'Bước 4'], loop=True)
        plan.update(gait_cycle=True, frame_duration_ms=200)
        for pose in plan['pose_set']:
            pose['grounded'] = True
        self.service.plan = plan

        def image(label, prompt, references, size):
            self.service.calls.append((label, len(references)))
            sheet = Image.new('RGBA', size)
            draw = ImageDraw.Draw(sheet)
            for index in range(4):
                x, y = index % 3 * CANVAS[0], index // 3 * CANVAS[1]
                draw.rectangle((x + 220, y + 280, x + 520, y + 550), fill='red')
                draw.rectangle((x + 240, y + 540, x + 285, y + 750), fill='red')
                draw.rectangle((x + 440, y + 540, x + 485, y + 750), fill='red')
            return png_bytes(sheet)

        self.service.image = image
        result = self.chat(text='Tạo GIF đi bộ')
        self.assertEqual(result['status'], 'needs_revision')
        self.assertEqual([label for label, _ in self.service.calls].count('chat_cycle_sheet_quality_retry'), 1)
        self.assertFalse(result['report']['motion_shape_review']['passed'])

    def test_motion_settings_follow_plan_instead_of_action_name(self):
        plan = motion_plan('Đi bộ', ['Pha 1', 'Pha 2', 'Pha 3', 'Pha 4'], loop=True)
        plan.update(gait_cycle=False, frame_duration_ms=150)
        self.service.plan = plan
        result = self.chat(text='Tạo GIF đi bộ')
        self.assertEqual([frame['durationMs'] for frame in result['animation']['frames']], [150] * 4)
        self.assertNotIn('motion_shape_review', result['report'])
        self.assertNotIn('chat_cycle_sheet_quality_retry', [label for label, _ in self.service.calls])

    def test_resume_reuses_sheet_and_plan_after_review_failure(self):
        self.service.fail_at = 'chat_set_review'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'):
            self.cycle()
        author = self.kit / '_internal/chat' / f'{1:032x}' / 'motion_sheet.png'
        before = author.read_bytes()
        self.service.calls.clear()
        self.service.fail_at = None
        result = self.cycle()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(self.service.calls, [('chat_set_review', 3)])
        self.assertEqual(author.read_bytes(), before)

    def test_unexpected_four_by_three_grid_exports_clean_six_frame_sequence(self):
        def image(label, prompt, references, canvas):
            self.service.calls.append((label, len(references)))
            authored = Image.new('RGBA', canvas)
            draw = ImageDraw.Draw(authored)
            for index in range(12):
                x, y = index % 4 * canvas[0] / 4, index // 4 * canvas[1] / 3
                draw.rectangle((round(x + canvas[0] / 16), round(y + canvas[1] / 24),
                                round(x + 3 * canvas[0] / 16), round(y + 7 * canvas[1] / 24)),
                               fill=(20 * index, 80, 100, 255))
            return png_bytes(authored)
        self.service.image = image
        result = self.cycle()
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual([label for label, _ in self.service.calls], ['chat_plan', 'chat_cycle_sheet', 'chat_set_review'])
        animation = result['animation']
        self.assertGreater(animation['sourceGrid'].pop('scaleNormalization'), 1.25)
        self.assertEqual(animation['sourceGrid'], {'columns': 4, 'rows': 3,
                                                 'sourceIndices': [0, 2, 4, 6, 8, 10], 'adjusted': True})
        self.assertEqual(len(animation['frames']), 6)
        for index, frame in enumerate(animation['frames']):
            with Image.open(self.kit / frame['image']) as exported:
                box = exported.getchannel('A').getbbox()
                self.assertEqual(exported.getpixel(((box[0] + box[2]) // 2,
                                                    (box[1] + box[3]) // 2))[:3], (40 * index, 80, 100))
                self.assertGreater(box[0], 0)
                self.assertGreater(box[1], 0)
                self.assertLess(box[2], 768)
                self.assertLess(box[3], 1024)

    def test_back_cycle_view_survives_manifest_exports_and_followup(self):
        alternate = self.kit / '_internal/references/back.png'
        alternate.parent.mkdir(parents=True, exist_ok=True)
        alternate.write_bytes(fixture_image('master'))
        self.service.plan['view'] = 'back'
        first = self.chat(text='Tạo chu kỳ chạy nhìn từ phía sau.')
        self.assertEqual(first['animation']['view'], 'back')
        manifest = read_json(self.kit / first['animation']['manifest'])
        self.assertEqual(manifest['view'], 'back')
        self.assertTrue(all(pose['preset']['view'] == 'back' for pose in first['poses']))
        config = read_json(self.kit / 'character_presets.json')
        self.assertTrue(all(config['presets'][pose['presetId']]['view'] == 'back'
                            for pose in first['poses']))
        image_prompt, image_refs = self.service.requests['chat_cycle_sheet']
        grid = json.loads(image_prompt.split('\nGRID: ')[1].split('\nIDENTITY:\n')[0])
        self.assertEqual(grid['view'], 'back')
        self.assertEqual(image_refs[-1], alternate)
        _, review_refs = self.service.requests['chat_set_review']
        self.assertEqual(review_refs[-1], alternate)
        self.service = CycleFixtureService(self.kit)
        second = self.chat(number=2, text='Chạy tiếp, giữ góc nhìn.', basePresetId=first['presetId'])
        self.assertEqual(second['animation']['view'], 'back')
        review_prompt, _ = self.service.requests['chat_set_review']
        reviewed = json.loads(review_prompt.split('\nPLAN:\n')[1].split('\nUSER REQUEST:\n')[0])
        self.assertEqual(reviewed['view'], 'back')

    def test_duplicate_frames_cannot_pass_even_if_review_says_passed(self):
        self.service.repeat = True
        result = self.cycle()
        self.assertEqual(result['status'], 'needs_revision')
        self.assertFalse(result['report']['technical_passed'])
        self.assertEqual(len(result['report']['cycle_checks']), 5)

    def test_empty_cell_is_flagged_and_cannot_pass(self):
        self.service.empty = True
        original_image = self.service.image
        retries = []

        def image(label, prompt, references, canvas):
            if label == 'chat_cycle_sheet_grid_retry':
                retries.append(prompt)
            return original_image('chat_cycle_sheet', prompt, references, canvas)

        self.service.image = image
        with self.assertRaises(ValueError):
            self.cycle()
        self.assertEqual(len(retries), 2)
        self.assertTrue(all('Previous sheet failed' in prompt for prompt in retries))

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

    def test_plan_rejects_incomplete_or_duplicate_motion_and_accepts_long_motion(self):
        plan = run_plan()
        ChatPlan.model_validate(plan)
        plan = motion_plan('Nhảy múa', [f'Pha {i}' for i in range(12)], loop=True)
        for count in range(2, 13):
            self.assertEqual(len(ChatPlan.model_validate({**plan, 'pose_set': plan['pose_set'][:count]}).pose_set), count)
        extended = [*plan['pose_set'], {'name': 'Extra', 'description': 'Extra phase', 'pose_instruction': 'Extra unique phase'}]
        self.assertEqual(len(ChatPlan.model_validate({**plan, 'pose_set': extended}).pose_set), 13)
        for changed in ({'pose_set': plan['pose_set'][:1]}, {'pose_set': [plan['pose_set'][0]] * 12}):
            with self.assertRaises(ValidationError): ChatPlan.model_validate({**plan, **changed})

    def test_arbitrary_actions_use_their_planned_frame_count_and_playback_mode(self):
        actions = [
            ('Gật đầu', ['Cúi đầu', 'Ngẩng đầu'], True),
            ('Vẫy tay', ['Nâng tay', 'Vẫy ra ngoài', 'Vẫy vào trong'], True),
            ('Ngồi xuống', ['Đứng', 'Gập gối', 'Hạ hông', 'Ngồi'], False),
            ('Nhảy một lần', ['Chuẩn bị', 'Bật lên', 'Bay', 'Tiếp đất', 'Đứng lại'], False),
            ('Đi bộ', ['Trái tiếp đất', 'Trái trụ', 'Phải vươn', 'Phải tiếp đất', 'Phải trụ', 'Trái vươn'], True),
            ('Tung cú đá xoay', [f'Pha xoay {i + 1}' for i in range(8)], False),
            ('Nhảy múa', [f'Nhịp múa {i + 1}' for i in range(12)], True),
        ]
        for number, (name, phases, loop) in enumerate(actions, 1):
            with self.subTest(action=name):
                self.service = CycleFixtureService(self.kit)
                self.service.plan = motion_plan(name, phases, loop=loop)
                result = self.chat(number=number, text='Tạo chuyển động ' + name)
                animation = result['animation']
                count = len(phases)
                self.assertEqual(result['status'], 'review_passed')
                self.assertEqual(animation['kind'], 'character-motion-v1')
                self.assertEqual(animation['frameCount'], count)
                self.assertEqual(animation['loop'], loop)
                self.assertEqual(animation['columns'], min(3, count))
                self.assertEqual([frame['name'] for frame in animation['frames']], phases)
                self.assertEqual(animation['frames'][-1]['phase'], (count - 1) / count if loop else 1)
                self.assertEqual([label for label, _ in self.service.calls],
                                 ['chat_plan', 'chat_cycle_sheet', 'chat_set_review'])
                prompt, _ = self.service.requests['chat_cycle_sheet']
                grid = json.loads(prompt.split('\nGRID: ')[1].split('\nIDENTITY:\n')[0])
                self.assertEqual(grid['loop'], loop)
                self.assertEqual(grid['shared_style'], self.service.plan['pose_instruction'])
                self.assertEqual(read_json(self.kit / animation['manifest'])['loop'], loop)
                with Image.open(self.kit / animation['sprite']) as sprite:
                    for frame in animation['frames']:
                        x, y, w, h = frame['rect']
                        with Image.open(self.kit / frame['image']) as image:
                            self.assertEqual(sprite.crop((x, y, x + w, y + h)).tobytes(), image.tobytes())

    def test_one_shot_can_return_to_identical_start_pose(self):
        original_image = self.service.image
        self.service.plan = motion_plan('Nhảy', ['Đứng trước', 'Bay', 'Đứng sau'])
        def returning_image(label, prompt, references, canvas):
            image = Image.open(io.BytesIO(original_image(label, prompt, references, canvas))).convert('RGBA')
            image.paste(image.crop((0, 0, *CANVAS)), (2 * CANVAS[0], 0))
            return png_bytes(image)
        self.service.image = returning_image
        result = self.chat(text='Nhảy một lần rồi trở về tư thế ban đầu.')
        self.assertEqual(result['status'], 'review_passed')
        self.assertFalse(result['animation']['loop'])
        self.assertEqual(result['report']['cycle_checks'], [])
        self.assertFalse((self.kit / '_internal/chat' / f'{1:032x}' / 'loop_closure.png').exists())

    def test_legacy_interrupted_sheet_resumes_without_generation(self):
        self.service.fail_at = 'chat_set_review'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'):
            self.cycle()
        turn = self.kit / '_internal/chat' / f'{1:032x}'
        (turn / 'motion_sheet.png').rename(turn / 'run_cycle_sheet.png')
        plan = read_json(turn / 'plan.json')
        plan.pop('loop')
        (turn / 'plan.json').write_text(json.dumps(plan))
        self.service.fail_at = None
        self.service.calls.clear()
        result = self.cycle()
        self.assertEqual(self.service.calls, [('chat_set_review', 3)])
        self.assertTrue(result['animation']['loop'])

    def test_turning_motion_exports_each_frames_orientation_for_followup_edits(self):
        self.service.plan = motion_plan('Quay lưng', ['Chính diện', 'Nghiêng phải', 'Quay về sau'])
        views = ['front', 'side_right', 'back']
        for phase, view in zip(self.service.plan['pose_set'], views):
            phase['view'] = view
        result = self.chat(text='Xoay người từ chính diện sang quay lưng.')
        self.assertEqual([pose['preset']['view'] for pose in result['poses']], views)
        self.assertEqual([frame['view'] for frame in result['animation']['frames']], views)
        self.service = ChatFixtureService(self.kit)
        self.service.plan = new_plan(view=None)
        edited = self.chat(number=2, text='Giữ tư thế cuối, đổi áo đỏ.',
                           basePresetId=result['poses'][-1]['presetId'])
        self.assertEqual(edited['preset']['view'], 'back')


if __name__ == '__main__':
    unittest.main()
