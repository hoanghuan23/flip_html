import { useState, type FormEvent } from "react";
import { LoaderCircle, Send, Undo2, X } from "lucide-react";
import type { PhaseEditing } from "./usePhaseEdits";
import s from "./Studio.module.css";

const stages: Record<string, string> = { queued: "Đang chờ sửa…", analyzing: "AI đang phân tích yêu cầu…",
  images: "Đang xử lý hình ảnh…", generating: "AI đang sửa animation…", compiling: "Đang biên dịch…", checking: "Đang kiểm tra preview…" };

export default function PhaseChat({ phaseId, phaseName, time, editing, disabledReason, onClose }: {
  phaseId: string; phaseName: string; time: number; editing: PhaseEditing; disabledReason?: string; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const thread = editing.session?.threads[phaseId];
  const disabled = editing.busy || !!disabledReason;
  async function send(event: FormEvent) {
    event.preventDefault();
    if (disabled || !text.trim()) return;
    if (await editing.send(phaseId, text.trim(), time)) setText("");
  }
  const latestUser = thread?.messages.filter(message => message.role === "user").at(-1);
  return <aside className={s.phaseChat} aria-label={`Sửa ${phaseName}`}>
    <div className={s.phaseChatHeading}><div><strong>Sửa phase này</strong><small>{phaseName}</small></div>
      <button type="button" className={s.iconButton} onClick={onClose} aria-label="Đóng chat sửa phase"><X size={16} /></button></div>
    <p className={s.phaseChatHint}>Mô tả điều muốn sửa để AI thực hiện. Lời đọc và thời lượng được giữ nguyên.</p>
    <div className={s.phaseConversation} aria-label="Hội thoại sửa phase" aria-live="polite">
      {!thread?.messages.length && <p>Bạn có thể yêu cầu nhiều thay đổi cùng lúc. Ví dụ: “Xóa tiêu đề, đưa nhân vật sang trái và thêm hiệu ứng bụi khi chạy.”</p>}
      {thread?.messages.map(message => <div key={message.id} className={message.role === "user" ? s.phaseUserMessage : s.phaseAssistantMessage}>
        <strong>{message.role === "user" ? "Bạn" : "AI"}</strong><p>{message.text}</p>
      </div>)}
    </div>
    {editing.busy && <p className={s.phaseChatStatus} role="status"><LoaderCircle size={15} className={s.spin} />{stages[editing.session?.stage || "queued"] || "Đang gửi yêu cầu…"}</p>}
    {editing.error && <p role="alert" className={s.phaseChatError}>{editing.error}</p>}
    {editing.session?.status === "failed" && latestUser?.text.trim() && <button type="button" className={s.secondarySmall} disabled={disabled}
      onClick={() => void editing.send(phaseId, latestUser.text, latestUser.time ?? time)}>Thử lại yêu cầu</button>}
    {disabledReason && <p className={s.phaseChatHint}>{disabledReason}</p>}
    <form onSubmit={event => void send(event)}>
      <textarea aria-label="Yêu cầu sửa phase" placeholder="Bạn muốn sửa gì trong phase này?" maxLength={4000}
        value={text} disabled={disabled} onChange={event => setText(event.target.value)} />
      <div className={s.phaseComposerActions}>
        <button type="submit" className={s.primary} disabled={disabled || !text.trim()}><Send size={14} />Gửi</button>
      </div>
    </form>
    <button type="button" className={s.secondarySmall} disabled={disabled || !thread?.history.length}
      onClick={() => void editing.undo(phaseId)}><Undo2 size={14} />Hoàn tác lần sửa gần nhất</button>
  </aside>;
}
