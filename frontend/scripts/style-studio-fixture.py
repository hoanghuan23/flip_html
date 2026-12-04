"""Temporary backend and deterministic AI service for the Style Studio browser test."""
import base64
import copy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.test_style_studio import DESIGN, png
from backend.test_scripts import screenplay

CODE = (ROOT / 'skills/render-engine/motion-canvas/examples/adapter.tsx').read_text()
HYBRID_CODE = '''import {makeScene2D, Img, Rect} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {asset} from '@flip/assets';
export default makeScene2D(function* (view) {
  const subject = createRef<Img>();
  view.add(<><Rect width={1920} height={1080} fill={'#ffffff'} />
  <Img ref={subject} src={asset('CLOUD')} width={512} height={512} x={-300}/></>);
  yield* subject().position.x(300, 6);
});'''


class AI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        prompt = request['prompt']
        mixed = 'watercolor' in prompt.split('\nCONVERSATION:\n')[-1].lower()
        if self.path == '/generate-image':
            response = {'success': True, 'data': [{'b64_json': base64.b64encode(png(size=(512, 512))).decode()}]}
        elif 'You are a Vietnamese graphic style designer' in prompt:
            design = copy.deepcopy(DESIGN)
            design.pop('name')
            design.update(asset_mode='mixed' if mixed else 'code',
                          assistant_message='Đã tạo phong cách Hybrid.' if mixed else 'Đã tạo phong cách Canvas Only.')
            response = {'success': True, 'result': json.dumps(design)}
        elif 'Return ONLY a complete JSON screenplay' in prompt:
            script = screenplay()
            script['assets'][0].update(render_mode='code' if 'MOTION CANVAS ONLY' in prompt else 'png', render_reason='fixture policy')
            script['total_duration'] = script['phases'][0]['duration'] = 6
            script['phases'][0]['narration'] = ''
            script['phases'][0].pop('caption', None)
            for action in script['phases'][0]['actions']:
                action['end'] = 6
            response = {'success': True, 'result': json.dumps(script)}
        else:
            # The context contains asset_mode; do not infer the mode from a filename.
            mixed = 'AVAILABLE PNG ASSETS' in prompt
            response = {'success': True, 'result': json.dumps({'code': HYBRID_CODE if mixed else CODE})}
        data = json.dumps(response).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 0), AI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    endpoint = f'http://127.0.0.1:{server.server_port}'
    os.environ.update(CODEX_API_URL=endpoint + '/generate', CODEX_API_TOKEN='fixture', CODEX_MODEL='fixture',
                      IMAGE_API_BASE_URL=endpoint + '/generate-image', IMAGE_API_KEY='fixture', IMAGE_MODEL='fixture')
    from backend import models, style_studio, style_routes
    import render_style
    from backend.app import create_app
    import uvicorn
    with tempfile.TemporaryDirectory(prefix='style-studio-e2e-') as temporary:
        temp = Path(temporary)
        (temp / 'config').mkdir()
        shutil.copy2(ROOT / 'config/style_config.json', temp / 'config/style_config.json')
        for path in (ROOT / 'skills/styles').glob('*/*.png'):
            target = temp / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        models.STYLE_CONFIG_PATH = temp / 'config/style_config.json'
        render_style.STYLES_ROOT = temp / 'skills/styles'
        style_studio.ROOT = style_routes.ROOT = temp
        app = create_app(temp / 'storage')
        uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')
    server.shutdown()
