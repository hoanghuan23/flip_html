/** Decode the supplied GIF once. No PNG assets or wall-clock animation. */
import {decompressFrames, parseGIF} from 'gifuct-js';

interface Animation {frames: HTMLCanvasElement[]; durations: number[]; width: number; height: number}
const animations = new Map<string, Animation>();

function canvas(width: number, height: number): HTMLCanvasElement {
  const value = document.createElement('canvas');
  value.width = width;
  value.height = height;
  return value;
}

export function gifAnimation(src: string): Animation {
  const cached = animations.get(src);
  if (cached) return cached;
  if (!src.startsWith('data:image/gif;base64,')) throw Error('Expected a trusted GIF');
  const bytes = Uint8Array.from(atob(src.split(',')[1]), char => char.charCodeAt(0));
  const gif = parseGIF(bytes.buffer);
  const {width, height, backgroundColorIndex} = gif.lsd;
  const patches = decompressFrames(gif, true);
  const rawFrames = gif.frames.filter(frame => 'image' in frame);
  if (!patches.length) throw Error('GIF contains no frames');
  const work = canvas(width, height);
  const context = work.getContext('2d')!;
  const patch = canvas(width, height);
  const patchContext = patch.getContext('2d')!;
  const background = gif.gct?.[backgroundColorIndex];
  const clear = (frame: typeof patches[number]) => {
    const {left, top, width: w, height: h} = frame.dims;
    context.clearRect(left, top, w, h);
    if (frame.transparentIndex === undefined && background) {
      context.fillStyle = `rgb(${background.join(',')})`;
      context.fillRect(left, top, w, h);
    }
  };
  if (patches[0].transparentIndex === undefined && background) {
    context.fillStyle = `rgb(${background.join(',')})`;
    context.fillRect(0, 0, width, height);
  }
  const frames: HTMLCanvasElement[] = [];
  const durations: number[] = [];
  for (const [index, frame] of patches.entries()) {
    const {left, top, width: w, height: h} = frame.dims;
    const restore = frame.disposalType === 3 ? context.getImageData(0, 0, width, height) : null;
    patch.width = w;
    patch.height = h;
    patchContext.putImageData(new ImageData(frame.patch, w, h), 0, 0);
    context.drawImage(patch, left, top);
    const output = canvas(width, height);
    output.getContext('2d')!.drawImage(work, 0, 0);
    frames.push(output);
    // Read the encoded delay, including zero (gifuct defaults zero to 100ms).
    const raw = rawFrames[index];
    durations.push(Math.max(10, ('gce' in raw ? raw.gce?.delay ?? 10 : 10) * 10));
    if (frame.disposalType === 2) clear(frame);
    else if (restore) context.putImageData(restore, 0, 0);
  }
  const animation = {frames, durations, width, height};
  animations.set(src, animation);
  return animation;
}
