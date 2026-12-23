/** Mentions use a shared library across styles and coexist with uploaded image mentions. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const styleConfig = require('../../config/style_config.json');
const dist = path.resolve(__dirname, '../dist');
const pixel = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9kAAAAASUVORK5CYII=';
const draft = {
  id: 'mention-project', title: 'Mentions', sourceContent: '', categoryId: 'all_styles',
  styleId: 'character-cartoon', scenes: [], messages: [], updatedAt: new Date().toISOString(),
  referenceImages: [{id: 'uploaded-image', name: 'photo.png', number: 1, dataUrl: pixel}],
};
const characters = ['haku', 'Ashitaka_render', 'chihiro', 'gấu nâu'].map((name, index) => ({id: String(index), name}));
let characterMode = 'ready';
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const json = value => {
    response.writeHead(200, {'Content-Type': 'application/json'});
    response.end(JSON.stringify(value));
  };
  if (pathname === '/api/style-config') return json(styleConfig);
  if (pathname === '/api/projects') return json({projects: []});
  if (pathname === '/api/styles/shared/characters') {
    if (characterMode === 'error') {
      response.writeHead(503, {'Content-Type': 'application/json'});
      return response.end(JSON.stringify({detail: 'Không thể đọc thư viện nhân vật.'}));
    }
    if (characterMode === 'empty') return json({characters: []});
    if (characterMode === 'loading') return setTimeout(() => json({characters}), 700);
    return json({characters});
  }

  if (pathname.endsWith('/kits')) return json({kits: []});
  if (pathname.endsWith('/kit-sessions')) return json({sessions: []});
  if (pathname.startsWith('/api/')) return json({});
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    response.writeHead(404); return response.end();
  }
  response.setHeader('Content-Type', {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(response);
});

(async () => {
  let browser;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox']});
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.evaluateOnNewDocument(value => localStorage.setItem('ai-video-studio:v1', JSON.stringify({
      version: 1, projects: [value], activeId: value.id,
    })), draft);
    await page.goto(`http://127.0.0.1:${server.address().port}`, {waitUntil: 'networkidle0'});
    await page.waitForFunction(() => document.querySelector('#source-mention-help')?.textContent.includes('nhân vật'));
    await page.click('#source-text');
    await page.type('#source-text', '@');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 5);
    assert.deepEqual(await page.$$eval('#source-mention-options [role=option]', nodes => nodes.map(node => node.children[1].textContent)),
      ['haku', 'Ashitaka_render', 'chihiro', 'gấu nâu', 'image_1']);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    assert.equal(await page.$eval('#source-text', node => node.value), '@Ashitaka_render ');
    await page.type('#source-text', '@chi');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 1);
    await page.click('#source-mention-options [role=option]');
    assert.equal(await page.$eval('#source-text', node => node.value), '@Ashitaka_render @chihiro ');
    const coloredMentions = await page.$eval('#source-text', node => [...node.previousElementSibling.querySelectorAll('span')]
      .map(span => ({text: span.textContent, color: getComputedStyle(span).color})));
    assert.deepEqual(coloredMentions, [
      {text: '@Ashitaka_render', color: 'rgb(37, 99, 235)'},
      {text: '@chihiro', color: 'rgb(37, 99, 235)'},
    ]);
    await page.keyboard.sendCharacter('@gấu n');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 1);
    assert.equal(await page.$eval('#source-mention-options [role=option]', node => node.children[1].textContent), 'gấu nâu');
    await page.keyboard.press('Enter');
    assert.equal(await page.$eval('#source-text', node => node.value), '@Ashitaka_render @chihiro @gấu nâu ');
    assert.deepEqual(await page.$eval('#source-text', node => [...node.previousElementSibling.querySelectorAll('span')]
      .map(span => span.textContent)), ['@Ashitaka_render', '@chihiro', '@gấu nâu']);
    await page.keyboard.sendCharacter('đuổi theo');
    assert.equal(await page.$('#source-mention-options'), null);
    await page.keyboard.sendCharacter('\n' + 'Hoạt ảnh: @haku đứng dưới mưa, nhìn về phía trước.\n'.repeat(35));
    await page.setViewport({width: 390, height: 844});
    await page.$eval('#source-text', node => {
      node.style.height = '300px';
      node.scrollTop = node.scrollHeight;
      node.dispatchEvent(new Event('scroll'));
    });
    await page.waitForFunction(() => {
      const input = document.querySelector('#source-text'), mirror = input.previousElementSibling;
      return input.clientWidth === mirror.clientWidth && input.clientHeight === mirror.clientHeight
        && input.scrollTop > 0 && Math.abs(input.scrollTop - mirror.scrollTop) < 1
        && input.scrollHeight === mirror.scrollHeight;
    });
    await page.setViewport({width: 1440, height: 1100});
    await page.click('button[aria-label="Data Visualization"]');
    await page.waitForFunction(() => document.querySelector('#source-mention-help')?.textContent.includes('thư viện dùng chung'));
    await page.click('#source-text');
    await page.keyboard.down('Control'); await page.keyboard.press('A'); await page.keyboard.up('Control');
    await page.type('#source-text', '@');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 5);
    assert.deepEqual(await page.$$eval('#source-mention-options [role=option]', nodes => nodes.map(node => node.children[1].textContent)),
      ['haku', 'Ashitaka_render', 'chihiro', 'gấu nâu', 'image_1']);

    // Empty shared libraries still explain why no characters are available.
    characterMode = 'empty';
    await page.evaluateOnNewDocument(value => localStorage.setItem('ai-video-studio:v1', JSON.stringify({
      version: 1, projects: [value], activeId: value.id,
    })), {...draft, referenceImages: [], styleId: 'data-visualization'});
    await page.reload({waitUntil: 'networkidle0'});
    await page.type('#source-text', '@');
    await page.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(node => node.textContent.includes('Chưa có nhân vật')));
    await page.keyboard.press('Escape');
    assert.equal(await page.$('#source-mention-options'), null);

    // A failed request stays visible and can be retried without leaving the input.
    characterMode = 'error';
    await page.click('button[aria-label="Character Cartoon"]');
    await page.click('#source-text');
    await page.keyboard.press('End');
    await page.type('#source-text', 'h');
    await page.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(node => node.textContent.includes('Không tải được danh sách nhân vật')));
    characterMode = 'loading';
    const retry = await page.$('div[role=status] button');
    await retry.click();
    await page.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(node => node.textContent.includes('Đang tải nhân vật')));
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 1);
    await page.keyboard.press('Enter');
    assert.equal(await page.$eval('#source-text', node => node.value), '@haku ');
    assert.deepEqual(errors, []);
    console.log('Character/image mentions, empty libraries, loading and retry passed.');
  } finally {
    await browser?.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
