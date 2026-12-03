/** Build an offline Motion Canvas fixture, then exercise Studio playback. No paid AI. */
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'flip-motion-ui-'));
const root = path.resolve(__dirname, '../..');
const fixture = `
import json, sys
from pathlib import Path
from backend.test_motion_canvas import short_script, CODE
from generate_kurzge import build_preview
from render_style import load_render_context
from backend.graphics import completed_snapshot
storage = Path(sys.argv[1])
job_id = 'd' * 32
output = storage / 'previews' / job_id
context = load_render_context('data-visualization')
fingerprint = build_preview(short_script(), output, lambda _: json.dumps({'code': CODE}), style_context=context)
completed_snapshot(storage, {'id': job_id, 'config': {'scriptId': 'a' * 32, 'styleId': 'data-visualization'}}, fingerprint)
`;
try {
  execFileSync('python3', ['-c', fixture, directory], {cwd: root, stdio: 'inherit', timeout: 120000});
  execFileSync(process.execPath, [path.join(__dirname, 'motion-canvas-e2e.cjs'),
    path.join(directory, 'previews', 'd'.repeat(32))], {cwd: root, stdio: 'inherit', timeout: 120000});
} finally {fs.rmSync(directory, {recursive: true, force: true});}
