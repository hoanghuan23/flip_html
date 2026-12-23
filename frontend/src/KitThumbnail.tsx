import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import type { KitImage } from './characterKitApi';
import KitFrameImage from './KitFrameImage';
import k from './CharacterKitPanel.module.css';

export default function KitThumbnail({ kit }: { kit: KitImage }) {
  const viewport = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const element = viewport.current!;
    const update = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  let style: CSSProperties | undefined;
  if (kit.framing && size.width && size.height) {
    const { width, height, bounds: [x, y, contentWidth, contentHeight] } = kit.framing;
    const scale = Math.min(size.width * .9 / contentWidth, size.height * .9 / contentHeight);
    style = {
      position: 'absolute', maxWidth: 'none', maxHeight: 'none', objectFit: 'fill',
      width: width * scale, height: height * scale,
      left: (size.width - contentWidth * scale) / 2 - x * scale,
      top: (size.height - contentHeight * scale) / 2 - y * scale,
    };
  }
  return <div ref={viewport} className={k.thumbnailArtwork}>
    <KitFrameImage animation={kit.animation} src={kit.imageUrl} alt={kit.name} loading="lazy" style={style} />
  </div>;
}
