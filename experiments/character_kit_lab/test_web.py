"""Exercise uploads, persistent jobs and artifact access without real AI calls."""
import base64
import json
from pathlib import Path
import tempfile
import threading
import unittest

from fastapi.testclient import TestClient

from .pipeline import run, write_json
from .test_pipeline import FixtureService, fixture_image, legacy_fixture
from .web import MAX_BODY, MAX_BYTES, create_app
from .test_chat import offline_chat, offline_cycle_chat, offline_jump_chat


def offline_run(*args, **kwargs):
    return run(*args, **kwargs, service_factory=FixtureService)


def upload_payload(**kwargs):
    return {'filename': 'nhan-vat.png', 'name': 'Nhân vật demo', 'pack': 'smoke', 'stage': 'master',
            'dataUrl': 'data:image/png;base64,' + base64.b64encode(fixture_image('master')).decode(), **kwargs}


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'runs'
        self.app = create_app(self.root, runner=offline_run, chat_runner=offline_chat)
        self.client = self.enterContext(TestClient(self.app))

    def wait(self):
        self.app.state.jobs.queue.join()

    def create(self, **kwargs):
        response = self.client.post('/api/jobs', json=upload_payload(**kwargs))
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()['id']

    def test_upload_resume_and_regeneration_never_split_parts(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertNotIn('id="tab-parts"', self.client.get('/').text)
        job_id = self.create(stage='all')
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'master_ready')
        self.assertTrue(view['canChat'])
        self.assertFalse(any(row.get('kind') == 'part' for row in view['files']))
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={}).status_code, 202)
        self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'master_ready')
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={'regenerate': ['arm_down_R']}).status_code, 422)
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={'regenerate': ['master']}).status_code, 202)
        self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'master_ready')

    def test_bad_images_and_options_are_rejected_before_queuing(self):
        invalid = upload_payload(dataUrl='data:image/png;base64,' + base64.b64encode(b'not an image').decode())
        self.assertEqual(self.client.post('/api/jobs', json=invalid).status_code, 422)
        self.assertEqual(self.client.post('/api/jobs', json=upload_payload(name='   ')).status_code, 422)
        self.assertEqual(self.client.post('/api/jobs', json=upload_payload(pack='invalid')).status_code, 422)
        self.assertEqual(self.client.get('/api/jobs').json()['jobs'], [])

    def test_four_views_are_saved_used_on_resume_and_reopened(self):
        calls = []
        def recording_run(*args, **kwargs):
            calls.append(kwargs.get('reference_views', {}).copy())
            return offline_run(*args, **kwargs)
        self.app.state.jobs.runner = recording_run
        payload = upload_payload()
        images = [{'view': view, 'filename': view + '.png', 'dataUrl': payload['dataUrl']}
                  for view in ('right', 'back', 'front', 'left')]
        response = self.client.post('/api/jobs', json={'name': 'Bốn góc', 'images': images})
        self.assertEqual(response.status_code, 202, response.text)
        job_id = response.json()['id']
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'master_ready', view.get('error'))
        self.assertEqual([row['view'] for row in view['sourceImages']], ['front', 'back', 'left', 'right'])
        self.assertEqual(view['filename'], 'front.png')
        for row in view['sourceImages']:
            image = self.client.get(row['url'])
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image.headers['content-type'], 'image/png')
        self.assertEqual(set(calls[0]), {'back', 'left', 'right'})
        for angle in calls[0]:
            self.assertTrue((self.root / job_id / f'kit/_internal/references/{angle}.png').is_file())
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}/source/invalid').status_code, 404)
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={}).status_code, 202)
        self.wait()
        self.assertEqual(calls[1], calls[0])
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'master_ready')
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Vẫy tay.'}).status_code, 202)
        self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'review_passed')
        with TestClient(create_app(self.root, runner=offline_run)) as reopened:
            saved = reopened.get(f'/api/jobs/{job_id}').json()
            self.assertEqual(saved['sourceImages'], view['sourceImages'])
            for row in saved['sourceImages']:
                self.assertEqual(reopened.get(row['url']).status_code, 200)

    def test_multi_view_validation_rejects_invalid_sets_and_bad_auxiliary_images(self):
        payload = upload_payload()
        front = {'view': 'front', 'filename': 'front.png', 'dataUrl': payload['dataUrl']}
        for images in ([], [{**front, 'view': 'back'}], [front, front], [front] * 5,
                       [front, {**front, 'view': 'unknown'}],
                       [front, {**front, 'view': 'back', 'dataUrl': 'data:image/png;base64,YmFk'}],
                       [front, {**front, 'view': 'left', 'dataUrl': 'data:image/png;base64,'
                                + base64.b64encode(b'x' * (MAX_BYTES + 1)).decode()}]):
            response = self.client.post('/api/jobs', json={'name': 'Invalid', 'images': images})
            self.assertEqual(response.status_code, 422, response.text)
        mixed = {**payload, 'images': [front]}
        self.assertEqual(self.client.post('/api/jobs', json=mixed).status_code, 422)
        self.assertEqual(self.client.get('/api/jobs').json()['jobs'], [])

    def test_front_only_works_with_the_new_upload_format(self):
        payload = upload_payload()
        response = self.client.post('/api/jobs', json={'name': 'Front', 'images': [
            {'view': 'front', 'filename': payload['filename'], 'dataUrl': payload['dataUrl']} ]})
        self.assertEqual(response.status_code, 202, response.text)
        self.wait()
        view = self.client.get('/api/jobs/' + response.json()['id']).json()
        self.assertEqual(view['status'], 'master_ready')
        self.assertEqual(len(view['sourceImages']), 1)
        self.assertEqual(self.client.get('/api/jobs/' + view['id'] + '/source/back').status_code, 404)

    def test_running_cycle_publishes_preview_frames_and_manifest_and_reopens(self):
        job_id = self.create()
        self.wait()
        self.app.state.jobs.chat_runner = offline_cycle_chat
        response = self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Tạo dáng chạy.'})
        self.assertEqual(response.status_code, 202, response.text)
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        animation = view['chat'][-1]['animation']
        self.assertEqual(view['chat'][-1]['cycleChecks'], [])
        self.assertEqual(len(view['presets']), 6)
        self.assertEqual(animation['frameCount'], 6)
        for url in (animation['sprite'], animation['manifest'], *(f['image'] for f in animation['frames'])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        manifest = self.client.get(animation['manifest']).json()
        self.assertTrue(manifest['loop'])
        self.assertFalse(manifest['sprite'].startswith('/api/'))
        turn_id = view['chat'][-1]['turnId']
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}/files/animations/{turn_id}/private.json').status_code, 404)
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}/files/_chat/{turn_id}/run_cycle_sheet.png').status_code, 404)
        with TestClient(create_app(self.root, runner=offline_run, chat_runner=offline_cycle_chat)) as reopened:
            saved = reopened.get(f'/api/jobs/{job_id}').json()
            self.assertEqual(saved['chat'][-1]['animation'], animation)
            self.assertEqual(len(saved['presets']), 6)

    def test_one_shot_motion_persists_its_frame_count_and_playback_mode(self):
        job_id = self.create()
        self.wait()
        self.app.state.jobs.chat_runner = offline_jump_chat
        response = self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Nhảy lên rồi tiếp đất một lần.'})
        self.assertEqual(response.status_code, 202, response.text)
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        animation = view['chat'][-1]['animation']
        self.assertFalse(animation['loop'])
        self.assertEqual(animation['frameCount'], 4)
        self.assertEqual(animation['frames'][-1]['phase'], 1)
        manifest = self.client.get(animation['manifest']).json()
        self.assertFalse(manifest['loop'])
        self.assertEqual(len(manifest['frames']), 4)
        with TestClient(create_app(self.root, runner=offline_run, chat_runner=offline_jump_chat)) as reopened:
            saved = reopened.get(f'/api/jobs/{job_id}').json()
            self.assertEqual(saved['chat'][-1]['animation'], animation)

    def test_delete_removes_only_selected_job_images_presets_and_chat(self):
        job_id = self.create(stage='all')
        self.wait()
        self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Buồn hơn.'})
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertTrue((self.root / job_id / 'chat.json').exists())
        other_id = self.create()
        self.wait()
        response = self.client.delete(f'/api/jobs/{job_id}')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'deleted': job_id})
        self.assertFalse((self.root / job_id).exists())
        self.assertTrue((self.root / other_id / 'kit/master.png').exists())
        self.assertEqual([row['id'] for row in self.client.get('/api/jobs').json()['jobs']], [other_id])
        for url in (f'/api/jobs/{job_id}', view['sourceUrl'], view['chat'][1]['image']):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.delete(f'/api/jobs/{job_id}').status_code, 404)
        with TestClient(create_app(self.root, runner=offline_run)) as reopened:
            self.assertEqual([row['id'] for row in reopened.get('/api/jobs').json()['jobs']], [other_id])

    def test_delete_rejects_queued_and_running_jobs(self):
        started, release = threading.Event(), threading.Event()
        runner = self.app.state.jobs.runner

        def paused(*args, **kwargs):
            started.set()
            release.wait(timeout=10)
            return runner(*args, **kwargs)

        self.app.state.jobs.runner = paused
        first_id = self.create()
        try:
            self.assertTrue(started.wait(timeout=3))
            queued_id = self.create()
            for job_id in (first_id, queued_id):
                self.assertEqual(self.client.delete(f'/api/jobs/{job_id}').status_code, 409)
                self.assertTrue((self.root / job_id / 'job.json').exists())
        finally:
            release.set()
            self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{queued_id}').json()['status'], 'master_ready')

    def test_delete_rejects_foreign_origin_invalid_ids_and_symlink_targets(self):
        job_id = self.create()
        self.wait()
        response = self.client.delete(f'/api/jobs/{job_id}', headers={'Origin': 'https://unrelated.example'})
        self.assertEqual(response.status_code, 403)
        self.assertTrue((self.root / job_id).exists())
        self.assertEqual(self.client.delete('/api/jobs/invalid').status_code, 404)
        alias_id = 'f' * 32
        (self.root / alias_id).symlink_to(self.root / job_id, target_is_directory=True)
        try:
            self.assertEqual(self.client.delete(f'/api/jobs/{alias_id}').status_code, 404)
            self.assertTrue((self.root / job_id / 'job.json').exists())
        finally:
            (self.root / alias_id).unlink()

    def test_resume_validates_target_and_private_files_are_not_served(self):
        job_id = self.create()
        self.wait()
        response = self.client.post(f'/api/jobs/{job_id}/resume', json={'regenerate': ['head_sad']})
        self.assertEqual(response.status_code, 422)
        for filename in ['_cache/private.png', 'prompts/master.txt', 'responses/identity.txt', '../job.json', '.lock']:
            self.assertEqual(self.client.get(f'/api/jobs/{job_id}/files/{filename}').status_code, 404)
        self.assertEqual(self.client.get('/api/jobs/invalid').status_code, 404)
        self.assertEqual(self.client.get('/ui/web.py').status_code, 404)

    def test_upload_size_and_cross_origin_mutation(self):
        response = self.client.post('/api/jobs', content=b'x' * (MAX_BODY + 1))
        self.assertEqual(response.status_code, 413)
        response = self.client.post('/api/jobs', json=upload_payload(), headers={'Origin': 'https://unrelated.example'})
        self.assertEqual(response.status_code, 403)

    def test_running_job_cannot_be_submitted_twice(self):
        started, release = threading.Event(), threading.Event()
        original = self.app.state.jobs.runner
        def paused(*args, **kwargs):
            started.set()
            release.wait(timeout=10)
            return original(*args, **kwargs)
        self.app.state.jobs.runner = paused
        job_id = self.create()
        try:
            self.assertTrue(started.wait(timeout=3))
            self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={}).status_code, 409)
        finally:
            release.set()
            self.wait()

    def test_service_failure_can_be_resumed(self):
        original = self.app.state.jobs.runner
        def failure(*args, **kwargs):
            raise ValueError('Dịch vụ thử nghiệm chưa phản hồi.')
        self.app.state.jobs.runner = failure
        job_id = self.create()
        self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'failed')
        self.app.state.jobs.runner = original
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={'stage': 'master'}).status_code, 202)
        self.wait()
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}').json()['status'], 'master_ready')

    def test_restart_preserves_completed_and_recovers_interrupted_jobs(self):
        job_id = self.create()
        self.wait()
        with TestClient(create_app(self.root, runner=offline_run)) as reopened:
            self.assertEqual(reopened.get(f'/api/jobs/{job_id}').json()['status'], 'master_ready')
        job_path = self.root / job_id / 'job.json'
        item = json.loads(job_path.read_text())
        item['status'] = 'running'
        write_json(job_path, item)
        with TestClient(create_app(self.root, runner=offline_run)) as reopened:
            self.assertEqual(reopened.get(f'/api/jobs/{job_id}').json()['status'], 'interrupted')

    def test_chat_creates_custom_preset_followup_and_persistent_messages(self):
        job_id = self.create()
        self.wait()
        response = self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Cho nhân vật cười và vẫy chào.'})
        self.assertEqual(response.status_code, 202, response.text)
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(len(view['chat']), 2)
        self.assertEqual(view['status'], 'review_passed')
        self.assertTrue(view['chat'][1]['presetId'].startswith('custom_'))
        self.assertEqual(self.client.get(view['chat'][1]['image']).status_code, 200)
        self.assertEqual(len(view['presets']), 1)
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Buồn hơn.'}).status_code, 202)
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(len(view['chat']), 4)
        self.assertEqual(len(view['presets']), 2)
        for filename in ['_chat/private/result.json', '_chat/private/plan.json']:
            self.assertEqual(self.client.get(f'/api/jobs/{job_id}/files/{filename}').status_code, 404)
        with TestClient(create_app(self.root, runner=offline_run, chat_runner=offline_chat)) as reopened:
            self.assertEqual(len(reopened.get(f'/api/jobs/{job_id}').json()['chat']), 4)

    def test_chat_failure_can_resume_the_same_turn_without_duplicating_messages(self):
        job_id = self.create()
        self.wait()
        runner = self.app.state.jobs.chat_runner
        def failure(*args, **kwargs):
            raise ValueError('Fixture chat unavailable')
        self.app.state.jobs.chat_runner = failure
        self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Mặt buồn.'})
        self.wait()
        before = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(before['chat'][1]['status'], 'failed')
        self.app.state.jobs.chat_runner = runner
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/resume', json={}).status_code, 202)
        self.wait()
        after = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(after['activeTurnId'], before['activeTurnId'])
        self.assertEqual(len(after['chat']), 2)
        self.assertEqual(after['status'], 'review_passed')

    def test_chat_rejects_invalid_messages_or_reference(self):
        job_id = self.create()
        self.wait()
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/chat', json={'text': '   '}).status_code, 422)
        self.assertEqual(self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Buồn.', 'basePresetId': 'missing'}).status_code, 422)

    def test_part_metadata_and_legacy_urls_remain_readable_after_migration(self):
        from .part_storage import migrate_kit
        from .test_part_storage import make_legacy
        job_id = self.create(stage='all')
        self.wait()
        kit = self.root / job_id / 'kit'
        legacy_fixture(self.root / job_id / 'input.png', kit)
        raw = (kit / 'parts/HAND/front_down_R.png').read_bytes()
        make_legacy(kit)
        migrate_kit(kit)
        response = self.client.get(f'/api/jobs/{job_id}/files/HAND/07_ARM/down_R.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, raw)
        view = self.client.get(f'/api/jobs/{job_id}').json()
        layer = next(row for row in view['files'] if row['file'] == '_internal/layers/HAND/front_down_R.png')
        self.assertEqual(layer['partKey'], 'arm_down_R')
        self.assertEqual(layer['slot'], 'arm_R')

    def test_reused_parts_appear_once_and_removed_presets_leave_no_gallery_parts(self):
        from .repair import repair_parts
        job_id = self.create(stage='all')
        self.wait()
        kit = self.root / job_id / 'kit'
        legacy_fixture(self.root / job_id / 'input.png', kit)
        result = repair_parts(kit, 'front_happy', {}, name='Dùng lại bộ phận')
        view = self.client.get(f'/api/jobs/{job_id}').json()
        layers = [row for row in view['files'] if row['file'].startswith('_internal/layers/')]
        self.assertEqual(len(view['presets']), 2)
        self.assertEqual(len(layers), 5, 'Copies reused by both presets should appear only once')
        config = json.loads((kit / 'character_presets.json').read_text())
        del config['presets']['front_happy']
        config['default_preset'] = result['presetId']
        write_json(kit / 'character_presets.json', config)
        view = self.client.get(f'/api/jobs/{job_id}').json()
        layers = [row for row in view['files'] if row['file'].startswith('_internal/layers/')]
        self.assertEqual(len(layers), 5)
        layout = json.loads((kit / 'layout.json').read_text())
        self.assertEqual({row['file'] for row in layers},
                         {layout['parts'][relative]['source_layer'] for relative in result['preset']['parts'].values()})
        self.assertNotIn('previews/front_happy.png', [row['file'] for row in view['files']])
        self.assertEqual(self.client.get(f'/api/jobs/{job_id}/files/layers/HEAD/variant_happy.png').status_code, 200)

    def test_changed_parts_still_appear_alongside_reused_parts(self):
        job_id = self.create(stage='all')
        self.wait()
        legacy_fixture(self.root / job_id / 'input.png', self.root / job_id / 'kit')
        self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Buồn hơn.', 'basePresetId': 'front_happy'})
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'review_passed', view.get('error'))
        layers = [row for row in view['files'] if row['file'].startswith('_internal/layers/')]
        self.assertEqual(len(layers), 5, 'Whole-image edits do not generate new body parts')
        self.assertEqual(sum(row['slot'] == 'head' for row in layers), 1)

    def test_chat_question_returns_a_reply_without_creating_a_preset(self):
        job_id = self.create()
        self.wait()
        self.app.state.jobs.chat_runner = lambda *a, **kw: {'operation': 'reply', 'message': 'Preset là tư thế lưu sẵn.'}
        self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Preset là gì?'})
        self.wait()
        view = self.client.get(f'/api/jobs/{job_id}').json()
        self.assertEqual(view['status'], 'master_ready')
        self.assertEqual(view['chat'][1]['status'], 'succeeded')
        self.assertEqual(view['presets'], [])

    def test_interrupted_chat_recovers_and_resumes_its_original_request(self):
        job_id = self.create()
        self.wait()
        self.client.post(f'/api/jobs/{job_id}/chat', json={'text': 'Tay phải vẫy chào.'})
        self.wait()
        job_path = self.root / job_id / 'job.json'
        item = json.loads(job_path.read_text())
        item['status'] = 'running'
        write_json(job_path, item)
        with TestClient(create_app(self.root, runner=offline_run, chat_runner=offline_chat)) as reopened:
            view = reopened.get(f'/api/jobs/{job_id}').json()
            self.assertEqual(view['chat'][1]['status'], 'interrupted')
            self.assertEqual(reopened.post(f'/api/jobs/{job_id}/resume', json={}).status_code, 202)
            reopened.app.state.jobs.queue.join()
            view = reopened.get(f'/api/jobs/{job_id}').json()
            self.assertEqual(view['status'], 'review_passed')
            self.assertEqual(len(view['chat']), 2)
            self.assertEqual(len(view['presets']), 1)


if __name__ == '__main__':
    unittest.main()
