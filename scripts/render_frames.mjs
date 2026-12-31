// Screenshot one phase page at given times, exactly as preview and export load it.
// node scripts/render_frames.mjs <request.json>
// request: {root, html, times:[s...], output_dir, chrome}; html and output_dir are relative to root.
// Prints {frames:[path...], problems:[text...]}: failed requests, page errors, missing renderAt.
import {createRequire} from 'node:module';
import {readFile, mkdir} from 'node:fs/promises';
import {createServer} from 'node:http';
import {dirname, extname, join, relative, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';

const repo = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(join(repo, 'frontend', 'package.json'));
const puppeteer = require('puppeteer-core');
const {root, html, times, output_dir: outputDir, chrome} = JSON.parse(await readFile(process.argv[2], 'utf8'));
const base = resolve(root);
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif',
  '.svg': 'image/svg+xml', '.json': 'application/json', '.wav': 'audio/wav', '.mp3': 'audio/mpeg',
  '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.otf': 'font/otf'};

// Serve only the workspace: anything else is a 404, as in the published preview.
const server = createServer(async (req, res) => {
  const path = resolve(base, '.' + decodeURIComponent(new URL(req.url, 'http://x').pathname));
  if (path !== base && !path.startsWith(base + sep)) { res.statusCode = 404; return res.end(); }
  try {
    const body = await readFile(path);
    res.setHeader('Content-Type', TYPES[extname(path).toLowerCase()] || 'application/octet-stream');
    res.end(body);
  } catch { res.statusCode = 404; res.end(); }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const origin = `http://127.0.0.1:${server.address().port}`;
const problems = new Set();
const local = url => url.startsWith(origin) ? decodeURIComponent(url.slice(origin.length + 1)) : url;
const browser = await puppeteer.launch({executablePath: chrome, headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--use-gl=angle', '--use-angle=swiftshader',
         '--enable-unsafe-swiftshader', '--autoplay-policy=no-user-gesture-required']});
try {
  const page = await browser.newPage();
  await page.setViewport({width: 1920, height: 1080, deviceScaleFactor: 1});
  page.on('response', r => { if (r.status() >= 400 && !r.url().endsWith('/favicon.ico')) problems.add(`HTTP ${r.status()} khi tải ${local(r.url())}`); });
  page.on('requestfailed', r => { if (!r.url().startsWith('data:')) problems.add(`Không tải được ${local(r.url())}`); });
  page.on('pageerror', e => problems.add('Lỗi JavaScript: ' + String(e.message || e).slice(0, 300)));
  page.on('console', m => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) problems.add('console.error: ' + m.text().slice(0, 300)); });
  await page.goto(`${origin}/${html.split('/').map(encodeURIComponent).join('/')}`, {waitUntil: 'networkidle0', timeout: 90000});
  const ready = await page.evaluate(async () => {
    if (typeof window.renderAt !== 'function') return false;
    if (window.previewReady) await window.previewReady;
    await document.fonts.ready;
    return true;
  });
  if (!ready) problems.add('Trang không expose window.renderAt(time).');
  const frames = [];
  await mkdir(resolve(base, outputDir), {recursive: true});
  const stem = html.split('/').pop().replace(/\.html?$/i, '');
  for (const t of ready ? times : []) {
    await page.evaluate(async t => {
      await window.renderAt(t);
      await Promise.all([...document.images].filter(i => i.getAttribute('src')).map(i => i.decode().catch(() => {})));
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    }, t);
    const file = resolve(base, outputDir, `${stem}_${String(t).replace('.', '_')}s.png`);
    await page.screenshot({path: file, clip: {x: 0, y: 0, width: 1920, height: 1080}});
    frames.push(relative(base, file).split(sep).join('/'));
  }
  // <img> elements that never decoded; images made with new Image() show up as failed requests above.
  for (const src of await page.evaluate(() => [...document.images]
      .filter(i => i.complete && !i.naturalWidth && i.src).map(i => i.src))) problems.add(`Ảnh hỏng ${local(src)}`);
  console.log(JSON.stringify({frames, problems: [...problems]}));
} finally { await browser.close(); server.close(); }
