"""Temporary backend and deterministic AI service for the Style Studio browser test."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.update(VIDEO_AI_BACKEND='codex-cli', AGENT_DATABASE_URL='', CODEX_MODEL='fixture')


def fake_request(prompt, *, references=(), image=False, transparent=False, size=None):
    from backend.test_style_studio import DESIGN, png
    if image:
        return png(size=(512, 512))
    if 'You are a Vietnamese graphic style designer' not in prompt:
        raise AssertionError('Unexpected style prompt')
    mixed = 'watercolor' in prompt.split('\nCONVERSATION:\n')[-1].lower()
    design = copy.deepcopy(DESIGN)
    design.pop('name')
    design.update(asset_mode='mixed' if mixed else 'code',
                  assistant_message='Đã tạo phong cách Hybrid.' if mixed else 'Đã tạo phong cách Canvas Only.')
    return json.dumps(design)


def start_worker(command, **kwargs):
    # Keep the real process and protocol. Install the fake in the fresh interpreter.
    assert command[2:4] == ['-m', 'backend.style_worker']
    return subprocess.Popen([sys.executable, '-X', 'utf8', '-u', __file__, '--worker', command[4]], **kwargs)


if __name__ == '__main__' and sys.argv[1] == '--worker':
    from backend import codex_cli, style_worker
    codex_cli.request = fake_request
    style_worker.run(Path(sys.argv[2]))
elif __name__ == '__main__':
    from backend import models, style_studio, style_routes
    import render_style
    from backend.app import create_app
    import uvicorn
    # Limit the launch override to Style Studio, leaving other subprocesses alone.
    style_studio.subprocess = SimpleNamespace(Popen=start_worker, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL)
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
        app = create_app(temp / 'storage', templates_root=temp / 'skills/templates')
        uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')
