// One-click workflow QA. Local API fixtures and a tiny local MP4; no AI requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const puppeteer = require('puppeteer-core');
const { chromePath } = require('./chrome-path.cjs');

const dist = path.resolve(__dirname, '../dist');
const id = 'a'.repeat(32), scriptId = 'b'.repeat(32), graphicsId = 'c'.repeat(32), exportId = 'd'.repeat(32);
const imageData = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=';
const image = Buffer.from(imageData.split(',')[1], 'base64');
const scenes = ['Cây xương rồng kỳ lạ', 'Cuộc sống giữa sa mạc'].map((name, index) => ({
  id: String(index + 1), name, duration: 1, narration: '', description: name,
  voiceover: 'Nước đóng băng trong mây.', duration_status: 'estimated',
  annotations: [{ text: 'Nước đóng băng', target: 'CLOUD', cue: 'đóng băng' }],
  illustrationNumbers: index === 0 ? [1] : [],
}));
const assets = [{ id: 'DESERT', name: 'Background sa mạc', category: 'background', pose: 'default', transparent: false },
  { id: 'XEKO', name: 'Xeko', category: 'character', pose: 'Cười, hai tay co nhẹ', transparent: true }]
  .map((asset) => ({ ...asset, assetId: asset.id, width: 32, height: 32,
    sha256: 'e'.repeat(64), url: `/api/graphics/${graphicsId}/previews/${asset.id}.png` }));
let input, videoJob, snapshot, video, createRequests = 0;
const forbiddenPosts = [], errors = [];
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  if (pathname.endsWith('.png')) { res.setHeader('Content-Type', 'image/png'); return res.end(image); }
  if (pathname === `/api/exports/${exportId}/video` || pathname === `/api/exports/${exportId}/download`) {
    res.setHeader('Content-Type', 'video/mp4'); return res.end(video);
  }
  if (pathname.startsWith('/api/previews/') && pathname.endsWith('.html')) {
    res.setHeader('Content-Type', 'text/html');
    return res.end('<html><body>Animation preview<script>addEventListener("message",()=>{});</script></body></html>');
  }
  if (pathname.startsWith('/api/')) {
    res.setHeader('Content-Type', 'application/json');
    if (req.method === 'POST') {
      let raw = ''; for await (const chunk of req) raw += chunk;
      if (pathname === '/api/images') return res.end(JSON.stringify({ id: 'f'.repeat(32), number: 1, kind: 'illustration' }));
      if (pathname === '/api/videos') {
        input = JSON.parse(raw); createRequests++;
        videoJob = { id, projectId: input.projectId, categoryId: input.categoryId, styleId: input.styleId,
          status: 'running', stage: 'script', error: null,
          script: { id: scriptId, status: 'running', stage: 'researching', result: null } };
        res.statusCode = 202;
      } else forbiddenPosts.push(pathname);
    }
    if (pathname === '/api/videos' || pathname === `/api/videos/${id}`) return res.end(JSON.stringify(videoJob));
    if (pathname === `/api/previews/${graphicsId}`) return res.end(JSON.stringify(snapshot));
    res.statusCode = 404; return res.end(JSON.stringify({ detail: 'Missing fixture' }));
  }
  const file = path.resolve(dist, '.' + (pathname === '/' ? '/index.html' : pathname));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file)) { res.statusCode = 404; return res.end(); }
  res.setHeader('Content-Type', ({ '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' })[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});

(async () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'studio-video-qa-'));
  let browser;
  try {
    const file = path.join(temporary, 'video.mp4');
    execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'color=c=purple:s=320x180:r=24',
      '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', file]);
    video = fs.readFileSync(file);
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    browser = await puppeteer.launch({ executablePath: chromePath(), headless: true, args: ['--no-sandbox'] });
    const page = await browser.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    const click = async (label) => {
      await page.waitForFunction((text) => [...document.querySelectorAll('button')]
        .some((b) => !b.disabled && b.textContent.trim() === text), {}, label);
      await page.evaluate((text) => [...document.querySelectorAll('button')]
        .find((b) => !b.disabled && b.textContent.trim() === text).click(), label);
    };
    await page.setViewport({ width: 1440, height: 1050 });
    await page.goto(`http://127.0.0.1:${server.address().port}`, { waitUntil: 'networkidle0' });
    assert.equal(await page.$eval('#phong-cach button[aria-busy]', (b) => b.disabled), true);
    assert.equal(await page.$$eval('button', (buttons) => buttons.filter((b) =>
      ['Tạo kịch bản', 'Tạo đồ họa', 'Xác nhận và tạo hoàn chỉnh', 'Xuất video'].includes(b.textContent.trim())).length), 0);
    await page.waitForFunction(() => localStorage.getItem('ai-video-studio:v1'));
    await page.evaluate((dataUrl) => {
      const state = JSON.parse(localStorage.getItem('ai-video-studio:v1'));
      state.projects[0].referenceImages = [{ id: 'upload', name: 'image_1', number: 1, kind: 'illustration', dataUrl }];
      localStorage.setItem('ai-video-studio:v1', JSON.stringify(state));
    }, imageData);
    await page.reload({ waitUntil: 'networkidle0' });
    await page.type('#source-text', 'Cây xương rồng sống giữa sa mạc như thế nào?');
    await click('Tạo');
    await page.waitForFunction(() => document.body.textContent.includes('nghiên cứu chủ đề'));
    assert.equal(createRequests, 1);
    assert.equal(input.content, 'Cây xương rồng sống giữa sa mạc như thế nào?');
    assert.equal(input.styleId, 'character-cartoon');
    assert.deepEqual(input.images, [{ number: 1, kind: 'illustration', imageId: 'f'.repeat(32) }]);
    assert.equal(JSON.stringify(input).includes('data:image/'), false);
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0].videoJobId);
    await page.reload({ waitUntil: 'networkidle0' });
    assert.equal(createRequests, 1);
    assert.equal(await page.$eval('#source-text', (input) => input.disabled), true);
    const signature = JSON.stringify({ projectId: input.projectId, scriptId, categoryId: input.categoryId, styleId: input.styleId });
    videoJob = { ...videoJob, stage: 'graphics', script: { ...videoJob.script, status: 'succeeded', stage: 'completed',
      result: { title: 'Cây xương rồng', scenes, input_type: 'topic', warnings: ['Kiểm tra số liệu.'],
        research: { status: 'sources_reported', sources: [{ title: 'Nguồn nghiên cứu', url: 'https://example.org/hail', claims: ['Nước đóng băng.'] }] } } },
      graphics: { id: graphicsId, sourceSignature: signature, status: 'running', stage: 'stills',
        completed: 1, total: 2, result: null, error: null,
        previews: scenes.map((scene) => ({ ...scene, complete: false, assets: assets.slice(0, 1) })) } };
    await page.waitForSelector('button[aria-label="Mở rộng kịch bản"]');
    assert.equal(await page.$eval('button[aria-label="Mở rộng kịch bản"]', (b) => b.getAttribute('aria-expanded')), 'false');
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (el) => el.checkVisibility()), false);
    await page.click('button[aria-label="Mở rộng kịch bản"]');
    await page.click('#kich-ban details summary');
    assert.equal(await page.$eval('#kich-ban details a', (a) => a.href), 'https://example.org/hail');
    await page.click('button[aria-label="Thu gọn kịch bản"]');
    await page.click('button[aria-label="Mở rộng ảnh PNG theo phase"]');
    await page.click('button[aria-label="Phóng to @image_1 · Phase 1"]');
    await page.waitForSelector('dialog[open] img');
    await page.keyboard.press('Escape');
    await page.click('button[aria-label="Thu gọn ảnh PNG theo phase"]');
    videoJob.graphics = { ...videoJob.graphics, confirmed: true, stage: 'phases',
      previews: scenes.map((scene) => ({ ...scene, complete: true, assets })) };
    snapshot = { id: graphicsId, revision: 'fixture', sourceSignature: signature, projectId: input.projectId,
      width: 1920, height: 1080, renderer: 'image-motion-v1', complete: false, totalPhases: 2,
      duration: 1, phases: [{ ...scenes[0], url: `/api/previews/${graphicsId}/phase_1.html` }] };
    videoJob.graphics.result = snapshot;
    await page.waitForSelector('#xem-truoc iframe');
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (el) => el.checkVisibility()), false);
    await page.click('#xem-truoc details summary');
    await page.waitForFunction(() => !document.querySelector('[aria-label="Phát preview"]').disabled);
    await page.click('[aria-label="Phát preview"]');
    await page.waitForFunction(() => Number(document.querySelector('[aria-label="Tua preview"]').value) > .1);
    await page.click('[aria-label="Tạm dừng preview"]');
    // Completion can happen while a different project is open.
    await click('Dự án của tôi');
    await click('Bắt đầu dự án mới');
    snapshot = { ...snapshot, complete: true, duration: 2, phases: scenes.map((scene, i) =>
      ({ ...scene, url: `/api/previews/${graphicsId}/phase_${i + 1}.html` })) };
    videoJob = { ...videoJob, stage: 'export', graphics: { ...videoJob.graphics, status: 'succeeded', result: snapshot },
      export: { id: exportId, snapshotId: graphicsId, status: 'running', stage: 'rendering', progress: 42,
        config: { filename: 'Cây xương rồng.mp4', fps: 30, quality: 'delivery' },
        duration: 2, width: 1920, height: 1080, result: null, error: null } };
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects.some((p) => p.jobId));
    assert.equal(await page.$('video'), null);
    await click('Dự án của tôi');
    await page.evaluate(() => [...document.querySelectorAll('dialog button strong')]
      .find((el) => el.textContent === 'Cây xương rồng').closest('button').click());
    await page.waitForFunction(() => document.body.textContent.includes('42%'));
    await page.reload({ waitUntil: 'networkidle0' });
    await page.waitForFunction(() => document.body.textContent.includes('42%'));
    assert.equal(createRequests, 1);
    videoJob = { ...videoJob, status: 'failed', error: 'Render cần thử lại.',
      export: { ...videoJob.export, status: 'failed', error: 'Render cần thử lại.' } };
    await page.waitForFunction(() => document.body.textContent.includes('Render cần thử lại.'));
    await click('Tạo');
    await page.waitForFunction(() => document.body.textContent.includes('nghiên cứu chủ đề'));
    assert.equal(createRequests, 2);
    // The backend returns the saved script/graphics when retrying export.
    videoJob = { ...videoJob, stage: 'completed', status: 'succeeded', script: { status: 'succeeded', id: scriptId,
      result: { title: 'Cây xương rồng', scenes } }, graphics: { id: graphicsId, status: 'succeeded', result: snapshot,
      previews: scenes.map((scene) => ({ ...scene, complete: true, assets })) },
      export: { id: exportId, snapshotId: graphicsId, status: 'succeeded', stage: 'complete', progress: 100,
        config: { filename: 'Cây xương rồng.mp4', fps: 30, quality: 'delivery' },
        duration: 2, width: 1920, height: 1080, error: null,
        result: { videoUrl: `/api/exports/${exportId}/video`, downloadUrl: `/api/exports/${exportId}/download`, bytes: video.length } } };
    await page.waitForSelector('video[aria-label="Video MP4 đã xuất"]');
    await page.waitForFunction(() => document.querySelector('video')?.readyState >= 1);
    await page.$eval('video', (video) => video.play());
    await page.waitForFunction(() => document.querySelector('video').currentTime > .1);
    await page.$eval('video', (video) => video.pause());
    assert.equal(await page.$eval('button[aria-label="Mở rộng kịch bản"]', (b) => b.getAttribute('aria-expanded')), 'false');
    assert.equal(await page.$eval('[aria-label="Ảnh PNG thành phần theo phase"]', (el) => el.checkVisibility()), false);
    assert.equal(await page.$eval('a[download]', (a) => a.getAttribute('href')), `/api/exports/${exportId}/download`);
    await page.reload({ waitUntil: 'networkidle0' });
    await page.waitForSelector('video[aria-label="Video MP4 đã xuất"]');
    for (const width of [375, 768, 1440]) {
      await page.setViewport({ width, height: 1050 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, `Overflow at ${width}`);
    }
    if (process.env.QA_SCREENSHOT) await page.screenshot({ path: process.env.QA_SCREENSHOT, fullPage: true });
    assert.deepEqual(forbiddenPosts, []);
    assert.deepEqual(errors, []);
    console.log('Passed: one-click creation, uploaded images, collapsed script/gallery, expand/zoom, HTML preview, background projects, reload, export retry, playable MP4, download, mobile layout.');
  } finally {
    if (browser) await browser.close();
    if (server.listening) await new Promise((resolve) => server.close(resolve));
    fs.rmSync(temporary, { recursive: true, force: true });
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
