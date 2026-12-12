import { useEffect, useId, useRef, useState } from "react";
import { ArrowUp, CloudUpload, ImagePlus, Pencil, Plus, Sparkles, X } from "lucide-react";
import { deleteKit, listKits, renameKit, uploadKit, type KitImage } from "./characterKitApi";
import s from "./Studio.module.css";
import k from "./CharacterKitPanel.module.css";

const errorText = (error: unknown) => error instanceof Error ? error.message : "Không thể lưu bộ kit. Hãy thử lại.";
type ChatMessage = { id: number; text?: string; image?: KitImage };
const suggestions = ["Tạo nhân vật từ ảnh tham khảo", "Thiết kế đồ vật cùng phong cách", "Tạo các góc nhìn của nhân vật"];

export default function CharacterKitPanel({ styleId, styleName }: { styleId: string; styleName: string }) {
  const headingId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const mutation = useRef(false);
  const conversation = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const nextMessageId = useRef(0);
  const [kits, setKits] = useState<KitImage[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [editingKit, setEditingKit] = useState<string>();
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [mode, setMode] = useState<"upload" | "ai">("ai");
  const [dragging, setDragging] = useState(false);
  const uploadDisabled = loading || busy || loadFailed || !styleId;

  useEffect(() => {
    if (conversation.current) conversation.current.scrollTop = conversation.current.scrollHeight;
  }, [messages, mode]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    setError("");
    listKits(styleId).then(result => {
      if (active) setKits(result.kits);
    }).catch(error => {
      if (active) { setError(errorText(error)); setLoadFailed(true); }
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [styleId, retry]);

  async function uploadFiles(files: File[], includeInChat = false) {
    if (!files.length || uploadDisabled || mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setEditingKit(undefined);
    setError("");
    const failures: string[] = [];
    let uploaded = 0;
    try {
      for (const [index, file] of files.entries()) {
        setStatus(`Đang tải ảnh ${index + 1}/${files.length}…`);
        try {
          const kit = await uploadKit(styleId, file);
          setKits(current => [...current, kit]);
          if (includeInChat) {
            const message = { id: nextMessageId.current++, image: kit };
            setMessages(current => [...current, message]);
          }
          uploaded += 1;
        } catch (error) { failures.push(`${file.name}: ${errorText(error)}`); }
      }
      setStatus(uploaded ? `Đã tải ${uploaded} ảnh vào bộ kit ${styleName}.` : "");
      setError(failures.join("\n"));
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  }

  async function saveName(kit: KitImage, value: string) {
    setEditingKit(undefined);
    const name = value.trim();
    if (!name || name === kit.name || mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const saved = await renameKit(styleId, kit.id, name);
      setKits(current => current.map(item => item.id === kit.id ? saved : item));
    } catch (error) { setError(errorText(error)); }
    finally { mutation.current = false; setBusy(false); }
  }

  async function removeKit(kit: KitImage) {
    if (mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setEditingKit(undefined);
    setError("");
    setStatus(`Đang xóa ảnh ${kit.name}…`);
    try {
      await deleteKit(styleId, kit.id);
      setKits(current => current.filter(item => item.id !== kit.id));
      setMessages(current => current.filter(message => message.image?.id !== kit.id));
      setStatus(`Đã xóa ảnh ${kit.name} khỏi bộ kit.`);
    } catch (error) {
      setStatus("");
      setError(errorText(error));
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  }

  return (
    <section className={k.panel} aria-labelledby={headingId} aria-busy={loading || busy}>
      <div className={s.headingLeft}>
        <span className={s.stepNumber}>2b</span>
        <div>
          <h3 id={headingId}>Bộ kit nhân vật &amp; đồ vật</h3>
          <p>Tải lên tài nguyên có sẵn hoặc tạo mới bằng AI theo phong cách đã chọn.</p>
        </div>
      </div>
      <input ref={fileInput} className={k.fileInput} type="file" multiple
        accept=".png,.jpg,.jpeg,.svg,.webp,image/png,image/jpeg,image/svg+xml,image/webp"
        aria-label="Chọn ảnh cho bộ kit" disabled={uploadDisabled}
        onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          void uploadFiles(files, mode === "ai");
        }} />
      <div className={k.kitWorkspace}>
        <div className={k.tabs} role="tablist" aria-label="Cách tạo bộ kit" onKeyDown={event => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const next = event.key === "Home" ? "upload" : event.key === "End" ? "ai" : mode === "upload" ? "ai" : "upload";
          setMode(next);
          setDragging(false);
          event.currentTarget.querySelector<HTMLButtonElement>(`[data-mode="${next}"]`)?.focus();
        }}>
          <button type="button" role="tab" id={`${headingId}-upload-tab`} data-mode="upload"
            aria-controls={`${headingId}-upload-panel`} aria-selected={mode === "upload"} tabIndex={mode === "upload" ? 0 : -1}
            className={k.tab} onClick={() => { setMode("upload"); setDragging(false); }}>Tải kit có sẵn</button>
          <button type="button" role="tab" id={`${headingId}-ai-tab`} data-mode="ai"
            aria-controls={`${headingId}-ai-panel`} aria-selected={mode === "ai"} tabIndex={mode === "ai" ? 0 : -1}
            className={k.tab} onClick={() => { setMode("ai"); setDragging(false); }}>Tạo kit bằng AI</button>
        </div>
        <div role="tabpanel" id={`${headingId}-upload-panel`} aria-labelledby={`${headingId}-upload-tab`} hidden={mode !== "upload"}>
          <div className={`${k.dropZone} ${dragging ? k.dragging : ""}`} aria-disabled={uploadDisabled}
            onDragEnter={event => {
              event.preventDefault();
              if (!uploadDisabled && event.dataTransfer.types.includes("Files")) setDragging(true);
            }}
            onDragOver={event => {
              event.preventDefault();
              event.dataTransfer.dropEffect = uploadDisabled ? "none" : "copy";
            }}
            onDragLeave={event => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
            }}
            onDrop={event => {
              event.preventDefault();
              setDragging(false);
              void uploadFiles(Array.from(event.dataTransfer.files));
            }}>
            <CloudUpload size={32} strokeWidth={1.8} aria-hidden="true" />
            <strong>Kéo thả ảnh nhân vật, đồ vật vào đây</strong>
            <p>Hoặc chọn nhiều ảnh từ thiết bị</p>
            <button type="button" className={k.chooseFilesButton} disabled={uploadDisabled} onClick={() => fileInput.current?.click()}>
              <Plus size={15} aria-hidden="true" />{busy ? "Đang tải ảnh…" : "Chọn ảnh tải lên"}
            </button>
            <span>PNG, JPG, SVG, WEBP · Tối đa 5 MB/ảnh</span>
          </div>
        </div>
        <div className={k.chat} role="tabpanel" id={`${headingId}-ai-panel`} aria-labelledby={`${headingId}-ai-tab`} hidden={mode !== "ai"}>
          <div ref={conversation} className={k.conversation} role="log" aria-label="Hội thoại bộ kit" aria-live="polite" tabIndex={0}>
            <div className={k.assistantMessage}>
              <span className={k.messageAvatar}><Sparkles size={16} aria-hidden="true" /></span>
              <div className={k.assistantBubble}>
                <strong>Cùng xây dựng bộ kit của bạn</strong>
                <p>Thêm ảnh tham khảo và mô tả nhân vật hoặc đồ vật bạn muốn tạo. Bạn có thể bắt đầu bằng một ý tưởng bên dưới.</p>
              </div>
            </div>
            {!messages.length && <div className={k.suggestions}>
              {suggestions.map(suggestion => <button key={suggestion} type="button" onClick={() => {
                setDraft(suggestion);
                composer.current?.focus();
              }}>{suggestion}</button>)}
            </div>}
            {messages.map(message => <div key={message.id} className={k.userMessage}>
              <span className={k.speaker}>Bạn</span>
              <div className={k.userBubble}>
                {message.image && <><img src={message.image.imageUrl} alt={message.image.name} /><span className={k.imageCaption}>{message.image.name}</span></>}
                {message.text && <p>{message.text}</p>}
              </div>
            </div>)}
          </div>
          <div className={k.composerArea}>
            <form className={k.composer} onSubmit={event => {
              event.preventDefault();
              if (!draft.trim()) return;
              const message = { id: nextMessageId.current++, text: draft.trim() };
              setMessages(current => [...current, message]);
              setDraft("");
              composer.current?.focus();
            }}>
              <textarea ref={composer} aria-label="Tin nhắn cho trợ lý bộ kit" placeholder="Mô tả nhân vật, đồ vật hoặc ý tưởng của bạn…"
                rows={2} maxLength={4000} value={draft} onChange={event => setDraft(event.target.value)}
                onKeyDown={event => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }} />
              <div className={k.composerActions}>
                <button type="button" className={k.attachButton} disabled={uploadDisabled}
                  onClick={() => fileInput.current?.click()}>
                  <ImagePlus size={17} aria-hidden="true" />{busy ? "Đang tải ảnh…" : "Tải ảnh lên"}
                </button>
                <button type="submit" className={k.sendButton} disabled={!draft.trim()} aria-label="Gửi tin nhắn" title="Gửi tin nhắn">
                  <ArrowUp size={18} aria-hidden="true" />
                </button>
              </div>
            </form>
            <div className={k.composerHint}><span>PNG, JPG, SVG, WEBP · Tối đa 5 MB/ảnh</span><span>Enter để gửi · Shift + Enter xuống dòng</span></div>
          </div>
        </div>
        {loading && <p className={k.message} role="status">Đang tải bộ kit…</p>}
        {error && <p className={`${k.message} ${k.error}`} role="alert">{error}</p>}
        {loadFailed && <button type="button" className={s.categoryButton} onClick={() => setRetry(value => value + 1)}>Tải lại bộ kit</button>}
        {status && <p className={k.message} role="status">{status}</p>}
      </div>
      <div className={k.libraryHeader}>
        <strong>Ảnh trong bộ kit <span>{kits.length}</span></strong>
        <div className={k.filters} role="group" aria-label="Lọc bộ kit">
          <button type="button" aria-pressed="true" className={`${s.categoryButton} ${s.activeCategory}`}>Tất cả</button>
        </div>
      </div>
      {!loading && !loadFailed && !kits.length && <p className={k.message}>Chưa có ảnh trong bộ kit. Tải ảnh lên để bắt đầu.</p>}
      <div className={k.grid}>
        {kits.map(kit => (
          <article key={kit.id} className={k.card} aria-label={kit.name}>
            <div className={k.preview}>
              <img src={kit.imageUrl} alt={kit.name} loading="lazy" />
              <button type="button" className={k.deleteButton} disabled={busy || editingKit === kit.id}
                aria-label={`Xóa kit ${kit.name}`} title="Xóa ảnh khỏi bộ kit" onClick={() => void removeKit(kit)}>
                <X size={15} strokeWidth={1.8} aria-hidden="true" />
              </button>
            </div>
            <div className={k.nameRow}>
              {editingKit === kit.id ? <input className={k.nameInput} autoFocus maxLength={80}
                aria-label={`Tên kit ${kit.name}`} defaultValue={kit.name}
                onFocus={event => event.currentTarget.select()}
                onBlur={event => { void saveName(kit, event.currentTarget.value); }}
                onKeyDown={event => {
                  if (event.nativeEvent.isComposing) return;
                  if (event.key === "Enter" || event.key === "Escape") {
                    event.preventDefault();
                    if (event.key === "Escape") event.currentTarget.value = kit.name;
                    event.currentTarget.blur();
                  }
                }} /> : <>
                <h4>{kit.name}</h4>
                <button type="button" className={k.renameButton} disabled={busy} aria-label={`Đổi tên kit ${kit.name}`}
                  title="Đổi tên kit" onClick={() => setEditingKit(kit.id)}>
                  <Pencil size={13} strokeWidth={1.7} aria-hidden="true" />
                </button>
              </>}
            </div>
            <p>{kit.format.toUpperCase()} · {Math.max(1, Math.round(kit.size / 1024))} KB</p>
          </article>
        ))}
      </div>
    </section>
  );
}
