/** Exercise the exact published bundle inside an opaque-origin, code-only iframe. No paid AI. */
const fs = require('node:fs');
const path = require('node:path');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const {actionTimes, reviewMotion} = require('./motion-quality.cjs');
const {reviewTextLayout, reviewTextChecks} = require('./text-layout.cjs');
async function main() {
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  const root = path.resolve(input.root);
  const three = input.renderer === 'three-js-v1';
  const source = input.html.replace(/<script src="(assets\/(?:motion-canvas|three-js)-[a-f0-9]{24}\.js)"><\/script>/g, (_, name) => {
    const file = path.resolve(root, name);
    if (!file.startsWith(root + path.sep)) throw Error('Invalid bundle path');
    return '<script>' + fs.readFileSync(file, 'utf8').replace(/<\/script/gi, '<\\/script') + '</script>';
  });
  const browser = await puppeteer.launch({executablePath: chromePath(), headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', ...(three ?
      ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : [])]});
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(45000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1920, height: 1080, deviceScaleFactor: 1});
    await page.setRequestInterception(true);
    page.on('request', request => {
      if (request.url().startsWith('data:') || request.url() === 'about:blank') request.continue();
      else {errors.push('Unexpected resource request: ' + request.url()); request.abort();}
    });
    async function mount() {
      await page.setContent('<html><body style="margin:0"><iframe sandbox="allow-scripts" style="border:0;width:1920px;height:1080px"></iframe></body></html>');
      await page.evaluate(source => {
        let id = 0;
        const pending = new Map();
        const frame = document.querySelector('iframe');
        window.motionReady = new Promise((resolve, reject) => {
          window.addEventListener('message', event => {
            if (event.source !== frame.contentWindow) return;
            const data = event.data;
            if (data?.type === 'preview-ready') resolve();
            if (data?.type === 'preview-error') reject(Error(data.message));
            if (data?.type === 'motion-rendered') {
              const callback = pending.get(data.id);
              if (callback) {pending.delete(data.id); data.error ? callback.reject(Error(data.error)) : callback.resolve(data);}
            }
          });
        });
        window.motionFrame = (t, fps, motionTargets = []) => new Promise((resolve, reject) => {
          const requestId = ++id;
          pending.set(requestId, {resolve, reject});
          frame.contentWindow.postMessage({type: 'motion-render', id: requestId, t, fps, inspect: true, motionTargets}, '*');
        });
        frame.srcdoc = source;
      }, source);
      await page.evaluate(() => Promise.race([window.motionReady, new Promise((_, reject) => setTimeout(() => reject(Error('Scene ready timeout')), 40000))]));
    }
    await mount();
    const samples = [];
    const textLayoutReports = [];
    const textChecks = input.textChecks ?? [];
    const textCheckReports = [];
    const motionChecks = input.motionChecks ?? [];
    const motionTargets = [...new Set([...motionChecks.map(check => check.key), ...(input.inspectionTargets ?? [])])];
    const motionReports = [];
    const reviewFrames = [];
    const actionReviewTimes = motionChecks.length ? motionChecks.flatMap(check => [
      Math.max(0, check.start - 1/30),
      ...(check.sample_fractions ?? [.5]).filter(f => f > 0 && f < .98)
        .map(f => check.start + (check.end - check.start) * f),
      Math.min(input.duration, check.end + 1/30)]) : [0, input.duration / 2, input.duration];
    const reviewTimes = [...new Set([...actionReviewTimes, ...(input.contactTimes ?? []),
      ...(input.visualReviewTimes ?? [])])];
    const reviewDir = input.reviewDir && path.resolve(input.reviewDir);
    if (reviewDir && !reviewDir.startsWith(root + path.sep)) throw Error('Invalid review directory');
    if (reviewDir) fs.mkdirSync(reviewDir, {recursive: true});
    for (const fps of input.fpses ?? [30]) {
      const times = [...new Set([0, Math.min(.2, input.duration / 4), input.duration / 2,
        input.duration * .83, input.duration, ...(input.sampleTimes ?? []),
        ...(reviewDir ? reviewTimes : []),
        ...textChecks.filter(check => check.time != null).map(check => check.time),
        ...motionChecks.flatMap(actionTimes)])].sort((a, b) => a - b);
      const actionSamples = [];
      const textSamples = [];
      for (const t of times) {
        const sample = await page.evaluate(({t, fps, motionTargets}) => window.motionFrame(t, fps, motionTargets), {t, fps, motionTargets});
        samples.push({t, fps, hash: sample.hash, different: sample.different,
          ...(input.inspectionTargets ? {media: sample.media, subjects: sample.subjects} : {})});
        const layoutErrors = reviewTextLayout(sample.texts);
        if (three) {
          for (const [i, a] of (sample.texts ?? []).entries()) {
            const [l, t, r, b] = a.bounds;
            for (const other of sample.texts.slice(0, i)) {
              const [ol, ot, or, ob] = other.bounds;
              const area = Math.max(0, Math.min(r, or) - Math.max(l, ol)) * Math.max(0, Math.min(b, ob) - Math.max(t, ot));
              if (area > .32 * Math.min((r-l)*(b-t), (or-ol)*(ob-ot))) layoutErrors.push(`Overlapping labels: "${a.text}", "${other.text}"`);
            }
          }
        }
        textLayoutReports.push({t, fps, checked: sample.texts?.length ?? 0, errors: layoutErrors,
          ...(input.includeTextBounds ? {texts: sample.texts} : {})});
        errors.push(...layoutErrors.map(error => `${t.toFixed(2)}s: ${error}`));
        textSamples.push({t, texts: sample.visibleTexts ?? sample.texts});
        actionSamples.push({t, subjects: sample.subjects, media: sample.media});
        if (reviewDir && !reviewFrames.some(frame => frame.t === t) && reviewTimes.includes(t)) {
          const file = path.join(reviewDir, `frame-${t.toFixed(6)}.png`);
          await page.screenshot({path: file});
          reviewFrames.push({t, fps, file: path.relative(root, file)});
        }
      }
      const textErrors = reviewTextChecks(textChecks, textSamples);
      textCheckReports.push({fps, checks: textChecks, passed: !textErrors.length, errors: textErrors});
      errors.push(...textErrors);
      for (const check of motionChecks) {
        const report = reviewMotion(check, actionSamples);
        motionReports.push({...report, fps});
        if (!report.passed) errors.push(report.error);
      }
      const t = input.duration * .43;
      const first = await page.evaluate(t => window.motionFrame(t), t);
      await page.evaluate(async duration => {await window.motionFrame(duration); await window.motionFrame(0);}, input.duration);
      const second = await page.evaluate(t => window.motionFrame(t), t);
      if (first.hash !== second.hash) errors.push('Backward seeking changes the same frame');
    }
    const at = input.duration * .43;
    const before = await page.evaluate(at => window.motionFrame(at, 30), at);
    await mount();
    const after = await page.evaluate(at => window.motionFrame(at, 30), at);
    if (before.hash !== after.hash) errors.push('Reload changes the same frame');
    if (!samples.some(sample => sample.different > 100)) errors.push('Scene contains no visible geometry or text');
    if (input.screenshot) {
      await page.evaluate(t => window.motionFrame(t), input.screenshotTime ?? input.duration * .83);
      await page.screenshot({path: input.screenshot});
    }
    process.stdout.write(JSON.stringify({passed: !errors.length, errors: [...new Set(errors)],
      sampledFrames: samples.length, samples, motionReports, textLayoutReports, textCheckReports,
      reviewFrames, visualReview: 'requires_frame_inspection'}));
  } finally {await browser.close();}
}
main().catch(error => {process.stderr.write(String(error.stack ?? error)); process.exitCode = 1;});
