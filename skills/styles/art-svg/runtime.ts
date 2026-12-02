/** MIT © 2026 JDhruv14 (drawing library); integration and timeline adapters below. */
import { el, pen, shape, blot, paint, limb, shoe, place, joint, inkDefs, f, pt, PEN, PAPER, type Vec } from './lib/ink.ts';
import { gait, type GaitKind } from './lib/gait.ts';
import { spring, pendulum, wobble, lerp, clamp } from './lib/motion.ts';
import { palette, applyPalette, nightTint, rgb } from './lib/daynight.ts';

type Rig = 'custom' | 'walker' | 'cyclist' | 'boat' | 'bird' | 'cat';
type Property = 'x' | 'y' | 'rotation' | 'scale' | 'opacity';
interface Actor {
  id: string; asset: string; rig: Rig; svg?: string;
  x: number; y: number; scale: number; direction?: 1 | -1;
  color?: string; gait?: GaitKind; start: number; end: number;
}
interface Track { target: string; property: string; keyframes: [number, number | string][]; easing?: 'linear' | 'smooth' | 'step' }
interface Scene { svg: string; actors: Actor[]; tracks: Track[]; dayNight?: {from: number; to: number} }
interface Data { scene: Scene; phase: {name: string; duration: number; background_image?: number} }
interface State { x: number; y: number; rotation: number; scale: number; opacity: number }
interface Frame { distance: number; arm: number; scarf: number; hang: number; moving: number }
interface Motion extends Frame { t: number; elapsed: number }
type Draw = (m: Motion) => void;
const step = 1 / 60;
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

/** Gait solves feet first; coat is drawn around the leading knee, as in examples/walker. */
function walker(parent: Element, actor: Actor, carryingBag = true): Draw {
  const fig = el('g', {}, parent);
  place(fig, 0, 0, 1, 1);
  const backArm = limb(fig, 3.6);
  const legs = [limb(fig, 4.2), limb(fig, 4.2)];
  const shoes = [blot(fig), blot(fig)];
  const coat = paint(fig, actor.color || '#6e8071');
  const seam = pen(fig, PEN * .5);
  const head = el('ellipse', {rx: 3.6, ry: 4.6, fill: PAPER, stroke: 'currentColor', 'stroke-width': PEN}, fig);
  const hair = blot(fig), scarf = paint(fig, '#a84d3d', PEN * .7);
  const arm = limb(fig, 3.6);
  const bag = el('g', {}, fig), handle = pen(bag, PEN * .6), casePath = paint(bag, '#78634b', PEN * .75);
  if (!carryingBag) bag.setAttribute('opacity', '0');
  const walk = gait({kind: actor.gait || 'walk'});
  return m => {
    // Distance drives the gait so the planted foot stays fixed, including slow travel.
    const p = walk.pose(m.distance / (walk.speed * walk.period), clamp(m.moving, 0, 1));
    p.feet.forEach((foot, i) => {
      legs[i].draw([p.hip, foot.knee, foot.ankle]); shoe(shoes[i], foot.ankle, foot.pitch);
    });
    fig.insertBefore(legs[p.front].g, coat); fig.insertBefore(shoes[p.front], coat);
    const b = p.bob, forward = p.feet[p.front];
    const fx = Math.max(forward.knee[0] + 2.4, 46.4);
    coat.setAttribute('d', 'M35 ' + f(42 + b) + ' Q40 ' + f(38 + b) + ' 46 ' + f(42 + b)
      + ' L' + f(fx) + ' ' + f(70 + b) + ' Q' + f(fx) + ' 82 ' + f(Math.max(fx, forward.ankle[0] - 4))
      + ' 92 L30.6 93 L33.2 ' + f(70 + b) + 'Z');
    seam.setAttribute('d', 'M44 ' + f(46 + b) + ' L45 ' + f(68 + b));
    const hc: Vec = [42.6, 31.6 + b];
    head.setAttribute('cx', f(hc[0])); head.setAttribute('cy', f(hc[1]));
    hair.setAttribute('d', 'M39 ' + f(hc[1] - 1) + ' Q36 ' + f(hc[1] - 7) + ' 43 ' + f(hc[1] - 7)
      + ' Q48 ' + f(hc[1] - 6) + ' 47 ' + f(hc[1] - 1) + ' Q43 ' + f(hc[1] - 5) + ' 39 ' + f(hc[1] - 1) + 'Z');
    const flow = m.scarf;
    scarf.setAttribute('d', 'M39 ' + f(hc[1] + 5) + ' Q' + f(35 + flow * .4) + ' ' + f(hc[1] + 10)
      + ' ' + f(38 + flow) + ' ' + f(hc[1] + 16) + ' l3 1 Q38 ' + f(hc[1] + 9) + ' 44 ' + f(hc[1] + 6) + 'Z');
    const armAt = (angle: number, offset: number): [Vec, Vec, Vec] => {
      const a: Vec = [41 + offset, 44 + b];
      const e: Vec = [a[0] + 17 * Math.sin(angle), a[1] + 17 * Math.cos(angle)];
      return [a, e, [e[0] + 16 * Math.sin(angle + .12), e[1] + 16 * Math.cos(angle + .12)]];
    };
    backArm.draw(armAt(-m.arm, -1));
    const joints = armAt(m.arm, 1.6); arm.draw(joints);
    const hand = joints[2];
    bag.setAttribute('transform', 'rotate(' + f(m.hang * 57.3) + ' ' + pt(hand) + ')');
    handle.setAttribute('d', 'M' + f(hand[0] - 2) + ' ' + f(hand[1] + 2) + ' Q' + pt(hand) + ' ' + f(hand[0] + 2) + ' ' + f(hand[1] + 2));
    casePath.setAttribute('d', 'M' + f(hand[0] - 7) + ' ' + f(hand[1] + 2) + ' h14 v10 h-14Z');
  };
}

/** Wheel angle equals ground travel / radius; knees solve to the moving pedals. */
function cyclist(parent: Element, actor: Actor): Draw {
  const bike = el('g', {}, parent);
  const wheels = [el('g', {}, bike), el('g', {}, bike)];
  wheels.forEach((g, i) => {
    el('circle', {cx: 0, cy: 0, r: 16, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.2}, g);
    for (let j = 0; j < 8; j++) {
      const angle = j * Math.PI / 4;
      pen(g, .45).setAttribute('d', 'M0 0 L' + f(16 * Math.cos(angle)) + ' ' + f(16 * Math.sin(angle)));
    }
    g.dataset.wheel = String(i);
  });
  pen(bike, 1.4).setAttribute('d', 'M-27 -16 L-9 -42 L8 -16 L-27 -16 M-9 -42 L20 -43 L8 -16 L29 -16 L18 -49 L25 -53 M-14 -45 L-3 -45');
  const farLeg = limb(bike, 3.7), nearLeg = limb(bike, 3.7);
  const body = paint(bike, actor.color || '#536b7b');
  body.setAttribute('d', 'M-9 -66 Q-14 -61 -13 -49 L-4 -40 L5 -43 L0 -58 L5 -63Z');
  el('ellipse', {cx: 1, cy: -73, rx: 4, ry: 5, fill: PAPER, stroke: 'currentColor', 'stroke-width': PEN}, bike);
  const arm = limb(bike, 3.2); arm.draw([[2, -61], [12, -53], [23, -51]]);
  const crank = pen(bike, 1);
  return m => {
    const turn = m.distance / 16;
    wheels.forEach((g, i) => g.setAttribute('transform', 'translate(' + (i ? 29 : -27) + ' -16) rotate(' + f(turn * 180 / Math.PI) + ')'));
    const center: Vec = [8, -16], hip: Vec = [-5, -43];
    const feet: Vec[] = [0, Math.PI].map(offset => [center[0] + 7 * Math.cos(turn * 2 + offset), center[1] + 7 * Math.sin(turn * 2 + offset)]);
    [farLeg, nearLeg].forEach((l, i) => l.draw([hip, joint(hip, feet[i], 18, 19), feet[i]]));
    crank.setAttribute('d', 'M' + pt(feet[0]) + ' L' + pt(feet[1]));
  };
}

function boat(parent: Element, actor: Actor): Draw {
  const hull = paint(parent, actor.color || '#a28c60', .95);
  hull.setAttribute('d', 'M-80 0 Q-55 23 54 12 Q74 9 80 -12 Q65 3 48 3 L-66 3Z');
  pen(parent, .6).setAttribute('d', 'M-65 7 Q0 18 59 7');
  const person = el('g', {transform: 'translate(-36 -9) scale(.55)'}, parent);
  const drawPerson = walker(person, {...actor, gait: 'shuffle'}, false);
  const pole = pen(parent, 1.3), arm = limb(parent, 2.1, .8);
  const hat = paint(parent, '#b49a65', .8);
  hat.setAttribute('d', 'M-47 -58 L-34 -69 L-19 -58Z');
  const load = el('g', {}, parent);
  for (let i = 0; i < 3; i++) {
    el('ellipse', {cx: 10 + i * 14, cy: -6, rx: 8, ry: 5, fill: '#c4b477', stroke: 'currentColor', 'stroke-width': .7}, load);
    pen(load, .5).setAttribute('d', 'M' + (10 + i * 14) + ' -11 v10');
  }
  return m => {
    drawPerson({...m, distance: 0, moving: 0, arm: -.25, hang: 0});
    const phase = (m.elapsed % 3.6) / 3.6;
    const planted = phase < .62;
    const angle = planted ? lerp(-.6, .45, phase / .62) : lerp(.45, -.6, (phase - .62) / .38);
    const hand: Vec = [-29, -38], end: Vec = [hand[0] + Math.sin(angle) * 57, hand[1] + Math.cos(angle) * 57];
    pole.setAttribute('d', 'M' + f(hand[0] - Math.sin(angle) * 17) + ' ' + f(hand[1] - Math.cos(angle) * 17) + ' L' + pt(end));
    arm.draw([[-35, -45], [-24, -43], hand]);
  };
}
function bird(parent: Element): Draw {
  const body = blot(parent), wings = pen(parent, 1.2);
  body.setAttribute('d', 'M-4 1 Q0 -3 6 0 L10 -2 L7 2 L2 4 L-5 3 L-10 5Z');
  return m => {
    const wing = Math.sin(m.elapsed * 11) * 9;
    wings.setAttribute('d', 'M0 1 Q-7 ' + f(-7 + wing) + ' -15 ' + f(-3 + wing) + ' M1 1 Q8 ' + f(-8 + wing) + ' 15 ' + f(-4 + wing));
  };
}
function cat(parent: Element, actor: Actor): Draw {
  const legs = [0, 1, 2, 3].map(() => pen(parent, .85));
  paint(parent, actor.color || '#b6aea0', 1).setAttribute('d', 'M-12 -10 Q-15 -24 2 -23 Q12 -24 13 -11 Q0 -7 -12 -10Z');
  shape(parent, .95).setAttribute('d', 'M5 -23 L6 -32 L11 -28 L17 -32 L19 -23 Q17 -16 10 -19Z');
  const tail = pen(parent, 1.1);
  return m => {
    tail.setAttribute('d', 'M-12 -18 Q-25 -20 -21 ' + f(-31 + m.scarf * .2));
    legs.forEach((node, i) => {
      const x = i < 2 ? -9 : 8;
      const angle = m.distance / 6 + (i % 2 ? Math.PI : 0);
      const stride = 4 * Math.sin(angle) * m.moving;
      const lift = Math.max(0, Math.cos(angle)) * 3 * m.moving;
      node.setAttribute('d', 'M' + x + ' -11 Q' + f(x + stride / 2) + ' -7 ' + f(x + stride) + ' ' + f(-lift));
    });
  };
}
function makeDraw(group: Element, actor: Actor): Draw {
  if (actor.rig === 'custom') { addDrawing(group, actor.svg!); return () => {}; }
  if (actor.rig === 'walker') return walker(group, actor);
  if (actor.rig === 'cyclist') return cyclist(group, actor);
  if (actor.rig === 'boat') return boat(group, actor);
  if (actor.rig === 'cat') return cat(group, actor);
  return bird(group);
}

/** Precompute small numeric channels at 60Hz. Arbitrary seeks never mutate physics. */
function bake(actor: Actor, tracks: Track[], duration: number): Frame[] {
  const walk = gait({kind: actor.gait || 'walk'});
  const arms = spring(60, 9), scarf = spring(30, 5), bag = pendulum(14, 1.8);
  const result: Frame[] = [];
  let distance = 0, last = state(actor, tracks, 0);
  for (let i = 0; i <= Math.ceil(duration / step); i++) {
    const t = Math.min(duration, i * step), s = state(actor, tracks, t);
    const active = t >= actor.start && t <= actor.end;
    const delta = active ? Math.hypot(s.x - last.x, s.y - last.y) / s.scale : 0;
    distance += delta;
    const moving = active && delta > 1e-6 ? 1 : 0;
    const phase = distance / (walk.speed * walk.period);
    const p = walk.pose(phase, moving);
    const legSwing = (p.feet[0].ankle[0] - 40) / (walk.stride / 2);
    result.push({distance, moving, arm: arms.step(legSwing * .25 * moving, step),
      scarf: scarf.step(-5 - moving * 3 - wobble(t, .3) * 2, step),
      hang: bag.step(-Math.cos(phase * Math.PI * 4) * moving * 1.2, step)});
    last = s;
  }
  return result;
}
function bakedAt(frames: Frame[], t: number, duration: number): Frame {
  const i = Math.min(frames.length - 1, Math.floor(t / step)), j = Math.min(frames.length - 1, i + 1);
  const interval = Math.min(j * step, duration) - i * step;
  const u = interval > 0 ? clamp((t - i * step) / interval, 0, 1) : 0;
  const result = {} as Frame;
  for (const key of ['distance', 'moving', 'arm', 'scarf', 'hang'] as const) result[key] = lerp(frames[i][key], frames[j][key], u);
  return result;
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
  // inkDefs uses inline defaults; preserve the configured warm paper from CSS.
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
    const tracks = scene.tracks.filter(track => track.target === actor.id);
    const group = el('g', {id: actor.id, 'data-asset': actor.asset, 'data-rig': actor.rig}, artwork);
    return {actor, tracks, group, draw: makeDraw(group, actor), frames: bake(actor, tracks, phase.duration)};
  });
  const actorIds = new Set(scene.actors.map(a => a.id));
  const attributes = scene.tracks.filter(track => !actorIds.has(track.target)).map(track => ({track, node: document.getElementById(track.target)!}));
  // Paper occludes line work; muted solid fills tint with the optional day/night palette.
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
    for (const {actor, tracks, group, draw, frames} of actors) {
      const s = state(actor, tracks, t);
      group.setAttribute('transform', 'translate(' + f(s.x) + ' ' + f(s.y) + ') rotate(' + f(s.rotation) + ') scale(' + f(s.scale * (actor.direction || 1)) + ' ' + f(s.scale) + ')');
      group.setAttribute('opacity', String(t < actor.start || t > actor.end ? 0 : s.opacity));
      draw({...bakedAt(frames, t, phase.duration), t, elapsed: Math.max(0, t - actor.start)});
    }
    for (const {track, node} of attributes) node.setAttribute(track.property, String(sample(track, t)));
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
  // Standalone and passive iframe previews autoplay. Export takes control via renderAt.
  const origin = performance.now();
  const tick = (now: number) => {
    if (manual) return;
    drawFrame!(((now - origin) / 1000) % phase.duration);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return true;
}
