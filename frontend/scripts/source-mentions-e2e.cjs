/** Mentions follow the selected style and coexist with uploaded image mentions. */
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
const characters = ['haku', 'Ashitaka_render', 'chihiro'].map((name, index) => ({id: String(index), name}));
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const json = value => {
    response.writeHead(200, {'Content-Type': 'application/json'});
    response.end(JSON.stringify(value));
  };
  if (pathname === '/api/style-config') return json(styleConfig);
  if (pathname === '/api/projects') return json({projects: []});
  if (pathname === '/api/styles/character-cartoon/characters') return json({characters});
  if (pathname === '/api/styles/art-svg/characters') return json({characters: []});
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
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 4);
    assert.deepEqual(await page.$$eval('#source-mention-options [role=option]', nodes => nodes.map(node => node.children[1].textContent)),
      ['haku', 'Ashitaka_render', 'chihiro', 'image_1']);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    assert.equal(await page.$eval('#source-text', node => node.value), '@Ashitaka_render ');
    await page.type('#source-text', '@chi');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 1);
    await page.click('#source-mention-options [role=option]');
    assert.equal(await page.$eval('#source-text', node => node.value), '@Ashitaka_render @chihiro ');
    await page.click('button[aria-label="Art Line"]');
    await page.waitForFunction(() => document.querySelector('#source-mention-help')?.textContent === 'Gõ @ để chọn ảnh tham khảo.');
    await page.click('#source-text');
    await page.keyboard.down('Control'); await page.keyboard.press('A'); await page.keyboard.up('Control');
    await page.type('#source-text', '@');
    await page.waitForFunction(() => document.querySelectorAll('#source-mention-options [role=option]').length === 1);
    assert.equal(await page.$eval('#source-mention-options [role=option]', node => node.children[1].textContent), 'image_1');
    assert.deepEqual(errors, []);
    console.log('Style scoped character mentions and image mentions passed.');
  } finally {
    await browser?.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
