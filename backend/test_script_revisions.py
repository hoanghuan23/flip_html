"""Revision scope, durable jobs and canonical-script reuse, using a local fake AI."""
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import plant_kurzge as planner
from backend.app import create_app
from backend.output_paths import resolve_output
from backend.projects import list_projects
from backend.script_revision_worker import revise
from backend.scripts import project_script
from backend.test_scripts import screenplay
from backend import test_videos as pipeline_tests


def animal_script():
    script = screenplay()
    script['assets'] = [{'id': 'DOG', 'name': 'Chó', 'category': 'character', 'description': 'Con chó chạy.'}]
    script['title'] = 'Chó chạy'
    for p in script['phases']:
        p.update(name='Chó chạy', narration='Chó chạy qua đường.', voiceover='Chó chạy qua đường.',
                 description='Con chó chạy từ trái sang phải.', annotations=[], duration_status='estimated',
                 initial_state='Chó ở bên trái.', final_state='Chó ở bên phải.')
        p['actions'][0]['target'] = 'DOG'
    return script


def cat_revision(script):
    # The fake AI updates the full canonical document, including action targets.
    return json.loads(json.dumps(script, ensure_ascii=False).replace('DOG', 'CAT').replace('Chó', 'Mèo').replace('chó', 'mèo'))


class RevisionPlannerTests(unittest.TestCase):
    def test_updates_canonical_script_and_source_without_restoring_old_voiceover(self):
        original = animal_script()
        original['phases'][0]['source'] = {'animation': 'Chó chạy.', 'voiceover': 'Chó chạy qua đường.'}
        original['phases'].append({**copy.deepcopy(original['phases'][0]), 'id': 2,
                                   'initial_state': 'Chó ở bên phải.', 'final_state': 'Chó rời đường.'})
        original['total_duration'] *= 2
        changed = cat_revision(original)
        request = {'instruction': 'Thay chó bằng mèo ở cảnh đầu', 'scope': 'all', 'sceneId': None}
        with patch.object(planner, 'request_text', return_value=json.dumps({
                'script': changed, 'sourceContent': 'Mèo chạy qua đường.'}, ensure_ascii=False)) as ai:
            result, content = revise(original, 'Chó chạy qua đường.', request, [])
        self.assertEqual(content, 'Mèo chạy qua đường.')
        self.assertEqual(result['phases'][0]['voiceover'], 'Mèo chạy qua đường.')
        self.assertEqual(result['phases'][0]['actions'][0]['target'], 'CAT')
        self.assertEqual(result['phases'][0]['source']['voiceover'], 'Mèo chạy qua đường.')
        self.assertEqual(result['phases'][0]['final_state'], result['phases'][1]['initial_state'])
        self.assertEqual(result['phases'][1]['actions'][0]['target'], 'CAT')
        self.assertIn('ở cả những cảnh trước và sau', ai.call_args.args[0])
        self.assertEqual(original['assets'][0]['id'], 'DOG')

    def test_scene_edit_repairs_shared_asset_mutation_and_keeps_other_scene_exactly(self):
        original = animal_script()
        original['phases'].append({**copy.deepcopy(original['phases'][0]), 'id': 2})
        original['total_duration'] *= 2
        broken = cat_revision(original)
        correct = copy.deepcopy(original)
        correct['assets'].append(cat_revision(original)['assets'][0])
        correct['phases'][0] = cat_revision(original)['phases'][0]
        request = {'instruction': 'Chỉ thay chó thành mèo ở cảnh 1', 'scope': 'scene', 'sceneId': '1'}
        with patch.object(planner, 'request_text', side_effect=[json.dumps({
                'script': value, 'sourceContent': 'Cảnh 1 mèo chạy. Cảnh 2 chó chạy.'}) for value in (broken, correct)]) as ai:
            result, _ = revise(original, 'Hai cảnh chó chạy.', request, [])
        self.assertEqual(ai.call_count, 2)
        self.assertIn('ngoài phạm vi', ai.call_args.args[0])
        self.assertEqual(result['phases'][1], original['phases'][1])
        self.assertEqual(result['assets'][0], original['assets'][0])
        self.assertEqual(result['phases'][0]['actions'][0]['target'], 'CAT')

    def test_invalid_targets_and_inconsistent_source_exhaust_repairs(self):
        original = animal_script()
        changed = cat_revision(original)
        changed['phases'][0]['actions'][0]['target'] = 'MISSING'
        with patch.object(planner, 'request_text', return_value=json.dumps({
                'script': changed, 'sourceContent': 'Mèo chạy.'})) as ai:
            with self.assertRaisesRegex(ValueError, 'chưa khai báo'):
                revise(original, 'Chó chạy.', {'instruction': 'Đổi mèo', 'scope': 'all'}, [])
        self.assertEqual(ai.call_count, 3)

    def test_revision_adds_missing_voiceover(self):
        original = animal_script()
        original['input_type'] = 'visual_script'
        original['phases'][0]['voiceover'] = ''
        changed = cat_revision(original)
        changed['phases'][0]['voiceover'] = 'Mèo chạy qua đường.'
        with patch.object(planner, 'request_text', side_effect=[json.dumps({
                'script': script, 'sourceContent': 'Mèo chạy.'}) for script in (cat_revision(original), changed)]) as ai:
            result, _ = revise(original, 'Chó chạy, không audio.', {'instruction': 'Đổi mèo', 'scope': 'all'}, [])
        self.assertEqual(ai.call_count, 2)
        self.assertEqual(result['phases'][0]['voiceover'], 'Mèo chạy qua đường.')


class RevisionApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base_id = 'a' * 32
        self.original = animal_script()
        self.responses, self.prompts = [], []
        self.reply_started = threading.Event()
        self.release_reply = threading.Event()
        self.release_reply.set()
        self.addCleanup(self.release_reply.set)
        owner = self

        class FakeAI(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.prompts.append(payload['prompt'])
                owner.reply_started.set()
                owner.release_reply.wait(5)
                result = owner.responses.pop(0) if owner.responses else {'script': cat_revision(owner.original), 'sourceContent': 'Mèo chạy qua đường.'}
                result = {'visual_requirements': [], **result}
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'success': True, 'result': json.dumps(result, ensure_ascii=False)}).encode())

        server = ThreadingHTTPServer(('127.0.0.1', 0), FakeAI)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, {'CODEX_API_URL': f'http://127.0.0.1:{server.server_port}/generate',
                                     'CODEX_API_TOKEN': 'fake', 'CODEX_MODEL': 'fake', 'SCRIPT_API_TIMEOUT_SECONDS': '5'})
        env.start()
        self.addCleanup(env.stop)
        self.seed(self.base_id, self.original)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def seed(self, script_id, script, project='revision-project', parent=None):
        directory = self.root / 'scripts' / script_id
        directory.mkdir(parents=True)
        (directory / 'input.txt').write_text('Chó chạy qua đường.', encoding='utf-8')
        (directory / 'kich_ban.json').write_text(json.dumps(script), encoding='utf-8')
        (directory / 'job.json').write_text(json.dumps({
            'id': script_id, 'projectId': project, 'status': 'succeeded', 'stage': 'completed',
            'createdAt': '2026-01-01', 'updatedAt': '2026-01-01', 'result': project_script(script),
            **({'baseScriptId': parent} if parent else {}),
        }), encoding='utf-8')

    def request(self, **changes):
        return {'projectId': 'revision-project', 'baseScriptId': self.base_id,
                'requestId': 'b' * 32, 'instruction': 'Thay chó thành mèo', **changes}

    def finish(self, job_id, status='succeeded'):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.client.get('/api/scripts/' + job_id).json()
            if job['status'] not in ('queued', 'running'):
                self.assertEqual(job['status'], status, job)
                return job
            time.sleep(.02)
        self.fail('Revision job timed out')

    def test_durable_revision_idempotency_and_recovery_keep_old_video(self):
        old = self.root / 'scripts' / self.base_id / 'kich_ban.json'
        old_bytes = old.read_bytes()
        assets = old.parent / 'assets/illustrations'
        assets.mkdir(parents=True)
        (assets / 'image_1.png').write_bytes(b'fake-png')
        (old.parent / 'references.json').write_text(json.dumps([{
            'src': 'assets/illustrations/image_1.png', 'number': 1, 'kind': 'reference',
            'sha256': hashlib.sha256(b'fake-png').hexdigest(),
        }]))
        # A previous preview should remain watchable, without restoring its old screenplay.
        preview = self.root / 'previews' / ('c' * 32)
        preview.mkdir(parents=True)
        (preview / 'snapshot.json').write_text(json.dumps({
            'id': 'c' * 32, 'projectId': 'revision-project', 'scriptId': self.base_id,
            'phases': [{'id': '1', 'duration': 7.25}], 'styleId': 'character-cartoon'}))
        response = self.client.post('/api/script-revisions', json=self.request())
        self.assertEqual(response.status_code, 202, response.text)
        result = self.finish(response.json()['id'])
        self.assertEqual(result['baseScriptId'], self.base_id)
        self.assertIn('Mèo', result['result']['scenes'][0]['voiceover'])
        self.assertEqual(result['result']['sourceContent'], 'Mèo chạy qua đường.')
        repeated = self.client.post('/api/script-revisions', json=self.request())
        self.assertEqual(repeated.json()['id'], result['id'])
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(old.read_bytes(), old_bytes)
        self.assertEqual((resolve_output(self.root / 'scripts', result['id']) / 'assets/illustrations/image_1.png').read_bytes(), b'fake-png')
        project, = list_projects(self.root)
        self.assertEqual(project['scriptId'], result['id'])
        self.assertEqual(project['snapshot']['scriptId'], self.base_id)
        self.assertIn('Mèo', project['scenes'][0]['voiceover'])
        self.assertIn('scriptRevision', project)
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(requestId='d' * 32)).status_code, 409)
        rejected = self.client.post('/api/script-revisions', json=self.request(
            baseScriptId=result['id'], requestId='e' * 32, operation='undo'))
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(len(self.prompts), 1)
        project, = list_projects(self.root)
        self.assertEqual(project['scriptId'], result['id'])

    def test_validation_ownership_and_busy_pipeline(self):
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(instruction=' ')).status_code, 422)
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(projectId='another')).status_code, 409)
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(scope='scene', sceneId='99')).status_code, 422)
        rejected = self.client.post('/api/script-revisions', json=self.request(scope='scene', sceneId='1'))
        self.assertEqual(rejected.status_code, 422)
        self.assertIn('Sửa đổi kịch bản', rejected.json()['detail'])
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(operation='undo')).status_code, 422)
        directory = self.root / 'videos' / ('f' * 32)
        directory.mkdir(parents=True)
        (directory / 'job.json').write_text(json.dumps({'id': 'f' * 32, 'projectId': 'revision-project', 'status': 'running'}))
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request()).status_code, 409)
        (directory / 'job.json').unlink()

    def test_failed_edit_keeps_original_and_conflicting_request_id_is_rejected(self):
        self.responses = [{'script': {}, 'sourceContent': 'Mèo'}] * 3
        response = self.client.post('/api/script-revisions', json=self.request())
        self.finish(response.json()['id'], 'failed')
        project, = list_projects(self.root)
        self.assertEqual(project['scriptId'], self.base_id)
        self.assertEqual(self.client.post('/api/script-revisions', json=self.request(instruction='Đổi khác')).status_code, 409)

    def test_late_worker_cannot_publish_over_newer_successful_script(self):
        self.release_reply.clear()
        response = self.client.post('/api/script-revisions', json=self.request())
        self.assertTrue(self.reply_started.wait(5))
        newer_id = '9' * 32
        self.seed(newer_id, self.original)
        path = self.root / 'scripts' / newer_id / 'job.json'
        job = json.loads(path.read_text())
        job['createdAt'] = '2099-01-01'
        path.write_text(json.dumps(job))
        self.release_reply.set()
        result = self.finish(response.json()['id'], 'failed')
        self.assertIn('đã thay đổi', result['error'])

    def test_server_restart_marks_pending_revision_failed_and_keeps_base(self):
        with patch.object(self.client.app.state.scripts.executor, 'submit'):
            response = self.client.post('/api/script-revisions', json=self.request())
        from backend.scripts import ScriptJobManager
        manager = ScriptJobManager(self.root)
        try:
            self.assertEqual(manager.read(response.json()['id'])['status'], 'failed')
            self.assertEqual(manager.read(self.base_id)['status'], 'succeeded')
        finally:
            manager.close()


class RevisedVideoTests(unittest.TestCase):
    # Inherit the existing fake graphics/export workers; this test verifies that
    # the orchestrator never invokes the script generator for a selected script.
    setUp = pipeline_tests.VideoPipelineTests.setUp
    start = pipeline_tests.VideoPipelineTests.start
    finish = pipeline_tests.VideoPipelineTests.finish

    def test_render_saved_revision_never_regenerates_script(self):
        first = self.finish(self.start()['id'])
        self.payload['scriptId'] = first['script']['id']
        self.payload['content'] = 'Văn bản cũ không được gọi lại AI.'
        second = self.finish(self.start()['id'])
        self.assertEqual(second['script']['id'], first['script']['id'])
        self.assertEqual(self.calls['script'], 1)
        self.assertEqual(self.calls['images'], 2)
        self.assertEqual(self.client.post('/api/videos', json={**self.payload, 'projectId': 'another'}).status_code, 409)
