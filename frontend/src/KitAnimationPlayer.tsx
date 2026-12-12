import { useEffect, useState } from 'react';
import type { KitAnimation } from './characterKitApi';
import k from './CharacterKitPanel.module.css';

export default function KitAnimationPlayer({ animation }: { animation: KitAnimation }) {
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    setIndex(0);
    setPlaying(false);
  }, [animation.sprite]);
  useEffect(() => {
    if (!playing || !animation.frames.length) return;
    const timer = window.setTimeout(() => {
      if (index + 1 < animation.frames.length) setIndex(index + 1);
      else if (animation.loop) setIndex(0);
      else setPlaying(false);
    }, animation.frames[index]?.durationMs || 100);
    return () => window.clearTimeout(timer);
  }, [playing, index, animation]);
  const frame = animation.frames[index];
  if (!frame) return null;
  return <div className={k.animation} aria-label={`Chuyển động ${animation.name}`}>
    <img src={frame.image} alt={`${animation.name} · ${frame.name}`} />
    <div className={k.playerControls}>
      <button type="button" onClick={() => {
        if (!playing && index === animation.frames.length - 1) setIndex(0);
        setPlaying(!playing);
      }}>{playing ? 'Dừng' : index === animation.frames.length - 1 ? 'Phát lại' : 'Phát'}</button>
      <span>Khung {index + 1}/{animation.frames.length} · {animation.loop ? 'Phát lặp' : 'Phát một lần'}</span>
    </div>
  </div>;
}
