/** Real uploads, persistence and shared library in the browser. No AI calls. */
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
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'character-kits-e2e-'));
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const fixture = `
import sys
from pathlib import Path
from PIL import Image
from backend.app import create_app
import uvicorn
root = Path(sys.argv[1])
for name, fmt in [('Bình cứu hỏa.png', 'PNG'), ('equipment.jpg', 'JPEG'), ('item.webp', 'WEBP')]:
    Image.new('RGB', (160, 240), '#dd3434').save(root / name, format=fmt)
(root / 'vector.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 80"><rect x="8" y="8" width="24" height="64" fill="red"/></svg>')
(root / 'broken.png').write_text('invalid image')
uvicorn.run(create_app(root / 'storage', templates_root=root / 'skills/templates'), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
`;
  const child = spawn('python3', ['-u', '-c', fixture, temporary, String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '', browser, page;
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  const url = `http://127.0.0.1:${port}`;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null) throw Error(logs);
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
    await page.goto(url, {waitUntil: 'networkidle0'});
    const inputSelector = '[aria-label="Chọn ảnh cho bộ kit"]';
    const waitReady = async () => {
      await page.waitForSelector('[role="tab"][data-mode="upload"]');
      await page.$eval('[role="tab"][data-mode="upload"]', node => { if (node.getAttribute('aria-selected') !== 'true') node.click(); });
      await page.waitForFunction(selector => {
        const input = document.querySelector(selector);
        return input && !input.disabled;
      }, {}, inputSelector);
    };
    const waitCount = count => page.waitForFunction(count => document.querySelectorAll('#phong-cach article').length === count, {}, count);
    const upload = async names => {
      await waitReady();
      await (await page.$(inputSelector)).uploadFile(...names.map(name => path.join(temporary, name)));
      await waitReady();
    };
    await waitReady();
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 0);
    assert.deepEqual(await page.$$eval('[aria-label="Lọc bộ kit"] button', nodes => nodes.map(node => node.textContent)), ['Tất cả']);
    await upload(['Bình cứu hỏa.png', 'equipment.jpg', 'vector.svg', 'item.webp']);
    await waitCount(4);
    await page.$eval(inputSelector, node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
    await page.waitForFunction(() => [...document.querySelectorAll('#phong-cach article img')].every(img => img.complete && img.naturalWidth > 0));
    const images = await page.$$eval('#phong-cach article img', nodes => nodes.map(node => node.src));
    assert.ok(images.every(src => src.includes('/styles/shared/kits/')));
    const imageSizes = await page.$$eval('#phong-cach article img', nodes => nodes.map(node => {
      const image = node.getBoundingClientRect(), preview = node.parentElement.getBoundingClientRect();
      return image.height <= preview.height + 1 && image.width <= preview.width + 1;
    }));
    assert.ok(imageSizes.every(Boolean), 'Previews stay inside cards');
    await (await page.$('section:has(> input[aria-label="Chọn ảnh cho bộ kit"])')).screenshot({path: path.join(temporary, 'desktop.png')});

    await page.click('[aria-label="Đổi tên kit Bình cứu hỏa"]');
    await page.type('[aria-label="Tên kit Bình cứu hỏa"]', 'Bình chữa cháy');
    await page.keyboard.press('Enter');
    await page.waitForSelector('[aria-label="Đổi tên kit Bình chữa cháy"]');
    await page.click('[aria-label="Data Visualization"][aria-pressed]');
    await waitReady();
    await waitCount(4);
    assert.ok(await page.$('[aria-label="Đổi tên kit Bình chữa cháy"]'), 'Renamed character remains available after switching style');
    assert.ok((await page.$eval('#phong-cach article img', node => node.src)).includes('/styles/shared/kits/'));
    await page.click('[aria-label="Character Cartoon"][aria-pressed]');
    await waitReady();
    await waitCount(4);
    await page.reload({waitUntil: 'networkidle0'});
    await waitReady();
    await waitCount(4);
    assert.ok(await page.$('[aria-label="Đổi tên kit Bình chữa cháy"]'));
    await upload(['broken.png', 'vector.svg']);
    await waitCount(5);
    assert.ok(await page.$eval('#phong-cach [role="alert"]', node => node.textContent.includes('broken.png')));
    await page.setViewport({width: 390, height: 844});
    await page.$eval(inputSelector, node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Mobile layout fits viewport');
    await (await page.$('section:has(> input[aria-label="Chọn ảnh cho bộ kit"])')).screenshot({path: path.join(temporary, 'mobile.png')});

    const saved = (await (await fetch(url + '/api/styles/character-cartoon/kits')).json()).kits;
    const firstKit = saved.find(kit => kit.name === 'Bình chữa cháy');
    const directory = kit => path.join(temporary, 'skills/templates/character_kits', kit.folder || kit.id);
    let failDelete = true;
    await page.setRequestInterception(true);
    page.on('request', request => {
      if (failDelete && request.url().endsWith('/' + firstKit.id + '/delete')) {
        failDelete = false;
        void request.respond({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'Không thể xóa ảnh. Hãy thử lại.'})});
      } else void request.continue();
    });
    const deleteButton = '[aria-label="Xóa kit Bình chữa cháy"]';
    await page.click(deleteButton);
    await waitReady();
    await waitCount(5);
    assert.ok(await page.$eval('#phong-cach [role="alert"]', node => node.textContent.includes('Không thể xóa ảnh')));
    assert.ok(fs.existsSync(path.join(directory(firstKit), 'image.json')), 'Failed delete keeps metadata');
    await page.click(deleteButton);
    await waitReady();
    await waitCount(4);
    assert.ok(!fs.existsSync(directory(firstKit)), 'Delete removes original image and image.json');
    assert.equal((await fetch(url + firstKit.imageUrl)).status, 404);

    const chatImageUrl = await page.$eval('[aria-label="Hội thoại bộ kit"] img', node => new URL(node.src).pathname);
    const chatKit = saved.find(kit => kit.imageUrl === chatImageUrl);
    await page.click(`#phong-cach article:has(img[src="${chatKit.imageUrl}"]) button[aria-label^="Xóa kit "]`);
    await waitReady();
    await waitCount(3);
    assert.equal(await page.$$eval('[aria-label="Hội thoại bộ kit"] img', nodes => nodes.length), 0, 'Deleted image is removed from chat');
    assert.ok(!fs.existsSync(directory(chatKit)));
    await page.reload({waitUntil: 'networkidle0'});
    await waitReady();
    await waitCount(3);
    assert.equal(await page.$(deleteButton), null, 'Deleted image stays removed after reload');
    for (const count of [2, 1, 0]) {
      await page.click('#phong-cach article button[aria-label^="Xóa kit "]');
      await waitReady();
      await waitCount(count);
    }
    assert.equal(fs.readdirSync(path.join(temporary, 'skills/templates/character_kits')).length, 0);
    assert.ok(await page.$eval('#phong-cach', node => node.textContent.includes('Chưa có ảnh trong bộ kit.')));
    await page.click('[aria-label="Data Visualization"][aria-pressed]');
    await waitReady();
    await waitCount(0);
    assert.deepEqual(errors, []);
    console.log('Character kits E2E passed: PNG/JPG/SVG/WEBP previews, batch upload, rename, reload, shared library, partial failure, mobile layout, delete with metadata cleanup, delete failure/retry, chat cleanup, delete all. Screenshot: ' + path.join(temporary, 'mobile.png'));
  } catch (error) {
    if (page) await page.screenshot({path: path.join(temporary, 'failure.png')}).catch(() => {});
    throw Error(error.stack + '\nBackend: ' + logs + '\nArtifacts: ' + temporary);
  } finally {
    if (browser) await browser.close();
    if (child.exitCode === null) {
      child.kill('SIGTERM');
      await new Promise(resolve => child.once('exit', resolve));
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
