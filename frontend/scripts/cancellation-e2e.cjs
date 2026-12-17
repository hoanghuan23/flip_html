/** Exercise cancellation races in the built Studio using local HTTP fixtures. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const config = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const action = '#phong-cach button[aria-busy]';
let job, creates = 0, cancels = 0;
let holdCreate = false, holdCancel = false, holdPoll = false, failCancel = false;
let pendingCreate, pendingCancel, pendingPoll, pendingUpload;
const json = (res, data, status = 200) => {
  res.writeHead(status, {'Content-Type': 'application/json'});
  res.end(JSON.stringify(data));
};
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  if (pathname === '/api/style-config') return json(res, config);
  if (pathname === '/api/images' && req.method === 'POST') {
    pendingUpload = () => json(res, {id: 'f'.repeat(32)});
    return;
  }
  if (pathname === '/api/videos' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { body += chunk; });
    req.on('end', () => {
      const request = JSON.parse(body);
      job = {id: (++creates).toString(16).padStart(32, '0'), projectId: request.projectId,
        styleId: request.styleId, categoryId: request.categoryId, status: 'queued', stage: 'script', error: null};
      if (holdCreate) pendingCreate = () => json(res, job, 202);
      else json(res, job, 202);
    });
    return;
  }
  if (pathname === `/api/videos/${job?.id}/cancel` && req.method === 'POST') {
    cancels++;
    if (failCancel) return json(res, {detail: 'Không thể dừng lúc này. Hãy thử lại.'}, 503);
    const finish = () => { job = {...job, status: 'cancelled', stage: 'cancelled'}; json(res, job); };
    if (holdCancel) pendingCancel = finish;
    else finish();
    return;
  }
  if (pathname === `/api/videos/${job?.id}`) {
    const captured = {...job};
    if (holdPoll) pendingPoll = () => json(res, captured);
    else json(res, captured);
    return;
  }
  if (pathname.startsWith('/api/')) return json(res, {}, 404);
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.writeHead(404); return res.end();
  }
  res.setHeader('Content-Type', {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
async function waitFor(check) {
  const deadline = Date.now() + 5000;
  while (!check()) {
    assert.ok(Date.now() < deadline, 'Expected HTTP request did not arrive');
    await new Promise(resolve => setTimeout(resolve, 10));
  }
}
(async () => {
  let browser;
  try {
    await new Promise((resolve, reject) => {server.once('error', reject); server.listen(0, '127.0.0.1', resolve);});
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox']});
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const waitButton = text => page.waitForFunction((selector, label) => {
      const button = document.querySelector(selector);
      return button?.textContent.trim() === label && !button.disabled;
    }, {timeout: 10000}, action, text);
    await page.evaluateOnNewDocument(() => {
      if (!localStorage.getItem('ai-video-studio:v1')) {
        localStorage.setItem('ai-video-studio:v1', JSON.stringify({version: 1, activeId: 'cancellation-ui',
          projects: [{id: 'cancellation-ui', title: 'Kiểm tra dừng', sourceContent: 'Vì sao có mưa?',
            categoryId: 'all_styles', styleId: 'character-cartoon', scenes: [], messages: [], updatedAt: new Date().toISOString()}]}));
      }
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});

    // Stop while the initial POST is pending; cancel its ID as soon as it arrives.
    holdCreate = true;
    await waitButton('Tạo'); await page.click(action);
    await waitFor(() => pendingCreate);
    await waitButton('Dừng'); await page.click(action);
    await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('Đang dừng'), {}, action);
    assert.ok(await page.$eval(action, button => button.disabled));
    pendingCreate(); pendingCreate = undefined; holdCreate = false;
    await waitButton('Tạo');
    assert.equal(cancels, 1); assert.equal(job.status, 'cancelled');
    await page.reload({waitUntil: 'networkidle0'});
    await waitButton('Tạo');

    // A queued job remains stoppable; a stale GET cannot revive it after cancel.
    holdCancel = true;
    await page.click(action); await waitButton('Dừng');
    holdPoll = true;
    await waitFor(() => pendingPoll);
    await page.click(action); await waitFor(() => pendingCancel);
    assert.ok(await page.$eval(action, button => button.disabled));
    await page.$eval(action, button => button.click());
    assert.equal(cancels, 2, 'Repeated clicks sent duplicate cancellation requests');
    pendingCancel(); pendingCancel = undefined; holdCancel = false;
    await waitButton('Tạo');
    holdPoll = false; pendingPoll(); pendingPoll = undefined;
    await page.waitForNetworkIdle();
    await waitButton('Tạo');

    // Failed cancellation keeps the active job visible and allows retrying Stop.
    await page.click(action); await waitButton('Dừng');
    failCancel = true;
    await page.click(action);
    await page.waitForFunction(() => document.body.textContent.includes('Không thể dừng lúc này'));
    await waitButton('Dừng');
    failCancel = false; await page.click(action); await waitButton('Tạo');
    assert.equal(cancels, 4);

    // Stop during image upload must never submit a new AI generation request.
    await page.waitForFunction(id => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].videoJobId === id, {}, job.id);
    await page.evaluateOnNewDocument(() => {
      const state = JSON.parse(localStorage.getItem('ai-video-studio:v1'));
      state.projects[0].referenceImages = [{id: 'upload', number: 1, name: 'image_1',
        dataUrl: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a6S8AAAAASUVORK5CYII='}];
      localStorage.setItem('ai-video-studio:v1', JSON.stringify(state));
    });
    await page.reload({waitUntil: 'networkidle0'});
    await waitButton('Tạo'); await page.click(action);
    await waitFor(() => pendingUpload);
    await waitButton('Dừng'); await page.click(action);
    pendingUpload(); pendingUpload = undefined;
    await waitButton('Tạo');
    assert.equal(creates, 3, 'Generation started after Stop was requested during upload');
    assert.deepEqual(errors, []);
    console.log('Cancellation UI: pending creation, queued jobs, stale polling, duplicate clicks, error retry, reload and image upload passed; no AI requests');
  } finally {
    if (browser) await browser.close();
    server.closeAllConnections(); server.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
