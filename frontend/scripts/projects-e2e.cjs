/** Project recovery, download links, retry and persistent deletion. No AI calls. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const styleConfig = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const exportId = 'a'.repeat(32), scriptId = 'b'.repeat(32);
const draft = {id: 'local-project', title: 'Bản nháp đang sửa', sourceContent: 'Nội dung đang sửa',
  categoryId: 'all_styles', styleId: 'character-cartoon', scriptId, scenes: [], messages: [],
  updatedAt: '2026-12-10T00:00:00Z'};
const historical = {...draft, id: 'old-project', title: 'Video cũ trên máy chủ', sourceContent: '',
  jobId: exportId, lastSuccessfulExportId: exportId};
const projects = [{...draft, title: 'Tên cũ trên máy chủ', sourceContent: 'Nội dung cũ'}, historical];
const job = {id: exportId, snapshotId: 'c'.repeat(32), status: 'succeeded', stage: 'complete',
  config: {filename: 'video-cu.mp4', fps: 30, quality: 'delivery'}, duration: 2, width: 1920, height: 1080,
  result: {videoUrl: `/api/exports/${exportId}/video`, downloadUrl: `/api/exports/${exportId}/download`, bytes: 500}};
let unavailable = true;
const posts = [];
const videoId = 'd'.repeat(32), graphicsId = 'e'.repeat(32);
const resumeDraft = {...draft, id: 'resume-project', title: 'Preview đang làm dở',
  videoJobId: videoId, graphicsPreviewId: graphicsId};
const scene = {id: '1', name: 'Cảnh đã lưu', narration: '', description: 'Nhân vật giới thiệu', duration: 3};
let resumed = false, resumePolls = 0, resumePayload;
const pipeline = () => ({id: videoId, projectId: resumeDraft.id, categoryId: resumeDraft.categoryId,
  styleId: resumeDraft.styleId, status: resumed ? 'running' : 'failed', stage: 'graphics',
  error: resumed ? null : 'Ảnh cần chỉnh sửa.',
  script: {id: scriptId, status: 'succeeded', result: {title: resumeDraft.title, scenes: [scene]}},
  graphics: {id: graphicsId, projectId: resumeDraft.id, status: resumed ? 'running' : 'failed',
    stage: resumed ? 'images' : 'failed', completed: 1, total: 4, result: null, error: null}});
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  const json = (data, status = 200) => {
    res.writeHead(status, {'Content-Type': 'application/json'}); res.end(JSON.stringify(data));
  };
  if (req.method === 'POST' && pathname === '/api/videos' && projects.includes(resumeDraft)) {
    posts.push(pathname);
    let body = '';
    for await (const chunk of req) body += chunk;
    resumePayload = JSON.parse(body);
    resumed = true;
    return json(pipeline(), 202);
  }
  if (req.method !== 'GET') { posts.push(pathname); return json({detail: 'No generation in this test'}, 400); }
  if (pathname === '/api/style-config') return json(styleConfig);
  if (pathname === '/api/projects') return json(unavailable ? {detail: 'Offline'} : {projects}, unavailable ? 503 : 200);
  if (pathname === `/api/exports/${exportId}`) return json(job);
  if (pathname === `/api/videos/${videoId}`) { resumePolls++; return json(pipeline()); }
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
    const seed = await page.evaluateOnNewDocument(draft => {
      if (window.top === window) localStorage.setItem('ai-video-studio:v1', JSON.stringify({
        version: 1, projects: [draft], activeId: draft.id,
      }));
    }, draft);
    const clickText = text => page.$$eval('button', (buttons, text) => {
      const button = buttons.find(button => button.textContent.trim() === text);
      if (!button) throw new Error(`Button not found: ${text}`);
      button.click();
    }, text);
    const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')));
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});
    await page.removeScriptToEvaluateOnNewDocument(seed.identifier);
    await clickText('Dự án của tôi');
    await page.waitForFunction(() => document.body.textContent.includes('Chưa tải được kết quả trên máy chủ'));
    unavailable = false;
    await clickText('Thử lại');
    await page.waitForFunction(() => document.body.textContent.includes('Video cũ trên máy chủ'));
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects.length === 2);
    let state = await stored();
    assert.equal(state.activeId, draft.id);
    assert.equal(state.projects[0].title, draft.title);
    assert.equal(state.projects[0].sourceContent, draft.sourceContent);
    assert.equal(await page.$$eval('button strong', nodes => nodes.filter(node => node.textContent === 'Video cũ trên máy chủ').length), 1);
    await page.$$eval('button', buttons => buttons.find(button => button.querySelector('strong')?.textContent === 'Video cũ trên máy chủ').click());
    await page.waitForSelector(`a[href="${job.result.downloadUrl}"]`);
    assert.equal(await page.$eval('video[aria-label="Video MP4 đã xuất"]', node => node.getAttribute('src')), job.result.videoUrl);
    await page.reload({waitUntil: 'networkidle0'});
    await clickText('Dự án của tôi');
    await page.waitForSelector('button[aria-label="Xóa Video cũ trên máy chủ"]');
    await page.click('button[aria-label="Xóa Video cũ trên máy chủ"]');
    await page.click('button[aria-label="Xác nhận xóa dự án"]');
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).deletedIds.includes('old-project'));
    await page.reload({waitUntil: 'networkidle0'});
    await clickText('Dự án của tôi');
    await page.waitForFunction(() => !document.body.textContent.includes('Đang tìm các kết quả đã lưu'));
    state = await stored();
    assert.equal(state.projects.length, 1);
    assert.equal(state.projects[0].title, draft.title);
    assert.equal(await page.$('button[aria-label="Xóa Video cũ trên máy chủ"]'), null);
    assert.deepEqual(posts, []);

    // An unfinished server project reconnects before any preview is available.
    // Its existing Create button resumes the same pipeline and polls its progress.
    projects.push(resumeDraft);
    await page.reload({waitUntil: 'networkidle0'});
    await clickText('Dự án của tôi');
    await page.waitForSelector('button[aria-label="Xóa Preview đang làm dở"]');
    await page.$$eval('button', buttons => buttons.find(button =>
      button.querySelector('strong')?.textContent === 'Preview đang làm dở').click());
    await page.waitForFunction(() => document.body.textContent.includes('Ảnh cần chỉnh sửa.'));
    await page.waitForFunction(() => document.querySelector('#phong-cach button[aria-busy]')?.textContent.trim() === 'Tạo');
    await page.click('#phong-cach button[aria-busy]');
    await page.waitForFunction(() => document.querySelector('#phong-cach button[aria-busy]')?.textContent.trim() === 'Dừng');
    await page.waitForFunction(id => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects
      .find(project => project.id === 'resume-project')?.graphicsPreviewId === id, {}, graphicsId);
    state = await stored();
    const restored = state.projects.find(project => project.id === resumeDraft.id);
    assert.equal(restored.videoJobId, videoId);
    assert.equal(restored.scriptId, scriptId);
    assert.equal(resumePayload.content, resumeDraft.sourceContent);
    assert.equal(resumePayload.projectId, resumeDraft.id);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(() => document.querySelector('#phong-cach button[aria-busy]')?.textContent.trim() === 'Dừng');
    assert.ok(resumePolls >= 2);
    assert.deepEqual(posts, ['/api/videos']);
    assert.deepEqual(errors, []);
    console.log('Project recovery: retry, browser edits, deduplication, MP4 links, reload, deletion and resuming a saved preview passed.');
  } finally {
    if (browser) await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
