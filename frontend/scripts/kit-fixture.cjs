/** Isolated Studio server and offline kit generation for browser tests. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const {spawn} = require('node:child_process');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const {testPython, stopBackend} = require('./python-fixture.cjs');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function runKitTest(test) {
  const root = path.resolve(__dirname, '../..');
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'character-kits-e2e-'));
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const fixture = `
import sys
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from backend import codex_cli
from backend.app import create_app
from backend.test_character_kit_studio import offline_pose, offline_motion
from backend.character_kit.test_pipeline import fixture_image
import backend.character_kit_studio as studio

def chat(output, request, **kwargs):
    runner = offline_motion if 'chạy' in request['text'].lower() else offline_pose
    return runner(output, request, **kwargs)

class OfflineStudio(studio.CharacterKitStudio):
    def __init__(self, templates, *, storage=None, **kwargs):
        super().__init__(templates, storage=storage, chat_runner=chat)

codex_cli.request = Mock(side_effect=AssertionError('Unexpected Codex request in offline kit test'))
studio.CharacterKitStudio = OfflineStudio
import uvicorn
root = Path(sys.argv[1])
(root / 'front.png').write_bytes(fixture_image('master'))
for name, fmt in [('Bình cứu hỏa.png', 'PNG'), ('equipment.jpg', 'JPEG'), ('item.webp', 'WEBP')]:
    Image.new('RGB', (160, 240), '#dd3434').save(root / name, format=fmt)
(root / 'vector.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 80"><rect x="8" y="8" width="24" height="64" fill="red"/></svg>')
(root / 'broken.png').write_text('invalid image')
uvicorn.run(create_app(root / 'storage', templates_root=root / 'skills/templates'), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
`;
  const python = testPython(process.env.KIT_TEST_PYTHON);
  const child = spawn(python, ['-X', 'utf8', '-u', '-c', fixture, temporary, String(port)], {
    cwd: root, env: {...process.env, VIDEO_AI_BACKEND: 'codex-cli', AGENT_DATABASE_URL: ''},
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let logs = '', browser, page;
  child.on('error', error => { logs += error.message; });
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  const url = `http://127.0.0.1:${port}`;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null || child.signalCode !== null || (!child.pid && logs)) throw Error(logs);
      try { if ((await fetch(url + '/api/style-config')).ok) { ready = true; break; } } catch {}
      await delay(100);
    }
    assert.ok(ready, 'Temporary API starts');
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage']});
    page = await browser.newPage();
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1100});
    await test({page, url, temporary});
    assert.deepEqual(errors, []);
  } catch (error) {
    if (page) await page.screenshot({path: path.join(temporary, 'failure.png')}).catch(() => {});
    throw Error(error.stack + '\nBackend: ' + logs + '\nArtifacts: ' + temporary);
  } finally {
    if (browser) await browser.close();
    await stopBackend(child);
  }
}

async function seedKit(url, temporary, motion = false) {
  const base = url + '/api/styles/shared';
  async function post(endpoint, body, status) {
    const response = await fetch(base + endpoint, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    assert.equal(response.status, status, JSON.stringify(data));
    return data;
  }
  const dataUrl = 'data:image/png;base64,' + fs.readFileSync(path.join(temporary, 'front.png')).toString('base64');
  const {id} = await post('/kit-references', {filename: 'Bình.png', dataUrl}, 201);
  for (const text of motion ? ['Mỉm cười', 'Chạy liên tục'] : ['Mỉm cười']) {
    await post('/kits/' + id + '/chat', {text}, 202);
    const deadline = Date.now() + 30000;
    let view;
    do {
      await delay(100);
      view = await (await fetch(base + '/kits/' + id)).json();
    } while (['running', 'queued'].includes(view.status) && Date.now() < deadline);
    assert.equal(view.status, 'review_passed', JSON.stringify(view.error));
  }
  return id;
}

module.exports = {runKitTest, seedKit};
