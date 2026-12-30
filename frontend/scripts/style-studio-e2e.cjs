/** Actual API, persistent drafts, worker subprocess and Chrome. AI service is local and deterministic. */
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
(async () => {
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const root = path.resolve(__dirname, '../..');
  const child = spawn(testPython(process.env.STYLE_TEST_PYTHON), ['-X', 'utf8', '-u', path.join(__dirname, 'style-studio-fixture.py'), String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '';
  child.on('error', error => { logs += error.message; });
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  let browser, page;
  const screenshots = process.env.STYLE_STUDIO_SCREENSHOTS || path.join(os.tmpdir(), 'style-studio-screenshots');
  fs.mkdirSync(screenshots, {recursive: true});
  const url = `http://127.0.0.1:${port}`;
  try {
    let ready = false;
    for (let count = 0; count < 100; count++) {
      if (child.exitCode !== null || child.signalCode !== null || (!child.pid && logs)) throw new Error(logs);
      try { if ((await fetch(url + '/api/style-config')).ok) { ready = true; break; } } catch {}
      await delay(100);
    }
    assert.ok(ready, 'Temporary API starts');
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage']});
    page = await browser.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1100});
    await page.goto(url, {waitUntil: 'networkidle0'});
    const clickText = text => page.evaluate(text => {
      const button = [...document.querySelectorAll('button')].find(node => node.textContent.trim() === text || node.querySelector('span')?.textContent.trim() === text);
      if (!button || button.disabled) throw Error('Unavailable button: ' + text);
      button.click();
    }, text);
    const waitSave = () => page.waitForFunction(() => [...document.querySelectorAll('button')].some(button => button.textContent.includes('Lưu phong cách') && !button.disabled));
    const waitPreview = () => page.waitForFunction(() => document.querySelector('dialog img[alt="Ảnh mẫu phong cách"]')?.naturalWidth > 0 &&
      [...document.querySelectorAll('button')].some(button => button.textContent.trim() === 'Tạo lại' && !button.disabled));
    await clickText('Tạo phong cách mới');
    await page.waitForFunction(() => document.querySelector('[role="log"]')?.textContent.includes('Xin chào!'));
    assert.equal(await page.$$eval('[role="log"] > div', nodes => nodes.length), 1);
    assert.equal(await page.$('dialog iframe'), null);
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), '');
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.disabled), false);
    await page.screenshot({path: path.join(screenshots, 'empty.png')});
    await page.type('dialog input[maxlength="80"]', 'Nét tím');
    const named = page.waitForResponse(response => response.url().endsWith('/name') && response.ok());
    await page.click('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]');
    await named;
    await page.type('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]', 'Tạo phong cách stickman nét tím');
    await page.click('[aria-label="Gửi yêu cầu chỉnh sửa"]');
    await page.click('[aria-label="Đóng AI Style Studio"]');
    await clickText('Tạo phong cách mới');
    await waitSave();
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), 'Nét tím');
    assert.ok((await page.$eval('[role="log"]', node => node.innerText)).includes('Đã tạo phong cách Canvas Only.'));
    assert.equal(await page.$eval('dialog option[value="both"]', option => option.selected), true);
    await waitPreview();
    assert.equal(await page.$('dialog iframe'), null);
    assert.equal(await page.$('[aria-label="Tua cảnh mẫu"]'), null);
    await page.screenshot({path: path.join(screenshots, 'canvas.png')});
    await clickText('Lưu phong cách');
    await page.waitForSelector('[aria-label="Nét tím"][aria-pressed="true"]');
    const originalThumb = await page.$eval('[aria-label="Nét tím"] img', node => node.src);
    assert.ok((await fetch(originalThumb)).ok);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForSelector('[aria-label="Nét tím"][aria-pressed="true"]');
    await page.click('[aria-label="Chỉnh sửa phong cách Nét tím"]');
    await waitSave();
    const input = await page.$('dialog input[maxlength="80"]');
    await input.click({clickCount: 3}); await input.type('Nét tím đã sửa');
    await clickText('Lưu phong cách');
    await page.waitForSelector('[aria-label="Nét tím đã sửa"][aria-pressed="true"]');
    assert.equal(await page.$('[aria-label="Nét tím"]'), null);
    await clickText('Tạo phong cách mới');
    await page.waitForFunction(() => document.querySelector('[role="log"]')?.textContent.includes('Xin chào!'));
    const upload = path.join(screenshots, 'reference.png');
    fs.copyFileSync(path.join(root, 'skills/styles/data-visualization/preview_data.png'), upload);
    await (await page.$('dialog input[type="file"]')).uploadFile(upload);
    await page.waitForSelector('dialog img[alt="reference.png"]');
    await browser.defaultBrowserContext().overridePermissions(url, ['clipboard-read', 'clipboard-write', 'clipboard-sanitized-write']);
    await page.evaluate(async base64 => {
      const bytes = Uint8Array.from(atob(base64), character => character.charCodeAt(0));
      await navigator.clipboard.write([new ClipboardItem({'image/png': new Blob([bytes], {type: 'image/png'})})]);
    }, fs.readFileSync(upload).toString('base64'));
    await page.click('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]');
    await page.keyboard.down('Control'); await page.keyboard.press('v'); await page.keyboard.up('Control');
    await page.waitForSelector('form img[alt="image.png"]');
    assert.equal(await page.$$eval('form img', nodes => nodes.length), 2);
    assert.equal(await page.$eval('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]', node => node.value), '');
    assert.equal(await page.$eval('[aria-label="Gửi yêu cầu chỉnh sửa"]', node => node.disabled), false);
    // Pasted images share the existing attachment limit and do not replace accepted images.
    await page.evaluate(() => {
      const clipboardData = new DataTransfer();
      for (let index = 0; index < 4; index++)
        clipboardData.items.add(new File(['image'], `extra-${index}.png`, {type: 'image/png'}));
      document.querySelector('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]')
        .dispatchEvent(new ClipboardEvent('paste', {clipboardData, bubbles: true, cancelable: true}));
    });
    await page.waitForFunction(() => document.querySelector('dialog [role="alert"]')?.textContent.includes('tối đa 5 ảnh'));
    assert.equal(await page.$$eval('form img', nodes => nodes.length), 2);
    await page.evaluate(() => navigator.clipboard.writeText('watercolor theo ảnh tham khảo'));
    await page.keyboard.down('Control'); await page.keyboard.press('v'); await page.keyboard.up('Control');
    assert.equal(await page.$eval('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]', node => node.value), 'watercolor theo ảnh tham khảo');
    await page.click('[aria-label="Gửi yêu cầu chỉnh sửa"]');
    await waitPreview();
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), '');
    assert.equal(await page.$eval('button', () => [...document.querySelectorAll('button')].find(button => button.textContent.includes('Lưu phong cách')).disabled), true);
    await page.type('dialog input[maxlength="80"]', 'Màu nước của tôi');
    await waitSave();
    assert.ok((await page.$eval('[role="log"]', node => node.innerText)).includes('Đã tạo phong cách Hybrid.'));
    assert.equal(await page.$eval('dialog option[value="both"]', option => option.selected), true);
    assert.equal(await page.$$eval('[role="log"] img[alt="reference.png"]', nodes => nodes.length), 1);
    assert.equal(await page.$$eval('[role="log"] img[alt="image.png"]', nodes => nodes.length), 1);
    assert.equal(await page.$eval('[role="log"] img[alt="image.png"]', node => node.complete && node.naturalWidth > 0), true);
    assert.equal(await page.$$eval('form img', nodes => nodes.length), 0);
    await waitPreview();
    await page.screenshot({path: path.join(screenshots, 'hybrid.png')});
    await clickText('Tạo lại'); await waitSave();
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), 'Màu nước của tôi');
    await clickText('Bắt đầu phong cách khác');
    await page.waitForFunction(() => document.querySelector('[role="log"] > div')?.textContent.startsWith('Xin chào!') && !document.querySelector('dialog img[alt="Ảnh mẫu phong cách"]'));
    assert.equal(await page.$$eval('[role="log"] > div', nodes => nodes.length), 1);
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), '');
    assert.deepEqual(errors, []);
    console.log('Style Studio E2E passed: greeting, resume while generating, static sample without playback, save/select/reload/edit, upload and Ctrl+V reference images, attachment limit, text paste, image/code capability, regenerate and fresh draft. Screenshots: ' + screenshots);
  } catch (error) { if (page) await page.screenshot({path: path.join(screenshots, 'failure.png')}).catch(() => {}); throw new Error(error.stack + '\nBackend: ' + logs); }
  finally {
    if (browser) await browser.close();
    await stopBackend(child);
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
