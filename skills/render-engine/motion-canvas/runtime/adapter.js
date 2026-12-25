// Trusted browser adapter. The application owns the clock; Motion Canvas owns the drawing.
import {BBox, Player, Stage, Vector2, PlaybackState, waitFor} from '@motion-canvas/core';
import {Img, Rect, Txt} from '@motion-canvas/2d';
const phaseDuration = __PHASE_DURATION__;
const config = {size: new Vector2(1920, 1080), fps: 30, range: [0, phaseDuration], audioOffset: 0, resolutionScale: 1};
const description = project.scenes[0];
const original = description.config;
description.config = function* (view) {
  if (presentation) {
    const {background, board, boardInBackground, actor, cue, height, position} = presentation;
    const [x, y, width, boardHeight] = board;
    const center = [x + width / 2 - 960, y + boardHeight / 2 - 540];
    const image = decoded.get(trustedImages[background]);
    const fit = Math.min(1920 / image.naturalWidth, 1080 / image.naturalHeight);
    view.add(new Img({key: 'subject:' + background, src: trustedImages[background],
      width: boardInBackground ? 1920 : image.naturalWidth * fit,
      height: boardInBackground ? 1080 : image.naturalHeight * fit}));
    if (!boardInBackground) {
      view.add(new Rect({key: 'board:rim', position: center, width: width + 30, height: boardHeight + 30,
        radius: 20, fill: '#8396a3', stroke: '#263641', lineWidth: 5, shadowBlur: 18,
        shadowColor: '#15233955', shadowOffsetY: 10}));
      view.add(new Rect({key: 'board:surface', position: center, width, height: boardHeight, fill: '#ffffff'}));
    }
    // The lesson has its own origin. A full-screen effect must stay inside the board.
    const safe = new Rect({key: 'board:margin', position: center, width: width * .9,
      height: boardHeight * .9, clip: true});
    const content = new Rect({key: 'board:lesson', size: [1920, 1080],
      scale: Math.min(width / 1920, boardHeight / 1080) * .9});
    view.add(safe);
    safe.add(content);
    const definition = trustedDefinitions[actor];
    const host = new TrustedKitMedia({media: definition, cue, height, position});
    view.add(host);
    if (definition.cues[cue].kind === 'motion') yield host.play(cue, phaseDuration);
    yield* original(content);
  } else {
    yield* original(view);
  }
  yield* waitFor(phaseDuration + 1);
};
const player = new Player(project, config, {paused: true, muted: true, loop: false});
// Cancel Player's RAF before its first tick. Drive PlaybackManager directly, including in frozen export clocks.
player.deactivate();
const stage = new Stage();
stage.configure({...config, colorSpace: 'srgb', background: '#f8fafc'});
stage.finalBuffer.id = 'motion-canvas-stage';
stage.finalBuffer.style.cssText = 'display:block;width:100%;height:100%;object-fit:contain';
document.getElementById('stage').append(stage.finalBuffer);
let fatal = null;
const imageReady = Promise.all([...new Set([...Object.values(trustedImages),
  ...trustedOverlays.filter(row => row.src).map(row => row.src)])].map(async src => {
  const image = new Image();
  image.src = src;
  await image.decode();
  decoded.set(src, image);
}));
project.logger.onLogged.subscribe(entry => {
  if (entry.level === 'error') fatal = new Error(String(entry.message));
});
async function draw(seconds) {
  if (!Number.isFinite(seconds)) throw new Error('Invalid frame time');
  const time = Math.max(0, Math.min(phaseDuration, seconds));
  const frame = Math.min(Math.floor(time * config.fps + 1e-7), Math.ceil(phaseDuration * config.fps) - 1);
  player.playback.state = PlaybackState.Paused;
  await player.playback.seek(Math.max(0, frame));
  TrustedKitMedia?.setSceneTime(frame / config.fps);
  await stage.render(player.playback.currentScene, player.playback.previousScene);
  // User illustration cues are trusted canvas layers, included in checks and export.
  let shown = null;
  for (const row of trustedOverlays) {
    if (row.time > time) continue;
    shown = row.operation === 'hide' ? null : row;
  }
  if (shown) {
    const ctx = stage.context;
    const image = decoded.get(shown.src);
    const [x, y, width, height] = presentation?.illustration ?? shown.bounds ?? [1340, 76, 500, 640];
    const captionHeight = shown.caption ? 48 : 0;
    const availableHeight = height - captionHeight;
    const ratio = Math.min(width / image.width, availableHeight / image.height);
    ctx.save();
    if (!shown.bounds && !presentation) {
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(x - 12, y - 12, width + 24, height + 24);
    }
    ctx.drawImage(image, x + (width - image.width * ratio) / 2,
      y + (availableHeight - image.height * ratio) / 2, image.width * ratio, image.height * ratio);
    if (shown.caption) {
      ctx.fillStyle = '#222222'; ctx.font = '600 28px Inter'; ctx.textBaseline = 'top';
      ctx.fillText(shown.caption, x, y + availableHeight + 8, width);
    }
    ctx.restore();
  }
  if (fatal) throw fatal;
}
let chain = Promise.all([imageReady, document.fonts.load('64px Inter', 'Đồ họa Việt Nam'), document.fonts.load('64px Inter', 'ABC')]).then(async () => {
  player.playback.fps = config.fps;
  await player.playback.recalculate();
  await draw(0);
});
function enqueue(task) {
  const result = chain.then(task);
  chain = result.catch(() => {});
  return result;
}
window.previewReady = chain;
window.renderAt = seconds => enqueue(() => draw(seconds));
window.configureRender = ({fps}) => enqueue(async () => {
  if (![24, 30, 60].includes(fps)) throw new Error('Unsupported frame rate');
  if (fps !== config.fps) {
    config.fps = fps;
    player.playback.fps = fps;
    player.playback.reload();
    await player.playback.recalculate();
    await draw(0);
  }
});
const appearanceHashes = new Map();
function inspect(motionTargets = []) {
  const bytes = stage.context.getImageData(0, 0, 1920, 1080).data;
  let hash = 2166136261, different = 0;
  const first = bytes.slice(0, 4);
  for (let i = 0; i < bytes.length; i += 4) {
    hash = Math.imul(hash ^ bytes[i], 16777619);
    hash = Math.imul(hash ^ bytes[i+1], 16777619);
    hash = Math.imul(hash ^ bytes[i+2], 16777619);
    if (bytes[i] !== first[0] || bytes[i+1] !== first[1] || bytes[i+2] !== first[2]) different++;
  }
  const subjects = {};
  const media = {};
  const scene = player.playback.currentScene;
  for (const key of motionTargets) {
    const root = scene.getNode(key);
    if (!root || !root.parent()) continue;
    if (TrustedKitMedia && root instanceof TrustedKitMedia) media[key] = root.inspectMedia();
    const nodes = [root, ...root.findAll(node => !media[key] || node.key !== key + ':mouth')];
    const painted = node => (typeof node.src === 'function' && !!node.src()) ||
      (typeof node.fill === 'function' && node.fill() != null) ||
      (typeof node.stroke === 'function' && node.stroke() != null);
    const anchor = nodes.find(node => painted(node) && node.absoluteOpacity() >= .05);
    subjects[key] = nodes.map(node => {
      // Local geometry excludes opacity, colour and camera/ancestor transforms.
      // Compare persistent nodes only: toggling two static poses is not motion.
      const transform = {}, shape = {};
      for (const name of ['position', 'rotation', 'scale', 'skew']) {
        if (typeof node[name] === 'function') transform[name] = node[name]();
      }
      for (const name of ['width', 'height', 'data', 'points', 'start', 'end', 'startAngle', 'endAngle']) {
        if (typeof node[name] === 'function') shape[name] = node[name]();
      }
      const serialize = value => JSON.stringify(value, (_, v) => typeof v === 'number' ? Math.round(v * 100) / 100 : v);
      const matrix = anchor && painted(node) ? anchor.worldToLocal().multiply(node.localToWorld()) : null;
      // A child wrapper moving the whole body is still rigid. Measure visible
      // parts relative to one another, cancelling shared camera/root transforms.
      const values = matrix ? [matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f] : null;
      const pose = values?.every(Number.isFinite) ? serialize({shape, matrix: values}) : null;
      let appearance = null;
      if (typeof node.src === 'function' && node.src() && typeof node.image === 'function') {
        const src = String(node.src());
        if (!appearanceHashes.has(src)) {
          const image = node.image();
          if (image?.naturalWidth && image?.naturalHeight) {
            const canvas = document.createElement('canvas');
            canvas.width = Math.min(512, image.naturalWidth);
            canvas.height = Math.min(512, image.naturalHeight);
            const context = canvas.getContext('2d', {willReadFrequently: true});
            context.drawImage(image, 0, 0, canvas.width, canvas.height);
            const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
            let hash = 2166136261;
            for (let i = 0; i < pixels.length; i++) hash = Math.imul(hash ^ pixels[i], 16777619);
            appearanceHashes.set(src, `${canvas.width}x${canvas.height}:${(hash >>> 0).toString(16)}`);
          }
        }
        appearance = appearanceHashes.get(src) ?? null;
      }
      return {key: node.key, root: node === root, opacity: node.absoluteOpacity(),
        geometry: serialize({transform, shape}), pose, anchor: anchor?.key, appearance};
    });
  }
  // Measure laid-out text after rendering, with fonts and ancestor transforms
  // applied. textAlign alone does not change a Txt node's centre anchor.
  const view = scene.getView();
  const boundsIn = (node, space) => {
    const matrix = space.worldToLocal().multiply(node.localToWorld());
    const box = BBox.fromPoints(...BBox.fromSizeCentered(node.size()).transformCorners(matrix));
    return [box.left, box.top, box.right, box.bottom];
  };
  const textNodes = view.findAll(node => node instanceof Txt && !node.parentTxt());
  const visibleTexts = textNodes.filter(node => node.absoluteOpacity() > .01 && node.text().trim())
    .map(node => ({text: node.text(), bounds: boundsIn(node, view)}))
    .filter(({bounds: [left, top, right, bottom]}) =>
      right > -960 && left < 960 && bottom > -540 && top < 540);
  const texts = textNodes
    .filter(node => node.absoluteOpacity() >= .95 && node.text().trim())
    .map(node => {
      // Only structural Rect ancestors define a text container. A sibling bar,
      // swatch or background must never be guessed to be its container.
      let container = node.parent();
      while (container && container !== view && !(container instanceof Rect)) container = container.parent();
      return {key: node.key, text: node.text(), bounds: boundsIn(node, view),
        ...(container && container !== view ? {container: {
          key: container.key, bounds: boundsIn(node, container),
          size: [container.width(), container.height()],
        }} : {})};
    });
  return {hash: (hash >>> 0).toString(16), different, subjects, media, texts, visibleTexts};
}
const sendError = error => parent.postMessage({type: 'preview-error', message: String(error.message ?? error)}, '*');
window.previewReady.then(() => parent.postMessage({type: 'preview-ready'}, '*')).catch(sendError);
// One awaited request at a time for export; preview ticks coalesce while a seek is in flight.
let latest = null, pumping = false;
async function pump() {
  pumping = true;
  try {
    while (latest !== null) {const t = latest; latest = null; await window.renderAt(t);}
  } catch (error) {sendError(error);} finally {pumping = false;}
}
window.addEventListener('message', async event => {
  if (event.source !== parent) return;
  const data = event.data;
  if (!data || typeof data !== 'object') return;
  try {
    await window.previewReady;
    if (data.type === 'preview-probe') parent.postMessage({type: 'preview-ready'}, '*');
    else if (data.type === 'motion-render') {
      if (data.fps !== undefined) await window.configureRender({fps: data.fps});
      await window.renderAt(data.t);
      parent.postMessage({type: 'motion-rendered', id: data.id, ...(data.inspect ? inspect(data.motionTargets) : {})}, '*');
    } else if (typeof data.t === 'number' && Number.isFinite(data.t)) {
      latest = data.t;
      if (!pumping) void pump();
    }
  } catch (error) {
    parent.postMessage({type: 'motion-rendered', id: data.id, error: String(error.message ?? error)}, '*');
    sendError(error);
  }
});
