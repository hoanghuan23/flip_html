import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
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
import time

def read(method, **params):
    message = json.loads(sys.stdin.readline())
    assert message['method'] == method
    for key, value in params.items():
        assert message['params'][key] == value
    return message


def send(**event):
    print(json.dumps(event), flush=True)


request = read('initialize')
send(id=request['id'], result={})
read('initialized')
request = read('thread/start', ephemeral=True, approvalPolicy='never',
               sandbox='workspace-write', model='model-test')
send(id=request['id'], result={'thread': {'id': 'video-thread'}})
root = Path.cwd()
count = 0
while True:
    line = sys.stdin.readline()
    if not line:
        break
    request = json.loads(line)
    assert request['method'] == 'turn/start'
    send(id=request['id'], result={'turn': {'id': str(count)}})
    identifier = re.search(r'tasks/([a-f0-9]{32})/request.json', request['params']['input'][0]['text'])[1]
    task = root / 'tasks' / identifier
    spec = json.loads((task / 'request.json').read_text())
    prompt = (task / 'prompt.txt').read_text()
    for reference in spec['references']:
        assert (task / reference).read_bytes().startswith(bytes.fromhex('89504e470d0a1a0a'))
    if spec['kind'] == 'image':
        payload = sys.argv[1] if 'failed PNG validation' in prompt else sys.argv[2]
        (task / spec['output']).write_bytes(base64.b64decode(payload))
    else:
        (task / spec['output']).write_text(json.dumps({'prompt':prompt,'refs':len(spec['references'])}))
    (task / 'ready').touch()
    count += 1
    total = {'inputTokens': count * 123, 'cachedInputTokens': count * 100, 'outputTokens': count * 40}
    for _ in range(2):
        send(method='thread/tokenUsage/updated', params={'threadId':'video-thread',
             'turnId':str(count), 'tokenUsage':{'total':total}})
    send(method='turn/completed', params={'threadId':'video-thread', 'turn':{'status':'completed'}})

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

    def test_unavailable_app_server_reports_tokens_for_each_task(self):
        actual_popen = subprocess.Popen
        commands = []
        legacy = """
import json, sys
from pathlib import Path
sys.stdin.read()
for task in Path('tasks').iterdir():
    if not (task / 'ready').exists():
        (task / 'result.txt').write_text('fallback result')
        (task / 'ready').touch()
print(json.dumps({'type': 'turn.completed', 'usage': {
    'input_tokens': 120, 'cached_input_tokens': 60, 'output_tokens': 30,
}}))
"""

        def start(command, **kwargs):
            commands.append(command[1])
            program = 'raise SystemExit(1)' if command[1] == 'app-server' else legacy
            return actual_popen([sys.executable, '-u', '-c', program], **kwargs)

        from token_usage import collect_usage
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              self.assertLogs('backend.codex_cli', level='WARNING')):
            with codex_cli.video_session({}, metrics=self.root / 'metrics.json') as workspace:
                with patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}):
                    with collect_usage(self.root, 'script', lambda **event: None):
                        self.assertEqual(request_text('script'), 'fallback result')
                    with collect_usage(self.root, 'animation', lambda **event: None):
                        self.assertEqual(request_text('animation'), 'fallback result')
        usage = codex_cli.read_json(self.root / 'token_usage.json')
        for stage in ('script', 'animation'):
            self.assertEqual(usage[stage]['total_tokens'], 150)
            self.assertEqual(usage[stage]['unknown_requests'], 0)
        self.assertEqual(commands, ['app-server', '-a', '-a'])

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
