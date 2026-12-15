import { useRef, useState, type FormEvent } from "react";
import { ImagePlus, LoaderCircle, Send, Undo2, X } from "lucide-react";
import type { PendingPhaseImage, PhaseEditing } from "./usePhaseEdits";
import s from "./Studio.module.css";

const stages: Record<string, string> = { queued: "Đang chờ sửa…", analyzing: "AI đang phân tích yêu cầu…",
  images: "Đang xử lý hình ảnh…", generating: "AI đang sửa animation…", compiling: "Đang biên dịch…", checking: "Đang kiểm tra preview…" };

export default function PhaseChat({ phaseId, phaseName, time, editing, disabledReason, onClose }: {
  phaseId: string; phaseName: string; time: number; editing: PhaseEditing; disabledReason?: string; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [images, setImages] = useState<PendingPhaseImage[]>([]);
  const [imageError, setImageError] = useState("");
  const [reading, setReading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const thread = editing.session?.threads[phaseId];
  const disabled = editing.busy || !!disabledReason || reading;
  async function attach(files: FileList | null) {
    if (!files?.length) return;
    setImageError(""); setReading(true);
    try {
      if (files.length + images.length > 5) throw new Error("Mỗi lượt gửi tối đa 5 ảnh.");
      const selected = await Promise.all(Array.from(files).map(file => new Promise<PendingPhaseImage>((resolve, reject) => {
        if (file.size > 5 * 1024 * 1024) return reject(new Error("Mỗi ảnh tối đa 5 MB."));
        if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) return reject(new Error("Chỉ nhận JPG, PNG hoặc WEBP."));
        const reader = new FileReader();
        reader.onload = () => resolve({ filename: file.name, dataUrl: String(reader.result), useAs: "reference" });
        reader.onerror = () => reject(new Error("Không đọc được ảnh."));
        reader.readAsDataURL(file);
      })));
      setImages(previous => [...previous, ...selected]);
    } catch (reason) { setImageError(reason instanceof Error ? reason.message : "Không đọc được ảnh."); }
    finally { setReading(false); if (fileRef.current) fileRef.current.value = ""; }
  }
  async function send(event: FormEvent) {
    event.preventDefault();
    if (disabled || (!text.trim() && !images.length)) return;
    if (await editing.send(phaseId, text.trim(), images, time)) { setText(""); setImages([]); }
  }
  const latestUser = thread?.messages.filter(message => message.role === "user").at(-1);
  return <aside className={s.phaseChat} aria-label={`Sửa ${phaseName}`}>
    <div className={s.phaseChatHeading}><div><strong>Sửa phase này</strong><small>{phaseName}</small></div>
      <button type="button" className={s.iconButton} onClick={onClose} aria-label="Đóng chat sửa phase"><X size={16} /></button></div>
    <p className={s.phaseChatHint}>Mô tả điều muốn sửa hoặc gửi ảnh để AI dễ hình dung. Lời đọc và thời lượng được giữ nguyên.</p>
    <div className={s.phaseConversation} aria-label="Hội thoại sửa phase" aria-live="polite">
      {!thread?.messages.length && <p>Bạn có thể yêu cầu nhiều thay đổi cùng lúc. Ví dụ: “Xóa tiêu đề, đưa nhân vật sang trái và thêm hiệu ứng bụi khi chạy.”</p>}
      {thread?.messages.map(message => <div key={message.id} className={message.role === "user" ? s.phaseUserMessage : s.phaseAssistantMessage}>
        <strong>{message.role === "user" ? "Bạn" : "AI"}</strong><p>{message.text}</p>
        {message.images.map(image => <a key={image.id} href={image.url} target="_blank" rel="noreferrer">
          <img src={image.url} alt={image.filename} /><small>{image.useAs === "asset" ? "Dùng trong phase" : "Ảnh tham khảo"}</small></a>)}
      </div>)}
    </div>
    {editing.busy && <p className={s.phaseChatStatus} role="status"><LoaderCircle size={15} className={s.spin} />{stages[editing.session?.stage || "queued"] || "Đang gửi yêu cầu…"}</p>}
    {(editing.error || imageError) && <p role="alert" className={s.phaseChatError}>{imageError || editing.error}</p>}
    {editing.session?.status === "failed" && latestUser && <button type="button" className={s.secondarySmall} disabled={disabled}
      onClick={() => void editing.send(phaseId, latestUser.text || "Hãy thử lại yêu cầu sửa với ảnh đã gửi ở trên.", [], latestUser.time ?? time)}>Thử lại yêu cầu</button>}
    {disabledReason && <p className={s.phaseChatHint}>{disabledReason}</p>}
    <form onSubmit={event => void send(event)}>
      <textarea aria-label="Yêu cầu sửa phase" placeholder="Bạn muốn sửa gì trong phase này?" maxLength={4000}
        value={text} disabled={disabled} onChange={event => setText(event.target.value)} />
      {!!images.length && <div className={s.phaseAttachments}>{images.map((image, index) => <div key={index}>
        <img src={image.dataUrl} alt={image.filename} />
        <button type="button" className={s.iconButton} disabled={disabled} aria-label={`Bỏ ảnh ${image.filename}`}
          onClick={() => setImages(previous => previous.filter((_, i) => i !== index))}><X size={14} /></button>
        <label><input type="checkbox" checked={image.useAs === "asset"} disabled={disabled}
          onChange={event => setImages(previous => previous.map((item, i) => i === index ? { ...item, useAs: event.target.checked ? "asset" : "reference" } : item))} />Dùng ảnh này trong phase</label>
      </div>)}</div>}
      <div className={s.phaseComposerActions}>
        <input ref={fileRef} hidden type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={event => void attach(event.target.files)} />
        <button type="button" className={s.secondarySmall} disabled={disabled || images.length >= 5} onClick={() => fileRef.current?.click()}><ImagePlus size={14} />Thêm ảnh</button>
        <button type="submit" className={s.primary} disabled={disabled || (!text.trim() && !images.length)}><Send size={14} />Gửi</button>
      </div>
    </form>
    <button type="button" className={s.secondarySmall} disabled={disabled || !thread?.history.length}
      onClick={() => void editing.undo(phaseId)}><Undo2 size={14} />Hoàn tác lần sửa gần nhất</button>
  </aside>;
}
