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
import sys
from pathlib import Path
import time

sys.stdin.read()
root = Path.cwd()
while not (root / 'closed').exists():
    for task in (root / 'tasks').iterdir():
        if not (task / 'request.json').is_file() or (task / 'ready').exists():
            continue
        spec = json.loads((task / 'request.json').read_text(encoding='utf-8'))
        prompt = (task / 'prompt.txt').read_text(encoding='utf-8')
        for reference in spec['references']:
            assert (task / reference).read_bytes().startswith(bytes.fromhex('89504e470d0a1a0a'))
        if spec['kind'] == 'image':
            payload = sys.argv[1] if 'failed PNG validation' in prompt else sys.argv[2]
            (task / spec['output']).write_bytes(base64.b64decode(payload))
        else:
            (task / spec['output']).write_text(json.dumps({'prompt':prompt,'refs':len(spec['references'])}),
                                                encoding='utf-8')
        (task / 'ready').touch()
    time.sleep(.03)
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':123,'output_tokens':40}}), flush=True)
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
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli, 'check_login'),
              patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              patch('plant_kurzge.urlopen', side_effect=AssertionError('Legacy text gateway called')),
              patch('image_asset_generator.urlopen', side_effect=AssertionError('Legacy image gateway called'))):
            with codex_cli.video_session({'content': 'Tạo một cảnh'}, metrics=metrics) as workspace:
                with patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}):
                    reply = request_text('Kịch bản', reference_images=[uri])
                    self.assertEqual(json.loads(reply), {'prompt': 'Kịch bản', 'refs': 1})
                    generator = ImageAssetGenerator(self.root / 'images', resume=True)
                    path, info = generator.generate('Nhân vật', transparent=True, requested_size=[24, 16])
                    self.assertTrue(path.is_file())
                    self.assertEqual(info['size'], [24, 16])
                    self.assertEqual(info['alpha_range'][0], 0)
                    self.assertFalse(info['resumed'])
                    _, cached = generator.generate('Nhân vật', transparent=True, requested_size=[24, 16])
                    self.assertTrue(cached['resumed'])
                    self.assertEqual(len(list((workspace / 'tasks').iterdir())), 3)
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
        self.assertEqual(command[command.index('--model') + 1], 'model-test')
        self.assertEqual(command[command.index('--effort') + 1], 'high')
        self.assertNotIn('CODEX_API_TOKEN', env)
        self.assertEqual(codex_cli.read_json(metrics)['usage']['input_tokens'], 123)

    def test_login_failure_is_reported_before_job_starts(self):
        status = subprocess.CompletedProcess(['codex', 'login', 'status'], 1)
        with (patch.object(codex_cli, 'executable', return_value='codex.exe'),
              patch.object(codex_cli.subprocess, 'run', return_value=status),
              self.assertRaisesRegex(codex_cli.CodexError, 'codex login')):
            codex_cli.AgentSession().start()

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
