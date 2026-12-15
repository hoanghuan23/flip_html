import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import k from './CharacterKitPanel.module.css';

export default function KitImagePreview({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    const opener = document.activeElement;
    element.showModal();
    return () => {
      element.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);

  return <dialog ref={dialog} className={k.imagePreview} aria-label={alt || 'Xem ảnh lớn'}
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClick={event => {
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
    }}>
    <button type="button" className={k.previewClose} aria-label="Đóng ảnh" onClick={onClose}><X size={20} /></button>
    <img className={k.previewImage} src={src} alt={alt} />
  </dialog>;
}
