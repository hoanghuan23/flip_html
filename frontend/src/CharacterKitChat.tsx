import { useEffect, useRef, useState } from 'react';
import { ArrowUp, ImagePlus, Sparkles, X } from 'lucide-react';
import { chatKit, getKit, isKitWorking, resumeKit, uploadReference, type KitDetail, type KitImage } from './characterKitApi';
import k from './CharacterKitPanel.module.css';

const suggestions = ['Nhân vật cười mỉm, hai tay buông, góc nhìn chính diện', 'Tạo chuyển động chạy sang phải', 'Nhân vật nhìn từ phía sau'];
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Không thể xử lý yêu cầu. Hãy thử lại.';
const statusLabels: Record<string, string> = {
  uploaded: 'Sẵn sàng tạo theo mô tả', queued: 'Đang chờ xử lý…', running: 'AI đang xử lý…',
  master_ready: 'Sẵn sàng tạo theo mô tả', review_passed: 'Đạt kiểm tra', needs_revision: 'Cần chỉnh sửa',
  failed: 'Lượt tạo bị lỗi', interrupted: 'Lượt tạo bị gián đoạn', unsupported: 'Ảnh chưa phù hợp',
};

function ImagePreview({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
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

export default function CharacterKitChat({ styleId, kit, referenceFile, onSession, onSaved, onUpload, uploadDisabled, onWorkingChange }: {
  styleId: string; kit?: KitImage; onUpload: () => void; uploadDisabled: boolean;
  referenceFile?: File; onSession: (kit: KitImage) => void; onSaved: (kit: KitImage) => void;
  onWorkingChange: (kitId: string | undefined) => void;
}) {
  const [detail, setDetail] = useState<KitDetail>();
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [draft, setDraft] = useState('');
  const [preview, setPreview] = useState<{ src: string; alt: string }>();
  const log = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const mounted = useRef(true);
  const sending = useRef(false);
  const referenceSession = useRef<KitImage>(undefined);
  const referenceImage = referenceFile ? kit : detail ? detail.reference : kit?.origin !== 'ai' ? kit : undefined;
  const working = isKitWorking(detail?.status);
  const disabled = submitting || working || (!detail && !referenceFile);
  const canSend = (!!referenceFile || !!detail?.canChat) && !disabled && !uploadDisabled;
  const chatHint = !kit ? 'Tải ảnh tham chiếu lên hoặc mở một kit đã tạo ở bên dưới để bắt đầu.'
    : working ? 'Đang xử lý. Bạn có thể gửi yêu cầu tiếp theo khi hoàn tất.'
    : kit.format === 'svg' ? 'Chọn ảnh PNG, JPG hoặc WEBP để tạo kit bằng AI.'
    : detail?.status === 'unsupported' ? 'Hãy chọn ảnh một nhân vật đầy đủ để tạo bộ kit.'
    : referenceFile || detail?.canChat ? ''
    : 'Đang tải nhân vật…';

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    if (!kit || referenceFile) return;
    const controller = new AbortController();
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const next = await getKit(styleId, kit!.id, controller.signal);
        if (!active) return;
        setDetail(next);
        setError('');
        if (isKitWorking(next.status)) timer = window.setTimeout(poll, 1500);
      } catch (error) {
        if (active) setError(errorText(error));
      }
    }
    void poll();
    return () => { active = false; controller.abort(); window.clearTimeout(timer); };
  }, [styleId, kit?.id, referenceFile, refresh]);
  useEffect(() => { onWorkingChange(working ? kit?.id : undefined); }, [working, kit?.id, onWorkingChange]);
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight; }, [detail?.chat.length, detail?.status]);
  useEffect(() => {
    if (detail?.configUrl && ['review_passed', 'needs_revision'].includes(detail.status)) onSaved(detail.kit);
  }, [detail?.status, detail?.configUrl, onSaved]);

  async function sendDescription() {
    if (!referenceFile) return chatKit(styleId, kit!.id, draft.trim(), kit?.presetId);
    referenceSession.current ??= await uploadReference(styleId, referenceFile);
    const session = referenceSession.current;
    try {
      const next = await chatKit(styleId, session.id, draft.trim());
      onSession(next.kit);
      return next;
    } catch (error) {
      onSession(session);
      throw error;
    }
  }

  async function mutate(action: () => Promise<KitDetail>, clearDraft = false) {
    if (sending.current || disabled) return;
    sending.current = true;
    setSubmitting(true);
    setError('');
    try {
      const next = await action();
      if (mounted.current) {
        setDetail(next);
        setRefresh(current => current + 1);
        if (clearDraft) setDraft('');
      }
    } catch (error) { if (mounted.current) setError(errorText(error)); }
    finally { sending.current = false; if (mounted.current) setSubmitting(false); }
  }

  return <>
    <div ref={log} className={k.conversation} role="log" aria-label="Hội thoại bộ kit" aria-live="polite" tabIndex={0}>
      <div className={k.assistantMessage}>
        <span className={k.messageAvatar}><Sparkles size={16} aria-hidden="true" /></span>
        <div className={k.assistantBubble}>
          <strong>Cùng xây dựng bộ kit của bạn</strong>
          <p>{kit ? 'Gửi mô tả ở ô chat bên dưới để tạo biểu cảm, tư thế hoặc chuyển động từ ảnh này. Chọn một ảnh đã tạo làm tham chiếu khi muốn chỉnh tiếp.'
            : 'Tải ảnh nhân vật lên rồi gửi mô tả bạn muốn tạo. Ảnh vừa tải sẽ được chọn tự động.'}</p>
        </div>
      </div>
      {referenceImage && <div className={k.userMessage} role="group" aria-label="Ảnh mẫu đã gửi">
        <span className={k.speaker}>Ảnh tham chiếu</span>
        <div className={k.userBubble}><button type="button" className={k.previewTrigger} aria-label={`Xem lớn ảnh ${referenceImage.name}`}
          onClick={() => setPreview({ src: referenceImage.imageUrl, alt: referenceImage.name })}>
          <img src={referenceImage.imageUrl} alt={referenceImage.name} />
        </button><span>{referenceImage.name}</span></div>
      </div>}
      {detail?.chat.map(message => <div key={message.id} className={message.role === 'user' ? k.userMessage : k.assistantMessage}>
        <div className={message.role === 'user' ? k.userBubble : k.assistantBubble}>
          {message.image ? <button type="button" className={k.previewTrigger} aria-label={`Xem lớn ${message.animation ? 'GIF' : 'ảnh'} ${message.text || ''}`.trim()}
            onClick={() => setPreview({ src: message.image!, alt: message.text || 'Ảnh kết quả' })}>
            <img className={k.resultImage} src={message.image} alt={message.text} />
          </button> : <>
            <p>{message.text}</p>
            {message.status && <span className={k.badge}>{statusLabels[message.status] || ''}</span>}
          </>}
        </div>
      </div>)}
      {(referenceFile || detail?.canChat) && !detail?.chat.length && <div className={k.suggestions}>
        {suggestions.map(suggestion => <button key={suggestion} type="button" disabled={disabled} onClick={() => {
          setDraft(suggestion); composer.current?.focus();
        }}>{suggestion}</button>)}
      </div>}
    </div>
    {preview && <ImagePreview src={preview.src} alt={preview.alt} onClose={() => setPreview(undefined)} />}
    <div className={k.composerArea}>
      {kit && !referenceFile && !detail && !error && <p className={k.message} role="status">Đang tải nhân vật…</p>}
      {detail && working && <p className={k.message} role="status">{statusLabels[detail.status]}{detail.events.length ? ` · ${detail.events.at(-1)?.message}` : ''}</p>}
      {(error || detail?.error) && <p className={`${k.message} ${k.error}`} role="alert">{error || detail?.error}</p>}
      {error && <button type="button" onClick={() => setRefresh(value => value + 1)}>Tải lại nhân vật</button>}
      {detail?.canResume && <button className={k.chooseFilesButton} type="button" disabled={disabled}
        onClick={() => void mutate(() => resumeKit(styleId, kit!.id))}>Chạy tiếp</button>}
      <label className={k.composerLabel} htmlFor={`kit-message-${kit?.id || 'empty'}`}>Chat tạo tư thế &amp; chuyển động</label>
      <form className={k.composer} onSubmit={event => { event.preventDefault(); if (canSend && draft.trim()) void mutate(sendDescription, true); }}>
          <textarea ref={composer} id={`kit-message-${kit?.id || 'empty'}`} aria-label="Tin nhắn cho trợ lý bộ kit" aria-describedby={chatHint ? `kit-chat-hint-${kit?.id || 'empty'}` : undefined}
            placeholder={kit ? 'Ví dụ: Nhân vật cười mỉm, hai tay buông, góc nhìn chính diện…' : 'Tải ảnh nhân vật lên để bắt đầu chat…'}
            rows={2} maxLength={4000} value={draft} disabled={disabled || uploadDisabled} onChange={event => setDraft(event.target.value)}
            onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
          <div className={k.composerActions}>
            <button type="button" className={k.attachButton} disabled={uploadDisabled} onClick={onUpload}><ImagePlus size={17} />{kit ? 'Tải ảnh nhân vật khác' : 'Tải ảnh nhân vật'}</button>
            <button type="submit" className={k.sendButton} disabled={!canSend || !draft.trim()} aria-label="Gửi tin nhắn" title={canSend ? 'Gửi tin nhắn' : chatHint}><ArrowUp size={18} /></button>
          </div>
      </form>
      {chatHint && <p id={`kit-chat-hint-${kit?.id || 'empty'}`} className={k.message}>{chatHint}</p>}
    </div>
  </>;
}
