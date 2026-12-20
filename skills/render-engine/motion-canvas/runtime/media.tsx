/** Trusted PNG poses and GIF animations from a character kit. */
import {Img, Node, NodeProps, Rect, RectProps} from '@motion-canvas/2d';
import {ThreadGenerator, createSignal, tween} from '@motion-canvas/core';
import {definitions, images, decoded} from '@flip/media-data';
import {gifAnimation} from './gif';

interface Interaction {assetId: string; owner: 'actor'|'scene'|'hidden'; start: number; end: number}
interface Cue {size?: [number, number]; kind: 'pose'|'motion'; gif?: string; frames?: string[]; durations: number[]; loop: boolean;
  registration?: [number, number, number];
  composition?: {version: number; interactions?: Interaction[]}}
interface Definition {assetId: string; kitId: string; cues: Record<string,Cue>}
interface Occlusion {cue: string; image: string; polygon: [number, number][]}
interface Props extends NodeProps {media: Definition; cue?: string; height?: number; occlusions?: Occlusion[]}

class GifImage extends Rect {
  constructor(props: RectProps, private readonly frame: () => HTMLCanvasElement | null) {super(props);}
  protected draw(context: CanvasRenderingContext2D): void {
    super.draw(context);
    const frame = this.frame();
    if (frame) context.drawImage(frame, -this.width() / 2, -this.height() / 2, this.width(), this.height());
  }
}

export function characterMedia(id: string): Definition {
  const value = definitions[id];
  if (!value) throw Error('Unknown character kit media: ' + id);
  return value as Definition;
}

export class KitMedia extends Node {
  private readonly definition: Definition;
  private readonly image: Img;
  private readonly gifImage: GifImage;
  private readonly displayHeight: number;
  private readonly cueId = createSignal('');
  private readonly frameIndex = createSignal(0);
  private readonly masks: Occlusion[];

  constructor({media, cue, height = 340, occlusions = [], ...props}: Props) {
    if (!Object.values(definitions).includes(media)) throw Error('Use a verified characterMedia() definition');
    super({...props, key: props.key ?? 'subject:' + media.assetId});
    if (!Number.isFinite(height) || height <= 0) throw Error('KitMedia height must be positive');
    this.definition = media;
    this.masks = occlusions;
    for (const {cue, image, polygon} of occlusions) {
      if (!Object.hasOwn(media.cues, cue) || !images[image]?.startsWith('data:image/png;') ||
          polygon.length < 3 || polygon.length > 64 ||
          polygon.some(p => p.length !== 2 || p.some(n => !Number.isFinite(n) || n < 0 || n > 1000))) {
        throw Error('Invalid occlusion: supply a cue, a rendered PNG ID and 3–64 points in 0..1000');
      }
    }
    this.displayHeight = height;
    const initialCue = cue ?? Object.keys(media.cues)[0];
    this.image = new Img({key: this.key + ':frame', height, width: height, src: null});
    this.gifImage = new GifImage({key: this.key + ':gif', height, width: height}, () => {
      const cue = this.definition.cues[this.cueId()];
      return cue?.gif ? gifAnimation(images[cue.gif]).frames[this.frameIndex()] : null;
    });
    this.add(this.image);
    this.add(this.gifImage);
    this.show(initialCue);
  }

  show(id: string): void {
    const cue = this.definition.cues[id];
    if (!cue) throw Error('Unknown planned character cue: ' + id);
    this.cueId(id);
    this.frameIndex(0);
    this.image.opacity(cue.gif ? 0 : 1);
    this.gifImage.opacity(cue.gif ? 1 : 0);
    const [scale, x, y] = cue.registration ?? [1, 0, 0];
    const frame = cue.gif ? this.gifImage : this.image;
    frame.scale(scale);
    frame.position([x * this.displayHeight, y * this.displayHeight]);
    if (cue.gif) {
      const animation = gifAnimation(images[cue.gif]);
      this.gifImage.size([this.displayHeight * animation.width / animation.height, this.displayHeight]);
      this.image.src('');
    } else {
      const [width, height] = cue.size ?? [1, 1];
      this.image.size([this.displayHeight * width / height, this.displayHeight]);
      this.image.src(images[cue.frames![0]]);
    }
  }

  *play(id: string, duration: number): ThreadGenerator {
    const cue = this.definition.cues[id];
    if (!cue || cue.kind !== 'motion') throw Error('play requires a planned motion cue');
    if (!Number.isFinite(duration) || duration <= 0) throw Error('Invalid motion duration');
    this.show(id);
    const durations = cue.gif ? gifAnimation(images[cue.gif]).durations : cue.durations;
    const total = durations.reduce((sum, value) => sum + value, 0);
    yield* tween(duration, progress => {
      const elapsed = cue.loop ? (progress * duration * 1000) % total : Math.min(progress * total, total - 1);
      let running = 0;
      let index = durations.length - 1;
      for (let i = 0; i < durations.length; i++) {
        running += durations[i];
        if (elapsed < running) {index = i; break;}
      }
      if (index !== this.frameIndex()) {
        this.frameIndex(index);
        if (!cue.gif) this.image.src(images[cue.frames![index]]);
      }
    });
  }

  private activeMasks() {return this.masks.filter(m => m.cue === this.cueId());}

  // destination-out must affect only this actor's offscreen surface.
  protected requiresCache(): boolean {
    return this.masks.length > 0 || super.requiresCache();
  }

  protected draw(context: CanvasRenderingContext2D): void {
    super.draw(context);
    for (const {image, polygon} of this.activeMasks()) {
      const src = images[image];
      const pixels = decoded.get(src);
      const siblings = this.parent()!.children();
      const matching = siblings.filter((n): n is Img => n instanceof Img && n.src() === src);
      const node = matching[0];
      if (!pixels || matching.length !== 1 || node.zIndex() > this.zIndex() ||
          (node.zIndex() === this.zIndex() && siblings.indexOf(node) >= siblings.indexOf(this))) {
        throw Error('Place one Img for ' + image + ' as a sibling before the masked KitMedia');
      }
      const m = this.worldToLocal().multiply(node.localToWorld());
      const w = node.width(), h = node.height();
      context.save();
      context.transform(m.a, m.b, m.c, m.d, m.e, m.f);
      context.translate(-w / 2, -h / 2);
      context.beginPath();
      for (const [x, y] of polygon) context.lineTo(w*x/1000, h*y/1000);
      context.closePath();
      context.clip();
      context.globalCompositeOperation = 'destination-out';
      context.globalAlpha = node.opacity() * node.alpha();
      context.drawImage(pixels, 0, 0, w, h);
      context.restore();
    }
  }

  inspectMedia() {
    return {assetId: this.definition.assetId, cue: this.cueId(), frame: this.frameIndex(),
      ...(this.masks.length ? {occluders: this.activeMasks().map(m => m.image)} : {})};
  }

  /** Gate separately drawn objects against the EXACT frame currently displayed.
   * Following a tween's raw time would disagree with discretely sampled frames
   * near a pickup/release boundary, especially after seeking.
   */
  sceneOpacity(assetId: string): number {
    const cue = this.definition.cues[this.cueId()];
    const count = cue.gif ? gifAnimation(images[cue.gif]).frames.length : cue.frames!.length;
    const phase = count < 2 ? 0 : this.frameIndex() / (cue.loop ? count : count - 1);
    const state = cue.composition?.interactions?.find(row => row.assetId === assetId &&
      phase >= row.start && (phase < row.end || (phase === 1 && row.end === 1)));
    return state && state.owner !== 'scene' ? 0 : 1;
  }
}
