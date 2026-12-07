/** Verify the built Studio against an already-generated Motion Canvas fixture. No AI requests. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const dist = path.resolve(__dirname, '../dist');
const preview = path.resolve(process.argv[2] || '');
const snapshot = JSON.parse(fs.readFileSync(path.join(preview, 'snapshot.json')));
const styleConfig = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../config/style_config.json')));
assert.equal(snapshot.renderer, 'motion-canvas-v1');
const types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.wav': 'audio/wav', '.woff2': 'font/woff2'};
const posts = [];
const server = http.createServer((req, res) => {
  const pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
  if (req.method !== 'GET') {posts.push(pathname); res.writeHead(405); return res.end();}
  if (pathname === '/api/style-config') {res.setHeader('Content-Type', 'application/json'); return res.end(JSON.stringify(styleConfig));}
  if (pathname === `/api/previews/${snapshot.id}`) {res.setHeader('Content-Type', 'application/json'); return res.end(JSON.stringify(snapshot));}
  const prefix = `/api/previews/${snapshot.id}/`;
  const root = pathname.startsWith(prefix) ? preview : dist;
  const relative = pathname.startsWith(prefix) ? pathname.slice(prefix.length) : pathname === '/' ? 'index.html' : pathname.slice(1);
  const file = path.resolve(root, relative);
  if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {res.writeHead(404); return res.end();}
  res.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
(async () => {
  let browser;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox']});
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1080});
    const url = `http://127.0.0.1:${server.address().port}`;
    await page.goto(url, {waitUntil: 'networkidle0'});
    await page.waitForFunction(() => localStorage.getItem('ai-video-studio:v1'));
    const seededState = await page.evaluate(snapshot => {
      const state = JSON.parse(localStorage.getItem('ai-video-studio:v1'));
      const project = state.projects[0];
      project.styleId = 'data-visualization'; project.categoryId = 'all_styles'; project.scriptId = snapshot.scriptId;
      project.sourceContent = 'Vẽ biểu đồ bằng code';
      project.snapshot = {...snapshot, projectId: project.id};
      project.snapshot.sourceSignature = JSON.stringify({projectId: project.id, scriptId: project.scriptId,
        categoryId: project.categoryId, styleId: project.styleId});
      return state;
    }, snapshot);
    // Seed after pagehide persists the old project during reload.
    await page.evaluateOnNewDocument(state => {
      if (window === window.top) localStorage.setItem('ai-video-studio:v1', JSON.stringify(state));
    }, seededState);
    await page.reload({waitUntil: 'networkidle0'});
    // Deliberately initialize with <details> closed, matching the actual application.
    await page.waitForSelector('#xem-truoc details');
    assert.equal(await page.$('#xem-truoc iframe'), null);
    await page.click('#xem-truoc details > summary');
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát preview"]').disabled);
    const frame = page.frames().find(frame => frame.url().endsWith('/phase_1.html'));
    const pixels = await frame.evaluate(async () => {
      await window.renderAt(.25);
      const canvas = document.querySelector('canvas');
      const ctx = canvas.getContext('2d');
      return [...ctx.getImageData(20, 20, 1, 1).data];
    });
    assert.deepEqual(pixels.slice(0, 3), [15, 23, 42], 'Scene must retain its background inside the initially collapsed preview');
    await page.click('[aria-label="Phát preview"]');
    await page.waitForFunction(() => Number(document.querySelector('[aria-label="Tua preview"]').value) > .05);
    await page.click('[aria-label="Tạm dừng preview"]');
    await page.evaluate(() => {
      const seek = document.querySelector('[aria-label="Tua preview"]');
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(seek, '.2'); seek.dispatchEvent(new Event('input', {bubbles: true})); seek.dispatchEvent(new Event('change', {bubbles: true}));
    });
    assert.equal(await page.$eval('[aria-label="Data Visualization"]', node => node.getAttribute('aria-pressed')), 'true');
    assert.equal(await page.$('[aria-label="Motion Canvas"]'), null);
    const text = await page.$eval('#xem-truoc', node => node.innerText);
    assert.ok(text.includes('MOTION CANVAS'));
    assert.equal(text.includes('Sinh ảnh (PNG)'), snapshot.assetMode !== 'code',
      'PNG usage follows the actual assets, independent of style');
    assert.deepEqual(posts, []);
    assert.deepEqual(errors, []);
    console.log('Motion Canvas UI: real bundle loaded, collapsed preview ready, playback/seek enabled, no AI requests');
  } finally {if (browser) await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
