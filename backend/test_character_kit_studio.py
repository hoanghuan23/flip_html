"""Main-server direct-reference workflow, using real processing and offline AI."""
import base64
import io
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app import create_app
from backend.character_kit_studio import CharacterKitStudio
from backend.character_kit.pipeline import png_bytes, run, write_json
from backend.character_kit.chat import run_chat
from backend.character_kit.models import Identity
from backend.character_kit.test_pipeline import FixtureService, fixture_image
from backend.character_kit.test_chat import (ChatFixtureService, CycleFixtureService,
                                                     motion_plan, new_plan, run_plan)

DESCRIPTION = 'Nhân vật mỉm cười nhẹ, nhìn chính diện, đứng thẳng với hai tay buông tự nhiên dọc thân.'


class DirectIdentityMixin:
    def vision(self, label, prompt, references, schema):
        if schema is Identity:
            return FixtureService.vision(self, label, prompt, references, schema)
        return super().vision(label, prompt, references, schema)


class DirectPoseService(DirectIdentityMixin, ChatFixtureService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = new_plan(name='Cười mỉm chính diện', description=DESCRIPTION,
                             view='front', pose_instruction=DESCRIPTION)


class DirectCycleService(DirectIdentityMixin, CycleFixtureService):
    pass


class QuadrupedCycleService(DirectCycleService):
    def vision(self, label, prompt, references, schema):
        if schema is Identity:
            self.calls.append((label, len(references)))
            assert 'four-legged animals such as a bear' in prompt
            return schema.model_validate({
                'supported': True, 'reason': 'Một chú gấu hoạt hình bốn chân đầy đủ.',
                'description': 'Gấu nâu nhìn nghiêng sang phải, thân tròn, bốn chân và bàn chân to.',
                'identity_traits': ['gấu nâu bốn chân', 'hướng sang phải'],
                'outfit': 'Không mặc trang phục.', 'occluded_regions': [],
                'view': 'side_right',
            }).model_dump()
        return super().vision(label, prompt, references, schema)


def offline_pose(*args, **kwargs):
    return run_chat(*args, **kwargs, service_factory=DirectPoseService, reference_only=True)


def offline_motion(*args, loop=True, **kwargs):
    def factory(*args, **kwargs):
        service = DirectCycleService(*args, **kwargs)
        service.plan = run_plan() if loop else motion_plan('Nhảy một lần', ['Chuẩn bị', 'Bật lên', 'Trên không', 'Tiếp đất'])
        return service
    return run_chat(*args, **kwargs, service_factory=factory, reference_only=True)


class CharacterKitStudioTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.templates = self.root / 'templates'
        self.app = create_app(self.root / 'storage', templates_root=self.templates)
        self.client = TestClient(self.app).__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.manager = self.app.state.character_kits
        self.manager.chat_runner = offline_pose
        self.style = 'character-cartoon'
        self.url = f'/api/styles/{self.style}/kits'
        self.image = fixture_image('master')

    def test_public_library_drops_scene_only_animation_constraints(self):
        composition = {'version': 2, 'included_assets': [],
                       'external_assets': [{'id': 'ROAD', 'category': 'background'},
                                           {'id': 'CAR', 'category': 'object'}],
                       'interactions': [
                           {'assetId': 'ROAD', 'owner': 'scene', 'relation': 'support', 'start': 0, 'end': 1},
                           {'assetId': 'CAR', 'owner': 'scene', 'relation': 'independent', 'start': 0, 'end': 1}],
                       'continuity': {'start': 'standing', 'end': 'standing'},
                       'support_references': [{'assetId': 'ROAD', 'sha256': 'old-road'}]}
        original = {'default_preset': None, 'presets': {},
                    'animations': {'run': {'description': 'run', 'composition': composition}}}
        visible = self.manager.visible_config('a' * 32, original, {})
        self.assertNotIn('composition', visible['animations']['run'])
        self.assertIn('composition', original['animations']['run'])

    def upload(self, style=None):
        response = self.client.post(f'/api/styles/{style or self.style}/kits', json={
            'filename': 'Nhân vật.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(self.image).decode()})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def wait(self, kit):
        url = self.url + '/' + kit['id']
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.text)
            view = response.json()
            if view['status'] not in ('queued', 'running'):
                return view
            time.sleep(.02)
        self.fail('Character kit job did not finish')

    def path(self, kit):
        return self.templates / 'character_kits' / kit.get('folder', kit['id'])

    def chat(self, kit, text=DESCRIPTION, **values):
        response = self.client.post(self.url + '/' + kit['id'] + '/chat', json={'text': text, **values})
        self.assertEqual(response.status_code, 202, response.text)
        return self.wait(kit)

    def test_character_mentions_restore_missing_publication_from_saved_session(self):
        kit = self.reference()
        self.chat(kit)
        public = self.path(kit)
        for missing in ('ai.json', 'kit/character_presets.json', 'all'):
            with self.subTest(missing=missing):
                if missing == 'all':
                    shutil.rmtree(public.parent)
                else:
                    (public / missing).unlink()
                response = self.client.get(f'/api/styles/{self.style}/characters')
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['characters'], [{'id': kit['id'], 'name': kit['name']}])
                self.assertTrue((public / 'ai.json').is_file())
                self.assertTrue((public / 'kit/character_presets.json').is_file())
                outputs = self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']
                self.assertTrue(outputs)
                self.assertTrue(all(self.client.get(output['imageUrl']).status_code == 200 for output in outputs))

        shutil.rmtree(public.parent)
        restored = CharacterKitStudio(self.templates, storage=self.root / 'storage')
        self.addCleanup(restored.close)
        index = json.loads((public.parent / 'index.json').read_text())
        self.assertEqual([row['id'] for row in index['characters']], [kit['id']])

    def test_named_reference_folders_share_names_with_uploads_and_keep_api_ids(self):
        uploaded = self.upload()
        self.assertEqual(uploaded['folder'], 'nhan-vat')
        response = self.client.post('/api/styles/shared/kit-references', json={
            'filename': 'Nhân vật.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(self.image).decode()})
        self.assertEqual(response.status_code, 201, response.text)
        reference = response.json()
        self.assertEqual(reference['folder'], 'nhan-vat-2')
        self.assertEqual(self.manager.directory('shared', reference['id']).name, 'nhan-vat-2')
        self.assertTrue((self.manager.work_root / 'nhan-vat-2/kit/source.png').is_file())
        self.assertTrue((self.manager.root / 'nhan-vat-2/kit/source.png').is_file())
        self.assertEqual(self.chat(reference)['status'], 'review_passed')
        restored = CharacterKitStudio(self.templates, storage=self.root / 'storage')
        self.addCleanup(restored.close)
        self.assertEqual(restored.directory('shared', reference['id']).name, 'nhan-vat-2')
        config = json.loads((self.manager.root / 'index.json').read_text())
        row = next(row for row in config['characters'] if row['id'] == reference['id'])
        self.assertEqual(row['config'], 'nhan-vat-2/kit/character_presets.json')

    def test_shared_reference_chat_outputs_and_deletion_across_styles(self):
        response = self.client.post('/api/styles/shared/kit-references', json={
            'filename': 'Shared.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(self.image).decode()})
        self.assertEqual(response.status_code, 201, response.text)
        kit = response.json()
        view = self.chat(kit)
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        art = '/api/styles/data-visualization/kits/' + kit['id']
        self.assertEqual(self.client.get(art).json()['presets'], view['presets'])
        self.assertEqual(len(self.client.get('/api/styles/data-visualization/kit-sessions').json()['sessions']), 1)
        output = self.client.get('/api/styles/shared/kits?origin=ai').json()['kits'][0]['outputs'][-1]
        renamed = self.client.post(art + '/outputs/' + output['outputId'] + '/name', json={'name': 'Dùng chung'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(self.client.get(output['imageUrl']).status_code, 200)
        self.assertEqual(self.client.post(art + '/delete').status_code, 200)
        self.assertEqual(self.client.get('/api/styles/shared/kit-sessions').json()['sessions'], [])
        self.assertFalse(self.path(kit).exists())
        self.assertFalse((self.manager.work_root / kit.get('folder', kit['id'])).exists())

    def test_direct_static_followup_config_and_index_without_master_generation(self):
        characters_url = f'/api/styles/{self.style}/characters'
        self.assertEqual(self.client.get(characters_url).json(), {'characters': []})
        kit = self.upload()
        initial = self.client.get(self.url + '/' + kit['id']).json()
        self.assertTrue(initial['canChat'])
        self.assertEqual(initial['presets'], [])
        service = DirectPoseService(self.path(kit) / 'kit')
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        view = self.chat(kit)
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        self.assertEqual(service.calls, [('identity', 1), ('chat_plan', 1), ('chat_pose', 1), ('chat_review', 2)])
        self.assertFalse((self.path(kit) / 'kit/master.png').exists(), 'No intermediate reference image is generated')
        self.assertEqual(len(view['presets']), 1)
        preset = view['presets'][0]
        self.assertEqual(preset['description'], DESCRIPTION)
        self.assertEqual(preset['status'], 'review_passed')
        self.assertEqual(self.client.get(preset['imageUrl']).status_code, 200)
        config = self.client.get(view['configUrl']).json()
        self.assertEqual(config['default_preset'], preset['id'])
        self.assertNotIn('master', config['presets'])
        self.assertFalse(config['presets'][preset['id']]['image'].startswith('/'))
        service.calls.clear()
        followup = self.chat(kit, 'Giữ tư thế, thêm sách ở tay trái.', basePresetId=preset['id'])
        self.assertEqual(service.calls, [('chat_plan', 2), ('chat_pose', 2), ('chat_review', 3)])
        self.assertEqual(len(followup['presets']), 2)
        turn = followup['chat'][-1]['turnId']
        context = json.loads((self.path(kit) / f'kit/_internal/chat/{turn}/context.json').read_text())
        self.assertEqual(context['selected_preset']['id'], preset['id'])
        image_prompt, references = service.requests['chat_pose']
        self.assertIn('There is no separate MASTER image', image_prompt)
        self.assertEqual([path.name for path in references], ['source.png', 'selected_reference.png'])
        review_prompt = service.requests['chat_review'][0]
        self.assertIn('Reference 3 is the selected previous pose', review_prompt)
        index = json.loads((self.path(kit).parent / 'index.json').read_text())
        self.assertEqual(index['characters'][0]['config'], kit.get('folder', kit['id']) + '/kit/character_presets.json')
        self.assertEqual(self.client.get(characters_url).json(), {
            'characters': [{'id': kit['id'], 'name': index['characters'][0]['name']}]})
        self.assertEqual(self.client.get('/api/styles/data-visualization/characters').json(), self.client.get(characters_url).json())
        self.assertEqual(len(followup['chat']), 4)
        self.assertTrue(followup['chat'][1]['image'].startswith('/api/styles/shared/kits/'))
        renamed = self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': 'Tên mới'})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(self.client.get(view['configUrl']).json()['character']['name'], 'Tên mới')
        self.assertEqual(self.client.get(characters_url).json()['characters'][0]['name'], 'Tên mới')
        (self.path(kit).parent / 'index.json').unlink()
        self.client.get(self.url)
        self.assertEqual(json.loads((self.path(kit).parent / 'index.json').read_text())['characters'][0]['name'], 'Tên mới')

    def test_direct_motion_descriptions_loop_one_shot_and_revision_statuses(self):
        for loop, revision in [(True, False), (False, True)]:
            kit = self.upload()
            plan = motion_plan('Vẫy tay' if loop else 'Nhảy', ['Chuẩn bị', 'Thực hiện', 'Kết thúc'], loop=loop)
            service = DirectCycleService(self.path(kit) / 'kit')
            service.plan = plan
            if revision:
                service.review = {'passed': False, 'summary': 'Tay chưa đúng.', 'issues': []}
            self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
            view = self.chat(kit, plan['name'])
            expected = 'needs_revision' if revision else 'review_passed'
            self.assertEqual(view['status'], expected, view.get('error'))
            self.assertEqual(service.calls, [('identity', 1), ('chat_plan', 1), ('chat_cycle_sheet', 1), ('chat_set_review', 3)])
            self.assertFalse((self.path(kit) / 'kit/master.png').exists())
            message = view['chat'][-1]
            frames = message['animation']['frames']
            self.assertEqual(len(frames), 3)
            self.assertEqual(message['image'], frames[0]['image'])
            response = self.client.get(message['image'])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'image/png')
            for frame in frames:
                self.assertEqual(frame['durationMs'], 100)
                with Image.open(io.BytesIO(self.client.get(frame['image']).content)) as png:
                    self.assertEqual(png.format, 'PNG')
                    self.assertFalse(png.is_animated)
                    self.assertEqual(png.size, (768, 1024))
                    self.assertEqual(png.convert('RGBA').getpixel((0, 0))[3], 0)
            self.assertEqual(view['kit']['format'], 'png')
            self.assertEqual(self.client.get(view['kit']['imageUrl']).content, response.content)
            animation = view['animations'][-1]
            self.assertEqual(animation['loop'], loop)
            self.assertEqual(animation['description'], plan['description'])
            self.assertEqual(self.client.get(animation['sprite']).status_code, 200)
            self.assertEqual(self.client.get(animation['manifest']).json()['description'], plan['description'])
            config = self.client.get(view['configUrl']).json()
            turn = view['chat'][-1]['turnId']
            self.assertEqual(config['animations'][turn]['status'], expected)
            library = self.manager.generated_items('shared')
            self.assertEqual(any(row['outputId'] == turn for item in library for row in item['outputs']),
                             not revision)
            self.assertNotIn('gif', config['animations'][turn])
            self.assertFalse(list(self.path(kit).rglob('*.gif')))
            for frame, spec in zip(animation['frames'], plan['pose_set']):
                saved = config['presets'][frame['presetId']]
                self.assertEqual(saved['description'], spec['description'])
                self.assertEqual(saved['status'], expected)

    def test_publication_retry_uses_cached_frames_without_another_generation(self):
        kit = self.reference()
        service = DirectCycleService(self.root)
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        with patch.object(self.manager, 'publish', side_effect=OSError('Publication interrupted')):
            failed = self.chat(kit, 'Chạy liên tục')
        self.assertEqual(failed['status'], 'failed')
        calls = service.calls.copy()
        self.client.post(self.url + '/' + kit['id'] + '/resume')
        resumed = self.wait(kit)
        self.assertEqual(resumed['status'], 'review_passed', resumed.get('error'))
        self.assertEqual(service.calls, calls)
        self.assertEqual(resumed['chat'][-1]['image'], resumed['animations'][0]['frames'][0]['image'])
        self.assertEqual(resumed['chat'][-1]['turnId'], failed['chat'][-1]['turnId'])

    def test_motion_png_frames_survive_cache_removal_and_support_followup(self):
        import shutil
        kit = self.reference()
        self.manager.chat_runner = offline_motion
        view = self.chat(kit, 'Chạy liên tục')
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        original = self.client.get(view['chat'][-1]['image']).content
        image_response = self.client.get(self.url + '/' + kit['id'] + '/image')
        self.assertEqual(image_response.headers['content-type'], 'image/png')
        self.assertEqual(image_response.content, original)
        shutil.rmtree(self.manager.directory(self.style, kit['id']))
        reloaded = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(self.client.get(reloaded['kit']['imageUrl']).content, original)
        self.assertEqual(reloaded['kit']['format'], 'png')
        self.manager.chat_runner = offline_pose
        edited = self.chat(kit, 'Thêm sách ở tay trái')
        self.assertEqual(edited['status'], 'review_passed', edited.get('error'))
        self.assertEqual(len(edited['presets']), 7)

    def test_library_has_one_card_per_static_or_motion_result(self):
        import shutil
        kit = self.reference()
        first = self.chat(kit)
        self.manager.chat_runner = offline_motion
        second = self.chat(kit, 'Chạy liên tục')
        self.manager.chat_runner = offline_pose
        third = self.chat(kit, 'Cười thêm một chút')
        turns = [view['chat'][-1]['turnId'] for view in (first, second, third)]
        def outputs():
            items = self.client.get(self.url + '?origin=ai').json()['kits']
            self.assertEqual(len(items), 1)
            return items[0]['outputs']
        cards = outputs()
        self.assertEqual([card['outputId'] for card in cards], ['original', *turns])
        self.assertEqual([card['format'] for card in cards], ['png'] * 4)
        self.assertEqual([bool(card.get('animation')) for card in cards], [False, False, True, False])
        self.assertEqual(len({card['imageUrl'] for card in cards}), 4)
        self.assertTrue(all(card['id'] == kit['id'] for card in cards))
        for card in cards:
            self.assertEqual(self.client.get(card['imageUrl']).status_code, 200)
        shutil.rmtree(self.manager.directory(self.style, kit['id']))
        self.assertEqual(outputs(), cards, 'Published result cards survive loss of the processing cache')

    def test_missing_old_preview_does_not_hide_new_generated_kits(self):
        kit = self.reference()
        self.chat(kit)
        published = self.path(kit)
        broken_id = 'f' * 32
        broken = published.parent / broken_id
        shutil.copytree(published, broken)
        metadata = json.loads((broken / 'ai.json').read_text(encoding='utf-8'))
        metadata['id'] = broken_id
        write_json(broken / 'ai.json', metadata)
        (broken / 'kit' / metadata['preview']).unlink()

        response = self.client.get(self.url + '?origin=ai')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item['id'] for item in response.json()['kits']], [kit['id']])

    def test_output_rename_and_removal_affect_only_that_card(self):
        kit = self.reference()
        first = self.chat(kit)
        self.manager.chat_runner = offline_motion
        second = self.chat(kit, 'Chạy liên tục')
        first_id = first['chat'][-1]['turnId']
        second_id = second['chat'][-1]['turnId']
        output_url = self.url + '/' + kit['id'] + '/outputs/' + first_id
        response = self.client.post(output_url + '/name', json={'name': 'Ảnh đứng yên'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['outputId'], first_id)
        self.assertEqual(self.client.post(output_url + '/delete').status_code, 200)
        items = self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']
        self.assertEqual([item['outputId'] for item in items], ['original', second_id])
        self.assertNotIn(first['presets'][0]['id'],
                         json.loads((self.path(kit) / 'kit/character_presets.json').read_text())['presets'])
        self.assertFalse((self.path(kit) / 'kit' / first['presets'][0]['image']).exists())
        self.assertNotIn(first_id, json.loads((self.path(kit) / 'outputs.json').read_text()))
        self.assertIn(first_id, json.loads((self.manager.directory(self.style, kit['id']) / 'deleted_outputs.json').read_text()))
        self.assertTrue((self.manager.directory(self.style, kit['id']) / 'kit' / first['presets'][0]['image']).is_file())
        self.assertEqual(self.client.get(first['presets'][0]['imageUrl']).status_code, 200)
        detail = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(len(detail['chat']), 4, 'Removing a card preserves the conversation and editing references')
        self.assertEqual(detail['chat'][1]['image'], first['chat'][-1]['image'])
        self.assertEqual(self.client.get(items[0]['imageUrl']).status_code, 200)
        self.manager.chat_runner = offline_pose
        followup = self.chat(kit)
        self.assertEqual(followup['status'], 'review_passed', followup.get('error'))
        items = self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']
        self.assertEqual(len(items), 3)
        self.assertNotIn(first_id, [item['outputId'] for item in items], 'Publication does not restore removed cards')
        self.assertEqual(self.client.post(output_url + '/delete').status_code, 404)
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/outputs/' + '0' * 32 + '/name', json={'name': 'Không tồn tại'}).status_code, 404)

    def test_deleted_motion_is_removed_from_published_style_kit_and_stays_deleted(self):
        kit = self.reference()
        still = self.chat(kit)
        self.manager.chat_runner = offline_motion
        motion = self.chat(kit, 'Chạy liên tục')
        turn = motion['chat'][-1]['turnId']
        animation = motion['animations'][0]
        published = self.path(kit)
        frames = [Path(frame['image'].split('/files/', 1)[1]) for frame in animation['frames']]
        self.assertTrue(all((published / 'kit' / frame).is_file() for frame in frames))
        old_file = published / 'kit/previews/animations' / turn / 'animation.gif'
        old_file.write_bytes(b'archived file')

        response = self.client.post(self.url + '/' + kit['id'] + '/outputs/' + turn + '/delete')
        self.assertEqual(response.status_code, 200, response.text)
        config = json.loads((published / 'kit/character_presets.json').read_text(encoding='utf-8'))
        self.assertNotIn(turn, config.get('animations', {}))
        self.assertNotIn(turn, json.loads((published / 'outputs.json').read_text()))
        self.assertTrue(all(frame['presetId'] not in config['presets'] for frame in animation['frames']))
        self.assertTrue(all(not (published / 'kit' / frame).exists() for frame in frames))
        workspace = self.manager.directory(self.style, kit['id']) / 'kit'
        self.assertTrue(all((workspace / frame).is_file() for frame in frames))
        self.assertEqual(old_file.read_bytes(), b'archived file')
        self.assertEqual(self.client.get(motion['chat'][-1]['image']).headers['content-type'], 'image/png')
        self.assertEqual(self.client.get(self.url + '/' + kit['id']).json()['chat'][-1]['image'], motion['chat'][-1]['image'])
        self.assertEqual([item['format'] for item in self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']], ['png', 'png'])

        self.manager.chat_runner = offline_pose
        followup = self.chat(kit, 'Cười thêm một chút')
        self.assertEqual(followup['status'], 'review_passed', followup.get('error'))
        self.assertTrue(self.manager.output_metadata(self.style, kit['id']).get(turn, {}).get('hidden'))
        config = json.loads((published / 'kit/character_presets.json').read_text(encoding='utf-8'))
        self.assertNotIn(turn, config.get('animations', {}))

    def test_deleting_all_outputs_unpublishes_kit_but_keeps_chat_session(self):
        kit = self.reference()
        view = self.chat(kit)
        turn = view['chat'][-1]['turnId']
        published = self.path(kit)
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/outputs/' + turn + '/delete').status_code, 200)
        self.assertEqual(json.loads((published / 'ai.json').read_text())['origin'], 'reference')
        self.assertEqual(json.loads((published / 'kit/character_presets.json').read_text())['presets'], {})
        self.assertEqual([item['outputId'] for item in self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']], ['original'])
        self.assertEqual(self.client.get(view['presets'][0]['imageUrl']).status_code, 200)
        self.assertEqual(self.client.get(self.url + '/' + kit['id']).json()['chat'][-1]['image'], view['chat'][-1]['image'])
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/outputs/original/delete').status_code, 200)
        self.assertFalse((published / 'ai.json').exists())
        self.assertFalse((published / 'kit').exists())
        self.assertEqual(self.client.get(f'/api/styles/{self.style}/characters').json()['characters'], [])
        self.assertEqual(self.client.get(self.url + '/' + kit['id']).status_code, 200)

    def test_saved_motion_uses_png_frames_from_its_turn_config(self):
        kit = self.upload()
        self.manager.chat_runner = offline_motion
        view = self.chat(kit, 'Chạy liên tục')
        directory = self.manager.directory(self.style, kit['id'])
        chat_path = directory / 'chat.json'
        saved = json.loads(chat_path.read_text())
        turn = saved['messages'][-1]['turnId']
        archived_path = f'previews/animations/{turn}/animation.gif'
        saved['messages'][-1].update(image=archived_path, animation=None)
        write_json(chat_path, saved)
        archive = directory / 'kit' / archived_path
        archive.write_bytes(b'archived file')
        reloaded = self.client.get(self.url + '/' + kit['id']).json()
        message = reloaded['chat'][-1]
        self.assertEqual(message['animation'], view['chat'][-1]['animation'])
        self.assertEqual(message['image'], message['animation']['frames'][0]['image'])
        self.assertEqual(self.client.get(message['image']).headers['content-type'], 'image/png')
        self.assertEqual(archive.read_bytes(), b'archived file')

    def test_retry_reuses_identity_image_and_turn_after_review_failure(self):
        kit = self.upload()
        service = DirectPoseService(self.path(kit) / 'kit')
        service.fail_at = 'chat_review'
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        failed = self.chat(kit)
        self.assertEqual(failed['status'], 'failed')
        self.assertTrue(failed['canResume'])
        self.assertEqual(len(failed['presets']), 0)
        retry_message = 'Chưa tạo xong. Bấm Tạo lại để thử lại lượt này.'
        self.assertEqual(failed['chat'][-1]['text'], retry_message)
        chat_path = self.path(kit) / 'chat.json'
        saved = json.loads(chat_path.read_text())
        saved['messages'][-1]['text'] = retry_message.replace('Tạo lại', 'Chạy tiếp')
        write_json(chat_path, saved)
        reloaded = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(reloaded['chat'][-1]['text'], retry_message)
        turn = failed['chat'][-1]['turnId']
        cached = self.path(kit) / 'kit/_internal/chat' / turn / 'pose.png'
        raw = cached.read_bytes()
        service.fail_at = None
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/resume').status_code, 202)
        resumed = self.wait(kit)
        self.assertEqual(resumed['status'], 'review_passed', resumed.get('error'))
        self.assertEqual(resumed['chat'][-1]['turnId'], turn)
        self.assertEqual(len(resumed['chat']), 2)
        self.assertEqual(len(resumed['presets']), 1)
        self.assertEqual(cached.read_bytes(), raw)
        self.assertEqual(sum(label == 'chat_pose' for label, _ in service.calls), 1)
        self.assertEqual(sum(label == 'identity' for label, _ in service.calls), 1)
        job_path = self.path(kit) / 'job.json'
        job = json.loads(job_path.read_text())
        job['status'] = 'failed'
        write_json(job_path, job)
        self.client.post(self.url + '/' + kit['id'] + '/resume')
        self.assertEqual(len(self.wait(kit)['presets']), 1)

    def test_resume_regenerates_invalid_motion_sheet_in_same_turn(self):
        kit = self.upload()
        service = DirectCycleService(self.path(kit) / 'kit')
        service.plan = motion_plan('Chạy', ['Bước trái', 'Bước phải', 'Lặp lại'], loop=True)
        original_image = service.image
        attempts = []

        def image(label, prompt, references, canvas):
            if label.startswith('chat_cycle_sheet'):
                attempts.append((label, prompt))
                if len(attempts) <= 3:
                    invalid = Image.new('RGBA', canvas)
                    ImageDraw.Draw(invalid).rectangle((10, 10, canvas[0] - 10, canvas[1] - 10), fill='#ff0000')
                    return png_bytes(invalid)
                return original_image('chat_cycle_sheet', prompt, references, canvas)
            return original_image(label, prompt, references, canvas)

        service.image = image
        self.manager.chat_runner = lambda *a, **kw: run_chat(
            *a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        failed = self.chat(kit, 'Tạo chuyển động chạy')
        self.assertEqual(failed['status'], 'failed')
        self.assertTrue(failed['canResume'])
        turn = failed['chat'][-1]['turnId']
        self.assertEqual(len(attempts), 3)

        response = self.client.post(self.url + '/' + kit['id'] + '/resume')
        self.assertEqual(response.status_code, 202, response.text)
        resumed = self.wait(kit)
        self.assertEqual(resumed['status'], 'review_passed', resumed.get('error'))
        self.assertEqual(resumed['chat'][-1]['turnId'], turn)
        self.assertEqual(len(resumed['chat']), 2)
        self.assertEqual(len(attempts), 4)
        self.assertIn('GRID CORRECTION ATTEMPT 3', attempts[-1][1])
        self.assertEqual(self.client.get(resumed['chat'][-1]['image']).status_code, 200)

    def test_busy_conflicts_and_queue_serialization(self):
        first, second = self.upload(), self.upload()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []
        def blocked(root, request, **kwargs):
            calls.append(request['id'])
            entered.set()
            release.wait(10)
            return offline_pose(root, request, **kwargs)
        self.manager.chat_runner = blocked
        self.client.post(self.url + '/' + first['id'] + '/chat', json={'text': DESCRIPTION})
        self.assertTrue(entered.wait(5))
        self.client.post(self.url + '/' + second['id'] + '/chat', json={'text': DESCRIPTION})
        self.assertEqual(len(calls), 1)
        for suffix, body in [('resume', {}), ('chat', {'text': 'Cười'}), ('name', {'name': 'Khác'}), ('delete', {})]:
            response = self.client.post(self.url + '/' + first['id'] + '/' + suffix, json=body)
            self.assertEqual(response.status_code, 409, (suffix, response.text))
        release.set()
        self.assertEqual(self.wait(first)['status'], 'review_passed')
        self.assertEqual(self.wait(second)['status'], 'review_passed')
        self.assertEqual(len(calls), 2)

    def test_restart_recovery_sharing_and_public_file_boundaries(self):
        kit = self.upload()
        self.chat(kit)
        self.manager.close()
        job_path = self.path(kit) / 'job.json'
        job = json.loads(job_path.read_text())
        job['status'] = 'running'
        write_json(job_path, job)
        manager = CharacterKitStudio(self.templates, storage=self.root / 'storage', chat_runner=offline_pose)
        self.addCleanup(manager.close)
        self.app.state.character_kits = manager
        recovered = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(recovered['status'], 'interrupted')
        self.assertEqual(recovered['chat'][-1]['status'], 'interrupted')
        self.client.post(self.url + '/' + kit['id'] + '/resume')
        resumed = self.wait(kit)
        self.assertEqual(resumed['status'], 'review_passed')
        self.assertEqual(len(resumed['presets']), 1)
        other = self.upload('data-visualization')
        for suffix in ['', '/files/source.png']:
            url = '/api/styles/data-visualization/kits/' + kit['id'] + suffix
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(manager.directory('data-visualization', kit['id']), manager.directory(self.style, kit['id']))
        for relative in ['_internal/identity.json', '_internal/experiment.json', '../image.json', 'previews/animations/bad/animation.json']:
            self.assertEqual(self.client.get(self.url + '/' + kit['id'] + '/files/' + relative).status_code, 404)
        escape = self.path(kit) / 'kit/previews/escape.png'
        escape.parent.mkdir(exist_ok=True)
        try:
            escape.symlink_to(self.path(other) / 'original.png')
        except OSError:
            self.skipTest('Windows không cho tạo symlink trong môi trường kiểm thử.')
        self.assertEqual(self.client.get(self.url + '/' + kit['id'] + '/files/previews/escape.png').status_code, 404)

    def test_invalid_requests_and_unsupported_source(self):
        kit = self.upload()
        for body in [{'text': ' '}, {'text': 'Cười', 'basePresetId': 'missing'}]:
            self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/chat', json=body).status_code, 422)
        self.assertFalse((self.path(kit) / 'job.json').exists())
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/generate', json={}).status_code, 404)
        service = DirectPoseService(self.path(kit) / 'kit')
        service.supported = False
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        result = self.chat(kit)
        self.assertEqual(result['status'], 'unsupported')
        self.assertFalse(result['canChat'])
        self.assertEqual(service.calls, [('identity', 1)])
        self.assertFalse((self.path(kit) / 'kit/master.png').exists())

    def test_legacy_rejected_quadruped_can_retry_and_create_motion_frames(self):
        kit = self.upload()
        rejected = DirectPoseService(self.path(kit) / 'kit')
        rejected.supported = False
        self.manager.chat_runner = lambda *a, **kw: run_chat(
            *a, **kw, service_factory=lambda *args, **kwargs: rejected, reference_only=True)
        self.assertEqual(self.chat(kit)['status'], 'unsupported')
        internal = self.path(kit) / 'kit/_internal'
        (internal / 'direct_identity_version.json').unlink()
        self.assertTrue(self.client.get(self.url + '/' + kit['id']).json()['canChat'])

        service = QuadrupedCycleService(self.path(kit) / 'kit')
        self.manager.chat_runner = lambda *a, **kw: run_chat(
            *a, **kw, service_factory=lambda *args, **kwargs: service, reference_only=True)
        result = self.chat(kit, 'Tạo chuyển động gấu chạy sang phải')
        self.assertEqual(result['status'], 'review_passed')
        self.assertTrue(result['canChat'])
        self.assertEqual(len(result['animations']), 1)
        self.assertEqual(result['animations'][0]['view'], 'side_right')
        self.assertEqual(self.client.get(result['animations'][0]['frames'][0]['image']).status_code, 200)
        self.assertEqual(service.calls[0], ('identity', 1))
        self.assertIn(('chat_cycle_sheet', 1), service.calls)

    def test_question_creates_no_images_and_next_request_can_create(self):
        kit = self.upload()
        service = DirectPoseService(self.path(kit) / 'kit')
        service.plan = new_plan(operation='reply', name='', description='', pose_instruction='',
                                assistant_message='Bạn có thể tạo tư thế hoặc hành động từ ảnh.')
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        view = self.chat(kit, 'Có thể làm gì với ảnh này?')
        self.assertEqual(view['status'], 'uploaded')
        self.assertEqual(view['presets'], [])
        self.assertEqual(service.calls, [('identity', 1), ('chat_plan', 1)])
        self.manager.chat_runner = offline_pose
        self.assertEqual(self.chat(kit)['status'], 'review_passed')

    def test_existing_master_based_kit_is_readable_without_recreating_master(self):
        kit = self.upload()
        root = self.path(kit) / 'kit'
        run(self.path(kit) / 'original.png', root, character_id='legacy', service_factory=FixtureService, emit=lambda message: None)
        original_master = (root / 'master.png').read_bytes()
        write_json(self.path(kit) / 'job.json', {'status': 'master_ready', 'workKind': 'base', 'events': []})
        view = self.chat(kit)
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        self.assertEqual(len(view['presets']), 1)
        self.assertEqual((root / 'master.png').read_bytes(), original_master)
        self.assertNotIn('master', self.client.get(view['configUrl']).json()['presets'])

    def reference(self):
        response = self.client.post(f'/api/styles/{self.style}/kit-references', json={
            'filename': 'Tham chiếu.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(self.image).decode()})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_original_only_character_can_be_mentioned_and_generate_first_pose(self):
        from character_media import bind_script, prepare_media, script_prompt

        kit = self.reference()
        renamed = self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': 'xeko'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        config_path = self.path(kit) / 'kit/character_presets.json'
        self.assertEqual(json.loads(config_path.read_text())['character']['name'], 'xeko')
        shutil.rmtree(self.path(kit).parent)
        restored = CharacterKitStudio(self.templates, storage=self.root / 'storage')
        self.addCleanup(restored.close)
        self.assertEqual(self.client.get(f'/api/styles/{self.style}/characters').json()['characters'],
                         [{'id': kit['id'], 'name': 'xeko'}])
        self.assertIn(kit['id'], script_prompt('@xeko đứng thẳng', self.style, self.templates))
        script = {'assets': [{'id': 'xeko', 'name': 'xeko', 'category': 'character'}],
                  'phases': [{'id': 1, 'duration': 2, 'actions': [], 'character_media': [
                      {'assetId': 'xeko', 'kind': 'pose', 'view': 'front',
                       'description': DESCRIPTION, 'start': 0, 'end': 2}]}]}
        bind_script(script, '@xeko đứng thẳng', self.style, self.templates)
        output = self.root / 'storage/previews' / ('b' * 32)
        with patch('backend.character_kit_studio.run_direct_chat', offline_pose):
            rows, definitions = prepare_media(script, {'id': self.style}, output,
                                             templates=self.templates,
                                             request=lambda _: self.fail('No existing pose needs AI lookup'))
        self.assertTrue(rows)
        self.assertEqual(definitions['xeko']['kitId'], kit['id'])
        self.assertTrue(json.loads(config_path.read_text())['presets'])

    def test_reference_is_saved_to_library_immediately_and_survives_generated_outputs(self):
        kit = self.reference()
        self.assertEqual(kit['origin'], 'reference')
        self.assertTrue((self.path(kit) / 'kit/source.png').is_file())
        config = json.loads((self.path(kit) / 'kit/character_presets.json').read_text())
        self.assertEqual(config['character']['name'], kit['name'])
        self.assertEqual(config['presets'], {})
        self.assertEqual(self.client.get(f'/api/styles/{self.style}/characters').json()['characters'],
                         [{'id': kit['id'], 'name': kit['name']}])
        self.assertEqual(self.client.get(self.url).json()['kits'], [])
        initial = self.client.get(self.url + '?origin=ai').json()['kits']
        self.assertEqual(len(initial), 1)
        original = initial[0]['outputs'][0]
        self.assertEqual(original['outputId'], 'original')
        self.assertEqual(original['name'], kit['name'] + ' - ảnh gốc')
        self.assertEqual(self.client.get(original['imageUrl']).status_code, 200)
        view = self.chat(kit)
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        self.assertEqual(view['kit']['origin'], 'ai')
        self.assertEqual(self.client.get(self.url).json()['kits'], [])
        saved = self.client.get(self.url + '?origin=ai').json()['kits']
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]['imageUrl'], view['presets'][0]['imageUrl'])
        self.assertEqual(self.client.get(saved[0]['imageUrl']).status_code, 200)
        self.assertTrue((self.path(kit) / 'ai.json').is_file())
        self.assertFalse((self.path(kit) / 'image.json').exists())
        self.assertTrue((self.path(kit) / 'kit/source.png').exists())
        self.assertFalse((self.path(kit) / 'kit/_internal').exists())
        self.assertEqual(list(self.path(kit).glob('original.*')), [])
        workspace = self.manager.directory(self.style, kit['id'])
        self.assertTrue(workspace.is_relative_to(self.root / 'storage'))
        self.assertTrue((workspace / 'kit/source.png').is_file())
        # A later pose stays in the same character config and updates the generated preview.
        next_view = self.chat(kit, basePresetId=view['presets'][0]['id'])
        self.assertEqual(len(next_view['presets']), 2)
        self.assertEqual(len(self.client.get(self.url + '?origin=ai').json()['kits']), 1)
        config = self.client.get(next_view['configUrl']).json()
        self.assertEqual(len(config['presets']), 2)

    def test_original_library_card_can_be_renamed_and_removed_without_losing_reference(self):
        kit = self.reference()
        self.manager.close()
        self.manager = CharacterKitStudio(self.templates, storage=self.root / 'storage', chat_runner=offline_pose)
        self.addCleanup(self.manager.close)
        self.app.state.character_kits = self.manager
        self.assertEqual(self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs'][0]['outputId'], 'original')
        output_url = self.url + '/' + kit['id'] + '/outputs/original'
        renamed = self.client.post(output_url + '/name', json={'name': 'Ảnh đầu vào'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        cards = self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']
        self.assertEqual(cards[0]['name'], 'Ảnh đầu vào')
        self.assertEqual(self.client.get(cards[0]['imageUrl']).status_code, 200)

        self.assertEqual(self.client.post(output_url + '/delete').status_code, 200)
        self.assertEqual(self.client.get(self.url + '?origin=ai').json()['kits'], [])
        self.assertEqual(self.client.get(f'/api/styles/{self.style}/characters').json()['characters'], [])
        self.assertEqual(self.client.get(self.url + '/' + kit['id']).status_code, 200)
        self.assertEqual(self.chat(kit)['status'], 'review_passed')
        cards = self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']
        self.assertEqual(len(cards), 1)
        self.assertNotEqual(cards[0]['outputId'], 'original')

    def test_uploaded_reference_stays_unchanged_after_pose_and_motion_results(self):
        kit = self.reference()
        initial = self.client.get(self.url + '/' + kit['id']).json()
        source_url = initial['reference']['imageUrl']
        self.assertTrue(source_url.endswith('/files/source.png'))
        self.assertEqual(kit['imageUrl'], source_url)
        original = self.client.get(source_url).content
        source = self.manager.directory(self.style, kit['id']) / 'kit/source.png'
        self.assertEqual(source.read_bytes(), original)
        for runner, request in ((offline_pose, DESCRIPTION), (offline_motion, 'Chạy liên tục')):
            self.manager.chat_runner = runner
            view = self.chat(kit, request)
            self.assertEqual(view['status'], 'review_passed', view.get('error'))
            self.assertEqual(view['reference']['imageUrl'], source_url)
            self.assertNotEqual(view['kit']['imageUrl'], source_url)
            self.assertEqual(self.client.get(view['reference']['imageUrl']).content, original)
            self.assertEqual(source.read_bytes(), original)
        self.manager.close()
        manager = CharacterKitStudio(self.templates, storage=self.root / 'storage', chat_runner=offline_pose)
        self.addCleanup(manager.close)
        self.app.state.character_kits = manager
        reloaded = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(reloaded['reference']['imageUrl'], source_url)
        self.assertEqual(self.client.get(reloaded['reference']['imageUrl']).content, original)
        self.assertEqual(reloaded['kit']['format'], 'png')

    def test_existing_uploaded_kit_keeps_its_original_preview(self):
        kit = self.upload()
        original = self.client.get(kit['imageUrl']).content
        initial = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(self.client.get(initial['reference']['imageUrl']).content, original)
        view = self.chat(kit)
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        self.assertEqual(self.client.get(view['reference']['imageUrl']).content, original)
        self.assertNotEqual(view['reference']['imageUrl'], view['kit']['imageUrl'])

    def test_reference_question_and_failed_request_keep_only_original(self):
        kit = self.reference()
        service = DirectPoseService(self.manager.directory(self.style, kit['id']) / 'kit')
        service.plan = new_plan(operation='reply', name='', description='', pose_instruction='', assistant_message='Bạn muốn tạo tư thế nào?')
        self.manager.chat_runner = lambda *a, **kw: run_chat(*a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        self.chat(kit, 'Tôi có thể làm gì?')
        self.assertEqual(json.loads((self.path(kit) / 'kit/character_presets.json').read_text())['presets'], {})
        self.assertEqual([item['outputId'] for item in self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']], ['original'])
        service.plan = new_plan(view='front')
        service.fail_at = 'chat_review'
        self.assertEqual(self.chat(kit)['status'], 'failed')
        self.assertEqual(json.loads((self.path(kit) / 'kit/character_presets.json').read_text())['presets'], {})
        self.assertEqual([item['outputId'] for item in self.client.get(self.url + '?origin=ai').json()['kits'][0]['outputs']], ['original'])
        service.fail_at = None
        self.client.post(self.url + '/' + kit['id'] + '/resume')
        self.assertEqual(self.wait(kit)['status'], 'review_passed')
        self.assertEqual(len(self.client.get(self.url + '?origin=ai').json()['kits']), 1)

    def test_explicit_preset_search_replies_without_creating_media(self):
        kit = self.reference()
        created = self.chat(kit)
        preset = created['chat'][-1]['presetId']
        self.manager.chat_runner = lambda *a, **kw: self.fail('A search must not use the image planner')

        def select(prompt):
            query, candidates = prompt.split('\nREQUEST: ')[1].split('\nCANDIDATES: ')
            self.assertEqual(json.loads(query), {'description': 'cười mỉm', 'kind': None})
            self.assertEqual([row['id'] for row in json.loads(candidates)], [preset])
            return json.dumps({'id': preset})

        with patch('plant_kurzge.request_text', side_effect=select) as lookup:
            found = self.chat(kit, 'Tìm preset cười mỉm')
        lookup.assert_called_once()
        self.assertEqual(found['chat'][-1]['status'], 'succeeded')
        self.assertIn('Cười mỉm chính diện', found['chat'][-1]['text'])
        self.assertEqual(len(found['presets']), len(created['presets']))
        self.assertNotIn('presetId', found['chat'][-1])

    def test_original_only_characters_appear_in_picker_without_chat_after_restart(self):
        expected = {}
        for name in ('xeko', 'gấu nâu'):
            kit = self.reference()
            response = self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': name})
            self.assertEqual(response.status_code, 200, response.text)
            expected[kit['id']] = name
        self.upload()  # An unused kit upload is not a character conversation.

        for stage in ('uploaded', 'restarted', 'processing_cache_removed'):
            with self.subTest(stage=stage):
                if stage != 'uploaded':
                    self.manager.close()
                    if stage == 'processing_cache_removed':
                        shutil.rmtree(self.manager.work_root)
                    self.manager = CharacterKitStudio(self.templates, storage=self.root / 'storage')
                    self.addCleanup(self.manager.close)
                    self.app.state.character_kits = self.manager
                response = self.client.get(f'/api/styles/{self.style}/kit-sessions')
                self.assertEqual(response.status_code, 200, response.text)
                sessions = response.json()['sessions']
                self.assertEqual({item['id']: item['name'] for item in sessions}, expected)
                self.assertTrue(all(item['status'] == 'uploaded' for item in sessions))
                library = self.client.get(self.url + '?origin=ai').json()['kits']
                self.assertEqual({item['id'] for item in library}, set(expected))
                for kit_id in expected:
                    detail = self.client.get(self.url + '/' + kit_id)
                    self.assertEqual(detail.status_code, 200, detail.text)
                    self.assertEqual(detail.json()['chat'], [])
                    self.assertEqual(detail.json()['presets'], [])
        self.assertEqual(self.client.get('/api/styles/data-visualization/kit-sessions').json()['sessions'], sessions)

    def test_unpublished_chat_can_be_found_and_deleted_with_its_workspace(self):
        kit = self.reference()
        service = DirectPoseService(self.manager.directory(self.style, kit['id']) / 'kit')
        service.plan = new_plan(operation='reply', name='', description='', pose_instruction='',
                                assistant_message='Bạn muốn tạo tư thế nào?')
        self.manager.chat_runner = lambda *a, **kw: run_chat(
            *a, **kw, service_factory=lambda *a, **kw: service, reference_only=True)
        self.chat(kit, 'Tôi có thể làm gì?')
        self.assertEqual(json.loads((self.path(kit) / 'kit/character_presets.json').read_text())['presets'], {})
        response = self.client.get(f'/api/styles/{self.style}/kit-sessions')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item['id'] for item in response.json()['sessions']], [kit['id']])

        response = self.client.post(self.url + '/' + kit['id'] + '/delete')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse((self.manager.work_root / kit.get('folder', kit['id'])).exists())
        self.assertEqual(self.client.get(f'/api/styles/{self.style}/kit-sessions').json()['sessions'], [])
        self.assertEqual(self.client.get(self.url + '/' + kit['id']).status_code, 404)

        self.manager.chat_runner = offline_pose
        uploaded = self.upload()
        self.chat(uploaded)
        sessions = self.client.get(f'/api/styles/{self.style}/kit-sessions').json()['sessions']
        self.assertEqual([item['id'] for item in sessions], [uploaded['id']])

    def test_generated_reference_kit_survives_restart_and_can_be_renamed_and_deleted(self):
        kit = self.reference()
        self.chat(kit)
        self.manager.close()
        manager = CharacterKitStudio(self.templates, storage=self.root / 'storage', chat_runner=offline_pose)
        self.addCleanup(manager.close)
        self.app.state.character_kits = manager
        self.assertEqual(len(self.client.get(self.url + '?origin=ai').json()['kits']), 1)
        response = self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': 'Kit AI mới'})
        self.assertEqual(response.status_code, 200, response.text)
        detail = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(detail['kit']['name'], 'Kit AI mới')
        self.assertEqual(self.client.get(detail['configUrl']).json()['character']['name'], 'Kit AI mới')
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/delete').status_code, 200)
        self.assertFalse(self.path(kit).exists())
        self.assertFalse((manager.work_root / kit.get('folder', kit['id'])).exists())
        self.assertEqual(self.client.get(self.url + '?origin=ai').json()['kits'], [])

    def test_published_ai_kit_remains_usable_after_processing_cache_is_removed(self):
        import shutil
        kit = self.reference()
        self.chat(kit)
        workspace = self.manager.directory(self.style, kit['id'])
        shutil.rmtree(workspace)
        self.assertEqual(len(self.client.get(self.url + '?origin=ai').json()['kits']), 1)
        view = self.client.get(self.url + '/' + kit['id']).json()
        self.assertEqual(self.client.get(view['presets'][0]['imageUrl']).status_code, 200)
        next_view = self.chat(kit, basePresetId=view['presets'][0]['id'])
        self.assertEqual(next_view['status'], 'review_passed', next_view.get('error'))
        self.assertEqual(len(next_view['presets']), 2)
        self.assertEqual(self.client.get(self.url).json()['kits'], [])
        self.assertFalse((self.path(kit) / 'image.json').exists())
        self.assertTrue((self.path(kit) / 'kit/source.png').exists())


if __name__ == '__main__':
    unittest.main()
