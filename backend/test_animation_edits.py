import base64
from contextlib import contextmanager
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

from backend.app import create_app
from backend.graphics import completed_snapshot
from backend.jobs import JobManager
from backend.scripts import project_script
from backend.test_graphics import seed_script
from backend.test_motion_canvas import short_script
from backend.test_png_motion_canvas import CODE, fixture_png
from generate_kurzge import build_preview
from render_hyperframes import collect_scenes, prepare_project
from render_style import load_render_context


@contextmanager
def edit_provider(plan, png):
    compiling = threading.Event()
    release = threading.Event()
    calls = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path == '/generate-image':
                step = 'image'
                response = {'success': True, 'data': [{'b64_json': base64.b64encode(png).decode()}]}
            elif value['prompt'].startswith('Edit an entire existing animation'):
                step = 'plan'
                response = {'success': True, 'result': json.dumps(plan)}
            else:
                step = 'compile'
                compiling.set()
                release.wait(25)
                response = {'success': True, 'result': json.dumps({'code': CODE})}
            calls.append((step, value))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = f'http://127.0.0.1:{server.server_port}'
    try:
        with patch.dict(os.environ, {'CODEX_API_URL': host + '/generate', 'CODEX_API_TOKEN': 'fixture',
                'CODEX_MODEL': 'fixture', 'IMAGE_API_BASE_URL': host + '/generate-image', 'IMAGE_API_KEY': 'fixture',
                'MOTION_CANVAS_REFERENCE_IMAGES': '0', 'CODEX_SUPPORTS_REFERENCE_IMAGES': '0'}):
            yield compiling, release, calls
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join()


class AnimationEditTests(unittest.TestCase):
    def test_reference_edit_rebuilds_shared_png_and_publishes_all_views_together(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            preview_id = 'b' * 32
            path = storage / 'previews' / preview_id
            script = short_script(two=True)
            script['assets'][0].update(render_mode='png', image_size=[96, 96])
            script_id = seed_script(storage, script)
            context = load_render_context('character-cartoon')
            old_png, _ = fixture_png(storage / 'original.png')
            new_png = storage / 'replacement.png'
            from PIL import Image
            with Image.open(old_png) as image:
                image.putpixel((48, 48), (255, 70, 70, 255))
                image.save(new_png)
            with patch('png_assets.ImageAssetGenerator') as generator:
                generator.return_value.generate.return_value = old_png, {}
                fingerprint = build_preview(script, path, lambda _: json.dumps({'code': CODE}), style_context=context)
            config = {'projectId': 'project-one', 'scriptId': script_id, 'categoryId': 'all_styles', 'styleId': 'character-cartoon'}
            base = completed_snapshot(storage, {'id': preview_id, 'config': config}, fingerprint)
            original_bundles = [json.loads((path / f'phase_{i}.scene.json').read_text(encoding='utf-8'))['bundle'] for i in (1, 2)]
            plan = {'intent': 'edit', 'message': 'Đã sửa đám mây', 'assets': [], 'visual_requirements': [], 'phases': [
                {'id': 1, 'instruction': 'Dùng đám mây đã vẽ lại.', 'fields': {'description': 'Đám mây điểm đỏ bay qua.'}}]}
            with edit_provider(plan, new_png.read_bytes()) as (compiling, release, calls), \
                    patch.object(JobManager, 'render'), TestClient(create_app(storage)) as client:
                project_url = '/api/projects/project-one/state'
                upload = client.post('/api/images', json={'projectId': 'project-one', 'number': 1, 'kind': 'reference',
                    'filename': 'sample.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(new_png.read_bytes()).decode()})
                self.assertEqual(upload.status_code, 201, upload.text)
                image_id = upload.json()['id']
                plan['assets'] = [{'id': 'CLOUD', 'fields': {'description': 'Đám mây xanh điểm đỏ.'},
                                   'referenceImageIds': [image_id]}]
                payload = {'projectId': 'project-one', 'baseSnapshotId': preview_id, 'requestId': 'request-1',
                           'referenceImageIds': [image_id], 'instruction': 'Đổi đám mây theo ảnh mẫu'}
                accepted = client.post('/api/animation-edits', json=payload)
                self.assertEqual(accepted.status_code, 202, accepted.text)
                job_id = accepted.json()['id']
                self.assertEqual(client.post('/api/animation-edits', json=payload).json()['id'], job_id)
                self.assertEqual(client.post('/api/animation-edits', json={**payload, 'requestId': 'other'}).status_code, 409)
                try:
                    self.assertTrue(compiling.wait(12), client.get(project_url).json()['animationEdit'])
                    self.assertEqual(client.get('/api/previews/' + job_id).status_code, 404)
                    self.assertEqual(client.get(project_url).json()['preview']['id'], preview_id)
                finally:
                    release.set()

                deadline = time.monotonic() + 35
                while True:
                    state = client.get(project_url).json()
                    if state['animationEdit']['status'] not in ('queued', 'running') or time.monotonic() > deadline:
                        break
                    time.sleep(.1)
                self.assertEqual(state['animationEdit']['status'], 'succeeded', state['animationEdit'])
                self.assertEqual([step for step, _ in calls], ['plan', 'image', 'compile', 'compile'])
                self.assertEqual(len(calls[1][1]['reference_images']), 1)

                self.assertEqual(state['animationEdit']['resultSnapshotId'], job_id)
                self.assertEqual(state['script']['result']['scenes'][0]['description'], 'Đám mây điểm đỏ bay qua.')
                self.assertEqual(state['preview']['scriptId'], state['script']['id'])
                self.assertEqual(client.get('/api/scripts/' + state['script']['id']).status_code, 200)
                for phase in state['preview']['imagePreviews']:
                    image = client.get(phase['assets'][0]['url'])
                    self.assertEqual(image.content, new_png.read_bytes())
                for i, bundle in enumerate(original_bundles, 1):
                    staged = storage / 'previews' / job_id / f'phase_{i}.scene.json'
                    self.assertNotEqual(json.loads(staged.read_text(encoding='utf-8'))['bundle'], bundle)
                self.assertEqual(client.get('/api/previews/' + preview_id).json(), base)
                export = client.post('/api/exports', json={'snapshotId': job_id, 'config': {}})
                self.assertEqual(export.status_code, 202, export.text)
                self.assertEqual(export.json()['snapshotId'], job_id)
                export_scenes = collect_scenes([storage / 'previews' / job_id])
                self.assertEqual(len(export_scenes), 2)
                prepare_project(export_scenes, storage / 'export-fixture', 30)

    def test_unpublished_files_are_not_visible_after_edit_failure(self):
        from backend.state import FileState, preview_record
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            edit_id, script_id = 'a' * 32, 'b' * 32
            edits = FileState(storage, 'animation_edits')
            edits.path(edit_id).parent.mkdir(parents=True)
            edits.write(edit_id, {'id': edit_id, 'status': 'failed'})
            scripts = FileState(storage, 'scripts')
            scripts.path(script_id).parent.mkdir(parents=True)
            scripts.write(script_id, {'id': script_id, 'animationEditId': edit_id, 'status': 'succeeded'})
            snapshot = storage / 'previews' / edit_id / 'snapshot.json'
            snapshot.parent.mkdir(parents=True)
            snapshot.write_text(json.dumps({'id': edit_id, 'animationEditId': edit_id}), encoding='utf-8')
            self.assertEqual(scripts.list(), [])
            with self.assertRaises(FileNotFoundError):
                scripts.read(script_id)
            with self.assertRaises(FileNotFoundError):
                preview_record(storage, edit_id)
