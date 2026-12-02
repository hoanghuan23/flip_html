// Check the exact trusted runtime + scene data before exposing a scene to preview/export.
const fs = require('node:fs');
const path = require('node:path');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
async function main() {
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  const root = path.resolve(input.root);
  const html = input.html.replace(/<script src="(assets\/art-svg-[a-f0-9]+\.js)"><\/script>/g, (_, relative) => {
    const runtime = path.resolve(root, relative);
    if (!runtime.startsWith(root + path.sep)) throw new Error('Invalid runtime path');
    return '<script>' + fs.readFileSync(runtime, 'utf8').replace(/<\/script/gi, '<\\/script') + '</script>';
  });
  const browser = await puppeteer.launch({executablePath: chromePath(), headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage']});
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.setRequestInterception(true);
    page.on('request', r => r.url().startsWith('data:') ? r.continue() : r.abort());
    await page.setViewport({width: 1920, height: 1080});
    await page.setContent(html, {waitUntil: 'load'});
    await page.evaluate(async () => {
      if (!window.previewReady) throw new Error('Missing previewReady');
      await window.previewReady;
      window.renderAt(0);
    });
    const report = await page.evaluate(({scene, duration}) => {
      const errors = [], seen = new Set();
      const times = new Set([0, duration, duration / 2]);
      for (let t = 0; t <= duration; t += Math.max(.1, duration / 30)) times.add(t);
      for (const track of scene.tracks) for (const [t] of track.keyframes) times.add(t);
      const root = document.getElementById('art-runtime-stage');
      const phase = JSON.parse(document.getElementById('scene-data').textContent).phase;
      if (phase.background_image !== undefined && getComputedStyle(document.getElementById('art-runtime-paper')).fill !== 'rgba(0, 0, 0, 0)') {
        errors.push('Paper hides uploaded background');
      }
      if (!root || !root.querySelector('path,rect,circle,ellipse,text,polygon,line')) errors.push('Empty SVG artwork');
      const ordered = Array.from(times).sort((a, b) => a - b);
      const sampled = ordered.length <= 400 ? ordered : Array.from({length: 400}, (_, i) => ordered[Math.round(i * (ordered.length - 1) / 399)]);
      for (const t of sampled) {
        window.renderAt(t);
        for (const actor of scene.actors) {
          const node = document.getElementById(actor.id);
          if (!node) { errors.push('Missing actor ' + actor.id); continue; }
          const bounds = node.getBoundingClientRect();
          if (![bounds.x, bounds.y, bounds.width, bounds.height].every(Number.isFinite)) errors.push('Nonfinite bounds ' + actor.id);
          if (bounds.width > 0 && bounds.height > 0 && bounds.right > 0 && bounds.left < 1920 && bounds.bottom > 0 && bounds.top < 1080 &&
              Number(node.getAttribute('opacity')) > .01) seen.add(actor.id);
          for (const child of node.querySelectorAll('*')) for (const attr of child.attributes) {
            if (/NaN|Infinity|undefined/.test(attr.value)) errors.push('Invalid geometry ' + actor.id);
          }
        }
      }
      for (const actor of scene.actors) if (!seen.has(actor.id)) errors.push('Actor never visible in canvas: ' + actor.id);
      const t = duration * .43;
      window.renderAt(t); const first = root.outerHTML;
      window.renderAt(duration); window.renderAt(0); window.renderAt(t);
      if (root.outerHTML !== first) errors.push('Arbitrary frame order changes the same frame');
      if (document.querySelector('input[type=range],button')) errors.push('Unexpected HTML playback controls');
      return {passed: !errors.length, errors: [...new Set(errors)], sampledFrames: times.size, actors: scene.actors.length};
    }, input);
    if (errors.length) { report.passed = false; report.errors.push(...errors); }
    if (input.screenshot) {
      await page.evaluate(t => window.renderAt(t), input.duration * .43);
      await page.screenshot({path: input.screenshot});
    }
    process.stdout.write(JSON.stringify(report));
  } finally { await browser.close(); }
}
main().catch(error => { process.stderr.write(error.stack); process.exitCode = 1; });
