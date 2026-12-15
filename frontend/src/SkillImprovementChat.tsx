import { Fragment, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ArrowUp, Check, LoaderCircle, RefreshCw, ScanText, Sparkles, X } from "lucide-react";
import { useSkillImprovements, improvementStages, type ImprovementItem } from "./useSkillImprovements";
import { StageUsage } from "./TokenUsage";
import s from "./SkillImprovementChat.module.css";

function Findings({items}: {items: ImprovementItem[]}) {
  return <ol className={s.findings} aria-label="Các thay đổi có thể đồng bộ">
        {items.map(item => <li key={item.id} className={item.applied ? s.applied : undefined}>
          <div className={s.findingTitle}><strong>{item.number}. {item.title}</strong>
            {item.applied && <span><Check size={13} />Đã đồng bộ</span>}</div>
          <p><b>Trước:</b> {item.before}</p><p><b>Hiện tại:</b> {item.after}</p>
          <p className={s.rule}><b>Quy tắc đề xuất:</b> {item.rule}</p>
          <small>Phạm vi: {item.phaseIds.map(id => `Phase ${id}`).join(", ")}</small>
          {item.verification === "limited" && <p className={s.blocked}>Chưa đủ bằng chứng để xác minh toàn bộ thay đổi hình ảnh.</p>}
          <details><summary>Bằng chứng từ source</summary><ul>{item.evidence.map((value, index) => <li key={index}>{value}</li>)}</ul></details>
        </li>)}
      </ol>;
}

export default function SkillImprovementChat({ projectId, snapshotId, styleName, disabledReason, onClose }: {
  projectId: string; snapshotId: string; styleName: string; disabledReason?: string; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const conversation = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const titleId = useId(), noticeId = useId();
  const [text, setText] = useState("");
  const {session, loading, busy, error, send, reanalyze, retryOpen} = useSkillImprovements(projectId, snapshotId);
  const disabled = busy || !!disabledReason || !!session?.outdated || !session?.analysis;
  const currentAnalysis = session?.analysis;
  const analysisMessageId = session?.messages.find(message => message.role === "assistant" && message.analysisId === currentAnalysis?.id)?.id;
  const suggestions = currentAnalysis?.items.some(item => !item.applied)
    ? ["Cập nhật tất cả", "Giải thích rõ hơn mục 1"] : [];
  const latestUser = session?.messages.filter(message => message.role === "user").at(-1);

  useEffect(() => {
    const element = dialog.current!;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    element.showModal();
    return () => { element.close(); document.body.style.overflow = previousOverflow; };
  }, []);

  useEffect(() => {
    conversation.current?.scrollTo({ top: conversation.current.scrollHeight });
  }, [session?.messages.length, session?.analysis?.id]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (disabled || !text.trim()) return;
    if (await send(text.trim())) { setText(""); input.current?.focus(); }
  }

  return <dialog ref={dialog} className={s.dialog} aria-labelledby={titleId} aria-describedby={noticeId}
    onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className={s.header}>
      <span className={s.mark}><Sparkles size={22} strokeWidth={1.6} /></span>
      <div className={s.heading}><h2 id={titleId}>Cải tiến Skill</h2><p>Giữ lại những điều làm video tốt hơn</p></div>
      <button type="button" className={s.close} aria-label="Đóng chat cải tiến Skill" onClick={onClose}><X size={19} /></button>
    </header>
    <div className={s.skill}><span className={s.skillIcon}><ScanText size={19} /></span>
      <div><span>Skill đang sử dụng</span><strong>{session?.styleName || styleName}</strong></div>
      {session && <span className={s.previewBadge}>Phiên bản {session.styleRevision}</span>}
    </div>
    <div ref={conversation} className={s.conversation} role="log" aria-label="Hội thoại cải tiến Skill" aria-live="polite">
      {!session?.messages.length && <div className={s.intro}>
        <span className={s.introIcon}><Sparkles size={28} strokeWidth={1.4} /></span>
        <h3>Từ một video tốt, đến một Skill tốt hơn</h3>
        <p>Đối chiếu các chỉnh sửa để tìm quy tắc bạn muốn giữ lại cho những video tiếp theo.</p>
      </div>}
      {session?.messages.map(message => <Fragment key={message.id}><div className={message.role === "user" ? s.user : s.assistant}>
        {message.role === "assistant" && <span className={s.avatar}><Sparkles size={15} /></span>}
        <div><strong>{message.role === "user" ? "Bạn" : "Trợ lý cải tiến Skill"}</strong><p>{message.text}</p>
          {message.analysisId && message.analysisId !== currentAnalysis?.id &&
            <span className={s.example}>Trao đổi thuộc lần phân tích trước.</span>}
        </div>
      </div>
        {message.id === analysisMessageId && !!currentAnalysis?.items.length && <Findings items={currentAnalysis.items} />}
      </Fragment>)}
      {busy && <p className={s.status} role="status"><LoaderCircle size={15} className={s.spinner} />
        {loading ? "Đang mở phiên cải tiến Skill…" : improvementStages[session?.stage || "queued"] || "Đang xử lý…"}</p>}
      {error && <div className={s.error} role="alert"><p>{error}</p>
        {!busy && (!session ? <button onClick={() => void retryOpen()}>Thử kết nối lại</button> :
          session.status === "failed" && latestUser && !session.outdated && <button onClick={() => void send(latestUser.text)}>Thử lại yêu cầu</button>)}
      </div>}
      {session && <StageUsage label="Cải tiến Skill" usage={session.tokenUsage.skill_improvements} codeOnly />}
    </div>
    <footer className={s.footer}>
      {session?.outdated && <p className={s.blocked} role="status">Video đã được chỉnh sửa thêm. Hãy phân tích lại trước khi chọn nội dung cập nhật.</p>}
      <div className={s.suggestions}>
        {!session?.outdated && suggestions.map(suggestion => <button key={suggestion} type="button" disabled={disabled}
          onClick={() => { setText(suggestion); input.current?.focus(); }}>{suggestion}</button>)}
        {session && <button type="button" disabled={busy || !!disabledReason} onClick={() => void reanalyze()}><RefreshCw size={12} />Phân tích lại</button>}
      </div>
      {disabledReason && <p className={s.blocked} role="status">{disabledReason}</p>}
      <form className={s.composer} onSubmit={event => void submit(event)}>
        <textarea ref={input} autoFocus aria-label="Nội dung chat cải tiến Skill" placeholder="Chọn mục muốn cập nhật hoặc trao đổi thêm…"
          maxLength={4000} rows={2} value={text} disabled={disabled} onChange={event => setText(event.target.value)} />
        <button type="submit" aria-label="Gửi tin nhắn cải tiến Skill" title="Gửi tin nhắn" disabled={disabled || !text.trim()}><ArrowUp size={19} /></button>
      </form>
      <p id={noticeId} className={s.notice}>Chỉ lưu vào Skill khi bạn yêu cầu cập nhật. Video hiện tại giữ nguyên.</p>
    </footer>
  </dialog>;
}
