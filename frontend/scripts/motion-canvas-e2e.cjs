/** Verify the built Studio against an already-generated Motion Canvas fixture. No AI requests. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const {reviewTextLayout} = require('./text-layout.cjs');
const dist = path.resolve(__dirname, '../dist');
const preview = path.resolve(process.argv[2] || '');
const manifest = fs.existsSync(path.join(preview, 'snapshot.json')) ? 'snapshot.json' : 'preview.json';
const snapshot = JSON.parse(fs.readFileSync(path.join(preview, manifest)));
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
    if (snapshot.phases[0].audio) {
      // Reproduce opening the player after its hidden audio has already loaded.
      await page.waitForFunction(() => document.querySelector('#xem-truoc audio')?.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA);
    }
    await page.click('#xem-truoc details > summary');
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát preview"]').disabled);
    const frame = page.frames().find(frame => frame.url().endsWith('/phase_1.html'));
    const visiblePixels = await frame.evaluate(async duration => {
      await window.renderAt(duration * .43);
      const canvas = document.querySelector('canvas');
      const ctx = canvas.getContext('2d');
      const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let different = 0;
      for (let i = 0; i < pixels.length; i += 4) {
        if (pixels[i] !== pixels[0] || pixels[i + 1] !== pixels[1] || pixels[i + 2] !== pixels[2]) different++;
      }
      return different;
    }, snapshot.phases[0].duration);
    assert.ok(visiblePixels > 100, 'Scene must contain visible geometry inside the initially collapsed preview');
    await page.click('[aria-label="Phát preview"]');
    await page.waitForFunction(() => Number(document.querySelector('[aria-label="Tua preview"]').value) > .05);
    await page.click('[aria-label="Tạm dừng preview"]');
    await page.$eval('#xem-truoc details > summary', node => node.click());
    await page.waitForFunction(() => !document.querySelector('#xem-truoc iframe'));
    await page.$eval('#xem-truoc details > summary', node => node.click());
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát preview"]').disabled);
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
    for (let i = 0; i < snapshot.phases.length; i++) {
      await page.$$eval('[aria-label="Danh sách phase"] button', (buttons, index) => buttons[index].click(), i);
      await page.waitForFunction(url => document.querySelector('#xem-truoc iframe')?.getAttribute('src') === url &&
        !document.querySelector('[aria-label="Phát preview"]').disabled, {}, snapshot.phases[i].url);
      const rendered = await page.evaluate(t => new Promise((resolve, reject) => {
        const frame = document.querySelector('#xem-truoc iframe');
        const timer = setTimeout(() => reject(Error('Layout inspection timeout')), 15000);
        const receive = event => {
          if (event.source !== frame.contentWindow || event.data?.id !== 'layout-e2e') return;
          clearTimeout(timer); window.removeEventListener('message', receive);
          event.data.error ? reject(Error(event.data.error)) : resolve(event.data);
        };
        window.addEventListener('message', receive);
        frame.contentWindow.postMessage({type: 'motion-render', id: 'layout-e2e', t, inspect: true}, '*');
      }), snapshot.phases[i].duration * .83);
      assert.deepEqual(reviewTextLayout(rendered.texts), [], `Phase ${i + 1}: text must fit the preview and its cards`);
    }
    assert.deepEqual(posts, []);
    assert.deepEqual(errors, []);
    console.log(`Motion Canvas UI: ${snapshot.phases.length} phases fit their text, real bundles loaded, preloaded audio ready, playback/seek enabled after opening and reopening, no AI requests`);
  } finally {if (browser) await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
