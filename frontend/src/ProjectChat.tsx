import { useEffect, useRef, useState } from "react";
import { LoaderCircle, MessageSquareText, Send, Square } from "lucide-react";
import type { ProjectChatState } from "./useProjectChat";
import st from "./Studio.module.css";
import s from "./ProjectChat.module.css";

const intro = {
  script: "Mô tả điều bạn muốn đổi trong kịch bản hoặc phân cảnh, ví dụ: “rút ngắn cảnh 3, giọng vui hơn”. AI sẽ sửa lời thoại, dựng lại phase liên quan và giữ phần còn lại.",
  html: "Mô tả cách bạn muốn đổi hình ảnh hay chuyển động, ví dụ: “chữ tiêu đề to hơn, biểu đồ chạy chậm lại”. AI giữ nguyên lời thoại và audio, chỉ sửa HTML animation.",
};

export default function ProjectChat({ chat, phases, currentPhaseId, onOpenPhase, disabledReason }: {
  chat: ProjectChatState;
  phases: { id: string; name: string }[];
  currentPhaseId?: string;
  onOpenPhase?: (phaseId: string) => void;
  disabledReason?: string;
}) {
  const [text, setText] = useState("");
  const listRef = useRef<HTMLDivElement>(null);
  const blocked = disabledReason || (!chat.available ? "Cần có video hoàn chỉnh trước khi chỉnh sửa." : "");
  const current = phases.findIndex((phase) => phase.id === currentPhaseId);
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [chat.messages.length, chat.mode]);
  const label = (id: string) => {
    const index = phases.findIndex((phase) => phase.id === id);
    return index >= 0 ? `Phase ${index + 1}` : `Phase ${id}`;
  };
  function submit() {
    if (!text.trim() || chat.busy || blocked) return;
    void chat.send(text, chat.mode === "html" ? currentPhaseId : undefined);
    setText("");
  }
  return <section className={s.chat} id="chat-ai" aria-label="Chat với AI">
    <div className={s.head}>
      <h3><MessageSquareText size={17} /> Chat với AI</h3>
      <div className={s.modes} role="group" aria-label="Chế độ chỉnh sửa">
        <button type="button" aria-pressed={chat.mode === "script"} disabled={chat.busy}
          onClick={() => chat.setMode("script")}>Sửa kịch bản &amp; phân cảnh</button>
        <button type="button" aria-pressed={chat.mode === "html"} disabled={chat.busy}
          onClick={() => chat.setMode("html")}>Sửa dựng HTML</button>
      </div>
    </div>
    <div className={s.messages} ref={listRef} aria-live="polite">
      {!chat.messages.length && <p className={s.empty}>{intro[chat.mode]}</p>}
      {chat.messages.map((message) => <div key={message.id}
        className={`${s.message} ${message.role === "user" ? s.user : s.assistant} ${message.pending ? s.pending : ""}`}>
        {message.text}
        {message.role === "assistant" && !!message.phaseIds?.length && <div className={s.chips}>
          {[...new Set(message.phaseIds)].map((id) => <button key={id} type="button"
            onClick={() => onOpenPhase?.(id)}>Xem {label(id)}</button>)}
        </div>}
      </div>)}
    </div>
    {chat.busy && <div className={s.status} role="status">
      <LoaderCircle size={15} className={st.spin} />{chat.status}
      <button type="button" className={st.secondarySmall} onClick={() => void chat.cancel()}>
        <Square size={12} /> Dừng
      </button>
    </div>}
    {chat.error && <div className={s.error} role="alert">{chat.error}</div>}
    {chat.mode === "html" && current >= 0 && <p className={s.context}>
      Đang xem Phase {current + 1} — {phases[current].name}. AI dùng phase này làm gợi ý, có thể sửa thêm phase khác nếu cần.
    </p>}
    <form className={s.form} onSubmit={(event) => { event.preventDefault(); submit(); }}>
      <textarea aria-label="Tin nhắn cho AI" rows={2} maxLength={10000} value={text}
        placeholder={blocked || (chat.mode === "script" ? "Bạn muốn sửa kịch bản thế nào?" : "Bạn muốn sửa hình ảnh, chuyển động thế nào?")}
        disabled={!!blocked} onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); }
        }} />
      <button type="submit" className={st.primary} disabled={!text.trim() || chat.busy || !!blocked} title={blocked || undefined}>
        <Send size={16} /> Gửi
      </button>
    </form>
  </section>;
}
