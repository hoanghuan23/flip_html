"""Trạng thái trong Postgres, nhiều user và key riêng. Cần AGENT_TEST_DATABASE_URL trỏ tới database thử nghiệm.

Mỗi test dùng một schema riêng rồi xóa, AI là máy chủ giả trong tiến trình này.
"""
import base64
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient

from backend import database
from backend.app import create_app
from backend.state import PgState, job_state
from backend.users import current_user, worker_env

URL = os.environ.get('AGENT_TEST_DATABASE_URL', '')
TOKEN = 'dich-vu-' + '0' * 32
TOPIC = 'Mưa đá hình thành như thế nào?'


class FakeAI(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        prompt = request['prompt']
        if self.path == '/generate-image':
            from PIL import Image
            image = io.BytesIO()
            Image.new('RGB', tuple(request['size']), '#8065cb').save(image, format='PNG')
            body = json.dumps({'data': [{'b64_json': base64.b64encode(image.getvalue()).decode()}],
                               'provider': 'fixture-images', 'model': 'resolved-image',
                               'usage': {'input_tokens': 6, 'output_tokens': 10, 'cost': '0.01', 'currency': 'EUR'}}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
            return
        if prompt.startswith('You are a Vietnamese graphic style designer'):
            from backend.test_style_studio import DESIGN
            step, result = 'style', json.dumps({k: v for k, v in DESIGN.items() if k != 'name'})
        elif prompt.startswith('You extract reusable improvements'):
            step, result = 'skill', json.dumps({'message': 'Đã đọc dữ liệu chỉnh sửa.', 'items': []})
        else:
            step, result = 'text', json.dumps({'message': 'fixture'})
        self.calls.append((step, self.headers['x-api-key']))
        body = json.dumps({'success': True, 'result': result, 'provider': 'fixture-provider', 'model': 'resolved-text',
                           'usage': {'input_tokens': 12, 'output_tokens': 4, 'cached_input_tokens': 2,
                                     'cost': '0.0001', 'currency': 'USD'}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(URL, 'Cần AGENT_TEST_DATABASE_URL')
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.schema = 'video_test_' + uuid.uuid4().hex[:12]
        with psycopg.connect(URL, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        FakeAI.calls = []
        self.ai = ThreadingHTTPServer(('127.0.0.1', 0), FakeAI)
        threading.Thread(target=self.ai.serve_forever, daemon=True).start()
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name).resolve()
        self.environment = patch.dict(os.environ, {
            'AGENT_DATABASE_URL': f"{URL}{'&' if '?' in URL else '?'}options=-csearch_path%3D{self.schema}",
            'AGENT_SERVICE_TOKEN': TOKEN, 'AGENT_KEY_SECRET': 'ab' * 32,
            'CODEX_API_URL': f'http://127.0.0.1:{self.ai.server_port}/generate',
            'CODEX_API_TOKEN': 'key-cua-may-chu', 'CODEX_MODEL': 'model-may-chu'})
        self.environment.start()

    def tearDown(self):
        import psycopg
        database.close()
        self.environment.stop()
        self.ai.shutdown()
        self.ai.server_close()
        self.folder.cleanup()
        with psycopg.connect(URL, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def start(self):
        return TestClient(create_app(self.root, templates_root=self.root / 'templates'))

    @staticmethod
    def user(name):
        return {'X-Service-Token': TOKEN, 'X-User-Id': name}

    def save_key(self, client, name, key, **extra):
        response = client.post('/api/provider-configs', json={'model': 'model-' + name, 'apiKey': key, **extra}, headers=self.user(name))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    @staticmethod
    def rows(sql, *values):
        with database.pool().connection() as db:
            return db.execute(sql, values).fetchall()

    def test_job_links_restore_video_state_and_keep_attempt_history(self):
        from psycopg.errors import ForeignKeyViolation
        from psycopg.types.json import Json

        database.migrate()
        video, script, graphics, export, old_export = (uuid.uuid4() for _ in range(5))
        with database.pool().connection() as db:
            project = db.execute("INSERT INTO projects (user_id, scope, external_id) VALUES ('an', 'video', 'linked')"
                                 ' RETURNING id').fetchone()['id']
            state = {'id': video.hex, 'projectId': 'linked', 'status': 'failed',
                     'error': 'a\0b', 'extra': {'literal': r'\u0000'}}
            for job, kind, data in ((video, 'videos', state), (script, 'scripts', {}), (graphics, 'graphics', {}),
                                    (export, 'exports', {}), (old_export, 'exports', {})):
                db.execute("INSERT INTO jobs (id, project_id, user_id, kind, state, status, created_at, updated_at)"
                           " VALUES (%s,%s,'an',%s,%s,'failed',now(),now())", (job, project, kind, Json(data)))
            db.execute('UPDATE jobs SET script_job_id=%s, graphics_job_id=%s, export_job_id=%s WHERE id=%s',
                       (script, graphics, export, video))
            db.execute("INSERT INTO job_attempts (job_id, number, user_id, status, queued_at, finished_at)"
                       " VALUES (%s,1,'an','failed',now(),now()), (%s,2,'an','failed',now(),now()),"
                       " (%s,1,'an','failed',now(),now())", (video, video, old_export))
            db.execute("INSERT INTO job_events (job_id, seq, attempt, type, data) VALUES (%s,1,1,'status','{}'),"
                       " (%s,2,2,'status','{}'), (%s,1,1,'status','{}')", (video, video, old_export))
        attempts = self.rows('SELECT * FROM job_attempts ORDER BY job_id, number')
        events = self.rows('SELECT * FROM job_events ORDER BY job_id, seq')

        database.migrate()
        self.assertEqual(self.rows("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema()"
                                   " AND table_type = 'BASE TABLE'"), [{'count': 10}])
        self.assertEqual(self.rows('SELECT * FROM job_attempts ORDER BY job_id, number'), attempts)
        self.assertEqual(self.rows('SELECT * FROM job_events ORDER BY job_id, seq'), events)

        videos = PgState(self.root, 'videos', 'an')
        restored = videos.read(video.hex)
        self.assertEqual(restored, {**state, 'scriptJobId': script.hex, 'graphicsJobId': graphics.hex,
                                    'exportJobId': export.hex})
        self.assertIn(restored, videos.list('linked'))
        from backend.project_state import postgres_project_data
        with patch('backend.project_state.owner', return_value='an'):
            self.assertIn(restored, postgres_project_data(self.root, 'linked')[0]['jobs']['videos'])
        self.assertEqual(list(self.rows('SELECT state FROM jobs WHERE id=%s', video)[0]['state'].items()),
                         list(state.items()))

        other_project = self.rows("INSERT INTO projects (user_id, scope, external_id) VALUES ('an','video','other')"
                                  ' RETURNING id')[0]['id']
        self.rows('UPDATE jobs SET project_id=%s WHERE id=%s RETURNING id', other_project, old_export)
        with self.assertRaises(ForeignKeyViolation):
            videos.write(video.hex, {**restored, 'exportJobId': old_export.hex})
        self.assertEqual(videos.read(video.hex), restored)
        self.rows('DELETE FROM jobs WHERE id=%s RETURNING id', export)
        restored.pop('exportJobId')
        self.assertEqual(videos.read(video.hex), restored)
        self.assertEqual(self.rows('SELECT * FROM job_attempts ORDER BY job_id, number'), attempts)

    def test_requests_need_service_token_and_user(self):
        with self.start() as client:
            self.assertEqual(client.get('/api/health').json()['storage'], 'postgres')
            self.assertEqual(client.get('/api/projects').status_code, 401)
            self.assertEqual(client.get('/api/projects', headers={'X-Service-Token': 'sai', 'X-User-Id': 'an'}).status_code, 401)
            self.assertEqual(client.get('/api/projects', headers={'X-Service-Token': TOKEN}).status_code, 400)
            self.assertEqual(client.get('/api/projects', headers=self.user('../an')).status_code, 400)
            self.assertEqual(client.get('/api/projects', headers=self.user('an')).json(), {'projects': []})

    def test_previous_migration_ledger_preserves_current_results_and_media(self):
        from psycopg.types.json import Json
        from backend.state import postgres_preview, published_artifact, screenplay_bytes, selected_version

        database.migrate()
        script, preview, edited, export, assets, style, analysis = (uuid.uuid4() for _ in range(7))
        project = self.rows("INSERT INTO projects (user_id, scope, external_id) VALUES ('an','video','versions')"
                            " RETURNING id")[0]['id']
        with database.pool().connection() as db:
            db.execute('DELETE FROM agent_migrations')
            for name, checksum in database.PREVIOUS_VIDEO_MIGRATIONS.items():
                db.execute('INSERT INTO agent_migrations (name, sha256) VALUES (%s, %s)', (name, checksum))
            for job, kind in ((script, 'scripts'), (preview, 'graphics'), (edited, 'phase_edits'),
                              (export, 'exports'), (style, 'style_drafts')):
                db.execute("INSERT INTO jobs (id,project_id,user_id,kind,state,status,created_at,updated_at)"
                           " VALUES (%s,%s,'an',%s,'{}','completed',now(),now())", (job, project, kind))
            for key, step, part, job, current in (
                (script, 'script', '', script, True),
                (analysis, 'analysis', 'research', script, False),
                (preview, 'preview', '', preview, False),
                (edited, 'preview', '', edited, True),
                (assets, 'assets', '', preview, True),
                (export, 'export', '', export, True),
                (style, 'style', style.hex, style, True),
            ):
                db.execute('INSERT INTO versions (id,project_id,step_key,part_key,job_id,data,is_current,selected_at,approved_at)'
                           " VALUES (%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END,CASE WHEN %s='assets' THEN now() END)",
                           (key, project, step, part, job, Json({'id': key.hex, 'text': 'a\0b'}), current, current, step))
            for key, path, mime, size in (
                (preview, f'previews/{preview.hex}', 'text/html', None),
                (edited, f'previews/{edited.hex}', 'text/html', None),
                (export, f'exports/{export.hex}/video.mp4', 'video/mp4', 5),
                (style, f'style_drafts/{style.hex}/preview.png', 'image/png', 5),
            ):
                db.execute('UPDATE versions SET storage_key=%s,mime=%s,bytes=%s,sha256=%s WHERE id=%s',
                           (path, mime, size, 'a' * 64 if size else None, key))
        versions = self.rows('SELECT * FROM versions ORDER BY id')
        ledger = self.rows('SELECT * FROM agent_migrations ORDER BY name')
        database.migrate()
        database.migrate()
        self.assertEqual(self.rows('SELECT * FROM versions ORDER BY id'), versions)
        self.assertEqual(self.rows('SELECT * FROM agent_migrations ORDER BY name'), ledger)
        for key in (preview, edited):
            directory = self.root / 'previews' / key.hex
            directory.mkdir(parents=True)
            (directory / 'snapshot.json').write_text('{}', encoding='utf-8')
        with patch('backend.state.owner', return_value='an'):
            self.assertEqual(selected_version(self.root, 'versions', 'preview')['id'], edited)
            self.assertEqual(postgres_preview(self.root, preview.hex)[1]['id'], preview.hex)
            self.assertEqual(json.loads(screenplay_bytes(self.root, script.hex))['text'], 'a\0b')
            self.assertEqual(published_artifact(self.root, export.hex, 'mp4'),
                             self.root / 'exports' / export.hex / 'video.mp4')
        with patch('backend.state.owner', return_value='binh'):
            self.assertIsNone(published_artifact(self.root, export.hex, 'mp4'))

    def test_incomplete_previous_migration_ledger_requires_upgrade(self):
        database.migrate()
        with database.pool().connection() as db:
            db.execute('DELETE FROM agent_migrations')
            name, checksum = next(iter(database.PREVIOUS_VIDEO_MIGRATIONS.items()))
            db.execute('INSERT INTO agent_migrations (name, sha256) VALUES (%s, %s)', (name, checksum))
        with self.assertRaisesRegex(RuntimeError, 'Ledger migration video cũ chưa đầy đủ'):
            database.migrate()

    def test_second_server_on_same_database_is_refused(self):
        with self.start():
            with self.assertRaisesRegex(RuntimeError, 'máy chủ video khác'):
                with database.SingleServer():
                    pass

    def test_worker_environment_has_no_platform_secrets(self):
        with self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            token = current_user.set('an')
            try:
                client.app.state.scripts
            finally:
                current_user.reset(token)
            storage = next((self.root / 'users').iterdir())
            plain, owned = worker_env(job_state(storage, 'exports')), worker_env(user='an', agent='video')
            for env in (plain, owned):
                self.assertFalse(env['AGENT_DATABASE_URL'] or env['AGENT_SERVICE_TOKEN'] or env['AGENT_KEY_SECRET'])
            self.assertEqual((plain['CODEX_API_TOKEN'], owned['CODEX_API_TOKEN']), ('', 'key-cua-an-1111'))
            self.assertEqual(Path(plain['VIDEO_TEMPLATES_DIR']), storage / 'templates')

    def test_old_jobs_previews_and_uploads_are_not_imported(self):
        key = uuid.uuid4().hex
        for parent, name in (('scripts', 'job.json'), ('previews', 'snapshot.json'), ('exports', 'job.json'),
                             ('character_kit_requests', 'job.json')):
            path = self.root / parent / key / name
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'id': key, 'projectId': 'cu', 'status': 'running', 'phases': []}))
        video = self.root / 'exports' / key / 'video.mp4'
        video.write_bytes(b'old media')
        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': ''}):
            for _ in range(2):
                with self.start() as client:
                    self.assertEqual(client.get('/api/projects').json(), {'projects': []})
                    self.assertEqual(client.get('/api/previews/' + key).status_code, 404)
                    self.assertEqual(client.get('/api/exports/' + key + '/file').status_code, 404)
                    self.assertEqual(self.rows('SELECT id FROM jobs'), [])
        self.assertEqual(video.read_bytes(), b'old media')
        self.assertTrue((self.root / 'scripts' / key / 'job.json').is_file())

    def test_character_turn_persists_and_recovers_without_chat_files(self):
        from PIL import Image
        from backend.character_kit_studio import CharacterKitStudio
        from token_usage import track_request
        image = io.BytesIO()
        Image.new('RGB', (48, 48), '#55aaff').save(image, format='PNG')
        upload = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode()

        def reply(root, request, *, emit):
            emit('Đang thử tạo.')
            with track_request(requested_model='preset-alias', operation='image') as observe:
                observe({'provider': 'fixture', 'model': 'preset-model', 'usage': {'input_tokens': 8}})
            return {'operation': 'reply', 'message': 'Đã nhận yêu cầu.'}

        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': ''}):
            with self.start() as client:
                manager = client.app.state.character_kits
                self.assertIsInstance(manager, CharacterKitStudio)
                manager.chat_runner = reply
                result = client.post('/api/styles/shared/kit-references', json={'filename': 'kit.png', 'dataUrl': upload})
                self.assertEqual(result.status_code, 201, result.text)
                kit = result.json()['id']
                url = '/api/styles/shared/kits/' + kit
                response = client.post(url + '/chat', json={'text': 'Nhân vật đứng.'})
                self.assertIn(response.status_code, (200, 202), response.text)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    data = client.get(url).json()
                    if data['status'] not in ('queued', 'running'):
                        break
                    time.sleep(.05)
                self.assertEqual(data['chat'][-1]['text'], 'Đã nhận yêu cầu.')
                self.assertEqual(self.rows("SELECT status FROM job_attempts WHERE job_id IN"
                                           " (SELECT id FROM jobs WHERE kind='character_kits')"), [{'status': 'completed'}])
                self.assertEqual(self.rows("SELECT model FROM usage_calls WHERE model='preset-model'"), [{'model': 'preset-model'}])
                self.assertFalse(list(self.root.glob('character_kit_requests/*/chat.json')))
            with self.start() as client:
                self.assertEqual(client.get(url).json()['chat'], data['chat'])

    @unittest.skipUnless(os.getenv('AGENT_TEST_REAL_RENDER') == '1', 'Cần công cụ render và AGENT_TEST_REAL_RENDER=1')
    def test_state_keeps_key_order_and_odd_text(self):
        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': ''}), self.start():
            state, key = job_state(self.root, 'exports'), uuid.uuid4().hex
            self.assertIsInstance(state, PgState)
            data = {'status': 'failed', 'id': key, 'zeta': 1, 'alpha': {'b': 1, 'a': 2}, 'snapshotId': 's', 'error': 'lỗi \0 lạ'}
            state.write(key, data)
            self.assertEqual(json.dumps(state.read(key)), json.dumps(data))


if __name__ == '__main__':
    unittest.main()
