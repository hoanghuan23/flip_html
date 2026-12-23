import { useEffect, useRef, useState, type ImgHTMLAttributes } from 'react';
import type { KitAnimation } from './characterKitApi';

export default function KitFrameImage({ animation, src, ...props }: ImgHTMLAttributes<HTMLImageElement> & {
  animation?: KitAnimation;
}) {
  const element = useRef<HTMLImageElement>(null);
  const [frame, setFrame] = useState(0);

  useEffect(() => {
    setFrame(0);
    const frames = animation?.frames;
    if (!frames || frames.length < 2) return;
    let stopped = false;
    let timer: number | undefined;
    let preload: Promise<unknown> | undefined;
    let playing = false;
    let index = 0;
    const start = async () => {
      playing = true;
      preload ??= Promise.all(frames.map(({ image }) => {
        const bitmap = new Image();
        bitmap.src = image;
        return bitmap.decode?.();
      }));
      try {
        await preload;
      } catch {
        return;
      }
      if (stopped || !playing || timer !== undefined) return;
      const advance = () => {
        index = (index + 1) % frames.length;
        setFrame(index);
        timer = window.setTimeout(advance, frames[index].durationMs);
      };
      timer = window.setTimeout(advance, frames[index].durationMs);
    };
    const pause = () => {
      playing = false;
      window.clearTimeout(timer);
      timer = undefined;
    };
    const observer = typeof IntersectionObserver === 'undefined' ? undefined : new IntersectionObserver(entries => {
      if (entries[0]?.isIntersecting) void start();
      else pause();
    });
    if (observer) observer.observe(element.current!);
    else void start();
    return () => {
      stopped = true;
      observer?.disconnect();
      pause();
    };
  }, [animation]);

  return <img {...props} ref={element} src={animation?.frames[frame]?.image ?? src} />;
}
