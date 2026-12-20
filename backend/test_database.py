"""Trạng thái trong Postgres, nhiều user và key riêng. Cần AGENT_TEST_DATABASE_URL trỏ tới database thử nghiệm.

Mỗi test dùng một schema riêng rồi xóa, AI là máy chủ giả trong tiến trình này.
"""
import asyncio
import base64
import io
import subprocess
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
from backend.test_analysis import classification, generated, research
from backend.users import current_user, worker_env
import plant_kurzge as planner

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
        elif request['model'] == 'model-render':
            from backend.test_motion_canvas import CODE, short_script
            if prompt.startswith('Đánh giá nội dung'):
                step, result = 'classify', json.dumps({'valid': True, 'reason': '', 'topic': 'Mây'})
            elif prompt.startswith('Create ONE complete Motion Canvas'):
                step, result = 'animation', json.dumps({'code': CODE})
            else:
                step, script = 'script', short_script()
                script['phases'][0]['voiceover'] = 'Mây trắng.'
                result = json.dumps(script)
        elif prompt.startswith('Đánh giá nội dung'):
            step, result = 'classify', classification('topic')
        elif prompt.startswith(planner.RESEARCH_PROMPT):
            step, result = 'research', research()
        else:
            step, result = 'script', json.dumps(generated('topic', TOPIC), ensure_ascii=False)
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

    def script(self, client, name, project='du-an', content=TOPIC):
        job = client.post('/api/scripts', json={'projectId': project, 'content': content}, headers=self.user(name)).json()
        deadline = time.monotonic() + 30
        while job['status'] in ('queued', 'running') and time.monotonic() < deadline:
            time.sleep(.05)
            job = client.get('/api/scripts/' + job['id'], headers=self.user(name)).json()
        return job

    @staticmethod
    def rows(sql, *values):
        with database.pool().connection() as db:
            return db.execute(sql, values).fetchall()

    def test_job_link_migration_preserves_history_and_restores_video_state(self):
        from psycopg.errors import ForeignKeyViolation, RaiseException
        from psycopg.types.json import Json
        initial = database.migration_files()[:1]
        with patch.object(database, 'migration_files', return_value=initial):
            database.migrate()
        video, script, graphics, export, old_export, missing = (uuid.uuid4() for _ in range(6))
        with database.pool().connection() as db:
            project = db.execute("INSERT INTO projects (user_id, scope, external_id) VALUES ('an', 'video', 'linked')"
                                 ' RETURNING id').fetchone()['id']
            state = {'id': video.hex, 'projectId': 'linked', 'status': 'failed', 'scriptJobId': script.hex,
                     'exportJobId': export.hex, 'error': 'a\0b', 'extra': {'literal': r'\u0000'}}
            for job, kind, data in ((video, 'videos', state), (script, 'scripts', {}), (graphics, 'graphics', {}),
                                    (export, 'exports', {}), (old_export, 'exports', {}), (missing, 'videos',
                                     {'id': missing.hex, 'exportJobId': uuid.uuid4().hex})):
                db.execute("INSERT INTO jobs (id, project_id, user_id, kind, state, status, created_at, updated_at)"
                           " VALUES (%s,%s,'an',%s,%s,'failed',now(),now())", (job, project, kind, Json(data)))
            db.execute("INSERT INTO job_links VALUES (%s,%s,%s,'script'), (%s,%s,%s,'graphics'), (%s,%s,%s,'export')",
                       (project, video, script, project, video, graphics, project, video, old_export))
            db.execute("INSERT INTO job_attempts (job_id, number, user_id, status, queued_at, finished_at)"
                       " VALUES (%s,1,'an','failed',now(),now()), (%s,2,'an','failed',now(),now()),"
                       " (%s,1,'an','failed',now(),now())", (video, video, old_export))
            db.execute("INSERT INTO job_events (job_id, seq, attempt, type, data) VALUES (%s,1,1,'status','{}'),"
                       " (%s,2,2,'status','{}'), (%s,1,1,'status','{}')", (video, video, old_export))
        attempts = self.rows('SELECT * FROM job_attempts ORDER BY job_id, number')
        events = self.rows('SELECT * FROM job_events ORDER BY job_id, seq')

        with self.assertRaisesRegex(RaiseException, 'conflicting job_links'):
            database.migrate()
        self.assertEqual(len(self.rows('SELECT * FROM job_links')), 3)
        self.rows("DELETE FROM job_links WHERE role = 'export' RETURNING role")
        database.migrate()
        database.migrate()
        self.assertEqual(self.rows("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema()"
                                   " AND table_type = 'BASE TABLE'"), [{'count': 10}])
        self.assertEqual(self.rows('SELECT * FROM job_attempts ORDER BY job_id, number'), attempts)
        self.assertEqual(self.rows('SELECT * FROM job_events ORDER BY job_id, seq'), events)

        videos = PgState(self.root, 'videos', 'an')
        restored = videos.read(video.hex)
        self.assertEqual(restored, {**state, 'graphicsJobId': graphics.hex})
        self.assertEqual(videos.read(missing.hex), {'id': missing.hex})
        self.assertIn(restored, videos.list('linked'))
        from backend.project_state import postgres_project_data
        with patch('backend.project_state.owner', return_value='an'):
            self.assertIn(restored, postgres_project_data(self.root, 'linked')[0]['jobs']['videos'])
        expected_state = {key: value for key, value in state.items() if key not in ('scriptJobId', 'exportJobId')}
        self.assertEqual(list(self.rows('SELECT state FROM jobs WHERE id=%s', video)[0]['state'].items()),
                         list(expected_state.items()))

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

    def test_simplify_versions_migration_preserves_current_results_and_media(self):
        from psycopg.types.json import Json
        from backend.state import postgres_preview, published_artifact, screenplay_bytes, selected_version

        with patch.object(database, 'migration_files', return_value=database.migration_files()[:2]):
            database.migrate()
        script, preview, edited, export, assets, scene, style, analysis = (uuid.uuid4() for _ in range(8))
        project = self.rows("INSERT INTO projects (user_id, scope, external_id) VALUES ('an','video','versions')"
                            " RETURNING id")[0]['id']
        with database.pool().connection() as db:
            for job, kind in ((script, 'scripts'), (preview, 'graphics'), (edited, 'phase_edits'),
                              (export, 'exports'), (style, 'style_drafts')):
                db.execute("INSERT INTO jobs (id,project_id,user_id,kind,state,status,created_at,updated_at)"
                           " VALUES (%s,%s,'an',%s,'{}','completed',now(),now())", (job, project, kind))
            for key, step, part, number, parent, job in (
                (script, 'script', '', 1, None, script),
                (analysis, 'analysis', 'research', 1, None, script),
                (preview, 'preview', '', 1, None, preview),
                (edited, 'preview', '', 2, preview, edited),
                (assets, 'assets', '', 1, None, preview),
                (scene, 'scene', '1', 1, None, preview),
                (export, 'export', '', 1, None, export),
                (style, 'style', style.hex, 1, None, style),
            ):
                db.execute('INSERT INTO versions (id,project_id,step_key,part_key,number,parent_id,job_id,data)'
                           ' VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                           (key, project, step, part, number, parent, job, Json({'id': key.hex, 'text': 'a\0b'})))
            for key, step, part in ((script, 'script', ''), (edited, 'preview', ''), (assets, 'assets', ''),
                                    (scene, 'scene', '1'), (export, 'export', ''), (style, 'style', style.hex)):
                db.execute('INSERT INTO selections (project_id,step_key,part_key,version_id,approved_at)'
                           " VALUES (%s,%s,%s,%s,CASE WHEN %s='assets' THEN now() END)",
                           (project, step, part, key, step))
            db.execute('INSERT INTO version_inputs VALUES (%s,%s,%s),(%s,%s,%s),(%s,%s,%s)',
                       (project, script, analysis, project, preview, scene, project, export, preview))
            for key, role, path, mime, size in (
                (preview, 'preview_bundle', f'previews/{preview.hex}', 'text/html', None),
                (edited, 'preview_bundle', f'previews/{edited.hex}', 'text/html', None),
                (export, 'mp4', f'exports/{export.hex}/video.mp4', 'video/mp4', 5),
                (style, 'style_preview', f'style_drafts/{style.hex}/preview.png', 'image/png', 5),
            ):
                db.execute('INSERT INTO artifacts VALUES (%s,%s,%s,%s,%s,%s)',
                           (key, role, path, mime, size, 'a' * 64 if size else None))
        old_versions = self.rows("SELECT id, data FROM versions WHERE step_key<>'scene' ORDER BY id")
        old_selection = self.rows("SELECT version_id AS id, approved_at, updated_at AS selected_at FROM selections"
                                  " WHERE step_key<>'scene' ORDER BY version_id")
        old_artifacts = self.rows('SELECT version_id AS id, storage_key,mime,bytes,sha256 FROM artifacts ORDER BY version_id')
        database.migrate()
        database.migrate()
        self.assertEqual(self.rows('SELECT id,data FROM versions ORDER BY id'), old_versions)
        self.assertEqual(self.rows('SELECT id,approved_at,selected_at FROM versions WHERE is_current ORDER BY id'), old_selection)
        self.assertEqual(self.rows('SELECT id,storage_key,mime,bytes,sha256 FROM versions'
                                   ' WHERE storage_key IS NOT NULL ORDER BY id'), old_artifacts)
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

    def test_animation_edit_selects_script_assets_and_preview_in_one_transaction(self):
        from backend.state import PgState, selected_version
        from backend.jobs import now
        from backend.test_motion_canvas import short_script

        database.migrate()
        keys = [uuid.uuid4().hex for _ in range(4)]
        base_script, base_preview, edited_script, edit_id = keys
        for root, key, filename in (('scripts', base_script, 'kich_ban.json'), ('scripts', edited_script, 'kich_ban.json'),
                                    ('previews', base_preview, 'snapshot.json'), ('previews', edit_id, 'snapshot.json')):
            directory = self.root / root / key
            directory.mkdir(parents=True)
            (directory / filename).write_text(json.dumps(short_script()), encoding='utf-8')
            if root == 'previews':
                (directory / 'index.html').write_text('<html></html>', encoding='utf-8')
                (directory / 'kich_ban.json').write_text(json.dumps(short_script()), encoding='utf-8')
        (self.root / 'previews' / edit_id / 'png_assets.json').write_text('{"assets":[{"id":"CLOUD"}]}', encoding='utf-8')
        def job(key, **fields):
            return {'id': key, 'projectId': 'animation-edit', 'createdAt': now(), 'updatedAt': now(),
                    'status': 'succeeded', 'stage': 'completed', **fields}
        def snapshot(key, script_id):
            return {'id': key, 'projectId': 'animation-edit', 'scriptId': script_id, 'complete': True}

        scripts = PgState(self.root, 'scripts', 'an')
        graphics = PgState(self.root, 'graphics', 'an')
        edits = PgState(self.root, 'animation_edits', 'an')
        scripts.write(base_script, job(base_script))
        graphics.write(base_preview, job(base_preview, result=snapshot(base_preview, base_script)))
        edits.write(edit_id, job(edit_id, status='running', stage='saving'))
        edited = job(edit_id, baseSnapshotId=base_preview, baseScriptId=base_script, instruction='Sửa đám mây',
                     snapshot=snapshot(edit_id, edited_script), scriptJob=job(edited_script, baseScriptId=base_script))
        with patch.object(edits, 'publish_snapshot', side_effect=ValueError('fixture failure')):
            with self.assertRaisesRegex(ValueError, 'fixture failure'):
                edits.write(edit_id, edited)
        with patch('backend.state.owner', return_value='an'):
            self.assertEqual(selected_version(self.root, 'animation-edit', 'script')['id'].hex, base_script)
            self.assertEqual(selected_version(self.root, 'animation-edit', 'preview')['id'].hex, base_preview)
            self.assertEqual(edits.read(edit_id)['status'], 'running')
            with self.assertRaises(FileNotFoundError):
                scripts.read(edited_script)
            edits.write(edit_id, edited)
            self.assertEqual(selected_version(self.root, 'animation-edit', 'script')['id'].hex, edited_script)
            self.assertEqual(selected_version(self.root, 'animation-edit', 'preview')['id'].hex, edit_id)
            self.assertEqual(selected_version(self.root, 'animation-edit', 'assets')['job_id'].hex, edit_id)

    def test_each_user_runs_with_own_key_and_sees_only_own_data(self):
        with self.start() as client:
            shown = self.save_key(client, 'an', 'key-cua-an-1111')
            self.assertEqual(shown['keyLast4'], '1111')
            self.assertNotIn('key-cua-an', json.dumps(shown))
            self.save_key(client, 'binh', 'key-cua-binh-2222')
            first, second = self.script(client, 'an'), self.script(client, 'binh')
            self.assertEqual([first['status'], second['status']], ['succeeded'] * 2, (first, second))
            self.assertEqual([key for _, key in FakeAI.calls], ['key-cua-an-1111'] * 3 + ['key-cua-binh-2222'] * 3)

            self.assertEqual(client.get('/api/scripts/' + first['id'], headers=self.user('binh')).status_code, 404)
            for name, job in (('an', first), ('binh', second)):
                projects = client.get('/api/projects', headers=self.user(name)).json()['projects']
                self.assertEqual([project['scriptId'] for project in projects], [job['id']])
                state = client.get('/api/projects/du-an/state', headers=self.user(name)).json()
                self.assertEqual(state['script']['id'], job['id'])
            self.assertEqual(client.delete('/api/provider-configs/' + shown['id'], headers=self.user('binh')).status_code, 404)

            self.assertEqual(client.get('/api/projects', headers=self.user('new-user')).json(), {'projects': []})
            sealed = self.rows('SELECT key_sealed FROM provider_configs')
            self.assertFalse(any(b'key-cua' in bytes(row['key_sealed']) for row in sealed))
            used = self.rows('SELECT DISTINCT a.user_id,u.requested_model,u.model,u.provider,c.user_id AS owner'
                             ' FROM job_attempts a JOIN provider_configs c ON c.id=a.provider_config_id'
                             ' JOIN usage_calls u ON (u.job_id,u.attempt)=(a.job_id,a.number) ORDER BY a.user_id')
            self.assertEqual([(r['user_id'], r['requested_model'], r['model'], r['provider'], r['owner']) for r in used],
                             [('an', 'model-an', 'resolved-text', 'fixture-provider', 'an'),
                              ('binh', 'model-binh', 'resolved-text', 'fixture-provider', 'binh')])

    def test_missing_or_deleted_key_never_falls_back_to_another_key(self):
        with self.start() as client:
            job = self.script(client, 'an')
            self.assertEqual(job['status'], 'failed')
            self.assertIn('chưa cấu hình provider', job['error'])
            saved = self.save_key(client, 'an', 'key-cua-an-1111')
            self.assertEqual(client.delete('/api/provider-configs/' + saved['id'], headers=self.user('an')).status_code, 204)
            self.assertEqual(self.script(client, 'an')['status'], 'failed')
            self.assertEqual(self.rows('SELECT key_sealed FROM provider_configs')[0]['key_sealed'], None)
            self.assertEqual(FakeAI.calls, [])

    def test_new_default_key_replaces_old_default_and_unknown_endpoint_is_refused(self):
        with self.start() as client:
            self.save_key(client, 'an', 'key-cu-00001111')
            self.save_key(client, 'an', 'key-moi-00002222')
            self.save_key(client, 'an', 'key-phu-00003333', isDefault=False)
            self.script(client, 'an')
            self.assertEqual({key for _, key in FakeAI.calls}, {'key-moi-00002222'}, 'Key không mặc định không tự được dùng')
            self.save_key(client, 'an', 'key-video-0004444', agentId='video')
            self.assertEqual(worker_env(user='an', agent='video')['CODEX_API_TOKEN'], 'key-video-0004444')
            self.assertEqual(worker_env(user='an', agent='character')['CODEX_API_TOKEN'], 'key-moi-00002222',
                             'Agent chưa có key riêng dùng key chung')
            self.assertEqual(self.save_key(client, 'an', 'key-video-0005555', agentId='video')['agentId'], 'video')
            self.assertEqual(len(self.rows("SELECT id FROM provider_configs WHERE is_default AND user_id = 'an'")), 2)
            response = client.post('/api/provider-configs', headers=self.user('an'), json={
                'model': 'm', 'apiKey': 'key-00000000', 'agentId': 'khong-co'})
            self.assertEqual(response.status_code, 422)
            response = client.post('/api/provider-configs', headers=self.user('an'), json={
                'model': 'm', 'apiKey': 'key-00000000', 'endpointId': 'http://xau.example'})
            self.assertEqual(response.status_code, 422)

    def test_analysis_json_is_reused_and_every_result_is_saved(self):
        with self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            first = self.script(client, 'an')
            self.assertEqual([step for step, _ in FakeAI.calls], ['classify', 'research', 'script'])
            second = self.script(client, 'an')
            self.assertEqual(second['status'], 'succeeded', second)
            self.assertEqual([step for step, _ in FakeAI.calls][3:], ['script'], 'Không được phân loại và nghiên cứu lại')
            third = self.script(client, 'an', content='Vì sao trời có gió?')
            self.assertEqual([step for step, _ in FakeAI.calls][4:], ['classify', 'research', 'script'])

            versions = self.rows("SELECT id, data, is_current FROM versions WHERE step_key = 'script' ORDER BY created_at, id")
            self.assertEqual([row['id'].hex for row in versions], [first['id'], second['id'], third['id']])
            self.assertEqual([row['is_current'] for row in versions], [False, False, True])
            self.assertIn('assets', versions[0]['data'], 'Lưu JSON đầy đủ, không phải bản rút gọn cho giao diện')
            cache = self.rows("SELECT part_key, input_hash FROM versions WHERE step_key='analysis' ORDER BY part_key")
            self.assertEqual([row['part_key'] for row in cache], ['classify', 'classify', 'research', 'research'])
            self.assertTrue(all(row['input_hash'] for row in cache))
            self.assertEqual(self.rows('SELECT m.content FROM messages m JOIN jobs j ON j.id=m.job_id ORDER BY j.created_at,m.position')[0]['content'], TOPIC)
            stages = [row['data']['stage'] for row in self.rows('SELECT data FROM job_events WHERE job_id = %s ORDER BY seq', versions[0]['id'])]
            self.assertEqual((stages[0], stages[-1]), ('queued', 'completed'))
            self.assertFalse(list((self.root / 'users').glob('*/scripts/*/job.json')))

    def test_restart_keeps_results_and_fails_interrupted_jobs(self):
        with self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            done = self.script(client, 'an')
        # Ghi sau khi máy chủ đã tắt, như khi mất điện giữa chừng.
        storage = next((self.root / 'users').iterdir())
        stuck = uuid.uuid4().hex
        (storage / 'scripts' / stuck).mkdir()
        job_state(storage, 'scripts').write(stuck, {'id': stuck, 'projectId': 'khac', 'status': 'running', 'stage': 'generating',
                                                    'createdAt': '2026-12-17T00:00:00+00:00', 'error': None})
        with self.start() as client:
            self.assertEqual(self.rows('SELECT status FROM jobs WHERE id = %s', uuid.UUID(stuck))[0]['status'], 'interrupted')
            self.assertEqual(client.get('/api/scripts/' + done['id'], headers=self.user('an')).json()['result'], done['result'])
            self.assertIn('khởi động lại', client.get('/api/scripts/' + stuck, headers=self.user('an')).json()['error'])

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

    def test_other_endpoint_never_sends_key_to_default_image_server(self):
        with patch.dict(os.environ, {'VIDEO_AI_ENDPOINTS': 'noi-bo=http://127.0.0.1:9/generate',
                                     'IMAGE_API_BASE_URL': 'http://anh-mac-dinh/generate-image', 'IMAGE_MODEL': 'anh'}), self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            self.assertEqual(worker_env(user='an', agent='video')['IMAGE_API_BASE_URL'], 'http://anh-mac-dinh/generate-image')
            self.save_key(client, 'an', 'key-noi-bo-2222', endpointId='noi-bo')
            env = worker_env(user='an', agent='video')
            self.assertEqual((env['CODEX_API_URL'], env['CODEX_API_TOKEN']), ('http://127.0.0.1:9/generate', 'key-noi-bo-2222'))
            self.assertFalse(env['IMAGE_API_BASE_URL'] or env['CODEX_IMAGE_API_URL'] or env['IMAGE_MODEL'])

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

    def test_usage_calls_preserve_unknowns_costs_and_replays(self):
        with self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            job = self.script(client, 'an')
            storage = next((self.root / 'users').iterdir())
            state = job_state(storage, 'scripts')
            call = {'id': uuid.uuid4().hex, 'stage': 'script', 'operation': 'image', 'phase': '1',
                    'provider': 'images', 'model': 'actual-image', 'requested_model': 'image-alias',
                    'outcome': 'failed', 'cost': '0.02', 'currency': 'EUR'}
            state.save_call(job['id'], call)
            state.save_call(job['id'], call)
            rows = self.rows("SELECT model, count(*) AS count, sum(cost) AS cost, sum(input_tokens) AS tokens"
                             " FROM usage_calls GROUP BY model ORDER BY model")
            self.assertEqual([(row['model'], row['count'], row['tokens']) for row in rows],
                             [('actual-image', 1, None), ('resolved-text', 3, 36)])
            self.assertEqual({row['currency'] for row in self.rows('SELECT currency FROM token_usage')}, {'USD', 'EUR'})

    def test_style_chat_and_image_usage_persist_under_distinct_models(self):
        image_url = f'http://127.0.0.1:{self.ai.server_port}/generate-image'
        headers = self.user('style')
        with patch.dict(os.environ, {'IMAGE_API_BASE_URL': image_url, 'IMAGE_MODEL': 'image-alias', 'IMAGE_API_KEY': ''}):
            with self.start() as client:
                self.save_key(client, 'style', 'key-cua-style')
                draft = client.post('/api/style-drafts', headers=headers, json={
                    'projectId': 'style-proj', 'categoryId': 'all_styles'}).json()
                url = '/api/style-drafts/' + draft['id']
                response = client.post(url + '/messages', headers=headers, json={
                    'revision': 0, 'text': 'Tạo nét màu tím.'})
                self.assertEqual(response.status_code, 202, response.text)
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    draft = client.get(url, headers=headers).json()
                    if draft['status'] not in ('queued', 'running'):
                        break
                    time.sleep(.05)
                self.assertEqual(draft['status'], 'succeeded', draft)
                self.assertGreater(len(draft['messages']), 2)
                self.assertEqual(client.get(draft['preview']['imageUrl'], headers=headers).status_code, 200)
                models = self.rows('SELECT requested_model,model,currency,cached_tokens FROM usage_calls ORDER BY model')
                self.assertEqual([(r['requested_model'], r['model'], r['currency'], r['cached_tokens']) for r in models],
                                 [('image-alias', 'resolved-image', 'EUR', None), ('model-style', 'resolved-text', 'USD', 2)])
                self.assertEqual(self.rows("SELECT step_key FROM versions WHERE is_current"), [{'step_key': 'style'}])
            with self.start() as client:
                self.assertEqual(client.get(url, headers=headers).json()['messages'], draft['messages'])

    def test_waiting_graphics_and_approval_keep_the_same_attempt(self):
        headers = self.user('an')
        with self.start() as client:
            self.save_key(client, 'an', 'key-cua-an-1111')
            script = self.script(client, 'an')
            storage = next((self.root / 'users').iterdir())
            state = job_state(storage, 'graphics')
            graphics = uuid.uuid4().hex
            output = storage / 'previews' / graphics
            output.mkdir(parents=True)
            (output / 'asset_previews.json').write_text(json.dumps({'assets': [{'id': 'cloud'}]}))
            state.write(graphics, {'id': graphics, 'projectId': 'du-an', 'workflow': 'assets-v1',
                                   'status': 'queued', 'config': {'scriptId': script['id']}})
            waiting = state.read(graphics)
            state.write(graphics, {**waiting, 'status': 'awaiting_confirmation'})
        with self.start() as client:
            url = '/api/graphics/' + graphics
            self.assertEqual(client.get(url, headers=headers).json()['status'], 'awaiting_confirmation')
            with patch('backend.graphics.load_stills', return_value=[]), patch('backend.graphics.GraphicsJobManager.submit_job'):
                confirmed = client.post(url + '/confirm', headers=headers)
            self.assertEqual(confirmed.status_code, 202, confirmed.text)
            self.assertTrue(confirmed.json()['confirmed'])
            attempts = self.rows('SELECT number,status,finished_at FROM job_attempts WHERE job_id=%s', uuid.UUID(graphics))
            self.assertEqual(attempts, [{'number': 1, 'status': 'queued', 'finished_at': None}])
            self.assertTrue(self.rows("SELECT approved_at FROM versions WHERE step_key='assets' AND is_current")[0]['approved_at'])

            from backend.project_events import ProjectEventBroker, stream_project_states

            async def first_event():
                stream = stream_project_states(storage, ProjectEventBroker(), 'du-an')
                try:
                    return await anext(stream)
                finally:
                    await stream.aclose()

            event = asyncio.run(first_event())
            self.assertIn('event: state', event)
            self.assertIn(graphics, event)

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
    def test_real_video_render_and_restart(self):
        # Use a short deterministic waveform so the real audio path and mux run
        # without downloading a speech model or contacting a production service.
        stub = self.root / 'python-fixture'
        stub.mkdir()
        (stub / 'vieneu.py').write_text(
            "import array, wave\n"
            "class Vieneu:\n"
            "    def infer(self, text, voice): return text\n"
            "    def save(self, samples, path):\n"
            "        with wave.open(path, 'wb') as stream:\n"
            "            stream.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))\n"
            "            stream.writeframes(array.array('h', [1000, -1000] * 10000).tobytes())\n")
        pythonpath = os.pathsep.join(filter(None, (str(stub), os.getenv('PYTHONPATH'))))
        headers = self.user('render')

        def poll(client, url, expected='succeeded'):
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                response = client.get(url, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                job = response.json()
                if job['status'] not in ('queued', 'running'):
                    self.assertEqual(job['status'], expected, job.get('error'))
                    return job
                time.sleep(.1)
            self.fail(f'Timed out at {url}')

        with patch.dict(os.environ, {'PYTHONPATH': pythonpath}):
            with self.start() as client:
                self.save_key(client, 'render', 'fixture-only-key')
                from backend.test_style_studio import png
                encoded = 'data:image/png;base64,' + base64.b64encode(png()).decode()
                uploaded = client.post('/api/images', headers=headers, json={
                    'projectId': 'real-render', 'number': 1, 'kind': 'reference', 'filename': 'tham-khao.png',
                    'dataUrl': encoded})
                self.assertEqual(uploaded.status_code, 201, uploaded.text)
                payload = {
                    'projectId': 'real-render', 'content': 'Mây trắng chuyển động trên trời.',
                    'styleId': 'data-visualization', 'categoryId': 'all_styles',
                    'images': [{'number': 1, 'kind': 'reference', 'imageId': uploaded.json()['id']}]}
                from backend.jobs import JobManager

                def fail_export(manager, job_id):
                    manager.update(job_id, status='failed', error='Lỗi xuất MP4 thử nghiệm.')

                with patch.object(JobManager, 'render', fail_export):
                    response = client.post('/api/videos', headers=headers, json=payload)
                    self.assertEqual(response.status_code, 202, response.text)
                    url = '/api/videos/' + response.json()['id']
                    failed = poll(client, url, 'failed')
                self.assertEqual(failed['export']['status'], 'failed')

                response = client.post('/api/videos', headers=headers, json=payload)
                self.assertEqual(response.status_code, 202, response.text)
                self.assertEqual(response.json()['id'], failed['id'])
                job = poll(client, url)
                self.assertEqual(job['scriptJobId'], failed['scriptJobId'])
                self.assertEqual(job['graphicsJobId'], failed['graphicsJobId'])
                self.assertNotEqual(job['exportJobId'], failed['exportJobId'])
                self.assertEqual(client.get('/api/exports/' + failed['exportJobId'], headers=headers).json()['status'], 'failed')
                video_id = uuid.UUID(job['id'])
                self.assertEqual(self.rows('SELECT number,status FROM job_attempts WHERE job_id=%s ORDER BY number', video_id),
                                 [{'number': 1, 'status': 'failed'}, {'number': 2, 'status': 'completed'}])
                self.assertEqual(self.rows('SELECT DISTINCT attempt FROM job_events WHERE job_id=%s ORDER BY attempt', video_id),
                                 [{'attempt': 1}, {'attempt': 2}])
                preview_id = job['graphics']['result']['id']
                self.assertEqual(client.get(f'/api/previews/{preview_id}/index.html', headers=headers).status_code, 200)
                audio_url = job['graphics']['result']['phases'][0]['audio']['url']
                self.assertTrue(client.get(audio_url, headers=headers).content.startswith(b'RIFF'))
                mp4 = job['export']['result']['videoUrl']
                downloaded = self.root / 'integration.mp4'
                response = client.get(mp4, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                downloaded.write_bytes(response.content)
                probe = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type',
                                                 '-of', 'json', str(downloaded)])
                self.assertEqual({row['codec_type'] for row in json.loads(probe)['streams']}, {'audio', 'video'})
                response = client.post('/api/exports', headers=headers, json={
                    'snapshotId': preview_id, 'config': {'filename': 'video-thu-lai.mp4'}})
                self.assertEqual(response.status_code, 202, response.text)
                export = poll(client, '/api/exports/' + response.json()['id'])
                export_url = f"/api/exports/{export['id']}/file"
                response = client.get(export_url + '?download=true', headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('attachment', response.headers['content-disposition'])
                self.assertIn('video-thu-lai.mp4', response.headers['content-disposition'])
                self.assertEqual(response.headers['content-type'], 'video/mp4')
                exported_bytes = response.content
                partial = client.get(export_url, headers={**headers, 'Range': 'bytes=0-31'})
                self.assertEqual(partial.status_code, 206)
                self.assertEqual(partial.content, exported_bytes[:32])
            with patch('backend.state._owners', {}), self.start() as client:
                state = client.get('/api/projects/real-render/state', headers=headers).json()
                restored = client.get('/api/projects', headers=headers).json()['projects'][0]
                self.assertEqual(restored['referenceImages'][0]['serverId'], uploaded.json()['id'])
                self.assertEqual(state['preview']['id'], preview_id)
                self.assertEqual(state['lastSuccessfulExport']['id'], export['id'])
                self.assertEqual(client.get(mp4, headers=headers).content, downloaded.read_bytes())
                self.assertEqual(client.get(export_url, headers=headers).content, exported_bytes)

    def test_state_keeps_key_order_and_odd_text(self):
        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': ''}), self.start():
            state, key = job_state(self.root, 'exports'), uuid.uuid4().hex
            self.assertIsInstance(state, PgState)
            data = {'status': 'failed', 'id': key, 'zeta': 1, 'alpha': {'b': 1, 'a': 2}, 'snapshotId': 's', 'error': 'lỗi \0 lạ'}
            state.write(key, data)
            self.assertEqual(json.dumps(state.read(key)), json.dumps(data))


if __name__ == '__main__':
    unittest.main()
