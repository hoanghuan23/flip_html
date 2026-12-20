/** Screenplay revision, reload and reuse in Chrome; all services are fake. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const styleConfig = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const ids = Object.fromEntries(['base', 'snapshot', 'export', 'edit', 'video'].map((key, index) => [key, (index + 10).toString(16).repeat(32)]));
const requests = [], jobs = new Map();
let project, snapshot, pipeline;
const scene = animal => ({id: '1', name: `${animal} chạy`, narration: `${animal} chạy.`,
  description: `${animal} chạy qua đường.`, duration: 3, voiceover: `${animal} chạy.`});
const scenes = animal => [scene(animal), {...scene(animal), id: '2', name: `${animal} đến nơi`}];
const result = animal => ({title: `${animal} chạy`, scenes: scenes(animal), sourceContent: `${animal} chạy.`});
const oldExport = {id: ids.export, snapshotId: ids.snapshot, status: 'succeeded', stage: 'complete',
  config: {filename: 'old.mp4', fps: 30, quality: 'delivery'}, duration: 3, width: 1920, height: 1080,
  result: {videoUrl: '/old.mp4', downloadUrl: '/download', bytes: 100}, error: null};
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  const json = (value, status = 200) => { res.writeHead(status, {'Content-Type': 'application/json'}); res.end(JSON.stringify(value)); };
  if (req.method === 'POST') {
    let text = ''; for await (const chunk of req) text += chunk;
    const body = JSON.parse(text); requests.push({pathname, body});
    if (pathname === '/api/phase-edits') return json({detail: 'Fixture không sửa phase.'}, 409);
    if (pathname === '/api/script-revisions') {
      if (body.operation !== 'edit') return json({detail: 'Invalid operation'}, 422);
      const id = ids.edit;
      const job = {id, projectId: body.projectId, baseScriptId: body.baseScriptId, status: 'running',
        stage: 'generating', error: null, result: null};
      jobs.set(id, job); return json(job, 202);
    }
    if (pathname === '/api/videos') {
      pipeline = {id: ids.video, projectId: body.projectId, categoryId: body.categoryId, styleId: body.styleId,
        status: 'failed', stage: 'graphics', error: 'Lỗi dựng giả lập',
        script: jobs.get(ids.edit)};
      return json(pipeline, 202);
    }
    return json({detail: 'Unexpected request'}, 400);
  }
  if (pathname === '/api/style-config') return json(styleConfig);
  if (pathname === '/api/projects') return json({projects: []});
  if (pathname === `/api/previews/${ids.snapshot}`) return json(snapshot);
  if (pathname === `/api/exports/${ids.export}`) return json(oldExport);
  if (pathname === `/api/videos/${ids.video}`) return json(pipeline);
  if (pathname.startsWith('/api/scripts/')) return json(jobs.get(pathname.split('/').at(-1)) || {}, jobs.has(pathname.split('/').at(-1)) ? 200 : 404);
  if (pathname.startsWith('/api/')) return json({}, 404);
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); return res.end(); }
  res.setHeader('Content-Type', {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
(async () => {
  let browser;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox']});
    const page = await browser.newPage(), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1000});
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});
    await page.waitForFunction(() => localStorage.getItem('ai-video-studio:v1'));
    project = await page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0]);
    Object.assign(project, {sourceContent: 'Chó chạy.', title: 'Chó chạy', scriptId: ids.base, scenes: scenes('Chó'),
      jobId: ids.export, lastSuccessfulExportId: ids.export});
    snapshot = {id: ids.snapshot, scriptId: ids.base, projectId: project.id, revision: 'v1', complete: true,
      styleId: project.styleId, categoryId: project.categoryId, duration: 3, width: 1920, height: 1080,
      sourceSignature: JSON.stringify({projectId: project.id, scriptId: ids.base, styleId: project.styleId, categoryId: project.categoryId}),
      phases: [{id: '1', name: 'Chó chạy', duration: 3, url: `/api/previews/${ids.snapshot}/phase_1.html`}]};
    project.snapshot = snapshot;
    const seed = await page.evaluateOnNewDocument(draft => {
      if (window.top === window) localStorage.setItem('ai-video-studio:v1', JSON.stringify({version: 1, projects: [draft], activeId: draft.id}));
    }, project);
    await page.reload({waitUntil: 'networkidle0'});
    await page.removeScriptToEvaluateOnNewDocument(seed.identifier);
    const clickText = async label => page.evaluate(text => {
      const button = [...document.querySelectorAll('button')].find(node => node.textContent.trim() === text);
      if (!button || button.disabled) throw new Error(`Button unavailable: ${text}`);
      button.click();
    }, label);
    const saved = () => page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0]);
    await page.click('button[aria-label="Mở rộng kịch bản"]');
    assert.equal(await page.$$('#kich-ban button[aria-label^="Sửa cảnh"]').then(nodes => nodes.length), 0);
    assert.equal(await page.$$('#kich-ban button[aria-label^="Xóa cảnh"]').then(nodes => nodes.length), 0);
    assert.ok(!(await page.$eval('#kich-ban', node => node.textContent)).includes('Thêm cảnh'));
    await clickText('Sửa đổi kịch bản');
    await page.type('dialog textarea', 'Thay chó thành mèo ở cảnh đầu.');
    await clickText('Áp dụng sửa đổi');
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].pendingScriptRevision?.jobId);
    assert.equal(requests.filter(r => r.pathname === '/api/script-revisions').length, 1);
    const request = requests.find(r => r.pathname === '/api/script-revisions').body;
    assert.equal(request.scope, 'all');
    assert.equal('sceneId' in request, false);
    assert.equal((await saved()).scriptId, ids.base, 'Do not replace the script before revision succeeds');
    await page.reload({waitUntil: 'networkidle0'});
    Object.assign(jobs.get(ids.edit), {status: 'succeeded', stage: 'completed', result: result('Mèo')});
    await page.waitForFunction(id => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].scriptId === id, {}, ids.edit);
    assert.equal(requests.filter(r => r.pathname === '/api/script-revisions').length, 1, 'Reload resumes polling without another edit');
    assert.equal((await saved()).sourceContent, 'Mèo chạy.');
    assert.equal((await saved()).scenes[1].name, 'Mèo đến nơi');
    assert.equal(await page.$eval('video[aria-label="Video MP4 đã xuất"]', node => node.getAttribute('src')), '/old.mp4');
    await page.click('button[aria-label="Mở rộng kịch bản"]');
    assert.ok(!(await page.content()).includes('Hoàn tác lần sửa gần nhất'));
    await clickText('Tạo video từ kịch bản đã sửa');
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].videoJobId);
    const rendered = requests.find(r => r.pathname === '/api/videos');
    assert.equal(rendered.body.scriptId, ids.edit);
    assert.equal(rendered.body.content, 'Mèo chạy.');
    await page.waitForFunction(() => [...document.querySelectorAll('button')].find(n => n.textContent.trim() === 'Sửa đổi kịch bản' && !n.disabled));
    assert.equal(requests.filter(r => r.pathname === '/api/videos').length, 1, 'Editing does not automatically render');
    assert.equal(requests.filter(r => r.pathname === '/api/phase-edits').length, 0, 'No phase session opens after export');
    assert.deepEqual(errors, []);
    console.log('Script revision E2E passed: edit, reload, old MP4 and canonical reuse.');
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
