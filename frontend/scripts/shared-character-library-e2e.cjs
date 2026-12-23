/** Shared character sessions survive graphics style changes. All AI is offline. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const {spawn} = require('node:child_process');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

(async () => {
  const root = path.resolve(__dirname, '../..');
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'character-kit-ai-e2e-'));
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const fixture = `
import sys
from pathlib import Path
import uvicorn
from backend.test_character_kit_studio import offline_pose, offline_motion, DirectPoseService
from backend.character_kit.test_chat import new_plan
from backend.character_kit.test_pipeline import fixture_image
from backend.character_kit.chat import run_chat
import backend.character_kit_studio as studio
root = Path(sys.argv[1])
(root / 'front.png').write_bytes(fixture_image('master'))
(root / 'chihiro.png').write_bytes(fixture_image('master'))
def chat(output, request, **kwargs):
    text = request['text'].lower()
    if 'chậm' in text:
        import time
        time.sleep(3)
    if 'chạy' in text: return offline_motion(output, request, **kwargs)
    if 'nhảy' in text: return offline_motion(output, request, **kwargs, loop=False)
    if 'lỗi' in text:
        marker = Path(output) / '_internal/fixture_failure'
        def factory(*args, **kw):
            service = DirectPoseService(*args, **kw)
            service.plan = new_plan(view='front')
            service.fail_at = None if marker.exists() else 'chat_review'
            return service
        try: return run_chat(output, request, **kwargs, service_factory=factory, reference_only=True)
        except Exception:
            marker.write_text('failed once')
            raise
    return offline_pose(output, request, **kwargs)
class OfflineStudio(studio.CharacterKitStudio):
    def __init__(self, templates, *, storage=None):
        super().__init__(templates, storage=storage, chat_runner=chat)
studio.CharacterKitStudio = OfflineStudio
from backend.app import create_app
uvicorn.run(create_app(root / 'storage', templates_root=root / 'templates'), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
`;
  const child = spawn(process.env.KIT_TEST_PYTHON || 'python3', ['-u', '-c', fixture, temporary, String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '', browser, page;
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  const url = `http://127.0.0.1:${port}`;
  try {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null) throw Error(logs);
      try { if ((await fetch(url + '/api/style-config')).ok) break; } catch {}
      await delay(100);
    }
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage']});
    page = await browser.newPage();
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1100});
    await page.goto(url, {waitUntil: 'networkidle0'});
    const input = '[aria-label="Chọn ảnh cho bộ kit"]';
    const composer = '[aria-label="Tin nhắn cho trợ lý bộ kit"]';
    const waitComposer = () => page.waitForFunction(selector => !document.querySelector(selector)?.disabled, {}, composer);
    await page.waitForFunction(selector => !document.querySelector(selector)?.disabled, {}, input);
    await (await page.$(input)).uploadFile(path.join(temporary, 'front.png'));
    await waitComposer();
    const sessions = (await (await fetch(url + '/api/styles/shared/kit-sessions')).json()).sessions;
    assert.equal(sessions.length, 1);
    const id = sessions[0].id;
    const reference = await page.$eval('[aria-label="Ảnh mẫu đã gửi"] img', node => node.src);
    await page.type(composer, 'Mô tả đang viết');
    await page.click('[aria-label="Data Visualization"][aria-pressed]');
    assert.equal(await page.$eval(composer, node => node.value), 'Mô tả đang viết', 'Style changes preserve unsent text');
    assert.equal(await page.$eval('[aria-label="Ảnh mẫu đã gửi"] img', node => node.src), reference);
    await page.$eval(composer, node => node.select());
    await page.type(composer, 'Tạo tư thế chậm');
    const accepted = page.waitForResponse(response => response.url().endsWith('/' + id + '/chat') && response.status() === 202);
    await page.click('[aria-label="Gửi tin nhắn"]');
    await accepted;
    await page.click('[aria-label="Character Cartoon"][aria-pressed]');
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 2);
    const search = '[aria-label="Tìm kit nhân vật"]';
    assert.equal(await page.$eval(search, node => node.checkVisibility()), false);
    await page.click('[aria-label="Mở rộng thư viện kit"]');
    await page.waitForSelector(search, {visible: true});
    assert.equal(await page.$eval('[aria-label="Ảnh mẫu đã gửi"] img', node => node.src), reference);
    const shared = await (await fetch(url + '/api/styles/shared/kits?origin=ai')).json();
    for (const style of ['character-cartoon', 'data-visualization', 'desktop-stickman-studio']) {
      assert.deepEqual(await (await fetch(url + '/api/styles/' + style + '/kits?origin=ai')).json(), shared);
      const characters = (await (await fetch(url + '/api/styles/' + style + '/characters')).json()).characters;
      assert.equal(characters[0].id, id);
    }
    await page.click('[aria-label="Data Visualization"][aria-pressed]');
    await page.reload({waitUntil: 'networkidle0'});
    await waitComposer();
    assert.equal(await page.$eval(search, node => node.checkVisibility()), false, 'Library starts collapsed again after reload');
    assert.equal(await page.$eval('[aria-label="Ảnh mẫu đã gửi"] img', node => node.src), reference, 'Shared selection survives reload in another style');
    assert.ok(await page.$('[aria-label="Hội thoại bộ kit"] img[alt*="Cười mỉm chính diện"]'));
    assert.equal(await page.evaluate(() => localStorage.getItem('character-kit-selected:shared')), id);
    assert.deepEqual(errors, []);
    console.log('Shared character E2E passed: upload, draft preservation, running AI job, style changes, global kits and mentions, history and reload.');
  } catch (error) {
    if (page) await page.screenshot({path: path.join(temporary, 'failure.png')}).catch(() => {});
    throw Error(error.stack + '\nBackend: ' + logs + '\nArtifacts: ' + temporary);
  } finally {
    await browser?.close();
    if (child.exitCode === null) {
      child.kill('SIGTERM');
      await new Promise(resolve => child.once('exit', resolve));
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
