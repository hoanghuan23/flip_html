"""Phase isolation, text requests, publication and API recovery without paid AI."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient
from PIL import Image

import motion_canvas_motion as mc
from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import completed_snapshot
from backend.jobs import JobManager
from backend.models import ExportRequest
from backend.phase_edits import PhaseEditManager, EditMessage, OpenEdit, read_json, write_json, validate_edit_source
from backend.phase_edit_worker import EditPlan, execute, prepare_edit, prepare_edited_assets
from backend.test_motion_canvas import CODE, fake_compile, short_script
from render_style import load_render_context
from token_usage import collect_usage, phase_usage, track_request


def image_data():
    buffer = io.BytesIO()
    Image.new('RGB', (32, 24), '#c45d8b').save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def seed_preview(storage, code=CODE):
    output = resolve_output(storage / 'previews', 'a' * 32)
    output.mkdir(parents=True)
    script = short_script(two=True)
    audio = output / 'assets' / 'audio'
    audio.mkdir(parents=True)
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(8000)
        stream.writeframes(b'\x00\x00' * 10000)
    raw = buffer.getvalue()
    digest = hashlib.sha256(raw).hexdigest()
    (audio / (digest + '.wav')).write_bytes(raw)
    for phase in script['phases']:
        phase.update(voiceover='Lời đọc giữ nguyên.', audio={'src': f'assets/audio/{digest}.wav',
                     'duration': 1.25, 'sha256': digest})
    context = load_render_context('data-visualization')
    config = {'projectId': 'project-one', 'scriptId': 'b' * 32, 'categoryId': 'all_styles', 'styleId': 'data-visualization'}
    with patch('backend.narration.prepare_narration'):
        fingerprint = mc.build_preview(script, output, Mock(return_value=json.dumps({'code': code})), style_context=context)
    snapshot = completed_snapshot(storage, {'id': output.name, 'config': config}, fingerprint)
    return snapshot


class PhaseEditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.storage = Path(self.temporary.name)
        self.prompts = []
        self.compile = patch.object(mc, 'compile_scene', side_effect=fake_compile).start()
        self.check = patch.object(mc, 'check_page', return_value={'passed': True}).start()
        self.probe = patch('backend.narration.probe_audio', return_value=1.25).start()
        self.addCleanup(patch.stopall)
        self.snapshot = seed_preview(self.storage)
        self.submit_worker = patch.object(PhaseEditManager, 'run').start()
        self.manager = PhaseEditManager(self.storage)
        self.addCleanup(self.manager.close)
        self.export = self.storage / 'exports' / ('c' * 32) / 'job.json'
        write_json(self.export, {'snapshotId': self.snapshot['id'], 'status': 'succeeded'})
        self.session = self.manager.open(OpenEdit(projectId='project-one', snapshotId=self.snapshot['id']))
        self.directory = self.manager.root / self.session['id']

    def message(self, phase_id='1', text='Đổi màu nền.', **kwargs):
        return self.manager.submit(self.session['id'], phase_id, EditMessage(
            revision=self.manager.read(self.session['id'])['revision'], requestId=uuid.uuid4().hex,
            text=text, **kwargs))

    def process(self, responses):
        events = []
        def capture(command, *, payload=None, **kwargs):
            Path(payload['screenshot']).write_bytes(base64.b64decode(image_data().split(',')[1]))
            self.assertEqual(payload['screenshotTime'], 0)
            return {'passed': True}
        def request(prompt, **kwargs):
            self.prompts.append(prompt)
            self.assertEqual(len(kwargs['reference_images']), 1)
            with track_request() as observe:
                observe({'usage': {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 2}})
                response = next(responses)
                if 'intent' in response:
                    response = {'visual_requirements': [], **response}
                return json.dumps(response)
        session = self.manager.read(self.session['id'])
        with patch.object(mc, 'run_tool', side_effect=capture), collect_usage(self.directory, 'phase_edits', lambda **event: events.append(event)), phase_usage(session['operation']['phaseId']):
            execute(self.directory, lambda **event: events.append(event), request=request)
        result = read_json(self.directory / 'operations' / session['operation']['id'] / 'result.json')
        self.manager.update(session['id'], tokenUsage=read_json(self.directory / 'token_usage.json'))
        return self.manager.accept_result(session['id'], session['operation'], result)

    def test_style_rejection_is_an_answer_before_rendering(self):
        text = 'Cho một nhân vật bước vào khung.'
        self.message(text=text)
        result = self.process(iter([{'intent': 'edit', 'message': 'Đang thêm nhân vật',
            'visual_requirements': [{'subject': 'character', 'group': 'body', 'source': text}]}]))
        self.assertEqual(result['snapshot'], self.snapshot)
        self.assertIn('chuyển động cơ thể', result['threads']['1']['messages'][-1]['text'])
        self.assertEqual(len(self.prompts), 1)

    def test_new_image_pose_in_a_phase_edit_uses_the_png_library(self):
        from png_assets import PNGAssetLibrary

        context = load_render_context('character-cartoon')
        original = short_script()
        original['assets'][0].update(category='character', render_mode='png', image_size=[64, 64])
        original['phases'][0]['actions'][0]['motion'] = 'rigid'
        source = self.storage / 'image-source'
        output = self.storage / 'image-edit'
        png = self.storage / 'character.png'
        image = Image.new('RGBA', (64, 64))
        image.paste('orange', (10, 8, 54, 56))
        image.save(png)
        action = {**original['phases'][0]['actions'][0], 'type': 'morph', 'motion': 'expression',
                  'from': {'pose': 'calm'}, 'to': {'pose': 'curious'}}
        plan = EditPlan(intent='edit', message='Đã đổi nét mặt.', actions=[action])
        with patch('png_assets.ImageAssetGenerator') as generator, patch('contact_alignment.enabled', return_value=False):
            generator.return_value.generate.return_value = (png, {})
            PNGAssetLibrary(original, source, style_context=context).prepare()
            shutil.copytree(source, output)
            candidate, asset_ids = prepare_edit(original, 1, plan, 'Đổi nét mặt.', context['id'], context=context)
            revised, _ = prepare_edited_assets(output, source, original, candidate, candidate['phases'][0],
                                                plan, asset_ids, context, 'Đổi nét mặt.')
        self.assertEqual(revised['assets'][0]['animation_mode'], 'image_pose')
        self.assertTrue({'calm', 'curious'} <= {row['pose'] for row in mc.load_assets(output)})
        self.assertTrue({'calm', 'curious'}.isdisjoint(row['pose'] for row in mc.load_assets(source)))

    def test_unlock_ownership_legacy_and_idempotent_open(self):
        request = OpenEdit(projectId='project-one', snapshotId=self.snapshot['id'])
        self.assertEqual(self.manager.open(request)['id'], self.session['id'])
        with self.assertRaisesRegex(ValueError, 'không thuộc'):
            self.manager.open(request.model_copy(update={'projectId': 'other'}))
        other = copy.deepcopy(self.snapshot)
        other['id'] = 'd' * 32
        write_json(resolve_output(self.storage / 'previews', other['id']) / 'snapshot.json', other)
        with self.assertRaisesRegex(ValueError, 'Xuất video'):
            self.manager.open(request.model_copy(update={'snapshotId': other['id']}))
        write_json(self.export, {'snapshotId': other['id'], 'status': 'succeeded'})
        with self.assertRaisesRegex(ValueError, 'thiếu source'):
            self.manager.open(request.model_copy(update={'snapshotId': other['id']}))

    def test_retry_deduplicates_and_revision_conflicts_do_not_append_messages(self):
        request = EditMessage(revision=0, requestId=uuid.uuid4().hex, text='Sửa màu nền')
        first = self.manager.submit(self.session['id'], '1', request)
        self.assertEqual(self.manager.submit(self.session['id'], '1', request), first)
        self.assertEqual(self.submit_worker.call_count, 1)
        with self.assertRaisesRegex(ValueError, 'nội dung khác'):
            self.manager.submit(self.session['id'], '1', request.model_copy(update={'text': 'other'}))
        with self.assertRaisesRegex(ValueError, 'Đang sửa'):
            self.message('2')
        self.manager.update(self.session['id'], status='failed')
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.manager.submit(self.session['id'], '1', request.model_copy(update={'requestId': uuid.uuid4().hex}))
        self.assertEqual(len(self.manager.read(self.session['id'])['threads']['1']['messages']), 1)

    def test_open_and_edit_checked_snapshot_after_runtime_update(self):
        output = resolve_output(self.storage / 'previews', self.snapshot['id'])
        original_source = (output / 'phase_1.tsx').read_bytes()
        (self.directory / 'job.json').unlink()
        with patch.object(mc, 'runtime_fingerprint', return_value='f' * 64):
            with self.assertRaisesRegex(ValueError, 'runtime đã thay đổi'):
                mc.validate_published(output, read_json(output / 'kich_ban.json'), self.snapshot['revision'],
                                      read_json(output / 'render_config.json'))
            self.session = self.manager.open(OpenEdit(projectId='project-one', snapshotId=self.snapshot['id']))
            self.directory = self.manager.root / self.session['id']
            self.message()
            result = self.process(iter([{'intent': 'edit', 'message': 'Đã sửa.'}, {'code': CODE + '\n// runtime update'}]))
            revised = resolve_output(self.storage / 'previews', result['snapshot']['id'])
            mc.validate_published(revised, read_json(revised / 'kich_ban.json'), result['snapshot']['revision'],
                                 read_json(revised / 'render_config.json'))
        self.assertEqual((output / 'phase_1.tsx').read_bytes(), original_source)
        self.assertNotEqual(result['snapshot']['id'], self.snapshot['id'])

    def test_runtime_compatibility_still_rejects_modified_source_bundle_and_audio(self):
        output = resolve_output(self.storage / 'previews', self.snapshot['id'])
        bundle = read_json(output / 'phase_1.scene.json')['bundle']
        audio = read_json(output / 'kich_ban.json')['phases'][0]['audio']['src']
        with patch.object(mc, 'runtime_fingerprint', return_value='f' * 64):
            for filename in ('phase_1.tsx', bundle, audio):
                with self.subTest(filename=filename):
                    path = output / filename
                    original = path.read_bytes()
                    path.write_bytes(original + b'changed')
                    try:
                        with self.assertRaises(ValueError):
                            validate_edit_source(output, self.snapshot)
                    finally:
                        path.write_bytes(original)

    def test_messages_require_text_and_reject_attachments_without_mutation(self):
        for payload in ({'text': ''}, {'text': '   '},
                        {'text': 'Sửa nền', 'images': []},
                        {'text': 'Sửa nền', 'images': [{'filename': 'ref.png', 'dataUrl': image_data()}]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.message(**payload)
        self.assertEqual(self.manager.read(self.session['id'])['revision'], 0)
        self.assertEqual(self.manager.read(self.session['id'])['threads']['1']['messages'], [])
        self.assertFalse((self.directory / 'images').exists())
        self.submit_worker.assert_not_called()

    def test_question_keeps_snapshot_and_tracks_cost_once(self):
        self.message()
        before = self.compile.call_count
        result = self.process(iter([{'intent': 'answer', 'message': 'Bạn muốn dùng màu nào?'}]))
        self.assertEqual(result['snapshot'], self.snapshot)
        self.assertEqual(self.compile.call_count, before)
        self.assertEqual(result['tokenUsage']['phase_edits']['phases']['1']['total_tokens'], 15)
        operation = read_json(self.directory / 'operations' / result['operation']['id'] / 'operation.json')
        self.assertEqual(operation['type'], 'answer')
        self.assertEqual(operation['status'], 'succeeded')
        self.assertIsNone(operation['resultSnapshotId'])
        self.assertEqual(operation['assistantMessageId'], result['threads']['1']['messages'][-1]['id'])

    def test_edits_keep_other_phase_bundle_audio_and_original_unchanged(self):
        original = resolve_output(self.storage / 'previews', self.snapshot['id'])
        original_files = {p.name: p.read_bytes() for p in original.glob('phase_*')}
        first_bundle = read_json(original / 'phase_2.scene.json')['bundle']
        self.message('1')
        first = self.process(iter([{'intent': 'edit', 'message': 'Đã đổi màu.'}, {'code': CODE + '\n// first edit'}]))
        first_output = resolve_output(self.storage / 'previews', first['snapshot']['id'])
        self.assertEqual(read_json(first_output / 'phase_2.scene.json')['bundle'], first_bundle)
        self.assertEqual(first['snapshot']['phases'][1]['audio']['duration'], 1.25)
        self.message('2')
        second = self.process(iter([{'intent': 'edit', 'message': 'Đã sửa phase 2.'}, {'code': CODE + '\n// second edit'}]))
        second_output = resolve_output(self.storage / 'previews', second['snapshot']['id'])
        self.assertEqual((second_output / 'phase_1.tsx').read_text(), CODE + '\n// first edit')
        self.assertEqual((second_output / 'phase_2.tsx').read_text(), CODE + '\n// second edit')
        self.assertEqual(read_json(second_output / 'phase_1.scene.json')['bundle'],
                         read_json(first_output / 'phase_1.scene.json')['bundle'])
        self.assertEqual(second['snapshot']['duration'], self.snapshot['duration'])
        self.assertEqual({p.name: p.read_bytes() for p in original.glob('phase_*')}, original_files)
        self.assertEqual(second['tokenUsage']['phase_edits']['total_tokens'], 60)
        operations = sorted((read_json(path) for path in (self.directory / 'operations').glob('*/operation.json')),
                            key=lambda operation: operation['sequence'])
        self.assertEqual([operation['type'] for operation in operations], ['edit', 'edit'])
        self.assertEqual(operations[-1]['baseSnapshotId'], first['snapshot']['id'])
        self.assertEqual(operations[-1]['resultSnapshotId'], second['snapshot']['id'])
        script = read_json(second_output / 'kich_ban.json')
        mc.validate_published(second_output, script, second['snapshot']['revision'], read_json(second_output / 'render_config.json'))
        with patch.object(JobManager, 'render'):
            manager = JobManager(self.storage)
            try:
                export = manager.create(ExportRequest(snapshotId=second['snapshot']['id'], config={}))
                self.assertEqual(export['snapshotId'], second['snapshot']['id'])
            finally:
                manager.close()

    def test_legacy_chat_images_are_ignored_and_current_frame_still_reaches_ai(self):
        self.message()
        session = self.manager.read(self.session['id'])
        session['threads']['1']['messages'][0]['images'] = [
            {'id': 'd' * 32, 'filename': 'old.png', 'useAs': 'asset', 'url': '/old.png'}]
        self.manager.write(session['id'], session)
        result = self.process(iter([{'intent': 'answer', 'message': 'Bạn muốn dùng màu nào?'}]))
        self.assertEqual(result['snapshot'], self.snapshot)
        self.assertNotIn('old.png', self.prompts[0])
        self.assertIn('current-preview', self.prompts[0])

    def test_image_generation_from_text_keeps_existing_artwork(self):
        self.message(text='Thêm nền màu tím.')
        def generate(generator, prompt, **kwargs):
            self.assertEqual(kwargs['reference_images'], [])
            self.assertIn('SAVED STYLE', prompt)
            destination = generator.output_dir / 'new.png'
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(base64.b64decode(image_data().split(',')[1]))
            return destination, {}
        with patch('image_asset_generator.ImageAssetGenerator.generate', autospec=True, side_effect=generate) as generated:
            result = self.process(iter([{'intent': 'edit', 'message': 'Đã tạo nền.', 'assets': [{
                'name': 'Nền mới', 'category': 'background', 'prompt': 'Nền màu tím'}]}, {'code': CODE}]))
        self.assertEqual(generated.call_count, 1)
        self.assertEqual(len(mc.load_assets(resolve_output(self.storage / 'previews', result['snapshot']['id']))), 1)
        self.assertEqual(mc.load_assets(resolve_output(self.storage / 'previews', self.snapshot['id'])), [])

    def test_failed_compilation_never_publishes_and_retries_three_times(self):
        self.message()
        self.compile.side_effect = ValueError('invalid TSX')
        responses = iter([{'intent': 'edit', 'message': 'Đổi màu.'}, *[{'code': 'bad'}] * 3])
        before = set((self.storage / 'previews').iterdir())
        with self.assertRaisesRegex(ValueError, 'sau 3 lần'):
            self.process(responses)
        self.assertEqual(set((self.storage / 'previews').iterdir()), before)
        self.assertEqual(self.manager.read(self.session['id'])['snapshot'], self.snapshot)

    def test_remove_title_repairs_invalid_action_before_code_generation(self):
        self.message(text='Xóa tiêu đề "Xeko chạy qua đường marathon"')
        source = resolve_output(self.storage / 'previews', self.snapshot['id'])
        original = read_json(source / 'kich_ban.json')
        result = self.process(iter([
            {'intent': 'edit', 'message': 'Xóa tiêu đề.', 'description': 'Không được giữ từ bản lỗi.',
             'actions': [{'target': 'title_Xeko_chay_qua_duong_marathon', 'type': 'remove',
                          'start': 0, 'end': 1.25}]},
            {'intent': 'edit', 'message': 'Đã xóa tiêu đề.', 'sceneChanges': [
                {'operation': 'remove', 'target': 'Xeko chạy qua đường marathon',
                 'instruction': 'Xóa Txt và khung riêng của tiêu đề, giữ biển marathon trong nền.'}]},
            {'code': CODE + '\n// title removed'},
        ]))
        output = resolve_output(self.storage / 'previews', result['snapshot']['id'])
        script = read_json(output / 'kich_ban.json')
        self.assertEqual(script, original)
        self.assertIn("action 'remove'", self.prompts[1])
        self.assertIn('chưa khai báo', self.prompts[1])
        self.assertIn('sceneChanges', self.prompts[1])
        self.assertIn('screenplayAssets', self.prompts[0])
        self.assertIn('Xeko chạy qua đường marathon', self.prompts[2])
        self.assertEqual(result['tokenUsage']['phase_edits']['total_tokens'], 45)
        operation = result['operation']['id']
        saved = read_json(self.directory / 'operations' / operation / 'plan.json')
        self.assertEqual(saved['sceneChanges'][0]['operation'], 'remove')

    def test_invalid_plans_exhaust_repairs_without_creating_assets_or_snapshot(self):
        self.message()
        before = set((self.storage / 'previews').iterdir())
        broken = {'intent': 'edit', 'message': 'Sửa.', 'assets': [{'name': 'Ảnh mới', 'prompt': 'Nền'}],
                  'actions': [{'target': 'unknown', 'type': 'remove'}]}
        with patch('backend.phase_edit_worker.add_assets') as assets:
            with self.assertRaisesRegex(ValueError, 'sau 3 lần.*unknown'):
                self.process(iter([broken] * 3))
        assets.assert_not_called()
        self.assertEqual(len(self.prompts), 3)
        self.assertEqual(set((self.storage / 'previews').iterdir()), before)
        self.assertEqual(self.manager.read(self.session['id'])['snapshot'], self.snapshot)

    def test_combined_scene_changes_allow_empty_motion_and_preserve_audio(self):
        self.message(text='Xóa mây, thêm nhãn và đổi bố cục trong nửa giây đầu.')
        result = self.process(iter([{'intent': 'edit', 'message': 'Đã sửa.', 'actions': [],
            'caption': 'Nhãn mới', 'initialState': 'Bố cục mới.', 'finalState': 'Giữ nhãn.',
            'sceneChanges': [
                {'operation': 'remove', 'target': 'subject:CLOUD', 'instruction': 'Xóa mây.'},
                {'operation': 'rearrange and reveal', 'target': 'Nhãn mới',
                 'instruction': 'Thêm nhãn ở bên trái và xuất hiện sớm.', 'start': 0, 'end': .5},
            ]}, {'code': CODE + '\n// multiple edits'}]))
        output = resolve_output(self.storage / 'previews', result['snapshot']['id'])
        phase = read_json(output / 'kich_ban.json')['phases'][0]
        self.assertEqual(phase['actions'], [])
        self.assertEqual(phase['caption'], 'Nhãn mới')
        self.assertEqual(phase['initial_state'], 'Bố cục mới.')
        self.assertEqual(phase['final_state'], 'Giữ nhãn.')
        self.assertEqual(phase['voiceover'], 'Lời đọc giữ nguyên.')
        self.assertEqual(phase['audio']['duration'], 1.25)
        self.assertIn('rearrange and reveal', self.prompts[-1])

    def generate_asset(self, *args, **kwargs):
        destination = self.storage / 'generated.png'
        destination.write_bytes(base64.b64decode(image_data().split(',')[1]))
        return destination, {}

    def test_new_asset_can_be_targeted_by_planned_id(self):
        self.message(text='Thêm ảnh mới xuất hiện dần.')
        action = {'target': 'new_photo', 'type': 'fade', 'start': 0, 'end': 1,
                  'from': {'opacity': 0}, 'to': {'opacity': 1}}
        with patch('image_asset_generator.ImageAssetGenerator.generate', side_effect=self.generate_asset):
            result = self.process(iter([{'intent': 'edit', 'message': 'Thêm ảnh.',
                'assets': [{'assetId': 'new_photo', 'name': 'Ảnh', 'prompt': 'Ảnh màu tím'}],
                'actions': [action]}, {'code': CODE}]))
        output = resolve_output(self.storage / 'previews', result['snapshot']['id'])
        script = read_json(output / 'kich_ban.json')
        self.assertEqual(script['phases'][0]['actions'], [action])
        self.assertEqual(mc.load_assets(output)[-1]['id'], 'new_photo')
        self.assertEqual([a['id'] for a in script['assets']], ['CLOUD', 'new_photo'])

    def test_generated_asset_keeps_its_own_id_when_referencing_another_asset(self):
        self.message(text='Thêm ảnh và nền theo ảnh vừa tạo.')
        def generate(generator, prompt, **kwargs):
            self.assertEqual([path.name for path in kwargs['reference_images']],
                             [] if 'Ảnh màu tím' in prompt else ['photo_ref.png'])
            destination = generator.output_dir / 'new.png'
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(base64.b64decode(image_data().split(',')[1]))
            return destination, {}
        with patch('image_asset_generator.ImageAssetGenerator.generate', autospec=True, side_effect=generate):
            result = self.process(iter([{'intent': 'edit', 'message': 'Thêm ảnh và nền.', 'assets': [
                {'assetId': 'photo_ref', 'name': 'Ảnh gốc', 'prompt': 'Ảnh màu tím'},
                {'assetId': 'new_bg', 'name': 'Nền', 'prompt': 'Tạo nền theo ảnh.', 'referenceAssetIds': ['photo_ref']},
            ]}, {'code': CODE}]))
        output = resolve_output(self.storage / 'previews', result['snapshot']['id'])
        self.assertEqual([asset['id'] for asset in mc.load_assets(output)], ['photo_ref', 'new_bg'])
        self.assertEqual([asset['file'] for asset in mc.load_assets(output)], ['assets/photo_ref.png', 'assets/new_bg.png'])

    def test_plan_validation_rejects_bad_windows_ids_and_media_without_mutation(self):
        script = short_script()
        original = copy.deepcopy(script)
        invalid = [
            {'sceneChanges': [{'operation': 'edit', 'target': 'title', 'instruction': 'Change', 'start': .2}]},
            {'sceneChanges': [{'operation': 'edit', 'target': 'title', 'instruction': 'Change', 'start': 1, 'end': 2}]},
            {'textChecks': [{'text': 'title', 'state': 'absent', 'time': 2}]},
            {'assets': [{'assetId': 'CLOUD', 'name': 'Collision'}]},
            {'assets': [{'name': 'Thiếu mô tả'}]},
            {'assets': [{'name': 'Ảnh', 'prompt': 'Tạo ảnh', 'referenceAssetIds': ['unknown']}]},
            {'characterMedia': [{'assetId': 'unknown', 'kind': 'pose'}]},
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                plan = EditPlan.model_validate({'intent': 'edit', 'message': 'Sửa.', **changes})
                with self.assertRaises(ValueError):
                    prepare_edit(script, 1, plan, 'Sửa.', 'data-visualization')
                self.assertEqual(script, original)

    def test_server_restart_marks_interrupted_operation_failed(self):
        self.message()
        other = PhaseEditManager(self.storage)
        try:
            restored = other.read(self.session['id'])
            self.assertEqual(restored['status'], 'failed')
            self.assertEqual(restored['snapshot'], self.snapshot)
            self.assertEqual(len(restored['threads']['1']['messages']), 1)
            record = read_json(self.directory / 'operations' / restored['operation']['id'] / 'operation.json')
            self.assertEqual(record['status'], 'failed')
            self.assertIn('khởi động lại', record['error'])
        finally:
            other.close()


class PhaseEditApiTests(unittest.TestCase):
    setUp = PhaseEditTests.setUp
    def test_api_routes_retire_phase_mutations_and_keep_saved_session_readable(self):
        with patch.object(JobManager, 'render'), TestClient(create_app(self.storage)) as client:
            opened = client.post('/api/phase-edits', json={'projectId': 'project-one', 'snapshotId': self.snapshot['id']})
            self.assertEqual(opened.status_code, 410, opened.text)
            session = self.session
            url = f"/api/phase-edits/{session['id']}"
            message = {'revision': session['revision'], 'requestId': uuid.uuid4().hex, 'text': 'Đổi màu nền'}
            result = client.post(url + '/phases/2/messages', json=message)
            self.assertEqual(result.status_code, 410, result.text)
            self.assertIn('Sửa đổi kịch bản', result.json()['detail'])
            saved = client.get(url).json()
            self.assertEqual(saved['revision'], 0)
            self.assertEqual(saved['snapshot'], self.snapshot)
            self.assertEqual(saved['threads']['2']['messages'], [])
            paths = client.get('/openapi.json').json()['paths']
            self.assertNotIn('/api/phase-edits/{session_id}/images/{image_id}', paths)
            self.assertNotIn('/api/phase-edits/{session_id}/phases/{phase_id}/undo', paths)
            self.assertEqual(client.post(url + '/phases/2/undo', json={
                'revision': session['revision'], 'requestId': uuid.uuid4().hex}).status_code, 404)
            self.assertEqual(client.get(url + '/images/' + 'd' * 32).status_code, 404)
            self.assertEqual(client.get('/api/phase-edits/not-an-id').status_code, 404)


class PhaseEditWorkerIntegrationTests(unittest.TestCase):
    def test_real_worker_compiles_and_checks_with_local_fake_ai(self):
        payloads = []
        title = 'Xeko chạy qua đường marathon'
        titled_code = CODE.replace('Đồ họa bằng code · Việt Nam', title)
        dimmed_code = titled_code.replace('fontSize={64}', 'fontSize={64} opacity={0.5}')
        edited_code = '\n'.join(line for line in titled_code.splitlines() if '<Txt text=' not in line)
        edited_code = edited_code.replace('#0f172a', '#172554')
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                payloads.append(payload)
                result = ({'intent': 'edit', 'message': 'Đã xóa tiêu đề và đổi màu nền.',
                           'visual_requirements': [],
                           'sceneChanges': [
                               {'operation': 'remove', 'target': title, 'instruction': 'Xóa node Txt tiêu đề.'},
                               {'operation': 'update', 'target': 'view.fill', 'instruction': 'Đổi nền xanh đậm.'}],
                           'textChecks': [{'text': title, 'state': 'absent'},
                                          {'text': title, 'state': 'absent', 'time': .6}]} if len(payloads) == 1
                          else {'code': dimmed_code if len(payloads) == 2 else edited_code})
                data = json.dumps({'success': True, 'result': json.dumps(result),
                                   'usage': {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 2}}).encode()
                self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {
            'CODEX_API_URL': f'http://127.0.0.1:{server.server_port}/generate', 'CODEX_API_TOKEN': 'test-only', 'CODEX_MODEL': 'fake'}):
            storage = Path(temporary)
            snapshot = seed_preview(storage, titled_code)
            write_json(storage / 'exports' / ('c' * 32) / 'job.json', {'snapshotId': snapshot['id'], 'status': 'succeeded'})
            manager = PhaseEditManager(storage)
            try:
                session = manager.open(OpenEdit(projectId='project-one', snapshotId=snapshot['id']))
                manager.submit(session['id'], '2', EditMessage(revision=0, requestId=uuid.uuid4().hex,
                    text=f'Xóa tiêu đề "{title}" và đổi màu nền xanh đậm', time=.6))
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    current = manager.read(session['id'])
                    if current['status'] not in ('queued', 'running'):
                        break
                    time.sleep(.1)
                self.assertEqual(current['status'], 'succeeded', current.get('error'))
                self.assertEqual(len(payloads), 3, 'Rendered text check must reject the unchanged title and trigger a code repair')
                self.assertIn('must be absent', payloads[2]['prompt'])
                self.assertEqual(len(payloads[0]['reference_images']), 1, 'Current frame reaches the AI')
                output = resolve_output(storage / 'previews', current['snapshot']['id'])
                self.assertEqual((output / 'phase_1.tsx').read_text(), titled_code)
                self.assertIn('#172554', (output / 'phase_2.tsx').read_text())
                self.assertNotIn(title, (output / 'phase_2.tsx').read_text())
                report = read_json(output / 'phase_2.check.json')
                self.assertTrue(report['passed'])
                self.assertTrue(report['textCheckReports'][0]['passed'])
                self.assertIn(.6, [sample['t'] for sample in report['samples']])
                self.assertEqual(current['tokenUsage']['phase_edits']['phases']['2']['total_tokens'], 45)
                self.assertEqual(current['snapshot']['duration'], snapshot['duration'])
            finally:
                manager.close()
