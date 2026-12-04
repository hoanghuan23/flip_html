/** Actual API, persistent drafts, worker subprocess and Chrome. AI service is local and deterministic. */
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
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const root = path.resolve(__dirname, '../..');
  const child = spawn('python3', ['-u', path.join(__dirname, 'style-studio-fixture.py'), String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '';
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  let browser, page;
  const screenshots = process.env.STYLE_STUDIO_SCREENSHOTS || path.join(os.tmpdir(), 'style-studio-screenshots');
  fs.mkdirSync(screenshots, {recursive: true});
  const url = `http://127.0.0.1:${port}`;
  try {
    for (let count = 0; count < 100; count++) {
      if (child.exitCode !== null) throw new Error(logs);
      try { if ((await fetch(url + '/api/style-config')).ok) break; } catch {}
      await delay(100);
    }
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
    const waitPreview = () => page.waitForFunction(() => !!document.querySelector('dialog iframe') &&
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
    assert.ok((await page.$eval('dialog', node => node.innerText)).includes('Canvas Only'));
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát cảnh mẫu"]').disabled);
    await page.click('[aria-label="Phát cảnh mẫu"]');
    await page.waitForFunction(() => Number(document.querySelector('[aria-label="Tua cảnh mẫu"]').value) > .1);
    await page.click('[aria-label="Tạm dừng cảnh mẫu"]');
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
    fs.copyFileSync(path.join(root, 'skills/styles/art-svg/preview_svg.png'), upload);
    await (await page.$('dialog input[type="file"]')).uploadFile(upload);
    await page.waitForSelector('dialog img[alt="reference.png"]');
    await page.type('textarea[aria-label="Yêu cầu chỉnh sửa phong cách"]', 'watercolor theo ảnh tham khảo');
    await page.click('[aria-label="Gửi yêu cầu chỉnh sửa"]');
    await waitPreview();
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), '');
    assert.equal(await page.$eval('button', () => [...document.querySelectorAll('button')].find(button => button.textContent.includes('Lưu phong cách')).disabled), true);
    await page.type('dialog input[maxlength="80"]', 'Màu nước của tôi');
    await waitSave();
    assert.ok((await page.$eval('dialog', node => node.innerText)).includes('Hybrid'));
    assert.equal(await page.$$eval('[role="log"] img[alt="reference.png"]', nodes => nodes.length), 1);
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát cảnh mẫu"]').disabled);
    await page.screenshot({path: path.join(screenshots, 'hybrid.png')});
    await clickText('Tạo lại'); await waitSave();
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), 'Màu nước của tôi');
    await clickText('Bắt đầu phong cách khác');
    await page.waitForFunction(() => document.querySelector('[role="log"] > div')?.textContent.startsWith('Xin chào!') && !document.querySelector('dialog iframe'));
    assert.equal(await page.$$eval('[role="log"] > div', nodes => nodes.length), 1);
    assert.equal(await page.$eval('dialog input[maxlength="80"]', node => node.value), '');
    assert.deepEqual(errors, []);
    console.log('Style Studio E2E passed: greeting, resume while rendering, animation playback, save/select/reload/edit, reference image, Hybrid, regenerate and fresh draft. Screenshots: ' + screenshots);
  } catch (error) { if (page) await page.screenshot({path: path.join(screenshots, 'failure.png')}).catch(() => {}); throw new Error(error.stack + '\nBackend: ' + logs); }
  finally { if (browser) await browser.close(); child.kill('SIGTERM'); await new Promise(resolve => child.once('exit', resolve)); }
})().catch(error => {console.error(error); process.exitCode = 1;});
