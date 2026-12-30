"""Exercise persistent orchestration without AI requests or costly renders."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import GraphicsJobManager, signature
from backend.jobs import JobManager
from backend.scripts import ScriptJobManager, project_script
from backend.test_scripts import screenplay


class VideoPipelineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.calls = {'script': 0, 'images': 0, 'confirm': 0, 'export': 0}
        self.fail_stage = None
        self.export_started = threading.Event()
        self.release_export = threading.Event()
        self.release_export.set()
        self.script_started = threading.Event()
        self.release_script = threading.Event()
        self.release_script.set()
        self.graphics_started = threading.Event()
        self.release_graphics = threading.Event()
        self.release_graphics.set()
        owner = self

        def script_run(manager, job_id):
            owner.calls['script'] += 1
            manager.update(job_id, status='running')
            owner.script_started.set()
            owner.release_script.wait(5)
            if owner.fail_stage == 'script':
                manager.update(job_id, status='rejected', error='Nội dung cần bổ sung.')
                return
            script = screenplay()
            (manager.root / job_id / 'kich_ban.json').write_text(json.dumps(script), encoding='utf-8')
            manager.update(job_id, status='succeeded', result=project_script(script))

        def graphics_run(manager, job_id):
            owner.calls['images'] += 1
            manager.update(job_id, status='running')
            owner.graphics_started.set()
            owner.release_graphics.wait(5)
            manager.update(job_id, status='failed' if owner.fail_stage == 'graphics' else 'awaiting_confirmation',
                           error='Ảnh lỗi.' if owner.fail_stage == 'graphics' else None)

        def confirm(manager, job_id):
            owner.calls['confirm'] += 1
            job = manager.read(job_id)
            assert job['status'] == 'awaiting_confirmation'
            snapshot = {'id': job_id, 'revision': 'fixture', **job['config'],
                        'sourceSignature': signature(job['config']),
                        'complete': owner.fail_stage != 'partial',
                        'duration': 7.25, 'width': 1920, 'height': 1080, 'phases': []}
            (resolve_output(manager.storage / 'previews', job_id) / 'snapshot.json').write_text(json.dumps(snapshot))
            return manager.update(job_id, status='succeeded', result=snapshot, confirmed=True)

        def render(manager, job_id):
            owner.calls['export'] += 1
            manager.update(job_id, status='running')
            owner.export_started.set()
            owner.release_export.wait(5)
            if owner.fail_stage == 'export':
                manager.update(job_id, status='failed', error='Render lỗi.')
                return
            (manager.jobs / job_id / 'video.mp4').write_bytes(b'fixture-video')
            manager.update(job_id, status='succeeded', stage='complete', progress=100,
                           result={'videoUrl': f'/api/exports/{job_id}/video',
                                   'downloadUrl': f'/api/exports/{job_id}/download', 'bytes': 13})

        for target, method, replacement in (
                (ScriptJobManager, 'run', script_run),
                (GraphicsJobManager, 'run', graphics_run),
                (GraphicsJobManager, 'confirm', confirm),
                (JobManager, 'render', render)):
            patched = patch.object(target, method, replacement)
            patched.start()
            self.addCleanup(patched.stop)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.addCleanup(self.release_export.set)
        self.addCleanup(self.release_script.set)
        self.addCleanup(self.release_graphics.set)
        self.payload = {'projectId': 'one-click', 'content': 'Vì sao có mưa?',
                        'categoryId': 'all_styles', 'styleId': 'character-cartoon'}

    def start(self):
        response = self.client.post('/api/videos', json=self.payload)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def test_codex_video_shares_one_session_between_script_and_graphics(self):
        self.release_script.clear()
        from backend.agent_video_session import AgentVideoSession
        self.release_graphics.clear()

        def run(session, prompt):
            session.prepare()
            session.update_usage({'inputTokens': 125, 'cachedInputTokens': 80, 'outputTokens': 25})
            path = session.root / 'kich_ban.json'
            path.write_text(json.dumps(screenplay()), encoding='utf-8')
            session.tool({'_name': 'publish_script', 'script_path': path.name})
            self.script_started.set()
            self.release_script.wait(5)
            session.update_usage({'inputTokens': 150, 'cachedInputTokens': 80, 'outputTokens': 30})
            (session.root / 'scene.html').write_text('<script>window.renderAt=t=>t</script>')
            session.publish_phase({'phase_id': '1', 'name': 'Cảnh một', 'duration': 7.25, 'html_path': 'scene.html'})
            self.graphics_started.set()
            self.release_graphics.wait(5)
            session.tool({'_name': 'finish_video', 'script_path': path.name})
            return path, session.snapshot()

        with (patch('backend.videos.codex_enabled', return_value=True),
              patch.object(AgentVideoSession, 'start', return_value=None) as start,
              patch.object(AgentVideoSession, 'run', run)):
            job_id = self.start()['id']
            self.assertTrue(self.script_started.wait(5))
            early = self.client.get('/api/videos/' + job_id).json()
            self.assertTrue(early['script']['result']['scenes'])
            self.assertEqual(early['script']['tokenUsage']['script']['total_tokens'], 150)
            self.assertIsNone(early['graphics']['result'])
            self.release_script.set()
            self.assertTrue(self.graphics_started.wait(5))
            running = self.client.get('/api/videos/' + job_id).json()
            self.assertEqual(running['stage'], 'graphics')
            self.assertEqual(running['script']['tokenUsage']['script']['total_tokens'], 150)
            self.assertFalse(running['graphics']['result']['complete'])
            self.assertEqual(running['graphics']['result']['phases'][0]['id'], '1')
            self.release_graphics.set()
            final = self.finish(job_id)
            self.assertEqual(final['graphics']['tokenUsage']['animation']['total_tokens'], 30)
            self.assertEqual(final['script']['id'], early['script']['id'])
            from render_hyperframes import collect_scenes
            output = resolve_output(self.root / 'previews', final['graphics']['id'])
            self.assertTrue((output / 'index.html').exists())
            self.assertEqual(collect_scenes([output])[0].duration, 7.25)
            start.assert_called_once()

    def finish(self, job_id, status='succeeded'):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            job = self.client.get('/api/videos/' + job_id).json()
            if job['status'] not in ('queued', 'running'):
                self.assertEqual(job['status'], status, job)
                return job
            time.sleep(.02)
        self.fail('Pipeline did not finish')

    def test_one_request_runs_all_stages_without_frontend_polling_and_serves_mp4(self):
        self.release_export.clear()
        first = self.start()
        # No polling or extra POSTs are needed for images, confirmation or export.
        self.assertTrue(self.export_started.wait(5))
        self.assertEqual(self.start()['id'], first['id'])
        pending = self.client.get('/api/videos/' + first['id']).json()
        self.assertEqual(pending['stage'], 'export')
        self.assertEqual(pending['script']['status'], 'succeeded')
        self.assertTrue(pending['graphics']['confirmed'])
        state = self.client.get('/api/projects/one-click/state').json()
        self.assertEqual(state['activeTask']['id'], first['id'])
        self.assertEqual(state['script']['id'], pending['script']['id'])
        self.assertEqual(state['export']['id'], pending['export']['id'])
        self.release_export.set()
        final = self.finish(first['id'])
        self.assertEqual(self.calls, {'script': 1, 'images': 1, 'confirm': 1, 'export': 1})
        self.assertEqual(final['export']['config']['fps'], 30)
        self.assertEqual(final['export']['config']['quality'], 'delivery')
        video = self.client.get(final['export']['result']['videoUrl'])
        self.assertEqual(video.status_code, 200)
        self.assertEqual(video.headers['content-type'], 'video/mp4')
        self.assertEqual(video.content, b'fixture-video')
        self.assertEqual(self.client.get(final['export']['result']['downloadUrl']).status_code, 200)
        state = self.client.get('/api/projects/one-click/state').json()
        self.assertIsNone(state['activeTask'])
        self.assertEqual(state['lastSuccessfulExport']['id'], final['export']['id'])
        self.assertEqual(self.client.get(state['lastSuccessfulExport']['result']['videoUrl']).content,
                         b'fixture-video')
        # A new server can reconstruct the full result from the saved child IDs.
        with TestClient(create_app(self.root)) as restored:
            self.assertEqual(restored.get('/api/videos/' + first['id']).json(), final)

    def test_retry_failed_export_reuses_script_and_graphics(self):
        self.fail_stage = 'export'
        first = self.finish(self.start()['id'], 'failed')
        self.assertIn('Render lỗi', first['error'])
        self.fail_stage = None
        retried = self.start()
        self.assertEqual(retried['id'], first['id'])
        final = self.finish(retried['id'])
        self.assertEqual(final['script']['id'], first['script']['id'])
        self.assertEqual(final['graphics']['id'], first['graphics']['id'])
        self.assertNotEqual(final['export']['id'], first['export']['id'])
        self.assertEqual(self.calls, {'script': 1, 'images': 1, 'confirm': 1, 'export': 2})

    def test_retry_after_runtime_fix_keeps_pipeline_screenplay_and_preview_ids(self):
        from render_style import load_render_context
        self.fail_stage = 'graphics'
        first = self.finish(self.start()['id'], 'failed')
        context = load_render_context(self.payload['styleId'], self.payload['categoryId'])
        context['runtime_revision'] = 'updated-review-prompt'
        self.fail_stage = None
        with patch('render_style.load_render_context', return_value=context):
            retried = self.start()
            self.assertEqual(retried['id'], first['id'])
            final = self.finish(retried['id'])
        self.assertEqual(final['script']['id'], first['script']['id'])
        self.assertEqual(final['graphics']['id'], first['graphics']['id'])
        self.assertEqual(self.calls, {'script': 1, 'images': 2, 'confirm': 1, 'export': 1})

    def test_runtime_retry_does_not_reuse_changed_content_or_style(self):
        from render_style import load_render_context
        self.fail_stage = 'graphics'
        first = self.finish(self.start()['id'], 'failed')
        context = load_render_context(self.payload['styleId'], self.payload['categoryId'])
        context['runtime_revision'] = 'updated-review-prompt'
        for change in ('content', 'style'):
            with self.subTest(change=change):
                updated = json.loads(json.dumps(context))
                payload = dict(self.payload)
                if change == 'content':
                    payload['content'] = 'Một chủ đề khác'
                else:
                    updated['preset']['prompt'] = 'A different visual direction'
                with patch('render_style.load_render_context', return_value=updated):
                    response = self.client.post('/api/videos', json=payload)
                    self.assertEqual(response.status_code, 202, response.text)
                    self.assertNotEqual(response.json()['id'], first['id'])
                    self.finish(response.json()['id'], 'failed')

    def test_errors_stop_later_stages_and_partial_html_cannot_export(self):
        for stage, images, confirms in [('script', 0, 0), ('graphics', 1, 0), ('partial', 1, 1)]:
            with self.subTest(stage=stage):
                self.calls = dict.fromkeys(self.calls, 0)
                self.payload['projectId'] = 'fail-' + stage
                self.fail_stage = stage
                job = self.finish(self.start()['id'], 'failed')
                self.assertTrue(job['error'])
                self.assertEqual(self.calls, {'script': 1, 'images': images, 'confirm': confirms, 'export': 0})

    def test_validates_input_before_starting_any_workers(self):
        for changes in ({'content': ' '}, {'styleId': 'unknown'}, {'categoryId': 'unknown_category'}):
            response = self.client.post('/api/videos', json={**self.payload, **changes})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.calls, dict.fromkeys(self.calls, 0))
        self.assertEqual(self.client.get('/api/videos/not-an-id').status_code, 404)
        self.assertEqual(self.client.get('/api/videos/' + 'f' * 32).status_code, 404)

    def test_cancel_script_stops_pipeline_and_allows_new_generation(self):
        self.release_script.clear()
        first = self.start()
        self.assertTrue(self.script_started.wait(5))
        response = self.client.post(f"/api/videos/{first['id']}/cancel")
        self.assertEqual(response.status_code, 200, response.text)
        stopped = response.json()
        self.assertEqual(stopped['status'], 'cancelled')
        self.assertEqual(stopped['script']['status'], 'cancelled')
        self.release_script.set()
        self.client.app.state.scripts.executor.submit(lambda: None).result(5)
        self.client.app.state.videos.executor.submit(lambda: None).result(5)
        self.assertEqual(self.finish(first['id'], 'cancelled'), stopped)
        self.assertEqual(self.calls, {'script': 1, 'images': 0, 'confirm': 0, 'export': 0})
        self.assertEqual(self.client.post(f"/api/videos/{first['id']}/cancel").json(), stopped)
        next_job = self.start()
        self.assertNotEqual(next_job['id'], first['id'])
        self.finish(next_job['id'])

    def test_cancel_graphics_preserves_script_and_prevents_export(self):
        self.release_graphics.clear()
        first = self.start()
        self.assertTrue(self.graphics_started.wait(5))
        stopped = self.client.post(f"/api/videos/{first['id']}/cancel").json()
        self.assertEqual(stopped['script']['status'], 'succeeded')
        self.assertEqual(stopped['graphics']['status'], 'cancelled')
        self.release_graphics.set()
        self.client.app.state.graphics.executor.submit(lambda: None).result(5)
        self.client.app.state.videos.executor.submit(lambda: None).result(5)
        self.assertEqual(self.finish(first['id'], 'cancelled'), stopped)
        self.assertEqual(self.calls, {'script': 1, 'images': 1, 'confirm': 0, 'export': 0})

    def test_cancel_export_cannot_be_overwritten_by_late_success(self):
        self.release_export.clear()
        first = self.start()
        self.assertTrue(self.export_started.wait(5))
        stopped = self.client.post(f"/api/videos/{first['id']}/cancel").json()
        self.assertEqual(stopped['status'], 'cancelled')
        self.assertEqual(stopped['export']['status'], 'cancelled')
        self.assertIsNone(stopped['error'])
        self.release_export.set()
        self.client.app.state.jobs.executor.submit(lambda: None).result(5)
        self.client.app.state.videos.executor.submit(lambda: None).result(5)
        self.assertEqual(self.finish(first['id'], 'cancelled'), stopped)
        with TestClient(create_app(self.root)) as restored:
            self.assertEqual(restored.get('/api/videos/' + first['id']).json(), stopped)

    def test_cancel_queued_video_never_launches_its_children(self):
        self.release_script.clear()
        first = self.start()
        self.assertTrue(self.script_started.wait(5))
        self.payload['projectId'] = 'queued-project'
        queued = self.start()
        self.assertEqual(queued['status'], 'queued')
        stopped = self.client.post(f"/api/videos/{queued['id']}/cancel").json()
        self.assertEqual(stopped['status'], 'cancelled')
        self.assertEqual(self.client.get('/api/videos/' + first['id']).json()['status'], 'running')
        self.client.post(f"/api/videos/{first['id']}/cancel")
        self.release_script.set()
        self.client.app.state.videos.executor.submit(lambda: None).result(5)
        self.assertEqual(self.calls, {'script': 1, 'images': 0, 'confirm': 0, 'export': 0})
        self.assertEqual(self.finish(queued['id'], 'cancelled'), stopped)

    def test_cancel_finished_video_is_noop_and_missing_ids_return_404(self):
        final = self.finish(self.start()['id'])
        self.assertEqual(self.client.post(f"/api/videos/{final['id']}/cancel").json(), final)
        for job_id in ('wrong', 'f' * 32):
            self.assertEqual(self.client.post(f'/api/videos/{job_id}/cancel').status_code, 404)


if __name__ == '__main__':
    unittest.main()
