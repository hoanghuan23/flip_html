/** Browser workflow with geometric fixtures; no real AI calls. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const {spawn} = require('node:child_process');
const puppeteer = require('../../frontend/node_modules/puppeteer-core');
const {chromePath} = require('../../frontend/scripts/chrome-path.cjs');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

(async () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'character-kit-ui-'));
  const root = path.resolve(__dirname, '../..');
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const fixture = `
import sys
from pathlib import Path
import uvicorn
from experiments.character_kit_lab.test_pipeline import fixture_image
from experiments.character_kit_lab.test_web import offline_run
from experiments.character_kit_lab.test_chat import offline_chat, offline_cycle_chat, offline_jump_chat
from experiments.character_kit_lab.web import create_app
def chat_runner(root, request, **kwargs):
    runner = offline_jump_chat if 'nhảy' in request['text'] else offline_cycle_chat if 'chạy' in request['text'] else offline_chat
    return runner(root, request, **kwargs)
root = Path(sys.argv[1])
(root / 'character.png').write_bytes(fixture_image('master'))
uvicorn.run(create_app(root / 'runs', runner=offline_run, chat_runner=chat_runner), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
`;
  const child = spawn('python3', ['-u', '-c', fixture, temporary, String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '', browser, page;
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  const url = `http://127.0.0.1:${port}`;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null) throw new Error(logs);
      try { if ((await fetch(url + '/api/jobs')).ok) { ready = true; break; } } catch {}
      await delay(100);
    }
    assert.ok(ready, 'Fixture server starts');
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage']});
    page = await browser.newPage();
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1100});
    await page.goto(url, {waitUntil: 'networkidle0'});
    await page.screenshot({path: path.join(temporary, 'empty-desktop.png'), fullPage: true});
    assert.equal(await page.$eval('#submit-button', node => node.disabled), true);
    for (const view of ['back', 'left', 'right']) {
      await (await page.$(`#image-input-${view}`)).uploadFile(path.join(temporary, 'character.png'));
    }
    assert.equal(await page.$eval('#submit-button', node => node.disabled), true, 'Front view is required');
    await (await page.$('#image-input')).uploadFile(path.join(temporary, 'character.png'));
    await page.waitForFunction(() => !document.querySelector('#submit-button').disabled);
    await page.waitForFunction(() => [...document.querySelectorAll('.input-preview')].every(node => node.complete && node.naturalWidth));
    await page.click('[aria-label="Xóa ảnh góc phải"]');
    assert.equal(await page.$$eval('.input-preview:not([hidden])', nodes => nodes.length), 3);
    assert.equal(await page.$eval('#submit-button', node => node.disabled), false);
    await (await page.$('#image-input-right')).uploadFile(path.join(temporary, 'character.png'));
    await page.setViewport({width: 390, height: 844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Four source slots fit mobile');
    await page.screenshot({path: path.join(temporary, 'four-views-mobile.png'), fullPage: true});
    await page.setViewport({width: 1440, height: 1100});
    await page.$eval('#character-name', node => { node.value = 'Nhân vật kiểm thử'; });
    await page.click('#submit-button');
    await page.waitForFunction(() => document.querySelector('#job-status').textContent === 'Dáng chuẩn sẵn sàng');
    await page.waitForFunction(() => [...document.querySelectorAll('#result-content img')].every(node => node.complete && node.naturalWidth));
    assert.equal(await page.$$eval('#result-content img', nodes => nodes.length), 5);
    const firstJob = (await (await fetch(url + '/api/jobs')).json()).jobs[0];
    const uploaded = await (await fetch(`${url}/api/jobs/${firstJob.id}`)).json();
    assert.deepEqual(uploaded.sourceImages.map(image => image.view), ['front', 'back', 'left', 'right']);
    assert.equal(await page.$('#tab-parts'), null, 'There is no body-parts tab');
    const regenResponse = page.waitForResponse(response => response.url().endsWith('/resume') && response.status() === 202);
    await page.click('#job-actions button');
    await regenResponse;
    await page.waitForFunction(() => document.querySelector('#job-status').textContent === 'Dáng chuẩn sẵn sàng');
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(() => document.querySelector('#job-status').textContent === 'Dáng chuẩn sẵn sàng');
    assert.equal(await page.$eval('#job-title', node => node.textContent), 'Nhân vật kiểm thử');
    assert.equal(await page.$$eval('.history-item', nodes => nodes.length), 1);
    assert.equal(await page.$$eval('#result-content img', nodes => nodes.length), 5, 'All source views reopen');

    await (await page.$('#image-input')).uploadFile(path.join(temporary, 'character.png'));
    await page.$eval('#character-name', node => { node.value = 'Nhân vật thứ hai'; });
    await page.click('#submit-button');
    await page.waitForFunction(() => document.querySelector('#job-title').textContent === 'Nhân vật thứ hai' && document.querySelector('#job-status').textContent === 'Dáng chuẩn sẵn sàng');
    // A master-only character can create a custom kit directly from chat.
    await page.$eval('#character-name', node => { node.value = 'Nhân vật chat'; });
    await page.click('#submit-button');
    await page.waitForFunction(() => document.querySelector('#job-title').textContent === 'Nhân vật chat' && document.querySelector('#job-status').textContent === 'Dáng chuẩn sẵn sàng');
    await page.type('#chat-input', 'Cười và vẫy tay phải chào.');
    await page.click('#chat-send');
    await page.waitForFunction(() => document.querySelectorAll('.chat-result').length === 1 && document.querySelector('#job-status').textContent === 'Đã qua kiểm tra');
    await page.type('#chat-input', 'Giữ dáng này, buồn hơn.');
    await page.focus('#chat-input');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelectorAll('.chat-result').length === 2 && document.querySelector('#job-status').textContent === 'Đã qua kiểm tra');
    await page.click('#tab-presets');
    assert.equal(await page.$$eval('#result-content figure', nodes => nodes.length), 2);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(() => document.querySelectorAll('.chat-result').length === 2);
    assert.equal(await page.$$eval('.chat-message.user', nodes => nodes.length), 2);
    assert.equal(await page.$$eval('#chat-base option', nodes => nodes.length), 3);
    await page.waitForFunction(() => [...document.querySelectorAll('.chat-result img')].every(node => node.complete && node.naturalWidth));
    await page.screenshot({path: path.join(temporary, 'result-desktop.png'), fullPage: true});
    await page.setViewport({width: 390, height: 844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Mobile fits viewport');
    await page.screenshot({path: path.join(temporary, 'result-mobile.png'), fullPage: true});
    await page.type('#chat-input', 'Tạo dáng chạy cho nhân vật.');
    await page.click('#chat-send');
    await page.waitForFunction(() => document.querySelector('.cycle-player') && document.querySelector('#job-status').textContent === 'Đã qua kiểm tra');
    await page.waitForFunction(() => document.querySelector('.cycle-sprite').complete && document.querySelector('.cycle-sprite').naturalWidth);
    assert.equal(await page.$$eval('.cycle-frames .image-card', nodes => nodes.length), 6);
    const checkFrame = async (phase, expected) => {
      const actual = await page.$eval('.cycle-sprite', (node, phase) => {
        const animation = node.getAnimations()[0]; animation.pause();
        animation.currentTime = animation.effect.getTiming().duration * phase;
        const matrix = new DOMMatrix(getComputedStyle(node).transform);
        return [matrix.m41 / node.getBoundingClientRect().width, matrix.m42 / node.getBoundingClientRect().height];
      }, phase);
      actual.forEach((value, i) => assert.ok(Math.abs(value - expected[i]) < 0.001, `Sprite phase ${phase}`));
    };
    await checkFrame(0, [0, 0]);
    await checkFrame(2.1 / 6, [-2 / 3, 0]);
    await checkFrame(3.1 / 6, [0, -1 / 2]);
    await checkFrame(5.1 / 6, [-2 / 3, -1 / 2]);
    await checkFrame(1, [0, 0]);
    await page.select('.cycle-speed', '15');
    await page.click('.cycle-controls button');
    await page.click('.cycle-controls button');
    assert.equal(await page.$eval('.cycle-sprite', node => node.getAnimations()[0].playState), 'paused');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Run cycle fits mobile');
    await page.screenshot({path: path.join(temporary, 'run-cycle-mobile.png'), fullPage: true});
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForSelector('.cycle-player');
    assert.equal(await page.$$eval('.cycle-frames .image-card', nodes => nodes.length), 6);

    await page.type('#chat-input', 'Tạo chuyển động nhảy một lần.');
    await page.click('#chat-send');
    await page.waitForFunction(() => document.querySelectorAll('.cycle-player').length === 2
      && document.querySelector('#job-status').textContent === 'Đã qua kiểm tra');
    assert.equal(await page.$$eval('.cycle-frames', nodes => nodes.at(-1).querySelectorAll('.image-card').length), 4);
    const finalFrame = await page.$$eval('.cycle-sprite', nodes => {
      const sprite = nodes.at(-1), animation = sprite.getAnimations()[0];
      const timing = animation.effect.getTiming();
      animation.finish();
      const matrix = new DOMMatrix(getComputedStyle(sprite).transform);
      return {iterations: timing.iterations, fill: timing.fill,
        x: matrix.m41 / sprite.getBoundingClientRect().width,
        y: matrix.m42 / sprite.getBoundingClientRect().height};
    });
    assert.equal(finalFrame.iterations, 1);
    assert.equal(finalFrame.fill, 'forwards');
    assert.ok(Math.abs(finalFrame.x) < 0.001 && Math.abs(finalFrame.y + 0.5) < 0.001,
      'One-shot playback holds the final sprite cell');
    await page.waitForFunction(() => [...document.querySelectorAll('.cycle-player')].at(-1)
      .querySelector('button').textContent === 'Phát lại');
    const restarted = await page.$$eval('.cycle-player', nodes => {
      const player = nodes.at(-1);
      player.querySelector('button').click();
      const animation = player.querySelector('.cycle-sprite').getAnimations()[0];
      const result = {state: animation.playState, time: animation.currentTime};
      animation.pause();
      return result;
    });
    assert.equal(restarted.state, 'running');
    assert.ok(restarted.time < 100, 'Replay starts from the first frame');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Motion fits mobile');
    // A single click deletes immediately, without selecting the row or opening a dialog.
    const dialogs = [];
    page.on('dialog', async dialog => { dialogs.push(dialog.message()); await dialog.dismiss(); });
    const jobIds = await page.$$eval('.history-row', nodes => nodes.map(node => node.dataset.jobId));
    const activeId = await page.$eval('.history-row.active', node => node.dataset.jobId);
    const inactiveId = jobIds.find(id => id !== activeId);
    const remainingId = jobIds.find(id => id !== activeId && id !== inactiveId);
    const remainingName = await page.$eval(`.history-row[data-job-id="${remainingId}"] strong`, node => node.textContent);
    await page.click(`.history-row[data-job-id="${inactiveId}"] .history-delete`);
    await page.waitForFunction(() => document.querySelectorAll('.history-row').length === 2);
    assert.equal(await page.$eval('.history-row.active', node => node.dataset.jobId), activeId);
    assert.equal((await fetch(`${url}/api/jobs/${inactiveId}`)).status, 404);
    // Delete the selected job, then the final job: preview/chat and saved selection clear.
    await page.click(`.history-row[data-job-id="${activeId}"] .history-delete`);
    await page.waitForFunction(() => document.querySelectorAll('.history-row').length === 1
      && document.querySelector('.history-item[aria-pressed="true"]'));
    assert.equal(await page.$eval('#job-title', node => node.textContent), remainingName);
    await page.click('.history-delete');
    await page.waitForFunction(() => document.querySelectorAll('.history-row').length === 0
      && document.querySelector('#job-panel').hidden && document.querySelector('#chat-panel').hidden);
    assert.equal(await page.$eval('#empty-state', node => node.hidden), false);
    assert.equal(await page.evaluate(() => localStorage.getItem('character-kit-lab-active')), null);
    await page.reload({waitUntil: 'networkidle0'});
    assert.equal(await page.$$eval('.history-row', nodes => nodes.length), 0);
    assert.equal(await page.$eval('#job-panel', node => node.hidden), true);
    assert.deepEqual(dialogs, []);
    assert.deepEqual(errors, []);
    console.log('UI E2E passed: full-image upload/edit, sprite playback, persistence, mobile, no body-parts tab, delete inactive/active/last job. Screenshots: ' + temporary);
  } catch (error) {
    if (page) await page.screenshot({path: path.join(temporary, 'failure.png'), fullPage: true}).catch(() => {});
    throw new Error(error.stack + '\nServer: ' + logs + '\nArtifacts: ' + temporary);
  } finally {
    if (browser) await browser.close();
    if (child.exitCode === null) {
      child.kill('SIGTERM');
      await new Promise(resolve => child.once('exit', resolve));
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
