/** Manual MP4 export, retries and reload recovery in the built UI. No AI or rendering. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const styleConfig = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const snapshotId = 'a'.repeat(32), pipelineId = 'b'.repeat(32), originalExportId = 'c'.repeat(32);
const jobs = new Map(), posts = [];
let snapshot, pipeline, rejectNext = false;
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  const json = (data, status = 200) => {
    res.writeHead(status, {'Content-Type': 'application/json'}); res.end(JSON.stringify(data));
  };
  if (req.method === 'POST') {
    let body = '';
    for await (const chunk of req) body += chunk;
    posts.push({pathname, body: JSON.parse(body)});
    if (pathname === '/api/phase-edits') return json({detail: 'Preview fixture thiếu source để sửa.'}, 409);
    if (pathname !== '/api/exports') return json({detail: 'Unexpected generation request'}, 400);
    if (rejectNext) {rejectNext = false; return json({detail: 'Không thể lưu tác vụ xuất video.'}, 503);}
    const id = (posts.length + 10).toString(16).padStart(32, '0');
    const job = {id, snapshotId, config: JSON.parse(body).config, status: 'queued', stage: 'queued',
      duration: 2, width: 1920, height: 1080, error: null, result: null};
    jobs.set(id, job);
    return json(job, 202);
  }
  if (pathname === '/api/style-config') return json(styleConfig);
  if (pathname === `/api/previews/${snapshotId}`) return json(snapshot);
  if (pathname === `/api/videos/${pipelineId}`) return json(pipeline);
  if (pathname.startsWith('/api/exports/')) {
    const job = jobs.get(pathname.split('/')[3]);
    if (job && pathname.split('/').length === 4) return json(job);
  }
  if (pathname.startsWith('/api/')) return json({}, 404);
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.writeHead(404); return res.end();
  }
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
    await page.setViewport({width: 1440, height: 1080});
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});
    await page.waitForFunction(() => localStorage.getItem('ai-video-studio:v1'));
    const project = await page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0]);
    Object.assign(project, {title: 'Bản chỉnh sửa', sourceContent: 'Nội dung thử nghiệm',
      categoryId: 'all_styles', styleId: 'data-visualization', scriptId: 'd'.repeat(32)});
    snapshot = {id: snapshotId, projectId: project.id, revision: 'e'.repeat(64), complete: true,
      sourceSignature: JSON.stringify({projectId: project.id, scriptId: project.scriptId,
        categoryId: project.categoryId, styleId: project.styleId}),
      styleId: project.styleId, styleRevision: styleConfig.styles.find(style => style.id === project.styleId).revision ?? 1,
      duration: 2, width: 1920, height: 1080,
      phases: [{id: '1', name: 'Cảnh đã sửa', duration: 2, url: `/api/previews/${snapshotId}/phase_1.html`}]};
    const button = '#xem-truoc button[aria-busy]';
    const seed = async draft => {
      const script = await page.evaluateOnNewDocument(project => {
        if (window.top !== window) return;
        localStorage.setItem('ai-video-studio:v1', JSON.stringify({
          version: 1, projects: [project], activeId: project.id,
        }));
      }, draft);
      await page.reload({waitUntil: 'networkidle0'});
      await page.removeScriptToEvaluateOnNewDocument(script.identifier);
      await page.waitForSelector(button);
    };
    await seed(project);
    assert.equal(await page.$eval(button, node => node.disabled), true, 'No preview cannot export');
    await seed({...project, snapshot: {...snapshot, complete: false}});
    assert.equal(await page.$eval(button, node => node.disabled), true, 'Partial preview cannot export');
    await seed({...project, snapshot: {...snapshot, sourceSignature: 'old-script'}});
    assert.equal(await page.$eval(button, node => node.disabled), true, 'Stale script cannot export');
    await seed({...project, snapshot: {...snapshot, styleRevision: snapshot.styleRevision + 1}});
    assert.equal(await page.$eval(button, node => node.disabled), true, 'Stale style cannot export');
    const config = {filename: 'ban-da-sua', fps: 24, quality: 'looks'};
    const oldExport = {id: originalExportId, snapshotId, config, status: 'failed', stage: 'failed',
      duration: 2, width: 1920, height: 1080, error: 'Lần xuất cũ bị lỗi.', result: null};
    jobs.set(originalExportId, oldExport);
    pipeline = {id: pipelineId, projectId: project.id, categoryId: project.categoryId, styleId: project.styleId,
      status: 'failed', stage: 'export', error: oldExport.error, export: oldExport,
      graphics: {id: snapshotId, status: 'succeeded', result: snapshot}};
    await seed({...project, snapshot, videoJobId: pipelineId, jobId: originalExportId, lastExportConfig: config});
    await page.waitForFunction(selector => !document.querySelector(selector).disabled, {}, button);
    await page.click(button);
    await page.waitForFunction(selector => document.querySelector(selector).getAttribute('aria-busy') === 'true', {}, button);
    const defaultConfig = {filename: project.title, fps: 30, quality: 'delivery'};
    assert.deepEqual(posts, [{pathname: '/api/exports', body: {snapshotId, config: defaultConfig}}]);
    const first = [...jobs.values()].at(-1);
    Object.assign(first, {status: 'running', stage: 'rendering', progress: 42});
    await page.waitForFunction(() => document.querySelector('progress[aria-label="Tiến độ xuất video"]')?.value === 42);
    await page.click(button);
    assert.equal(posts.length, 1, 'Disabled export button prevents duplicate requests');
    // The old failed pipeline must retain the manual export ID after reloading.
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(() => document.querySelector('progress[aria-label="Tiến độ xuất video"]')?.value === 42);
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].jobId), first.id);
    Object.assign(first, {status: 'failed', stage: 'failed', error: 'Lỗi xuất thử nghiệm.'});
    await page.waitForFunction(() => document.querySelector('#xem-truoc [role="alert"]')?.textContent.includes('Lỗi xuất thử nghiệm.'));
    await page.waitForFunction(selector => !document.querySelector(selector).disabled, {}, button);
    await page.click(button);
    await page.waitForFunction(selector => document.querySelector(selector).disabled, {}, button);
    const second = [...jobs.values()].at(-1);
    assert.notEqual(second.id, first.id);
    assert.deepEqual(second.config, defaultConfig);
    Object.assign(second, {status: 'succeeded', stage: 'complete', result: {
      videoUrl: `/api/exports/${second.id}/video`, downloadUrl: `/api/exports/${second.id}/download`, bytes: 2048,
    }});
    await page.waitForSelector('#xem-truoc a[download]');
    assert.equal(await page.$eval('#xem-truoc a[download]', node => node.getAttribute('href')), second.result.downloadUrl);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForSelector('#xem-truoc a[download]');
    assert.equal(await page.$eval('#xem-truoc video', node => node.getAttribute('src')), second.result.videoUrl);
    rejectNext = true;
    await page.click(button);
    await page.waitForFunction(() => document.querySelector('#xem-truoc [role="alert"]')?.textContent.includes('Không thể lưu tác vụ'));
    assert.equal(await page.$eval(button, node => node.disabled), false, 'Request failure allows retry');
    await seed({...project, snapshot});
    await page.click(button);
    await page.waitForFunction(selector => document.querySelector(selector).disabled, {}, button);
    assert.deepEqual(posts.at(-1).body, {snapshotId, config: {filename: project.title, fps: 30, quality: 'delivery'}});
    assert.ok(posts.every(post => ['/api/exports', '/api/phase-edits'].includes(post.pathname)), 'Export must not regenerate AI assets');
    assert.deepEqual(errors, []);
    console.log('Manual export UI: eligibility, fixed defaults despite legacy settings, progress, retries, reload recovery and latest MP4; no AI requests');
  } finally {if (browser) await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
