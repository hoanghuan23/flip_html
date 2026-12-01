// Local API fixtures only: no real AI calls or changes to stored projects.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const puppeteer = require('puppeteer-core');
const { chromePath } = require('./chrome-path.cjs');

const dist = path.resolve(__dirname, '../dist');
const id = 'c'.repeat(32);
const imageData = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=';
const project = {
  id: 'png-review', title: 'Bộ PNG cây xương rồng', sourceContent: 'Cây xương rồng',
  scriptId: 'a'.repeat(32), categoryId: 'education_entertainment', styleId: 'character-cartoon',
  messages: [], updatedAt: new Date().toISOString(), graphicsJobId: id, graphicsPreviewId: id,
  referenceImages: [1, 2, 3].map((number) => ({ id: `upload-${number}`, name: `image_${number}`,
    number, kind: number === 2 ? 'reference' : 'illustration', dataUrl: imageData })),
  scenes: ['Cây xương rồng kỳ lạ', 'Cuộc sống giữa sa mạc'].map((name, index) => ({
    id: String(index + 1), name, duration: 4, narration: '', description: name,
    illustrationNumbers: index === 0 ? [1, 2] : [],
  })),
};
const sourceSignature = JSON.stringify({ projectId: project.id, scriptId: project.scriptId,
  categoryId: project.categoryId, styleId: project.styleId });
const assets = [
  { id: 'DESERT', name: 'Background sa mạc', category: 'background', pose: 'default', transparent: false },
  { id: 'XEKO', name: 'Xeko', category: 'character', pose: 'Cười, hai tay co nhẹ', transparent: true },
  { id: 'CACTUS', name: 'Cây xương rồng', category: 'object', pose: 'default', transparent: true },
].map((asset) => ({ ...asset, assetId: asset.id, width: 32, height: 32,
  sha256: 'd'.repeat(64), url: `/api/graphics/${id}/previews/${asset.id}.png` }));
let job = { id, projectId: project.id, sourceSignature, status: 'running', stage: 'stills',
  completed: 1, total: 3, result: null, error: null,
  previews: project.scenes.map((scene) => ({ id: scene.id, name: scene.name, complete: false, assets: assets.slice(0, 1) })) };
let confirms = 0;
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64');
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  if (pathname.endsWith('.png')) { res.setHeader('Content-Type', 'image/png'); return res.end(image); }
  if (pathname.startsWith(`/api/previews/${id}/phase_`)) {
    res.setHeader('Content-Type', 'text/html');
    return res.end('<html><body>Animation preview</body></html>');
  }
  if (pathname === `/api/previews/${id}`) {
    res.setHeader('Content-Type', 'application/json');
    return res.end(JSON.stringify(job.result));
  }
  if (pathname === `/api/graphics/${id}/confirm`) {
    confirms++;
    job = { ...job, status: 'running', stage: 'phases', confirmed: true };
    res.statusCode = 202;
  }
  if (pathname.startsWith('/api/')) {
    res.setHeader('Content-Type', 'application/json');
    return res.end(JSON.stringify(pathname.startsWith('/api/graphics/') ? job : { url: null }));
  }
  const file = path.resolve(dist, '.' + (pathname === '/' ? '/index.html' : pathname));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file)) { res.statusCode = 404; return res.end(); }
  res.setHeader('Content-Type', ({ '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' })[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});

(async () => {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await puppeteer.launch({ executablePath: chromePath(), headless: true, args: ['--no-sandbox'] });
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.setViewport({ width: 1440, height: 1050 });
    await page.goto(`http://127.0.0.1:${server.address().port}`, { waitUntil: 'networkidle0' });
    await page.evaluate((project) => {
      const draft = { ...project };
      delete draft.graphicsJobId;
      delete draft.graphicsPreviewId;
      localStorage.setItem('ai-video-studio:v1', JSON.stringify({
        version: 1, activeId: draft.id, projects: [draft],
      }));
    }, project);
    await page.reload({ waitUntil: 'networkidle0' });
    assert.equal(await page.$$eval('#phong-cach img', (nodes) => nodes.length), 1);
    assert.equal(await page.$$eval('[aria-label="Phase 2: Cuộc sống giữa sa mạc"] img', (nodes) => nodes.length), 0);
    await page.click('button[aria-label="Phóng to @image_1 · Phase 1"]');
    await page.waitForSelector('dialog[open] img');
    assert.equal(await page.$eval('dialog[open] img', (image) => image.src), imageData);
    await page.keyboard.press('Escape');
    await page.evaluate((project) => localStorage.setItem('ai-video-studio:v1', JSON.stringify({
      version: 1, activeId: project.id, projects: [project],
    })), project);
    await page.reload({ waitUntil: 'networkidle0' });
    await page.waitForFunction(() => document.body.textContent.includes('0/2 phase đủ ảnh'));
    assert.equal(await page.$$eval('#phong-cach img', (nodes) => nodes.length), 3);
    assert.equal(await page.$eval('#phong-cach button:last-child', (button) => button.disabled), true);
    await page.click('button[aria-label="Thu gọn ảnh PNG theo phase"]');
    assert.equal(await page.$eval('button[aria-label="Mở rộng ảnh PNG theo phase"]', (button) =>
      button.getAttribute('aria-expanded')), 'false');
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (group) =>
      group.checkVisibility()), false);
    job = { ...job, status: 'awaiting_confirmation', stage: 'awaiting_confirmation',
      previews: project.scenes.map((scene) => ({ id: scene.id, name: scene.name, complete: true, assets })) };
    await page.waitForFunction(() => document.body.textContent.includes('2/2 phase đủ ảnh'));
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (group) =>
      group.checkVisibility()), false);
    await page.click('button[aria-label="Mở rộng ảnh PNG theo phase"]');
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (group) =>
      group.checkVisibility()), true);
    assert.equal(await page.$$eval('#phong-cach img', (nodes) => nodes.length), 7);
    for (const image of await page.$$('#phong-cach img')) await image.scrollIntoView();
    await page.waitForFunction(() => [...document.querySelectorAll('#phong-cach img')]
      .every((image) => image.complete && image.naturalWidth > 0));
    await page.click('button[aria-label="Phóng to Xeko · Cười, hai tay co nhẹ · Phase 1"]');
    await page.waitForSelector('dialog[open] img');
    assert.match(await page.$eval('dialog[open]', (dialog) => dialog.textContent), /Cười, hai tay co nhẹ/);
    await page.keyboard.press('Escape');
    assert.equal(await page.$('dialog[open]'), null);
    for (const width of [390, 1440]) {
      await page.setViewport({ width, height: 1050 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    }
    if (process.env.QA_SCREENSHOT) await page.screenshot({ path: process.env.QA_SCREENSHOT, fullPage: true });
    await page.evaluate(() => [...document.querySelectorAll('button')]
      .find((button) => button.textContent.includes('Xác nhận và tạo hoàn chỉnh')).click());
    await page.waitForFunction(() => document.body.textContent.includes('Đang tạo hoàn chỉnh'));
    assert.equal(confirms, 1);
    assert.equal(await page.$$eval('#phong-cach img', (nodes) => nodes.length), 7);
    const snapshot = { id, revision: 'e'.repeat(64), sourceSignature, projectId: project.id,
      width: 1920, height: 1080, renderer: 'image-motion-v1', complete: false, totalPhases: 2,
      duration: 4, phases: [{ ...project.scenes[0], url: `/api/previews/${id}/phase_1.html` }] };
    job = { ...job, completed: 1, total: 2, result: snapshot };
    await page.waitForSelector('#xem-truoc iframe');
    await page.waitForFunction(() => document.querySelector('#xem-truoc').textContent.includes('1/2 phase sẵn sàng'));
    assert.equal(await page.$$eval('[aria-label="Danh sách phase"] button', (nodes) => nodes.length), 1);
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát preview"]').disabled);
    await page.click('[aria-label="Phát preview"]');
    await page.waitForFunction(() => Number(document.querySelector('[aria-label="Tua preview"]').value) > .1);
    await page.click('[aria-label="Tạm dừng preview"]');
    await page.evaluate(() => {
      window.partialFrame = document.querySelector('#xem-truoc iframe');
      window.partialTime = document.querySelector('[aria-label="Tua preview"]').value;
    });
    const exportDisabled = () => page.$$eval('button', (buttons) =>
      buttons.find((button) => button.textContent.includes('Xuất video')).disabled);
    assert.equal(await exportDisabled(), true);
    // Keep completed phases available if a later phase fails, including after reload.
    job = { ...job, status: 'failed', stage: 'failed', error: 'Phase 2 cần thử lại' };
    await page.waitForFunction(() => document.body.textContent.includes('Phase 2 cần thử lại'));
    assert.equal(await page.$eval('#xem-truoc iframe', (frame) => frame === window.partialFrame), true);
    assert.equal(await page.$eval('[aria-label="Tua preview"]', (slider) => slider.value === window.partialTime), true);
    assert.equal(await exportDisabled(), true);
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].snapshot?.phases.length === 1);
    await page.reload({ waitUntil: 'networkidle0' });
    await page.waitForSelector('#xem-truoc iframe');
    assert.equal(await exportDisabled(), true);
    await page.waitForFunction(() => [...document.querySelectorAll('button')]
      .some((button) => button.textContent.includes('Xác nhận và tạo hoàn chỉnh') && !button.disabled));
    await page.evaluate(() => [...document.querySelectorAll('button')]
      .find((button) => button.textContent.includes('Xác nhận và tạo hoàn chỉnh')).click());
    await page.waitForFunction(() => document.body.textContent.includes('Đang tạo hoàn chỉnh'));
    await page.evaluate(() => { window.partialFrame = document.querySelector('#xem-truoc iframe'); });
    job = { ...job, error: null, completed: 2, result: { ...snapshot, duration: 8,
      phases: [...snapshot.phases, { ...project.scenes[1], url: `/api/previews/${id}/phase_2.html` }] } };
    await page.waitForFunction(() => document.querySelector('#xem-truoc').textContent.includes('2/2 phase sẵn sàng'));
    assert.equal(await page.$eval('#xem-truoc iframe', (frame) => frame === window.partialFrame), true);
    assert.equal(await exportDisabled(), true);
    await page.evaluate(() => [...document.querySelectorAll('[aria-label="Danh sách phase"] button')][1].click());
    await page.waitForSelector(`iframe[src="/api/previews/${id}/phase_2.html"]`);
    job = { ...job, status: 'succeeded', stage: 'completed', result: { ...job.result, complete: true } };
    await page.waitForFunction(() => [...document.querySelectorAll('button')]
      .some((button) => button.textContent.includes('Xuất video') && !button.disabled));
    assert.deepEqual(errors, []);
    console.log('Passed: PNG review, confirmation, incremental playable phases, recovery after failure/reload, stable iframe, phase switching, export after completion, desktop/mobile layout.');
  } finally {
    if (browser) await browser.close();
    await new Promise((resolve) => server.close(resolve));
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
