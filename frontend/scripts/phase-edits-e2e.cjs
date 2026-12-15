/** Phase chat, image roles, undo, reload and MP4 versioning. No paid services. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const styles = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const rootId = 'a'.repeat(32), sessionId = 'b'.repeat(32), pipelineId = 'c'.repeat(32);
const uploads = [], renderJobs = new Map(), messages = [];
const png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j7ioAAAAASUVORK5CYII=';
let root, session, serial = 20, rejectExport = false;
const clone = value => JSON.parse(JSON.stringify(value));
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  const json = (value, status = 200) => {res.writeHead(status, {'Content-Type': 'application/json'}); res.end(JSON.stringify(value));};
  if (req.method === 'POST') {
    let raw = ''; for await (const part of req) raw += part;
    const body = JSON.parse(raw);
    if (pathname === '/api/exports') {
      if (rejectExport) {rejectExport = false; return json({detail: 'Render fixture failed'}, 503);}
      const id = (++serial).toString(16).padStart(32, '0');
      const value = {id, snapshotId: body.snapshotId, revision: root.revision, config: body.config,
        status: 'succeeded', stage: 'complete', createdAt: '2026-12-09', duration: 4, width: 1920, height: 1080,
        error: null, result: {videoUrl: `/api/exports/${id}/video`, downloadUrl: `/api/exports/${id}/download`, bytes: 100}};
      renderJobs.set(id, value); return json(value, 202);
    }
    if (pathname === '/api/phase-edits') {
      if (!renderJobs.size) return json({detail: 'Export first'}, 409);
      session ??= {id: sessionId, projectId: root.projectId, rootSnapshotId: rootId, snapshotIds: [rootId],
        snapshot: clone(root), revision: 0, status: 'idle', stage: 'idle', error: null, tokenUsage: {},
        threads: {'1': {messages: [], history: []}, '2': {messages: [], history: []}}};
      return json(session);
    }
    const action = pathname.match(new RegExp(`^/api/phase-edits/${sessionId}/phases/([12])/(messages|undo)$`));
    if (action) {
      if (body.revision !== session.revision) return json({detail: 'Revision conflict'}, 409);
      const phaseId = action[1], thread = session.threads[phaseId];
      session.revision++; session.status = 'queued'; session.stage = 'analyzing';
      session.operation = {phaseId, undo: action[2] === 'undo', baseSnapshotId: session.snapshot.id};
      if (action[2] === 'messages') {
        messages.push({phaseId, ...body});
        const images = (body.images || []).map((image, i) => ({...image, id: String(i), url: png}));
        uploads.push(...images);
        thread.messages.push({id: body.requestId, role: 'user', text: body.text, images, time: body.time});
      }
      return json(session, 202);
    }
    return json({detail: 'Unexpected mutation'}, 400);
  }
  if (pathname === '/api/style-config') return json(styles);
  if (pathname === `/api/phase-edits/${sessionId}`) return json(session);
  if (pathname === `/api/videos/${pipelineId}`) return json({id: pipelineId, projectId: root.projectId,
    status: 'succeeded', stage: 'completed', graphics: {id: rootId, status: 'succeeded', result: root},
    export: [...renderJobs.values()][0]});
  if (/^\/api\/previews\/[a-f0-9]{32}$/.test(pathname)) return json(pathname.endsWith(rootId) ? root : session.snapshot);
  if (pathname.endsWith('.html') && pathname.startsWith('/api/previews/')) {
    res.setHeader('Content-Type', 'text/html');
    return res.end('<script>window.addEventListener("message",()=>parent.postMessage({type:"preview-ready"},"*"));parent.postMessage({type:"preview-ready"},"*");</script>');
  }
  if (/^\/api\/exports\/[a-f0-9]{32}$/.test(pathname)) return json(renderJobs.get(pathname.split('/')[3]));
  if (pathname.startsWith('/api/')) {res.writeHead(404); return res.end();}
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file)) {res.writeHead(404); return res.end();}
  res.setHeader('Content-Type', {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});

function finish() {
  const {phaseId, undo, baseSnapshotId} = session.operation;
  const thread = session.threads[phaseId];
  const snapshot = clone(session.snapshot);
  snapshot.id = (++serial).toString(16).padStart(32, '0');
  snapshot.editSessionId = session.id; snapshot.rootSnapshotId = rootId;
  snapshot.phases.forEach((phase, i) => {phase.url = `/api/previews/${snapshot.id}/phase_${i + 1}.html`;});
  if (undo) thread.history.pop(); else thread.history.push(baseSnapshotId);
  thread.messages.push({id: 'assistant-' + serial, role: 'assistant', text: undo ? 'Đã hoàn tác phase.' : 'Đã sửa phase.', images: []});
  session.snapshot = snapshot; session.snapshotIds.push(snapshot.id); session.status = 'succeeded'; session.stage = 'completed';
  return snapshot.id;
}

(async () => {
  let browser;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox']});
    const page = await browser.newPage(), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1600, height: 1100});
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});
    const project = await page.evaluate(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0]);
    Object.assign(project, {sourceContent: 'Một câu chuyện', scriptId: 'd'.repeat(32), categoryId: 'all_styles', styleId: 'data-visualization'});
    root = {id: rootId, projectId: project.id, revision: 'e'.repeat(64), scriptId: project.scriptId,
      categoryId: project.categoryId, styleId: project.styleId, complete: true, renderer: 'motion-canvas-v1',
      sourceSignature: JSON.stringify({projectId: project.id, scriptId: project.scriptId, categoryId: project.categoryId, styleId: project.styleId}),
      styleRevision: styles.styles.find(style => style.id === project.styleId).revision ?? 1, duration: 4, width: 1920, height: 1080,
      phases: ['1', '2'].map((id, i) => ({id, name: `Cảnh ${id}`, duration: 2, url: `/api/previews/${rootId}/phase_${i + 1}.html`}))};
    const seed = await page.evaluateOnNewDocument(project => {
      if (window.top === window) localStorage.setItem('ai-video-studio:v1', JSON.stringify({version: 1, projects: [project], activeId: project.id}));
    }, {...project, snapshot: root});
    await page.reload({waitUntil: 'networkidle0'});
    await page.removeScriptToEvaluateOnNewDocument(seed.identifier);
    const findButton = text => page.evaluateHandle(text => [...document.querySelectorAll('button')].filter(button => button.textContent.trim() === text).at(-1), text);
    const click = async text => {const handle = await findButton(text); await handle.asElement().click(); await handle.dispose();};
    const disabled = text => page.evaluate(text => [...document.querySelectorAll('button')].find(button => button.textContent.trim() === text)?.disabled, text);
    const waitReady = () => page.waitForFunction(() => [...document.querySelectorAll('button')].some(button => button.textContent.trim() === 'Sửa phase này' && !button.disabled));
    const waitWorking = () => page.waitForFunction(() => document.querySelector('[class*="phaseChatStatus"]')?.textContent.includes('AI đang phân tích'));
    const openDetails = () => page.$eval('details[class*="animationDetails"]', node => {node.open = true;});
    const chooseOtherPhase = async () => {
      const selector = 'button[aria-pressed="false"][class*="phaseButton"]';
      // Keep the click below the sticky header, including after chat layout changes.
      await page.$eval(selector, node => node.scrollIntoView({block: 'center', behavior: 'instant'}));
      await page.click(selector);
    };
    await openDetails();
    assert.equal(await disabled('Sửa phase này'), true);
    await click('Xuất video');
    await waitReady();
    assert.equal(renderJobs.size, 1);
    await chooseOtherPhase();
    await click('Sửa phase này');
    await page.type('textarea[aria-label="Yêu cầu sửa phase"]', 'Dùng ảnh này làm nền');
    const chooserPromise = page.waitForFileChooser(); await click('Thêm ảnh');
    const chooser = await chooserPromise;
    const temporary = path.join(require('node:os').tmpdir(), `phase-chat-${process.pid}.png`);
    fs.writeFileSync(temporary, Buffer.from(png.split(',')[1], 'base64'));
    try {
      await chooser.accept([temporary]);
      await page.waitForSelector('[class*="phaseAttachments"] input[type="checkbox"]');
    } finally {fs.unlinkSync(temporary);}
    await page.click('[class*="phaseAttachments"] input[type="checkbox"]');
    await click('Gửi');
    await waitWorking();
    assert.equal(await disabled('Xuất video'), true);
    assert.equal(messages[0].phaseId, '2'); assert.equal(uploads[0].useAs, 'asset');
    const first = finish();
    await waitReady();
    await page.waitForFunction(id => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].snapshot.id === id, {}, first);
    assert.equal(await page.$eval('button[aria-pressed="true"][class*="phaseButton"]', node => node.textContent.includes('Phase 2')), true);
    assert.equal(renderJobs.size, 1, 'Chat never auto-exports');
    assert.ok((await page.content()).includes('Có chỉnh sửa chưa xuất video'));
    assert.ok(!(await page.content()).includes('Cần cập nhật preview'));
    assert.equal(await disabled('Xuất video'), false, 'A checked edit can be exported immediately');
    // The saved edit keeps its style even if the library is updated before reload.
    styles.styles.find(style => style.id === root.styleId).revision = root.styleRevision + 1;
    const reloadSeed = await page.evaluateOnNewDocument(id => {
      if (window.top !== window) return;
      const state = JSON.parse(localStorage.getItem('ai-video-studio:v1')); state.projects[0].videoJobId = id;
      state.projects[0].styleId = 'art-svg'; // Generation controls are independent of the edited snapshot.
      localStorage.setItem('ai-video-studio:v1', JSON.stringify(state));
    }, pipelineId);
    await page.reload({waitUntil: 'networkidle0'}); await page.removeScriptToEvaluateOnNewDocument(reloadSeed.identifier); await openDetails(); await waitReady();
    await page.waitForFunction(id => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].snapshot.id === id, {}, first);
    assert.ok(!(await page.content()).includes('Cần cập nhật preview'));
    assert.ok(!(await page.content()).includes('Kịch bản hoặc phong cách đã thay đổi'));
    assert.equal(await disabled('Xuất video'), false, 'Reload must retain export access to the edited revision');
    await click('Sửa phase này');
    assert.equal(await page.$eval('[aria-label="Hội thoại sửa phase"]', node => node.textContent.includes('Dùng ảnh này làm nền')), false);
    await chooseOtherPhase();
    await page.waitForFunction(() => document.querySelector('[aria-label="Hội thoại sửa phase"]')?.textContent.includes('Dùng ảnh này làm nền'));
    await click('Hoàn tác lần sửa gần nhất');
    await waitWorking();
    const undone = finish(); await waitReady();
    assert.equal(session.threads['2'].history.length, 0);
    await page.type('textarea[aria-label="Yêu cầu sửa phase"]', 'Đổi màu tiêu đề'); await click('Gửi');
    await waitWorking();
    const latest = finish(); await waitReady();
    assert.notEqual(latest, undone);
    rejectExport = true; await click('Xuất video');
    await page.waitForFunction(() => [...document.querySelectorAll('[role="alert"]')]
      .some(node => node.textContent.includes('Render fixture failed')));
    assert.equal(await page.$$('video[aria-label="Video MP4 đã xuất"]').then(v => v.length), 1, 'Prior MP4 stays visible');
    await click('Xuất video');
    await page.waitForFunction(() => !document.body.textContent.includes('Có chỉnh sửa chưa xuất video'));
    assert.equal([...renderJobs.values()].at(-1).snapshotId, latest);
    await waitReady();
    await page.screenshot({path: path.join(require('node:os').tmpdir(), 'phase-chat-desktop.png'), fullPage: true});
    await page.setViewport({width: 430, height: 900});
    assert.equal(await page.$eval('[class*="phaseChat"]', node => node.getBoundingClientRect().width <= 430), true);
    await page.screenshot({path: path.join(require('node:os').tmpdir(), 'phase-chat-mobile.png'), fullPage: true});
    assert.deepEqual(errors, []);
    console.log('Phase chat E2E passed: export unlock, image upload/use, phase isolation, undo, reload, old pipeline, manual re-export and mobile layout.');
  } finally {if (browser) await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
