import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app import PHASE_BRIDGE, create_app
from backend.jobs import JobManager
from backend.models import ExportConfig, ExportRequest
from render_hyperframes import PreviewError, verify_video
from background_music import with_music

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.no_render = patch.object(JobManager, 'render', return_value=None)
        self.no_render.start()
        self.addCleanup(self.no_render.stop)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def preview(self):
        snapshot_id = 'a' * 32
        directory = self.root / 'previews' / snapshot_id
        directory.mkdir(exist_ok=True)
        source = '<html><head></head><body><svg viewBox="0 0 1920 1080"></svg><script>var D=2;window.renderAt=function(t){};</script></body></html>'
        (directory / 'phase_1.html').write_text(source)
        playlist = [{'src': 'phase_1.html', 'title': 'Cảnh', 'duration': 2}]
        (directory / 'index.html').write_text('<script type="application/json" id="data">' + json.dumps(playlist) + '</script>')
        snapshot = {'id': snapshot_id, 'revision': hashlib.sha256(source.encode()).hexdigest(),
                    'duration': 2, 'width': 1920, 'height': 1080,
                    'phases': [{'id': '1', 'name': 'Cảnh', 'duration': 2,
                                'url': f'/api/previews/{snapshot_id}/phase_1.html'}]}
        (directory / 'snapshot.json').write_text(json.dumps(snapshot))
        return snapshot

    def test_swagger_groups_public_operations_by_workflow(self):
        response = self.client.get('/openapi.json')
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        tags = {tag['name'] for tag in schema['tags']}
        self.assertNotIn('/api/{path}', schema['paths'])
        self.assertEqual(schema['paths']['/api/style-config']['get']['tags'], ['Phong cách đồ họa'])
        self.assertEqual(schema['paths']['/api/style-drafts']['post']['tags'], ['Tạo và chỉnh sửa phong cách'])
        self.assertEqual(schema['paths']['/api/videos']['post']['tags'], ['Tạo video tự động'])
        visible_tags = set()
        for path, methods in schema['paths'].items():
            for method, operation in methods.items():
                with self.subTest(path=path, method=method):
                    self.assertEqual(len(operation.get('tags', [])), 1)
                    self.assertTrue(operation.get('summary'))
                    self.assertTrue(operation.get('description'))
                    for parameter in operation.get('parameters', []):
                        self.assertTrue(parameter.get('description'), parameter['name'])
                    if 'requestBody' in operation:
                        body = operation['requestBody']['content']['application/json']
                        self.assertTrue(body['examples'])
                        model_name = body['schema']['$ref'].rsplit('/', 1)[-1]
                        fields = schema['components']['schemas'][model_name]['properties']
                        for name, field in fields.items():
                            self.assertTrue(field.get('description'), name)
                    visible_tags.update(operation['tags'])
        self.assertEqual(visible_tags, tags)
        video_body = schema['paths']['/api/videos']['post']['requestBody']['content']['application/json']
        self.assertNotIn('scriptId', video_body['examples']['text']['value'])
        self.assertIn('@image_1', video_body['examples']['image']['value']['content'])
        for removed in ('/api/scripts', '/api/graphics', '/api/script-revisions', '/api/animation-edits'):
            self.assertNotIn(removed, schema['paths'])

    def test_legacy_pipeline_routes_are_gone_but_preview_and_export_routes_remain(self):
        snapshot = self.preview()
        self.assertEqual(self.client.get('/api/previews/' + snapshot['id']).json(), with_music(snapshot))
        self.assertEqual(self.client.get(snapshot['phases'][0]['url']).status_code, 200)
        for path in ('/api/previews', '/api/graphics', '/api/scripts', '/api/script-revisions', '/api/animation-edits'):
            self.assertEqual(self.client.post(path, json={}).status_code, 404, path)
        self.assertEqual(self.client.post('/api/graphics/' + 'b' * 32 + '/confirm').status_code, 404)
        self.assertEqual(self.client.get('/api/scripts/' + 'b' * 32).status_code, 404)
        self.assertEqual(self.client.get('/api/styles/flat/preview').status_code, 404)
        self.assertEqual(self.client.get('/api/styles/3d-technical-animation/preview').status_code, 404)
        self.assertTrue(hasattr(self.client.app.state, 'graphics'))
        self.assertTrue(hasattr(self.client.app.state, 'scripts'))
        self.assertEqual(self.client.post('/api/videos', json={}).status_code, 422)

    def test_preview_phase_wrapper_scales_ui_without_replacing_export_phase(self):
        snapshot = self.preview()
        response = self.client.get('/api/previews/' + snapshot['id'] + '/preview_phase_1.html')
        self.assertEqual(response.status_code, 200)
        self.assertIn('width:1920px;height:1080px', response.text)
        self.assertIn('/api/previews/' + snapshot['id'] + '/phase_1.html', response.text)
        stored = self.root / 'previews' / snapshot['id'] / 'phase_1.html'
        source = stored.read_text()
        served = self.client.get(snapshot['phases'][0]['url']).text
        # A renderAt-only phase gets the {t} -> renderAt bridge; the exported file stays untouched.
        self.assertIn('window.renderAt(t)', served)
        self.assertEqual(served.replace(PHASE_BRIDGE, ''), source)
        self.assertNotIn('window.renderAt(t)', stored.read_text())
        listening = source.replace('</body>', '<script>addEventListener("message",e=>0)</script></body>')
        stored.write_text(listening)
        self.assertEqual(self.client.get(snapshot['phases'][0]['url']).text, listening)

    def export(self, snapshot, **config):
        return self.client.post('/api/exports', json={'snapshotId': snapshot['id'], 'config': config})

    def test_export_config_validation_and_deduplication(self):
        snapshot = self.preview()
        for config in [{'fps': 15}, {'fps': 24}, {'fps': 60}, {'quality': 'draft'},
                       {'quality': 'looks'}, {'quality': 'other'},
                       {'filename': '../outside'}, {'filename': '\n'}]:
            self.assertEqual(self.export(snapshot, **config).status_code, 422)
        first = self.export(snapshot)
        self.assertEqual(first.status_code, 202)
        job = first.json()
        self.assertEqual(self.export(snapshot).json()['id'], job['id'])
        self.assertEqual(job['config']['filename'], 'video-cua-toi.mp4')
        self.assertEqual(job['config']['fps'], 30)
        self.assertEqual(job['config']['quality'], 'delivery')
        self.assertEqual(self.client.get('/api/exports/'+job['id']+'/file').status_code, 409)

    def test_named_preview_serves_assets_and_exports_using_original_id(self):
        snapshot = self.preview()
        directory = self.root / 'previews' / snapshot['id']
        directory.rename(directory.with_name('du-an-thu-nghiem--' + snapshot['id']))
        self.assertEqual(self.client.get('/api/previews/' + snapshot['id']).json(), with_music(snapshot))
        self.assertEqual(self.client.get(snapshot['phases'][0]['url']).status_code, 200)
        self.assertEqual(self.client.get('/api/previews/' + snapshot['id'] + '/index.html').status_code, 200)
        self.assertEqual(self.export(snapshot).status_code, 202)

    def test_preview_serves_character_png_with_its_original_bytes_and_mime_type(self):
        from io import BytesIO
        from PIL import Image

        def png(color):
            image = BytesIO()
            Image.new('RGBA', (8, 8), color).save(image, format='PNG')
            return image.getvalue()
        snapshot = self.preview()
        path = self.root / 'previews' / snapshot['id'] / 'assets/characters/media/run.png'
        path.parent.mkdir(parents=True)
        raw = png('red')
        path.write_bytes(raw)
        response = self.client.get('/api/previews/' + snapshot['id'] + '/assets/characters/media/run.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-type'], 'image/png')
        self.assertEqual(response.content, raw)

    def test_partial_preview_serves_only_published_phases_and_cannot_export(self):
        snapshot = self.preview()
        directory = self.root / 'previews' / snapshot['id']
        snapshot.update(complete=False, totalPhases=2)
        (directory / 'snapshot.json').unlink()
        (directory / 'preview.json').write_text(json.dumps(snapshot))
        # A leftover file from an earlier attempt must not become visible.
        (directory / 'phase_2.html').write_text('stale phase')
        self.assertEqual(self.client.get('/api/previews/' + snapshot['id']).json(), with_music(snapshot))
        self.assertEqual(self.client.get(snapshot['phases'][0]['url']).status_code, 200)
        for filename in ('phase_2.html', 'index.html'):
            self.assertEqual(self.client.get('/api/previews/' + snapshot['id'] + '/' + filename).status_code, 404)
        self.assertEqual(self.export(snapshot).status_code, 404)

    def test_missing_snapshots_jobs_and_paths(self):
        unknown = 'a'*32
        self.assertEqual(self.client.post('/api/exports', json={'snapshotId': unknown, 'config': {}}).status_code, 404)
        self.assertEqual(self.client.get('/api/exports/'+unknown).status_code, 404)
        self.assertEqual(self.client.get('/api/previews/not-an-id').status_code, 404)
        snapshot = self.preview()
        self.assertEqual(self.client.get('/api/previews/'+snapshot['id']+'/draft.json').status_code, 404)

    def test_export_recreates_removed_output_root_without_changing_preview(self):
        snapshot = self.preview()
        source = self.root / 'previews' / snapshot['id']
        before = {path.name: path.read_bytes() for path in source.iterdir()}
        (self.root / 'exports').rmdir()
        response = self.export(snapshot)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertTrue((self.root / 'exports' / response.json()['id'] / 'job.json').is_file())
        self.assertEqual({path.name: path.read_bytes() for path in source.iterdir()}, before)
        self.assertEqual(self.client.get('/api/previews/'+snapshot['id']).status_code, 200)

    def test_export_storage_errors_do_not_claim_preview_is_missing(self):
        snapshot = self.preview()
        for error in (FileNotFoundError('export storage removed'), PermissionError('not writable')):
            with self.subTest(error=type(error).__name__), patch.object(
                    self.client.app.state.jobs, 'write', side_effect=error):
                response = self.export(snapshot)
            self.assertEqual(response.status_code, 503, response.text)
            self.assertIn('lưu tác vụ xuất video', response.json()['detail'])
            self.assertNotIn('Preview không còn', response.json()['detail'])

    def test_video_range_and_attachment_use_the_same_file(self):
        job = self.export(self.preview(), filename='Câu chuyện').json()
        output = self.root / 'exports' / job['id'] / 'video.mp4'
        output.write_bytes(b'0123456789'*100)
        self.client.app.state.jobs.update(job['id'], status='succeeded')
        response = self.client.get('/api/exports/'+job['id']+'/file', headers={'Range': 'bytes=5-14'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b'5678901234')
        self.assertEqual(response.headers['content-type'], 'video/mp4')
        self.assertTrue(response.headers['content-disposition'].startswith('inline'))
        download = self.client.get('/api/exports/'+job['id']+'/file?download=true')
        self.assertTrue(download.headers['content-disposition'].startswith('attachment'))
        self.assertEqual(len(download.content), 1000)
        output.unlink()
        self.assertEqual(self.client.get('/api/exports/'+job['id']+'/file').status_code, 404)

    def test_unified_export_file_supports_playback_and_download(self):
        snapshot = self.preview()
        path = self.root / 'previews' / snapshot['id'] / 'snapshot.json'
        snapshot['projectId'] = 'file-project'
        path.write_text(json.dumps(snapshot))
        job = self.export(snapshot, filename='Câu chuyện').json()
        self.assertEqual(job['projectId'], 'file-project')
        url = f"/api/exports/{job['id']}/file"
        self.assertEqual(self.client.get(url).status_code, 409)
        self.assertEqual(self.client.get(url + '?download=invalid').status_code, 422)
        output = self.root / 'exports' / job['id'] / 'video.mp4'
        output.write_bytes(b'0123456789' * 100)
        self.client.app.state.jobs.update(job['id'], status='succeeded')
        for suffix in ('/file', '/file?download=false'):
            response = self.client.get(f"/api/exports/{job['id']}" + suffix,
                                       headers={'Range': 'bytes=5-14'})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.content, b'5678901234')
            self.assertEqual(response.headers['content-type'], 'video/mp4')
            self.assertTrue(response.headers['content-disposition'].startswith('inline'))
        for suffix in ('/file?download=true',):
            response = self.client.get(f"/api/exports/{job['id']}" + suffix)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, output.read_bytes())
            self.assertTrue(response.headers['content-disposition'].startswith('attachment'))
        self.assertEqual(self.client.get('/api/exports/' + 'f' * 32 + '/file').status_code, 404)
        self.assertEqual(self.client.get('/api/exports/invalid/file').status_code, 404)
        output.unlink()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_restart_marks_incomplete_jobs_failed_but_preserves_success(self):
        snapshot = self.preview()
        complete = self.export(snapshot).json()
        self.client.app.state.jobs.update(complete['id'], status='succeeded')
        job = self.export(snapshot, filename='lan-xuat-moi').json()
        # A fresh manager emulates startup after a crash, reading persisted metadata.
        restored = JobManager(self.root)
        try:
            result = restored.read(job['id'])
            self.assertEqual(result['status'], 'failed')
            self.assertIn('khởi động lại', result['error'])
            self.assertEqual(restored.read(complete['id'])['status'], 'succeeded')
            self.assertNotEqual(restored.create(ExportRequest(snapshotId=job['snapshotId'], config=ExportConfig()))['id'], job['id'])
        finally:
            restored.close()



class VerificationTests(unittest.TestCase):
    def test_verifies_actual_duration_size_and_fps(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.mp4'; path.write_bytes(b'fixture')
            metadata = {'format': {'duration': '2'}, 'streams': [{'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1'}]}
            def verify():
                with patch('render_hyperframes.subprocess.run') as run:
                    run.return_value.stdout = json.dumps(metadata)
                    verify_video(path, 2, 30, 1920, 1080)
            verify()
            for field, value in [('width', 1280), ('avg_frame_rate', '24/1')]:
                saved = metadata['streams'][0][field]; metadata['streams'][0][field] = value
                with self.assertRaises(PreviewError): verify()
                metadata['streams'][0][field] = saved
            metadata['format']['duration'] = '3'
            with self.assertRaises(PreviewError): verify()
