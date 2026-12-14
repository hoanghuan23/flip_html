"""Character kit lookup, snapshotting and quality gates."""
import io
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from character_media import (REVIEW_CORRECTION, _generate, _pending_motion_request, _previous_revision, bind_script,
                             composition_for_phase, prepare_media, script_prompt)
from token_usage import collect_usage


def png(color):
    stream = io.BytesIO()
    image = Image.new('RGBA', (32, 32))
    image.paste(color, (4, 4, 28, 28))
    image.save(stream, format='PNG')
    return stream.getvalue()


class CharacterMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.style = 'character-cartoon'
        self.kit = 'a' * 32
        self.public = self.root / 'templates/style_kits' / self.style / self.kit / 'kit'
        self.public.mkdir(parents=True)
        (self.public.parent.parent / 'index.json').write_text(json.dumps({
            'characters': [{'id': self.kit, 'name': 'xeko', 'description': 'Cậu bé áo đỏ'}]}), encoding='utf-8')
        self.config = {'character': {'name': 'xeko'}, 'presets': {}, 'animations': {}}
        self.output = self.root / 'storage/previews' / ('b' * 32)
        self.output.mkdir(parents=True)
        self.context = {'id': self.style}

    def save(self):
        (self.public / 'character_presets.json').write_text(json.dumps(self.config), encoding='utf-8')

    def script(self, kind, description):
        return {'assets': [{'id': 'xeko', 'name': 'xeko', 'category': 'character',
                            'kit_id': self.kit, 'render_mode': 'png', 'animation_mode': 'kit_media'}],
                'phases': [{'id': 1, 'duration': 2, 'actions': [{'target': 'xeko', 'type': 'move',
                            'start': 0, 'end': 2}],
                            'character_media': [{'assetId': 'xeko', 'kind': kind,
                                                 'description': description, 'view': 'side_right',
                                                 'start': 0, 'end': 2}]}]}

    def test_mention_binding_and_explicit_cue(self):
        script = self.script('motion', 'chạy sang phải')
        script['assets'][0].pop('kit_id')
        script['assets'][0].pop('animation_mode')
        bind_script(script, '@xeko chạy sang phải', self.style, self.root / 'templates')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)
        self.assertIn('character_media', script_prompt('@xeko chạy sang phải', self.style,
                                                      self.root / 'templates'))

    def test_edit_can_add_a_named_character(self):
        script = self.script('pose', 'đứng nhìn phải')
        script['assets'] = []
        bind_script(script, 'Thêm @xeko đứng nhìn phải', self.style,
                    self.root / 'templates', add_missing=True)
        self.assertEqual(script['assets'][0]['id'], 'xeko')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)

    def test_reuses_reviewed_gif_frames_without_generation(self):
        folder = self.public / 'previews/animations' / ('c' * 32)
        folder.mkdir(parents=True)
        for i, color in enumerate(('red', 'blue')):
            (folder / f'{i}.png').write_bytes(png(color))
        self.config['animations']['c' * 32] = {
            'name': 'Chạy phải', 'kind': 'character-motion-v1', 'description': 'chạy sang phải',
            'view': 'side_right', 'status': 'review_passed', 'loop': True,
            'frames': [{'image': f'previews/animations/{"c" * 32}/{i}.png', 'durationMs': 100}
                       for i in range(2)]}
        self.save()
        script = self.script('motion', 'chạy sang phải')
        rows, definitions = prepare_media(script, self.context, self.output,
                                          request=lambda _: self.fail('Unexpected AI lookup'),
                                          templates=self.root / 'templates')
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(definitions['xeko']['cues']['p1_0']['frames']), 2)
        self.assertTrue((self.output / 'character_media.json').is_file())

    def test_needs_revision_blocks_reuse(self):
        self.config['presets']['custom_test'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'needs_revision', 'image': 'previews/test.png'}
        self.save()
        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'summary': 'Vẫn cần sửa.'}}) as generate:
            with self.assertRaisesRegex(ValueError, 'cần chỉnh sửa.*Vẫn cần sửa'):
                prepare_media(self.script('pose', 'đứng nhìn phải'), self.context, self.output,
                              request=lambda _: self.fail('Unexpected AI lookup'),
                              templates=self.root / 'templates')
        generate.assert_called_once()

    def test_v2_motion_retries_failed_review_once_and_preserves_the_gate(self):
        self.save()
        frames = self.public / 'previews'
        frames.mkdir()
        for i, color in enumerate(('red', 'blue')):
            (frames / f'{i}.png').write_bytes(png(color))
        failure = {'status': 'needs_revision', 'review': {
            'passed': False, 'summary': 'Frame 4 must hold PHONE at t=0.5.',
            'issues': [{'target': '4', 'severity': 'error', 'detail': 'Missing PHONE.'}]}}
        for repaired in (True, False):
            with self.subTest(repaired=repaired):
                script = self.script('motion', 'ngồi rồi nhìn điện thoại')
                script['assets'].append({'id': 'PHONE', 'name': 'Điện thoại',
                                         'category': 'prop', 'description': 'Điện thoại đen.'})
                cue = script['phases'][0]['character_media'][0]
                cue['interactions'] = [
                    {'assetId': 'PHONE', 'owner': 'hidden', 'relation': 'stored', 'start': 0, 'end': .5},
                    {'assetId': 'PHONE', 'owner': 'actor', 'relation': 'held', 'start': .5, 'end': 1}]
                cue['continuity'] = {'start': 'standing', 'end': 'sitting', 'instruction': 'Ngồi xuống.'}
                accepted = {'id': 'c' * 32, 'kind': 'motion', 'status': 'review_passed',
                    'view': cue['view'], 'description': cue['description'], 'loop': False,
                    'frames': [{'image': f'previews/{i}.png', 'durationMs': 100} for i in range(2)]}
                with patch('character_media._generate', side_effect=[failure, accepted if repaired else failure]) as api:
                    if repaired:
                        _, definitions = prepare_media(script, self.context, self.output,
                            templates=self.root / 'templates')
                        self.assertEqual(len(definitions['xeko']['cues']['p1_0']['frames']), 2)
                    else:
                        with self.assertRaisesRegex(ValueError, 'Phase 1:.*Frame 4 must hold PHONE'):
                            prepare_media(script, self.context, self.output, templates=self.root / 'templates')
                    self.assertEqual(api.call_count, 2)
                    original, retry = [call.args[2] for call in api.call_args_list]
                    self.assertNotIn('revision_notes', original)
                    self.assertEqual(retry['composition'], original['composition'])
                    self.assertEqual(retry['description'], original['description'])
                    notes = json.loads(retry['revision_notes'])
                    self.assertEqual(notes['visual_review'], failure['review'])

    def test_revision_feedback_matches_latest_request_and_scene_without_recursive_history(self):
        text = 'Tạo GIF hành động: gãi đầu rồi bấm nhiều lần. Góc nhìn: side_right'
        composition = {'version': 1, 'external_assets': [{'id': 'PHONE'}]}
        report = {'request': text, 'visual_review': {'passed': False, 'summary': 'Thiếu pha rút ngón.'},
                  'cycle_checks': [{'detail': 'Khung cuối bị cắt.'}]}
        failed = {'status': 'needs_revision', 'createdAt': '2026-12-14T01:00:00+00:00',
                  'composition': composition, 'report': report}
        entries = [failed,
                   {**failed, 'createdAt': '2026-12-14T02:00:00+00:00', 'report': {
                       **report, 'request': text + REVIEW_CORRECTION + 'OLD_FEEDBACK',
                       'visual_review': {'summary': 'Vẫn thiếu khoảng cách ở ngón tay.'}}},
                   {**failed, 'createdAt': '2026-12-14T03:00:00+00:00', 'composition': None},
                   {**failed, 'createdAt': '2026-12-14T04:00:00+00:00', 'report': {
                       **report, 'request': text.replace('side_right', 'front')}},
                   {**failed, 'createdAt': '2026-12-14T05:00:00+00:00', 'status': 'review_passed'}]
        for i, entry in enumerate(entries):
            folder = self.root / '_internal/chat' / str(i)
            folder.mkdir(parents=True)
            (folder / 'result.json').write_text(json.dumps(entry), encoding='utf-8')
        notes = _previous_revision(self.root, text, composition)
        self.assertIn('Vẫn thiếu khoảng cách ở ngón tay.', notes)
        self.assertIn('Khung cuối bị cắt.', notes)
        self.assertNotIn('OLD_FEEDBACK', notes)
        self.assertNotIn('Thiếu pha rút ngón.', notes)
        self.assertEqual(_previous_revision(self.root, 'Hành động khác', composition), '')
        self.assertEqual(_previous_revision(self.root, text, {'external_assets': []}), '')

    def test_pending_sheet_resumes_only_matching_request_and_reference_pixels(self):
        from experiments.character_kit_lab.prompts import composition_prompt
        import hashlib
        turn = self.root / '_internal/chat' / ('c' * 32)
        (turn / 'prompts').mkdir(parents=True)
        composition = {'version': 2, 'external_assets': [], 'included_assets': [{'id': 'PHONE'}]}
        reference = png('red')
        request = {'id': 'd' * 32, 'text': 'Tạo GIF bấm điện thoại', 'createdAt': '2026-12-14',
                   'composition': composition, 'sceneReferences': [{'sha256': hashlib.sha256(reference).hexdigest()}]}
        (turn / 'context.json').write_text(json.dumps({'request': request['text']}))
        (turn / 'plan.json').write_text(json.dumps({'pose_set': [{'name': 'Pha 1'}, {'name': 'Pha 2'}]}))
        (turn / 'motion_sheet.png').write_bytes(png('blue'))
        (turn / 'scene_reference_0.png').write_bytes(reference)
        (turn / 'prompts/chat_cycle_sheet.txt').write_text(composition_prompt(composition))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'c' * 32)
        self.assertEqual(_pending_motion_request(self.root, {**request, 'text': 'Hành động khác'})['id'], 'd' * 32)
        self.assertEqual(_pending_motion_request(self.root, {**request, 'composition': {}})['id'], 'd' * 32)
        (turn / 'scene_reference_0.png').write_bytes(png('green'))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'd' * 32)
        (turn / 'scene_reference_0.png').write_bytes(reference)
        (turn / 'request.json').write_text(json.dumps({**request, 'id': 'c' * 32}))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'c' * 32)
        (turn / 'result.json').write_text('{"status":"needs_revision"}')
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'd' * 32)

    def test_failed_generation_replans_with_review_feedback_then_reuses_approved_output(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DirectCycleService
        from experiments.character_kit_lab.chat import run_chat
        from experiments.character_kit_lab.test_chat import motion_plan
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        try:
            reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        finally:
            manager.close()
        cue = {'kind': 'motion', 'description': 'gãi đầu rồi bấm màn hình nhiều lần',
               'view': 'side_right', 'composition': {'version': 1, 'external_assets': [{'id': 'PHONE'}]}}
        services = []

        def offline(root, request, **kwargs):
            service = DirectCycleService(root)
            service.plan = motion_plan('Gãi đầu rồi bấm', ['Chuẩn bị', 'Nâng tay', 'Gãi đầu',
                'Hạ tay', 'Chạm màn hình', 'Rút ngón, cách màn hình', 'Chạm lần nữa'])
            service.plan.update(description=cue['description'], view=cue['view'])
            service.review = {'passed': bool(services), 'issues': [] if services else [{
                'target': 'frame 5→6', 'severity': 'error', 'detail': 'Thiếu pha rút ngón.'}],
                'summary': 'Đạt.' if services else 'Thiếu pha rút ngón.'}
            services.append(service)
            return run_chat(root, request, **kwargs, service_factory=lambda *a, **k: service,
                            reference_only=True)

        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline) as generate:
            first = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(first['status'], 'needs_revision')
            second = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(second['status'], 'review_passed')
            reused = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(reused['id'], second['id'])
            self.assertEqual(generate.call_count, 2)
        for label in ('chat_plan', 'chat_cycle_sheet', 'chat_set_review'):
            prompt = services[1].requests[label][0]
            request_text = (json.loads(prompt.split('\nCONTEXT:\n')[1])['request']
                            if label == 'chat_plan' else prompt)
            self.assertIn(REVIEW_CORRECTION, request_text)
            self.assertIn('Thiếu pha rút ngón.', prompt)
            self.assertNotIn(REVIEW_CORRECTION, services[0].requests[label][0])

    def test_interrupted_packed_sheet_is_published_without_another_image_call(self):
        from PIL import ImageDraw
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DirectCycleService
        from experiments.character_kit_lab.chat import run_chat
        from experiments.character_kit_lab.pipeline import png_bytes
        from experiments.character_kit_lab.test_chat import motion_plan
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        try:
            reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        finally:
            manager.close()
        services = []
        cue = {'kind': 'motion', 'description': 'Ngồi gãi đầu và bấm điện thoại', 'view': 'side_right',
               'composition': {'version': 2, 'external_assets': [], 'included_assets': [{'id': 'PHONE'}]}}
        def offline(root, request, **kwargs):
            service = DirectCycleService(root)
            service.plan = motion_plan(cue['description'], [f'Pha {i + 1}' for i in range(8)])
            service.plan.update(description=cue['description'], view=cue['view'])
            service.image = lambda *a, **k: self.fail('Saved sheet must not call image generation')
            services.append(service)
            return run_chat(root, request, **kwargs, service_factory=lambda *a, **k: service, reference_only=True)
        def interrupted(root, request, turn, *args):
            sheet = Image.new('RGBA', (2304, 3072))
            draw = ImageDraw.Draw(sheet)
            for i in range(8):
                x, y = 650 + i % 3 * 344, i // 3 * 1024
                draw.rectangle((x, y + 200, x + 280, y + 800), fill=(i * 30, 80, 100, 255))
            (turn / 'motion_sheet.png').write_bytes(png_bytes(sheet))
            raise ValueError('Fixture interruption before slicing')
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline):
            with patch('experiments.character_kit_lab.chat.create_motion_sequence', side_effect=interrupted):
                with self.assertRaisesRegex(ValueError, 'Fixture interruption'):
                    _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            result = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(result['frameCount'], 8)
        self.assertTrue(result['sourceGrid']['recoveredGutters'])
        self.assertEqual([label for label, _ in services[1].calls], ['chat_set_review'])
        turns = list((storage / 'character_kit_requests' / self.style / reference['id'] / 'kit/_internal/chat').glob('*'))
        self.assertEqual(len(turns), 1, 'Resume should preserve the original turn and its caches')

    def test_scene_ownership_excludes_other_phases_and_invalidates_legacy_pixels(self):
        script = self.script('pose', 'ngồi trên giường')
        script['assets'].extend([
            {'id': 'BG_BEDROOM', 'name': 'Phòng ngủ', 'category': 'background',
             'description': 'Phòng ngủ gồm giường và nệm.'},
            {'id': 'BG_ROAD', 'name': 'Ngã tư', 'category': 'background',
             'description': 'Mặt đường và đảo an toàn.'},
            {'id': 'PHONE', 'name': 'Điện thoại', 'category': 'prop', 'description': 'Điện thoại riêng.'}])
        phase = script['phases'][0]
        phase['initial_state'] = 'BG_BEDROOM phủ khung. PHONE ở trong tay xeko.'
        composition = composition_for_phase(script, phase)
        self.assertEqual([row['id'] for row in composition['external_assets']], ['BG_BEDROOM', 'PHONE'])
        (self.public / 'previews').mkdir()
        (self.public / 'previews/old.png').write_bytes(png('red'))
        self.config['presets']['old'] = {'kind': 'image', 'description': 'ngồi trên giường',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/old.png'}
        self.save()

        def generate(*args):
            self.assertEqual(args[2]['composition'], composition)
            (self.public / 'previews/new.png').write_bytes(png('blue'))
            entry = {**self.config['presets']['old'], 'image': 'previews/new.png', 'composition': composition}
            self.config['presets']['new'] = entry
            self.save()
            return {'id': 'new', **entry, 'kind': 'pose'}

        with patch('character_media._generate', side_effect=generate) as generated:
            rows, definitions = prepare_media(script, self.context, self.output,
                request=lambda _: self.fail('Legacy pixels must not be selected'), templates=self.root / 'templates')
        self.assertEqual(generated.call_count, 1)
        self.assertNotIn('composition', phase['character_media'][0])
        self.assertEqual(definitions['xeko']['cues']['p1_0']['composition'], composition)
        self.assertEqual((self.output / rows[0]['file']).read_bytes(), png('blue'))
        with patch('character_media._generate') as generated:
            prepare_media(script, self.context, self.output,
                request=lambda _: self.fail('Exact composed pose should be reused'), templates=self.root / 'templates')
        generated.assert_not_called()

    def test_generation_failure_identifies_phase_and_review_reason(self):
        self.save()
        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'summary': 'Chuyển tiếp đầu bị nhảy.'}}):
            with self.assertRaisesRegex(ValueError, 'Phase 1:.*Chuyển tiếp đầu bị nhảy'):
                prepare_media(self.script('motion', 'quay đầu'), self.context, self.output,
                              templates=self.root / 'templates')

        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'passed': True, 'summary': 'Chuyển động đạt.',
                'technical_issues': [{'detail': 'Khung 1 bị cắt cụt.'}]}}):
            with self.assertRaisesRegex(ValueError, 'Phase 1:.*Khung 1 bị cắt cụt'):
                prepare_media(self.script('motion', 'quay đầu'), self.context, self.output,
                              templates=self.root / 'templates')

    def test_external_layer_regeneration_preserves_approved_motion_as_reference(self):
        script = self.script('motion', 'nằm ngửa rồi ngồi dậy')
        script['assets'].append({'id': 'BG_BEDROOM', 'category': 'background',
                                 'description': 'Giường và nệm.'})
        self.config['animations']['old_motion'] = {
            'description': 'nằm ngửa rồi ngồi dậy', 'view': 'side_right', 'status': 'review_passed',
            'sprite': 'previews/old.png'}
        self.save()
        (self.public / 'previews').mkdir()
        (self.public / 'previews/old.png').write_bytes(png('red'))
        (self.public / 'previews/new.png').write_bytes(png('blue'))

        def generate(*args):
            self.assertEqual(args[2]['motionReferenceId'], 'old_motion')
            return {'id': 'new_motion', 'kind': 'motion', 'description': 'nằm ngửa rồi ngồi dậy',
                    'status': 'review_passed', 'frames': [{'image': 'previews/new.png'}]}

        with patch('character_media._generate', side_effect=generate) as generated:
            prepare_media(script, self.context, self.output, templates=self.root / 'templates',
                          request=lambda _: self.fail('Exact reference needs no AI lookup'))
        self.assertEqual(generated.call_count, 1)

    def test_missing_pose_is_generated_and_added(self):
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/new.png').write_bytes(png('green'))
            self.config['presets']['custom_new'] = {'kind': 'image', 'description': 'đứng nhìn phải',
                'view': 'side_right', 'status': 'review_passed', 'image': 'previews/new.png'}
            self.save()
            return {'id': 'custom_new', **self.config['presets']['custom_new'], 'kind': 'pose'}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(script['phases'][0]['character_media'][0]['media_id'], 'p1_0')

    def test_missing_saved_pixels_are_treated_as_missing_media(self):
        self.config['presets']['custom_broken'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/missing.png'}
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/replacement.png').write_bytes(png('blue'))
            entry = {'kind': 'pose', 'description': 'đứng nhìn phải', 'view': 'side_right',
                     'status': 'review_passed', 'image': 'previews/replacement.png'}
            self.config['presets']['custom_replacement'] = {**entry, 'kind': 'image'}
            self.save()
            return {'id': 'custom_replacement', **entry}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)

    def test_generated_pose_is_published_back_to_character_library(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DESCRIPTION, offline_pose
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'pose', 'description': DESCRIPTION, 'view': 'front'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_pose):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'style_kits' / self.style / reference['id'] / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        self.assertTrue((published / entry['image']).is_file())
        self.assertIn(entry['id'], json.loads((published / 'character_presets.json').read_text())['presets'])

    def test_generated_motion_is_published_as_gif(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import offline_motion
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'motion', 'description': 'chạy sang phải', 'view': 'side_right'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_motion):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'style_kits' / self.style / reference['id'] / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        config = json.loads((published / 'character_presets.json').read_text())
        gif = published / config['animations'][entry['id']]['gif']
        self.assertTrue(gif.is_file())
        with Image.open(gif) as opened:
            self.assertGreater(opened.n_frames, 1)

    def test_new_reference_pose_and_gif_count_toward_video_images_once(self):
        import plant_kurzge as planner
        from backend.character_kit_studio import CharacterKitStudio
        from experiments.character_kit_lab.pipeline import CANVAS
        from experiments.character_kit_lab.test_chat import CycleFixtureService, new_plan, run_plan
        from experiments.character_kit_lab.test_pipeline import IDENTITY, fixture_image

        configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture',
                         'key': 'test', 'quality': 'medium'}
        for kind in ('pose', 'motion'):
            with self.subTest(kind=kind):
                templates = self.root / kind / 'templates'
                storage = self.root / kind / 'storage'
                manager = CharacterKitStudio(templates, storage=storage)
                try:
                    reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
                finally:
                    manager.close()
                plan = (new_plan(description='đứng nhìn phải', view='side_right') if kind == 'pose'
                        else run_plan())
                plan['view'] = 'side_right'
                cue = {'kind': kind, 'description': plan['description'], 'view': plan['view']}
                text_results = iter([{**IDENTITY, 'view': 'front'}, plan,
                                     {'passed': True, 'summary': 'Fixture only.', 'issues': []}])
                raw = (fixture_image('master') if kind == 'pose' else
                       CycleFixtureService(None).image('chat_cycle_sheet', '', [],
                                                        (CANVAS[0] * 3, CANVAS[1] * 2)))

                def text_response(*args, **kwargs):
                    return io.BytesIO(json.dumps({'success': True, 'result': json.dumps(next(text_results)),
                        'usage': {'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 20}}).encode())

                image_response = json.dumps({'success': True,
                    'data': [{'b64_json': base64.b64encode(raw).decode()}],
                    'usage': {'input_tokens': 200, 'cached_input_tokens': 50, 'output_tokens': 100},
                    'metrics': {'model_steps': 1, 'image_tool_calls': 1}}).encode()
                output = storage / 'previews' / ('d' * 32)
                output.mkdir(parents=True)
                with patch.object(planner, 'API_URL', 'http://fixture/generate'), \
                        patch.object(planner, 'API_KEY', 'test'), patch.object(planner, 'MODEL', 'fixture'), \
                        patch.object(planner, 'urlopen', side_effect=text_response) as text_api, \
                        patch('image_asset_generator.image_config', return_value=configuration), \
                        patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(image_response)) as image_api:
                    with collect_usage(output, 'images', lambda **event: None):
                        _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
                    path = output / 'token_usage.json'
                    usage = json.loads(path.read_text())
                    row = usage['images']
                    self.assertEqual(set(usage), {'images'})
                    self.assertEqual(row['requests'], 4)
                    self.assertEqual(row['input_tokens'], 500)
                    self.assertEqual(row['output_tokens'], 160)
                    self.assertEqual(row['cached_input_tokens'], 230)
                    self.assertEqual(row['image_tool_calls'], 1)
                    self.assertEqual(row['unknown_requests'], 0)
                    script = self.script(kind, cue['description'])
                    script['assets'][0]['kit_id'] = reference['id']
                    with collect_usage(output, 'images', lambda **event: None):
                        prepare_media(script, self.context, output, templates=templates)
                    self.assertEqual(json.loads(path.read_text()), usage)
                    self.assertEqual((text_api.call_count, image_api.call_count), (3, 1))
                kit_usage = json.loads((storage / 'character_kit_requests' / self.style /
                    reference['id'] / 'kit/_internal/token_usage.json').read_text())
                self.assertEqual(sum(row['input_tokens'] for row in kit_usage['character_chat'].values()), 500)

    def test_motion_frames_compile_and_seek_on_scene_timeline(self):
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, scene_page, check_page
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        frames = {}
        for name, color in [('first', 'red'), ('second', 'blue')]:
            frames[name] = 'data:image/png;base64,' + base64.b64encode(png(color)).decode()
        definition = {'xeko': {'assetId': 'xeko', 'kitId': self.kit,
                      'cues': {'p1_0': {'kind': 'motion', 'frames': ['first', 'second'],
                                       'durations': [100, 100], 'loop': True}}}}
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0"/>);
 yield* actor().play("p1_0",1);
});'''
        compiled = compile_scene(code, 1, self.output, assets=frames, media=definition)
        phase = {'id': 1, 'name': 'Kit media', 'duration': 1}
        page = scene_page(phase, compiled['bundle'], 'media-test')
        check = {'action': 0, 'target': 'xeko', 'key': 'subject:xeko', 'type': 'move',
                 'start': 0, 'end': 1, 'articulated': True, 'kit_media': True}
        report = check_page(page, phase, self.output, motion=[check])
        self.assertTrue(report['passed'], report['errors'])

    def test_object_ownership_gate_follows_frames_through_pickup_release_storage_and_seek(self):
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, run_tool, scene_page
        from backend.jobs import ROOT
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        images = {str(i): 'data:image/png;base64,' + base64.b64encode(png(color)).decode()
                  for i, color in enumerate(('red', 'blue', 'green', 'orange'))}
        interactions = [{'assetId': 'PHONE', 'owner': owner, 'start': start, 'end': end}
                        for owner, start, end in [('scene', 0, .25), ('actor', .25, .5),
                                                   ('scene', .5, .75), ('hidden', .75, 1)]]
        media = {'xeko': {'assetId': 'xeko', 'kitId': self.kit, 'cues': {
            'pickup': {'kind': 'motion', 'frames': list(images), 'durations': [100] * 4,
                       'loop': False, 'composition': {'version': 2, 'interactions': interactions}}}}}
        code = '''import {makeScene2D,Rect,Txt} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="pickup"/>);
 view.add(<Rect key="subject:PHONE" width={100} height={200} x={300} fill="black"
   opacity={() => actor().sceneOpacity("PHONE")}/>);
 view.add(<Txt key="state" y={300} text={() => String(actor().sceneOpacity("PHONE"))} fontSize={40}/>);
 yield* actor().play("pickup",.8);
});'''
        compiled = compile_scene(code, .8, self.output, assets=images, media=media)
        with self.assertRaisesRegex(ValueError, 'included/stored in character frames'):
            compile_scene(code.replace('opacity={() => actor().sceneOpacity("PHONE")}', 'opacity={1}'),
                          .8, self.output, assets=images, media=media)
        page = scene_page({'id': 1, 'name': 'Handoff', 'duration': .8}, compiled['bundle'], 'ownership')
        report = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')], payload={
            'html': page, 'root': str(self.output.resolve()), 'duration': .8,
            'includeTextBounds': True, 'fpses': [24, 30, 60], 'sampleTimes': [.28, .55],
            'inspectionTargets': ['subject:xeko', 'subject:PHONE']})
        self.assertTrue(report['passed'], report['errors'])
        expected = ['1', '0', '1', '0']
        for fps in (24, 30, 60):
            samples = [row for row in report['samples'] if row['fps'] == fps]
            self.assertEqual({row['media']['subject:xeko']['frame'] for row in samples}, {0, 1, 2, 3})
            for sample in samples:
                layout = next(row for row in report['textLayoutReports'] if row['fps'] == fps and row['t'] == sample['t'])
                label = next(text['text'] for text in layout['texts'] if text['key'] == 'state')
                frame = sample['media']['subject:xeko']['frame']
                self.assertEqual(label, expected[frame])
                root = next(node for node in sample['subjects']['subject:PHONE'] if node['root'])
                self.assertEqual(root['opacity'], int(expected[frame]))
        hashes = [row['hash'] for row in report['samples']]
        self.assertGreater(len(set(hashes)), 1)

    def test_preview_uses_reviewed_pose_from_library(self):
        from backend.app import chrome_available
        from backend.test_scripts import screenplay
        from generate_kurzge import build_preview
        from motion_canvas_motion import ENGINE_ROOT
        from render_style import load_render_context
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        (self.public / 'previews').mkdir()
        (self.public / 'previews/still.png').write_bytes(png('green'))
        self.config['presets']['custom_still'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/still.png'}
        self.save()
        script = screenplay()
        script['assets'] = self.script('pose', 'đứng nhìn phải')['assets']
        script['phases'][0]['duration'] = 1
        script['phases'][0]['actions'][0].update(target='xeko', start=0, end=1,
                                                  **{'from': {'x': 960, 'y': 540},
                                                     'to': {'x': 1160, 'y': 540}})
        script['phases'][0]['character_media'] = [{**self.script('pose', 'đứng nhìn phải')['phases'][0]['character_media'][0],
                                                    'end': 1}]
        script['total_duration'] = 1
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0" position={[0,0]}/>);
 yield* actor().position([200,0],1);
});'''
        with patch('character_media.TEMPLATES', self.root / 'templates'):
            result = build_preview(script, self.output, lambda _: json.dumps({'code': code}),
                                   style_context=load_render_context(self.style), resume=False)
        self.assertTrue(result)
        self.assertTrue((self.output / 'character_media.json').is_file())
        self.assertTrue((self.output / 'phase_1.html').is_file())
        self.assertTrue(json.loads((self.output / 'phase_1.check.json').read_text())['passed'])


if __name__ == '__main__':
    unittest.main()
