"""Trạng thái trong Postgres, nhiều user và key riêng. Cần AGENT_TEST_DATABASE_URL trỏ tới database thử nghiệm.

Mỗi test dùng một schema riêng rồi xóa, AI là máy chủ giả trong tiến trình này.
"""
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
        prompt = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['prompt']
        if prompt.startswith('Đánh giá nội dung'):
            step, result = 'classify', classification('topic')
        elif prompt.startswith(planner.RESEARCH_PROMPT):
            step, result = 'research', research()
        else:
            step, result = 'script', json.dumps(generated('topic', TOPIC), ensure_ascii=False)
        self.calls.append((step, self.headers['x-api-key']))
        body = json.dumps({'success': True, 'result': result}).encode()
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
        return TestClient(create_app(self.root))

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

    def test_requests_need_service_token_and_user(self):
        with self.start() as client:
            self.assertEqual(client.get('/api/health').json()['storage'], 'postgres')
            self.assertEqual(client.get('/api/projects').status_code, 401)
            self.assertEqual(client.get('/api/projects', headers={'X-Service-Token': 'sai', 'X-User-Id': 'an'}).status_code, 401)
            self.assertEqual(client.get('/api/projects', headers={'X-Service-Token': TOKEN}).status_code, 400)
            self.assertEqual(client.get('/api/projects', headers=self.user('../an')).status_code, 400)
            self.assertEqual(client.get('/api/projects', headers=self.user('an')).json(), {'projects': []})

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

            sealed = self.rows('SELECT key_sealed FROM provider_configs')
            self.assertFalse(any(b'key-cua' in bytes(row['key_sealed']) for row in sealed))
            used = self.rows('SELECT j.user_id, j.model, c.user_id AS owner FROM jobs j JOIN provider_configs c ON c.id = j.provider_config_id'
                             ' ORDER BY j.user_id')
            self.assertEqual([(row['user_id'], row['model'], row['owner']) for row in used],
                             [('an', 'model-an', 'an'), ('binh', 'model-binh', 'binh')])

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
            self.script(client, 'an', content='Vì sao trời có gió?')
            self.assertEqual([step for step, _ in FakeAI.calls][4:], ['classify', 'research', 'script'])

            versions = self.rows("SELECT id, number, data FROM versions WHERE step_key = 'script' ORDER BY number")
            self.assertEqual([row['number'] for row in versions], [1, 2, 3])
            self.assertEqual([row['id'].hex for row in versions[:2]], [first['id'], second['id']])
            self.assertIn('assets', versions[0]['data'], 'Lưu JSON đầy đủ, không phải bản rút gọn cho giao diện')
            inputs = self.rows('SELECT i.version_id, v.part_key FROM version_inputs i JOIN versions v ON v.id = i.input_version_id'
                               ' WHERE i.version_id = %s ORDER BY v.part_key', versions[1]['id'])
            self.assertEqual([row['part_key'] for row in inputs], ['classify', 'research'])
            self.assertEqual(self.rows('SELECT content FROM messages ORDER BY id')[0]['content'], TOPIC)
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
            self.assertEqual(self.rows('SELECT status FROM jobs WHERE id = %s', uuid.UUID(stuck))[0]['status'], 'failed')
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

    def test_existing_files_are_imported_once_with_their_versions(self):
        script, snapshot, export, edited = ('a' * 32, 'b' * 32, 'c' * 32, 'd' * 32)
        session, video = 'e' * 32, 'f' * 32

        def write(path, data):
            path = self.root / path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

        at = [f'2026-12-17T0{hour}:00:00+00:00' for hour in range(6)]
        phases = [{'id': 1, 'name': 'Một', 'duration': 5}, {'id': 2, 'name': 'Hai', 'duration': 5}]
        screenplay = {'title': 'Mưa', 'phases': phases}
        write(f'scripts/{script}/job.json', {'id': script, 'projectId': 'cu', 'status': 'succeeded', 'createdAt': at[1],
                                             'result': {'title': 'Mưa', 'scenes': []}})
        write(f'scripts/{script}/kich_ban.json', screenplay)
        for item, code in ((snapshot, 'gốc'), (edited, 'đã sửa')):
            write(f'previews/{item}/kich_ban.json', screenplay)
            write(f'previews/{item}/phase_1.scene.json', {'code': 'giữ nguyên'})
            write(f'previews/{item}/phase_2.scene.json', {'code': code})
            write(f'previews/{item}/snapshot.json', {'id': item, 'projectId': 'cu', 'scriptId': script, 'phases': phases, 'revision': 'x'})
        result = {'id': snapshot, 'projectId': 'cu', 'scriptId': script, 'complete': True, 'revision': 'x'}
        usage = {'animation': {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 0, 'requests': 1, 'unknown_requests': 0,
                               'phases': {'1': {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 0, 'requests': 1, 'unknown_requests': 0},
                                          '2': {'input_tokens': 0, 'output_tokens': 0, 'cached_input_tokens': 0, 'requests': 2, 'unknown_requests': 2}},
                               'shared': {}}}
        write(f'graphics/{snapshot}/job.json', {'id': snapshot, 'projectId': 'cu', 'status': 'succeeded', 'createdAt': at[2],
                                                'config': {'scriptId': script}, 'result': result, 'tokenUsage': usage})
        write(f'exports/{export}/job.json', {'id': export, 'snapshotId': snapshot, 'projectId': 'cu', 'status': 'succeeded',
                                             'createdAt': at[3], 'config': {'filename': 'mua.mp4'}})
        (self.root / 'exports' / export / 'video.mp4').write_bytes(b'mp4')
        write(f'videos/{video}/job.json', {'id': video, 'projectId': 'cu', 'status': 'succeeded', 'createdAt': at[0],
                                           'scriptJobId': script, 'graphicsJobId': snapshot, 'exportJobId': export})
        write(f'phase_edits/{session}/job.json', {
            'id': session, 'projectId': 'cu', 'status': 'succeeded', 'createdAt': at[4], 'snapshotIds': [snapshot, edited],
            'snapshot': {'id': edited, 'projectId': 'cu', 'scriptId': script, 'revision': 'y'},
            'operation': {'id': '9' * 32, 'phaseId': '2', 'undo': False},
            'threads': {'1': {'messages': []}, '2': {'messages': [{'id': '9' * 32, 'role': 'user', 'text': 'Đổi màu'},
                                                                  {'id': '8' * 32, 'role': 'assistant', 'text': 'Đã đổi'}]}}})
        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': '', 'VIDEO_USER_ID': 'chu-cu'}):
            for _ in range(2):  # Khởi động lại không nhập trùng.
                with self.start() as client:
                    self.assertEqual(client.get('/api/projects').json()['projects'][0]['id'], 'cu')
                    jobs = {row['kind']: row for row in self.rows('SELECT * FROM jobs')}
                    self.assertEqual(len(self.rows('SELECT id FROM jobs')), 5)
                    self.assertEqual({row['user_id'] for row in jobs.values()}, {'chu-cu'})
                    self.assertEqual({jobs[kind]['parent_id'] for kind in ('scripts', 'graphics', 'exports')}, {uuid.UUID(video)})
                    scenes = self.rows("SELECT part_key, number, parent_id, note FROM versions WHERE step_key = 'scene' ORDER BY part_key, number")
                    self.assertEqual([(row['part_key'], row['number'], row['note']) for row in scenes],
                                     [('1', 1, ''), ('2', 1, ''), ('2', 2, 'Đổi màu')])
                    self.assertIsNotNone(scenes[2]['parent_id'])
                    preview = self.rows('SELECT parent_id FROM versions WHERE id = %s', uuid.UUID(edited))[0]
                    self.assertEqual(preview['parent_id'], uuid.UUID(snapshot))
                    stale = self.rows('SELECT step_key FROM stale_selections')
                    self.assertEqual([row['step_key'] for row in stale], ['export'], 'Sửa cảnh xong thì MP4 cũ cần xuất lại')
                    tokens = self.rows('SELECT part_key, input_tokens FROM usage ORDER BY part_key')
                    self.assertEqual([(row['part_key'], row['input_tokens']) for row in tokens], [('1', 10), ('2', None)])
                    self.assertEqual([row['content'] for row in self.rows("SELECT content FROM messages WHERE part_key = '2' ORDER BY id")],
                                     ['Đổi màu', 'Đã đổi'])
                    mp4 = self.rows("SELECT bytes FROM files WHERE mime = 'video/mp4'")
                    self.assertEqual([row['bytes'] for row in mp4], [3])
        self.assertTrue((self.root / 'scripts' / script / 'job.json').is_file(), 'File gốc phải còn nguyên')

    def test_state_keeps_key_order_and_odd_text(self):
        with patch.dict(os.environ, {'AGENT_SERVICE_TOKEN': ''}), self.start():
            state, key = job_state(self.root, 'exports'), uuid.uuid4().hex
            self.assertIsInstance(state, PgState)
            data = {'status': 'failed', 'id': key, 'zeta': 1, 'alpha': {'b': 1, 'a': 2}, 'snapshotId': 's', 'error': 'lỗi \0 lạ'}
            state.write(key, data)
            self.assertEqual(json.dumps(state.read(key)), json.dumps(data))


if __name__ == '__main__':
    unittest.main()
