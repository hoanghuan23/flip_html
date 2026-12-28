import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import threading
from unittest.mock import patch

from PIL import Image
from fastapi.testclient import TestClient

from backend import codex_cli
from backend.app import create_app
from cartoon_review import ArtworkReviewMismatch, review_scene
from generate_kurzge import build_preview
from image_asset_generator import ImageAssetGenerator
from plant_kurzge import request_text


FAKE_CLI = '''
import base64
import json
import re
import sys
from pathlib import Path

def send(**event):
    print(json.dumps(event), flush=True)

root = Path.cwd()
threads = {}
while True:
    line = sys.stdin.readline()
    if not line:
        break
    req = json.loads(line)
    method = req['method']
    if method == 'initialize':
        send(id=req['id'], result={})
    elif method == 'initialized':
        pass
    elif method == 'thread/start':
        params = req['params']
        assert params['ephemeral'] and params['approvalPolicy'] == 'never'
        assert params['model'] == 'model-test'
        isolated = params.get('isolatedDynamicTools', False)
        if isolated:
            assert params['environments'] == []
            assert [x['name'] for x in params['dynamicTools']] == ['task_complete']
            assert params['sandbox'] == 'read-only'
        tid = 'thread-' + str(len(threads))
        threads[tid] = {'count': 0, 'isolated': isolated}
        send(id=req['id'], result={'thread': {'id': tid}})
    elif method == 'turn/start':
        tid = req['params']['threadId']
        thread = threads[tid]
        turn = str(thread['count'])
        send(id=req['id'], result={'turn': {'id': turn}})
        inputs = req['params']['input']
        text = inputs[0]['text']
        if thread['isolated']:
            prompt = text.removesuffix('\\nSubmit the complete result with task_complete.')
            refs = [x['path'] for x in inputs if x['type'] == 'localImage']
            for ref in refs:
                assert Path(ref).read_bytes().startswith(bytes.fromhex('89504e470d0a1a0a'))
            send(id='completion-' + tid + turn, method='item/tool/call', params={
                'threadId': tid, 'turnId': turn, 'tool': 'task_complete',
                'arguments': {'text': json.dumps({'prompt': prompt, 'refs': len(refs)})}})
            reply = json.loads(sys.stdin.readline())
            assert reply['result']['success']
        else:
            identifier = re.search(r'tasks/([a-f0-9]{32})/request.json', text)[1]
            task = root / 'tasks' / identifier
            spec = json.loads((task / 'request.json').read_text())
            prompt = (task / 'prompt.txt').read_text(encoding='utf-8')
            payload = sys.argv[1] if 'failed PNG validation' in prompt else sys.argv[2]
            (task / spec['output']).write_bytes(base64.b64decode(payload))
            (task / 'ready').touch()
            for method in ('item/started', 'item/completed'):
                send(method=method, params={'threadId': tid, 'turnId': turn,
                     'item': {'id': 'img-' + turn, 'type': 'imageGeneration'}})
        thread['count'] += 1
        count = thread['count']
        total = {'inputTokens': count * 123, 'cachedInputTokens': count * 100, 'outputTokens': count * 40}
        for _ in range(2):
            send(method='thread/tokenUsage/updated', params={'threadId': tid,
                 'turnId': turn, 'tokenUsage': {'total': total, 'last': {'totalTokens': 163}}})
        send(method='turn/completed', params={'threadId': tid, 'turn': {'status': 'completed'}})
    elif method == 'turn/interrupt':
        send(id=req['id'], result={})
    else:
        raise AssertionError(method)
'''



def png(transparent):
    image = Image.new('RGBA', (12, 8), 'white')
    if transparent:
        image.putpixel((0, 0), (0, 0, 0, 0))
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


class CodexSessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.environment = patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_MODEL': 'model-test',
            'CODEX_REASONING_EFFORT': 'high', 'CODEX_CLI_TIMEOUT_SECONDS': '10', 'CODEX_API_TOKEN': 'private'})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_same_process_produces_text_and_repairs_image_without_http(self):
        actual_popen = subprocess.Popen
        launched = []

        def start(command, **kwargs):
            if command[0] != 'codex.exe':
                return actual_popen(command, **kwargs)
            launched.append((command, kwargs['env']))
            images = [base64.b64encode(png(transparent)).decode('ascii') for transparent in (True, False)]
            return actual_popen([sys.executable, '-u', '-c', FAKE_CLI, *images], **kwargs)

        reference = png(True)
        uri = 'data:image/png;base64,' + base64.b64encode(reference).decode('ascii')
        metrics = self.root / 'metrics.json'
        codex_cli.write_json(metrics, {'provider': 'codex-cli',
                                       'usage': {'input_tokens': 50, 'cached_input_tokens': 20, 'output_tokens': 10}})
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              patch('plant_kurzge.urlopen', side_effect=AssertionError('Legacy text gateway called')),
              patch('image_asset_generator.urlopen', side_effect=AssertionError('Legacy image gateway called'))):
            with codex_cli.video_session({'content': 'Tạo một cảnh'}, metrics=metrics) as workspace:
                with patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}):
                    from token_usage import collect_usage
                    with collect_usage(self.root, 'script', lambda **event: None):
                        reply = request_text('Kịch bản', reference_images=[uri])
                    usage = codex_cli.read_json(self.root / 'token_usage.json')['script']
                    self.assertEqual(usage['input_tokens'], 123)
                    self.assertEqual(usage['cached_input_tokens'], 100)
                    self.assertEqual(usage['output_tokens'], 40)
                    self.assertEqual(usage['unknown_requests'], 0)
                    self.assertEqual(json.loads(reply), {'prompt': 'Kịch bản', 'refs': 1})
                    self.assertEqual(codex_cli.video_usage(metrics), {
                        'input_tokens': 173, 'cached_input_tokens': 120, 'output_tokens': 50,
                        'fresh_input_tokens': 53, 'total_tokens': 223,
                    })
                    generator = ImageAssetGenerator(self.root / 'images', resume=True)
                    path, info = generator.generate('Nhân vật', transparent=True, requested_size=[24, 16])
                    self.assertTrue(path.is_file())
                    self.assertEqual(info['size'], [24, 16])
                    self.assertEqual(info['alpha_range'][0], 0)
                    self.assertFalse(info['resumed'])
                    _, cached = generator.generate('Nhân vật', transparent=True, requested_size=[24, 16])
                    self.assertTrue(cached['resumed'])
                    self.assertEqual(len(list((workspace / 'tasks').iterdir())), 3)
                    from concurrent.futures import ThreadPoolExecutor
                    from contextvars import copy_context
                    from token_usage import phase_usage

                    def animation(phase):
                        with phase_usage(phase):
                            return request_text('Animation ' + phase)

                    with collect_usage(self.root, 'animation', lambda **event: None):
                        with ThreadPoolExecutor(max_workers=2) as pool:
                            futures = [pool.submit(copy_context().run, animation, phase) for phase in ('1', '2')]
                            for future in futures:
                                future.result(timeout=5)
                    animation_usage = codex_cli.read_json(self.root / 'token_usage.json')['animation']
                    self.assertEqual(animation_usage['total_tokens'], 326)
                    for phase in ('1', '2'):
                        self.assertEqual(animation_usage['phases'][phase]['total_tokens'], 163)
                        self.assertEqual(animation_usage['phases'][phase]['unknown_requests'], 0)
                    if os.name == 'nt':
                        # The result may be owned by Codex's sandbox account in production.
                        account = subprocess.check_output(['whoami.exe', '/user', '/fo', 'csv', '/nh'])
                        sid = account.strip().rsplit(b',', 1)[1].strip(b'"').decode('ascii')
                        result = next((workspace / 'tasks').glob('*/result.txt'))
                        match = subprocess.check_output(['icacls.exe', str(result), '/findsid', f'*{sid}'])
                        self.assertIn(b'result.txt', match)

        self.assertFalse(workspace.exists())
        self.assertEqual(len(launched), 1)
        command, env = launched[0]
        self.assertEqual(command, ['codex.exe', 'app-server', '--listen', 'stdio://'])
        self.assertNotIn('CODEX_API_TOKEN', env)
        self.assertEqual(codex_cli.video_usage(metrics), {
            'input_tokens': 665, 'cached_input_tokens': 520, 'output_tokens': 210,
            'fresh_input_tokens': 145, 'total_tokens': 875,
        })

    def test_login_failure_is_reported_before_job_starts(self):
        status = subprocess.CompletedProcess(['codex', 'login', 'status'], 1)
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli.subprocess, 'run', return_value=status),
              self.assertRaisesRegex(codex_cli.CodexError, 'codex login')):
            codex_cli.AgentSession().start()

    def test_permanent_telemetry_write_failure_warns_and_reader_completes_next_job(self):
        from token_usage import collect_usage
        actual_popen, actual_write = subprocess.Popen, codex_cli.write_json

        def start(command, **kwargs):
            if command[0] != 'codex.exe':
                return actual_popen(command, **kwargs)
            return actual_popen([sys.executable, '-u', '-c', FAKE_CLI], **kwargs)

        def write(path, value):
            if path.name == 'telemetry.json':
                raise PermissionError('Retries exhausted: destination remains locked')
            return actual_write(path, value)

        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              patch.object(codex_cli, 'write_json', side_effect=write),
              self.assertLogs('backend.codex_task_session', level='WARNING') as warning):
            with codex_cli.video_session({}) as workspace:
                with (patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}),
                      collect_usage(self.root, 'animation', lambda **event: None)):
                    for prompt in ('first task', 'second task'):
                        self.assertEqual(json.loads(request_text(prompt))['prompt'], prompt)
        rows = [json.loads(line) for line in (self.root / 'usage_calls.jsonl').read_text().splitlines()]
        final = [row for row in rows if row['journal_event'] == 'final']
        self.assertEqual(len(final), 2)
        self.assertEqual(len(warning.output), 2)
        for row in final:
            self.assertEqual(row['outcome'], 'completed')
            self.assertTrue(row['usage_complete'])
            self.assertEqual(row['input_tokens'], 123)
            self.assertEqual(row['output_tokens'], 40)
            self.assertGreater(row['telemetry_write_failures'], 0)

    def test_atomic_json_write_stops_retrying_after_deadline(self):
        with (patch.object(Path, 'replace', side_effect=PermissionError('locked')),
              patch.object(codex_cli.time, 'monotonic', side_effect=[0, 2]),
              self.assertRaises(PermissionError)):
            codex_cli.write_json(self.root / 'telemetry.json', {'test': True})

    def test_usage_limit_stops_active_task_and_prohibits_another_model_turn(self):
        from backend.codex_task_session import TaskVideoSession
        from token_usage import collect_usage
        actual_popen = subprocess.Popen

        def start(command, **kwargs):
            if command[0] != 'codex.exe':
                return actual_popen(command, **kwargs)
            return actual_popen([sys.executable, '-u', '-c', FAKE_CLI], **kwargs)

        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start)):
            session = TaskVideoSession({}, metrics=None).start()
            session.token_budget = 100
            try:
                with (patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(session.root)}),
                      collect_usage(self.root, 'animation', lambda **event: None),
                      self.assertRaisesRegex(codex_cli.CodexError, 'budget exceeded')):
                    request_text('one task exceeds the cap')
                self.assertTrue(session.budget_exceeded.is_set())
                with self.assertRaisesRegex(codex_cli.CodexError, 'no further model calls'):
                    session.open_thread(session.root, {'kind': 'text'})
            finally:
                session.close()

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_atomic_json_write_survives_destination_open_without_delete_sharing(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        path = self.root / 'telemetry.json'
        codex_cli.write_json(path, {'old': True})
        handle = kernel.CreateFileW(str(path), 0x80000000, 1 | 2, None, 3, 0x80, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        blocked = threading.Event()
        failures = []
        original = Path.replace

        def replace(source, destination):
            try:
                return original(source, destination)
            except PermissionError:
                blocked.set()
                raise

        def write():
            try:
                codex_cli.write_json(path, {'new': True})
            except Exception as error:
                failures.append(error)

        with patch.object(Path, 'replace', replace):
            worker = threading.Thread(target=write)
            worker.start()
            try:
                self.assertTrue(blocked.wait(2))
                self.assertEqual(codex_cli.read_json(path), {'old': True})
            finally:
                kernel.CloseHandle(handle)
                worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(codex_cli.read_json(path), {'new': True})

    def test_task_threads_isolate_reviews_lookups_and_mouths_but_keep_scene_repairs(self):
        from token_usage import collect_usage, phase_usage, request_details
        actual_popen = subprocess.Popen

        def start(command, **kwargs):
            if command[0] != 'codex.exe':
                return actual_popen(command, **kwargs)
            images = [base64.b64encode(png(flag)).decode('ascii') for flag in (True, False)]
            return actual_popen([sys.executable, '-u', '-c', FAKE_CLI, *images], **kwargs)

        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              patch('plant_kurzge.urlopen', side_effect=AssertionError('Network forbidden'))):
            with codex_cli.video_session({'content': 'must not enter review context'}) as workspace:
                with (patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}),
                      collect_usage(self.root, 'animation', lambda **event: None)):
                    for kind, phase in [('animation', '1'), ('animation', '1'), ('animation', '2'),
                                        ('animation_review', '1'), ('animation_review', '1'),
                                        ('mouth_layout', '1'), ('mouth_layout', '1'), ('library_lookup', '1')]:
                        with phase_usage(phase), request_details(work_kind=kind, asset_id='AN'):
                            request_text('explicit task data')
        rows = [json.loads(line) for line in (self.root / 'usage_calls.jsonl').read_text().splitlines()]
        final = [row for row in rows if row['journal_event'] == 'final']
        self.assertEqual(len(final), 8)
        self.assertEqual(final[0]['thread_id'], final[1]['thread_id'])
        self.assertTrue(final[1]['resumed'])
        self.assertFalse(final[0]['resumed'])
        self.assertEqual(len({row['thread_id'] for row in final}), 7)
        for row in final:
            self.assertEqual(row['input_tokens'], 123)
            self.assertEqual(row['cached_input_tokens'], 100)
            self.assertEqual(row['output_tokens'], 40)
            self.assertEqual(row['fresh_input_tokens'], 23)
            self.assertEqual(row['context_start_tokens'], 163)
            self.assertEqual(row['context_end_tokens'], 163)
            self.assertEqual(row['tool_calls'], 1)
            self.assertEqual(row['usage_updates'], 1)
            self.assertIsNone(row['model_steps'])
            self.assertTrue(row['usage_complete'])
            self.assertEqual(row['asset_id'], 'AN')
        totals = codex_cli.read_json(self.root / 'token_usage.json')['animation']
        self.assertEqual(totals['requests'], 8)
        self.assertEqual(totals['input_tokens'], 8 * 123)

    def test_failed_turn_preserves_partial_usage_and_identity(self):
        from token_usage import collect_usage
        actual_popen = subprocess.Popen
        fake = FAKE_CLI.replace("'status': 'completed'", "'status': 'interrupted'")
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=lambda command, **kwargs:
                           actual_popen([sys.executable, '-u', '-c', fake]
                                        if command[0] == 'codex.exe' else command, **kwargs))):
            with codex_cli.video_session({}) as workspace:
                with (patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}),
                      collect_usage(self.root, 'animation', lambda **event: None),
                      self.assertRaises(codex_cli.CodexError)):
                    request_text('fail this offline fixture')
        final = json.loads((self.root / 'usage_calls.jsonl').read_text().splitlines()[-1])
        self.assertEqual(final['outcome'], 'failed')
        self.assertFalse(final['usage_complete'])
        self.assertEqual(final['input_tokens'], 123)
        self.assertEqual(final['thread_id'], 'thread-0')

    def test_hard_killed_worker_keeps_last_observation_and_recovery_is_idempotent(self):
        from token_usage import finish_interrupted_calls
        program = '''
import sys
from pathlib import Path
from token_usage import collect_usage, track_request
with collect_usage(Path(sys.argv[1]), 'animation', lambda **event: None):
    with track_request() as observe:
        observe({'usage': {'input_tokens': 100, 'cached_input_tokens': 80, 'output_tokens': 4},
                 'trace': {'thread_id': 'killed-thread', 'turn_id': 'turn-1', 'tool_calls': 2}})
        print('ready', flush=True)
        sys.stdin.read()
'''
        worker = subprocess.Popen([sys.executable, '-u', '-c', program, str(self.root)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(worker.stdout.readline().strip(), 'ready')
            worker.kill()
            worker.wait(timeout=5)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait()
            worker.stdin.close()
            worker.stdout.close()
        with (self.root / 'usage_calls.jsonl').open('ab') as stream:
            stream.write(b'{"truncated')
        finish_interrupted_calls(self.root, cancelled=True)
        rows = (self.root / 'usage_calls.jsonl').read_text().splitlines()
        last = json.loads(rows[-1])
        self.assertEqual(last['termination'], 'cancelled')
        self.assertEqual(last['thread_id'], 'killed-thread')
        self.assertEqual(last['input_tokens'], 100)
        self.assertFalse(last['usage_complete'])
        finish_interrupted_calls(self.root, cancelled=True)
        self.assertEqual((self.root / 'usage_calls.jsonl').read_text().splitlines(), rows)

    def test_unavailable_app_server_does_not_silently_drop_isolation(self):
        actual_popen = subprocess.Popen
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=lambda command, **kw:
                           actual_popen([sys.executable, '-c', 'raise SystemExit(1)']
                                        if command[0] == 'codex.exe' else command, **kw)),
              self.assertRaises(codex_cli.AppServerUnavailable)):
            with codex_cli.video_session({}, metrics=self.root / 'metrics.json'):
                self.fail('An unavailable transport must not launch a model fallback')

    def test_windows_local_mode_opens_studio_with_file_storage(self):
        with patch.dict(os.environ, {'AGENT_DATABASE_URL': '', 'AGENT_SERVICE_TOKEN': ''}):
            with TestClient(create_app(self.root)) as client:
                self.assertEqual(client.get('/api/health').json()['storage'], 'file')
                self.assertEqual(client.get('/api/projects').status_code, 200)

    def test_exited_agent_does_not_leave_worker_waiting(self):
        (self.root / 'tasks').mkdir()
        codex_cli.write_json(self.root / 'exited.json', {'error': 'Phiên đã dừng.'})
        with (patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(self.root)}),
              self.assertRaisesRegex(codex_cli.CodexError, 'Phiên đã dừng')):
            request_text('Kịch bản')

    def test_rendered_frame_feedback_targets_one_generated_png(self):
        board = png(False)
        verdict = {'passed': False, 'summary': 'Logo sai.', 'issues': [
            {'target': 'asset:poster', 'severity': 'error', 'detail': 'Sửa logo trên tấm áp phích.'}]}
        report = {}
        visual = {'reasons': ['bố cục'], 'times': [0], 'instructions': 'Kiểm tra cảnh.',
                  'repairable_artwork': ['poster']}
        with (patch('contact_alignment.review_board', return_value=board),
              self.assertRaises(ArtworkReviewMismatch) as rejected):
            review_scene(self.root, self.root, report, visual, None, lambda *_args, **_kw: json.dumps(verdict))
        self.assertEqual(rejected.exception.asset_id, 'poster')
        with patch('motion_canvas_motion.build_preview', side_effect=[rejected.exception, 'checked']) as render:
            self.assertEqual(build_preview({'phases': []}, self.root, request_text,
                                           style_context={'render_engine': 'motion-canvas'}), 'checked')
        self.assertEqual(render.call_count, 2)
        self.assertEqual(render.call_args.kwargs['artwork_repair'], ('poster', 'Sửa logo trên tấm áp phích.'))


if __name__ == '__main__':
    unittest.main()
