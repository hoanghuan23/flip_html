/** Trusted PNG poses and GIF animations from a character kit. */
import {Img, Node, NodeProps, Rect, RectProps} from '@motion-canvas/2d';
import {ThreadGenerator, createSignal, tween} from '@motion-canvas/core';
import {definitions, images} from '@flip/media-data';
import {gifAnimation} from './gif';

interface Interaction {assetId: string; owner: 'actor'|'scene'|'hidden'; start: number; end: number}
interface Cue {size?: [number, number]; kind: 'pose'|'motion'; gif?: string; frames?: string[]; durations: number[]; loop: boolean;
  composition?: {version: number; interactions?: Interaction[]}}
interface Definition {assetId: string; kitId: string; cues: Record<string,Cue>}
interface Props extends NodeProps {media: Definition; cue?: string; height?: number}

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

  constructor({media, cue, height = 340, ...props}: Props) {
    if (!Object.values(definitions).includes(media)) throw Error('Use a verified characterMedia() definition');
    super({...props, key: props.key ?? 'subject:' + media.assetId});
    if (!Number.isFinite(height) || height <= 0) throw Error('KitMedia height must be positive');
    this.definition = media;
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

  inspectMedia() {return {assetId: this.definition.assetId, cue: this.cueId(), frame: this.frameIndex()};}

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
