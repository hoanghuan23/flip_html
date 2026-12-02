/** Declarative SVG player. Artwork comes from scene data, never stock figures. */
import { el, inkDefs, f, PAPER } from './lib/ink.ts';
import { lerp, clamp } from './lib/motion.ts';
import { palette, applyPalette, nightTint, rgb } from './lib/daynight.ts';

type Property = 'x' | 'y' | 'rotation' | 'scale' | 'opacity';
interface Actor {
  id: string; asset: string; rig: 'custom'; svg: string;
  x: number; y: number; scale: number; direction?: 1 | -1;
  subject?: 'human' | 'other'; anatomy?: Record<string, unknown>;
  start: number; end: number;
}
interface Track {
  target: string; property: string; keyframes: [number, number | string][];
  easing?: 'linear' | 'smooth' | 'step'; pivot?: [number, number];
}
interface Scene { svg: string; actors: Actor[]; tracks: Track[]; dayNight?: {from: number; to: number} }
interface Data { scene: Scene; phase: {name: string; duration: number; background_image?: number} }
interface State { x: number; y: number; rotation: number; scale: number; opacity: number }
const numeric = /[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?/g;
const pathCache = new Map<string, number[]>();
function mixPath(a: string, b: string, u: number): string {
  const values = (s: string) => {
    if (!pathCache.has(s)) pathCache.set(s, Array.from(s.matchAll(numeric), m => Number(m[0])));
    return pathCache.get(s)!;
  };
  const aa = values(a), bb = values(b);
  let i = 0;
  return a.replace(numeric, () => String(lerp(aa[i], bb[i++], u)));
}
function sample(track: Track, time: number): number | string {
  const keys = track.keyframes;
  if (time <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) {
    if (time <= keys[i][0]) {
      const [ta, a] = keys[i - 1], [tb, b] = keys[i];
      let u = clamp((time - ta) / (tb - ta), 0, 1);
      if (track.easing === 'smooth') u = u * u * (3 - 2 * u);
      if (track.easing === 'step') u = time < tb ? 0 : 1;
      return typeof a === 'number' ? lerp(a, b as number, u) : mixPath(a, b as string, u);
    }
  }
  return keys[keys.length - 1][1];
}
function state(actor: Actor, tracks: Track[], time: number): State {
  const s: State = {x: actor.x, y: actor.y, scale: actor.scale, rotation: 0, opacity: 1};
  for (const track of tracks) s[track.property as Property] = Number(sample(track, time));
  return s;
}
function addDrawing(parent: Element, source: string): void {
  const parsed = new DOMParser().parseFromString(source, 'image/svg+xml');
  if (parsed.querySelector('parsererror')) throw new Error('Invalid scene SVG');
  for (const child of Array.from(parsed.documentElement.children)) parent.appendChild(document.importNode(child, true));
}

let drawFrame: ((t: number) => void) | undefined;
let manual = false;
export function renderAt(time: number): void {
  manual = true;
  drawFrame?.(time);
}
export async function start(): Promise<boolean> {
  const data: Data = JSON.parse(document.getElementById('scene-data')!.textContent!);
  const {scene, phase} = data;
  const svg = document.getElementById('art-runtime-stage') as unknown as SVGSVGElement;
  svg.style.setProperty('--paper', getComputedStyle(svg).getPropertyValue('--paper').trim() || PAPER);
  const uploadedBackground = phase.background_image !== undefined;
  const background = el('rect', {id: 'art-runtime-paper', width: 1920, height: 1080, fill: uploadedBackground ? 'transparent' : 'var(--paper)'}, svg);
  svg.insertBefore(background, svg.firstChild);
  const {filter} = inkDefs(svg, 'art-runtime-ink');
  const artwork = el('g', {id: 'art-runtime-artwork', filter}, svg);
  for (const node of Array.from(svg.children)) {
    if (node !== artwork && node !== background && node.tagName.toLowerCase() !== 'defs') artwork.appendChild(node);
  }
  const actors = scene.actors.map(actor => {
    if (actor.rig !== 'custom') throw new Error('Scene requires AI-authored custom SVG');
    const tracks = scene.tracks.filter(track => track.target === actor.id);
    const group = el('g', {id: actor.id, 'data-asset': actor.asset, 'data-rig': actor.rig}, artwork);
    addDrawing(group, actor.svg);
    return {actor, tracks, group};
  });
  const actorIds = new Set(scene.actors.map(a => a.id));
  const attributes = scene.tracks.filter(track => !actorIds.has(track.target)).map(track => {
    const node = document.getElementById(track.target)!;
    return {track, node, baseTransform: node.getAttribute('transform') || ''};
  });
  const colors = Array.from(svg.querySelectorAll('[fill]')).flatMap(node => {
    const fill = node.getAttribute('fill')!;
    if (['#fdfcf8', '#fdfdfc'].includes(fill)) { node.classList.add('pp'); return []; }
    return /^#[0-9a-fA-F]{6}$/.test(fill) ? [{node, color: fill}] : [];
  });
  drawFrame = value => {
    const t = clamp(Number.isFinite(value) ? value : 0, 0, phase.duration);
    if (scene.dayNight) {
      const P = palette(lerp(scene.dayNight.from, scene.dayNight.to, t / phase.duration) % 1);
      applyPalette(svg, P); background.setAttribute('fill', uploadedBackground ? 'transparent' : rgb(P.paper));
      for (const {node, color} of colors) node.setAttribute('fill', nightTint(color, P));
    }
    for (const {actor, tracks, group} of actors) {
      const s = state(actor, tracks, t);
      group.setAttribute('transform', 'translate(' + f(s.x) + ' ' + f(s.y) + ') rotate(' + f(s.rotation) + ') scale(' + f(s.scale * (actor.direction || 1)) + ' ' + f(s.scale) + ')');
      group.setAttribute('opacity', String(t < actor.start || t > actor.end ? 0 : s.opacity));
    }
    for (const {track, node, baseTransform} of attributes) {
      const value = sample(track, t);
      if (track.property === 'rotation') {
        const [x, y] = track.pivot!;
        node.setAttribute('transform', `${baseTransform} rotate(${value} ${x} ${y})`.trim());
      } else node.setAttribute(track.property, String(value));
    }
    dispatchEvent(new CustomEvent('preview-seek', {detail: t}));
  };
  drawFrame(0);
  await Promise.all([document.fonts.ready, ...Array.from(document.images).map(image => image.decode())]);
  parent.postMessage({type: 'preview-ready'}, '*');
  addEventListener('message', event => {
    if (event.source === parent && event.data?.type === 'preview-probe') parent.postMessage({type: 'preview-ready'}, '*');
    if (event.source === parent && Number.isFinite(event.data?.t)) renderAt(event.data.t);
  });
  addEventListener('hf-seek', event => renderAt((event as CustomEvent).detail.time));
  const origin = performance.now();
  const tick = (now: number) => {
    if (manual) return;
    drawFrame!(((now - origin) / 1000) % phase.duration);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return true;
}
