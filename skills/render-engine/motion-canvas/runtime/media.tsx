/** Trusted complete-pose and animation frames from a character kit. */
import {Img, Node, NodeProps} from '@motion-canvas/2d';
import {ThreadGenerator, tween} from '@motion-canvas/core';
import {definitions, images} from '@flip/media-data';

interface Cue {kind: 'pose'|'motion'; frames: string[]; durations: number[]; loop: boolean}
interface Definition {assetId: string; kitId: string; cues: Record<string,Cue>}
interface Props extends NodeProps {media: Definition; cue?: string; height?: number}

export function characterMedia(id: string): Definition {
  const value = definitions[id];
  if (!value) throw Error('Unknown character kit media: ' + id);
  return value as Definition;
}

export class KitMedia extends Node {
  private readonly definition: Definition;
  private readonly image: Img;
  private cueId: string;
  private frameIndex = 0;

  constructor({media, cue, height = 340, ...props}: Props) {
    if (!Object.values(definitions).includes(media)) throw Error('Use a verified characterMedia() definition');
    super({...props, key: props.key ?? 'subject:' + media.assetId});
    if (!Number.isFinite(height) || height <= 0) throw Error('KitMedia height must be positive');
    this.definition = media;
    this.cueId = cue ?? Object.keys(media.cues)[0];
    this.image = new Img({key: this.key + ':frame', height, width: height});
    this.add(this.image);
    this.show(this.cueId);
  }

  show(id: string): void {
    const cue = this.definition.cues[id];
    if (!cue) throw Error('Unknown planned character cue: ' + id);
    this.cueId = id;
    this.frameIndex = 0;
    this.image.src(images[cue.frames[0]]);
  }

  *play(id: string, duration: number): ThreadGenerator {
    const cue = this.definition.cues[id];
    if (!cue || cue.kind !== 'motion') throw Error('play requires a planned motion cue');
    if (!Number.isFinite(duration) || duration <= 0) throw Error('Invalid motion duration');
    this.show(id);
    const total = cue.durations.reduce((sum, value) => sum + value, 0);
    yield* tween(duration, progress => {
      const elapsed = cue.loop ? (progress * duration * 1000) % total : Math.min(progress * total, total - 1);
      let running = 0;
      let index = cue.frames.length - 1;
      for (let i = 0; i < cue.frames.length; i++) {
        running += cue.durations[i];
        if (elapsed < running) {index = i; break;}
      }
      if (index !== this.frameIndex) {
        this.frameIndex = index;
        this.image.src(images[cue.frames[index]]);
      }
    });
  }

  inspectMedia() {return {assetId: this.definition.assetId, cue: this.cueId, frame: this.frameIndex};}
}
