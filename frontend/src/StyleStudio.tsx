import { useEffect, useId, useRef, useState, type ClipboardEvent, type FormEvent } from "react";
import { ArrowUp, ImagePlus, MessageCircle, RefreshCw, Save, Sparkles, X, Plus } from "lucide-react";
import { applyStyleConfig } from "./styleConfig";
import { errorText } from "./components";
import { ApiError } from "./services";
import { openStyleDraft, getStyleDraft, sendStyleMessage, regenerateStyle, renameStyleDraft, saveStyleDraft,
  styleStages, type StyleDraft, type PendingStyleImage, type StyleCapabilities } from "./styleStudioApi";
import s from "./Studio.module.css";

const defaultCapabilities: StyleCapabilities = {
  character_kit: "image", other_characters: "both", motion: "image_and_code",
  illustrations: true, reference_images: true,
};

export default function StyleStudio({ projectId, categoryId, sourceStyleId, onClose, onSave }: {
  projectId: string; categoryId: string; sourceStyleId?: string;
  onClose: () => void; onSave: (styleId: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const conversation = useRef<HTMLDivElement>(null);
  const mounted = useRef(true);
  const draftRef = useRef<StyleDraft | undefined>(undefined);
  const requestInFlight = useRef(false);
  const titleId = useId(), nameId = useId();
  const [draft, setDraft] = useState<StyleDraft>();
  const [name, setName] = useState("");
  const [capabilities, setCapabilities] = useState(defaultCapabilities);
  const capabilityError = capabilities.motion === "code" && capabilities.character_kit === "image"
    ? "Character Kit cần chế độ chuyển động ảnh và code."
    : !capabilities.illustrations && ["image", "both"].includes(capabilities.other_characters)
      ? "Nhân vật PNG ngoài Kit cần khả năng ảnh minh họa." : "";
  const [input, setInput] = useState("");
  const [images, setImages] = useState<PendingStyleImage[]>([]);
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [readingImages, setReadingImages] = useState(false);
  const busy = loading || submitting || readingImages || draft?.status === "queued" || draft?.status === "running";
  function accept(value: StyleDraft) {
    if (!mounted.current) return;
    const previous = draftRef.current;
    if (previous?.id !== value.id)
      setName(value.displayName ?? (value.sourceStyleId ? value.design?.name : "") ?? "");
    if (previous?.id !== value.id || previous?.status !== value.status || previous?.revision !== value.revision)
      setCapabilities(value.design?.capabilities ?? defaultCapabilities);
    draftRef.current = value; setDraft(value);
  }
  useEffect(() => {
    mounted.current = true;
    const element = dialog.current!;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden"; element.showModal();
    void openStyleDraft(projectId, categoryId, sourceStyleId).then(accept)
      .catch(error => { if (mounted.current) setNotice(errorText(error)); })
      .finally(() => { if (mounted.current) setLoading(false); });
    return () => { mounted.current = false; element.close(); document.body.style.overflow = overflow; };
  }, [projectId, categoryId, sourceStyleId]);
  useEffect(() => {
    if (!draft || !["queued", "running"].includes(draft.status)) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await getStyleDraft(draft!.id);
        if (cancelled) return;
        accept(value); setNotice("");
        if (["queued", "running"].includes(value.status)) timer = setTimeout(() => void poll(), 1500);
      } catch (error) {
        if (cancelled) return;
        setNotice(errorText(error)); timer = setTimeout(() => void poll(), 3000);
      }
    }
    timer = setTimeout(() => void poll(), 500);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [draft?.id, draft?.revision, draft?.status]);
  useEffect(() => { conversation.current?.scrollTo({ top: conversation.current.scrollHeight }); }, [draft?.messages.length, busy]);

  async function action(operation: () => Promise<StyleDraft>) {
    if (requestInFlight.current) return;
    requestInFlight.current = true; setSubmitting(true); setNotice("");
    try { accept(await operation()); }
    catch (error) {
      if (mounted.current) setNotice(errorText(error));
      if (error instanceof ApiError && error.status === 409 && draftRef.current)
        try { accept(await getStyleDraft(draftRef.current.id)); } catch { /* Keep the current preview. */ }
    } finally { requestInFlight.current = false; if (mounted.current) setSubmitting(false); }
  }
  function send(event: FormEvent) {
    event.preventDefault();
    if (!draft || busy || (!input.trim() && !images.length)) return;
    void action(async () => {
      const value = await sendStyleMessage(draft, input.trim(), images);
      if (mounted.current) { setInput(""); setImages([]); }
      return value;
    });
  }
  function paste(event: ClipboardEvent<HTMLFormElement>) {
    const files = Array.from(event.clipboardData.items)
      .filter(item => item.kind === "file" && item.type.startsWith("image/"))
      .map(item => item.getAsFile()).filter((file): file is File => file !== null);
    if (!files.length)
      files.push(...Array.from(event.clipboardData.files).filter(file => file.type.startsWith("image/")));
    if (!files.length) return;
    event.preventDefault();
    void attach(files);
  }
  async function attach(files: FileList | File[] | null) {
    if (!files?.length || busy || !draft) return;
    setReadingImages(true); setNotice("");
    try {
      const existing = draft?.messages.reduce((count, message) => count + message.images.length, 0) ?? 0;
      if (files.length + images.length + existing > 5) throw new Error("Mỗi phong cách nhận tối đa 5 ảnh tham khảo.");
      const additions: PendingStyleImage[] = [];
      for (const file of Array.from(files)) {
        if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 5 * 1024 * 1024)
          throw new Error("Chọn ảnh JPG, PNG hoặc WebP tối đa 5 MB/ảnh.");
        const dataUrl = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader(); reader.onload = () => resolve(String(reader.result));
          reader.onerror = () => reject(new Error("Không đọc được hình ảnh.")); reader.readAsDataURL(file);
        });
        additions.push({ filename: file.name, dataUrl });
      }
      if (mounted.current) setImages(value => [...value, ...additions]);
    } catch (error) { if (mounted.current) setNotice(errorText(error)); }
    finally { if (mounted.current) setReadingImages(false); }
  }
  async function save() {
    if (!draft || busy || capabilityError || !name.trim() || draft.status !== "succeeded" || draft.preview?.revision !== draft.revision) return;
    if (requestInFlight.current) return;
    requestInFlight.current = true; setSubmitting(true); setNotice("");
    try {
      const result = await saveStyleDraft(draft, name.trim(), capabilities);
      applyStyleConfig(result.config);
      if (mounted.current) onSave(result.style.id);
    } catch (error) { if (mounted.current) setNotice(errorText(error)); }
    finally { requestInFlight.current = false; if (mounted.current) setSubmitting(false); }
  }
  return <dialog ref={dialog} className={s.styleStudioModal} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className={s.studioHeader}>
      <span className={s.studioMark}><Sparkles size={22} strokeWidth={1.6} /></span>
      <div><h2 id={titleId}>AI Style Studio</h2><p>Thiết kế phong cách đồ họa của riêng bạn</p></div>
      <button type="button" className={s.studioIconButton} aria-label="Đóng AI Style Studio" onClick={onClose}><X size={18} /></button>
    </header>
    <div className={s.studioColumns}>
      <section className={s.studioChat} aria-label="Trò chuyện với AI">
        <h3><MessageCircle size={16} strokeWidth={1.6} />Trò chuyện với AI</h3>
        <div ref={conversation} className={s.studioMessages} role="log" aria-live="polite" aria-label="Hội thoại thiết kế phong cách">
          {draft?.messages.map((message, index) => <div key={index}
            className={message.role === "user" ? s.studioUserMessage : s.studioAssistantMessage}>
            {message.text && <p>{message.text}</p>}
            {message.images.length > 0 && <div className={s.studioAttachments}>{message.images.map(image =>
              <img key={image.id} src={`/api/style-drafts/${draft.id}/references/${image.id}.png`} alt={image.filename} title={image.filename} />)}</div>}
          </div>)}
          {loading && <p>Đang mở bản nháp…</p>}
          {draft && ["queued", "running"].includes(draft.status) && <p role="status">{styleStages[draft.stage] ?? "AI đang tạo phong cách…"}</p>}
        </div>
        {(notice || draft?.error) && <p className={s.studioNotice} role="alert">{notice || draft?.error}</p>}
        {!draft && !loading && <button type="button" onClick={() => void action(() => openStyleDraft(projectId, categoryId, sourceStyleId))}>Thử mở lại</button>}
        <form className={s.studioComposer} onSubmit={send} onPaste={paste}>
          <textarea aria-label="Yêu cầu chỉnh sửa phong cách" placeholder="Mô tả phong cách, yêu cầu chỉnh sửa hoặc dán ảnh (Ctrl+V)…"
            maxLength={4000} value={input} onChange={event => setInput(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send(event); } }} />
          {!!images.length && <div className={s.studioAttachments}>{images.map((image, index) => <span key={index}>
            <img src={image.dataUrl} alt={image.filename} />
            <button type="button" aria-label={`Bỏ ảnh ${image.filename}`} disabled={busy} onClick={() => setImages(value => value.filter((_, i) => i !== index))}><X size={12} /></button>
          </span>)}</div>}
          <div className={s.studioComposerTools}>
            <button type="button" className={s.studioIconButton} disabled={busy || !draft} aria-label="Thêm hình ảnh tham khảo" onClick={() => fileInput.current?.click()}><ImagePlus size={17} /></button>
            <button type="submit" className={s.studioSend} aria-label="Gửi yêu cầu chỉnh sửa" disabled={!draft || busy || (!input.trim() && !images.length)}><ArrowUp size={18} /></button>
          </div>
          <input type="file" multiple hidden accept="image/png,image/jpeg,image/webp" ref={fileInput}
            onChange={event => { void attach(event.target.files); event.target.value = ""; }} />
        </form>
        <button type="button" className={s.studioStartNew} disabled={busy || !draft}
          onClick={() => void action(async () => { const value = await openStyleDraft(projectId, categoryId, undefined, true); setInput(""); setImages([]); return value; })}>
          <Plus size={14} />Bắt đầu phong cách khác
        </button>
      </section>
      <section className={s.studioDesign} aria-label="Phong cách của bạn">
        <div className={s.studioDesignHeading}><h3>Phong cách của bạn</h3><span>Bản nháp</span></div>
        <label htmlFor={nameId}>Tên phong cách</label>
        <input id={nameId} className={s.studioName} maxLength={80} value={name} disabled={busy || !draft}
          placeholder="Nhập tên phong cách của bạn" onChange={event => setName(event.target.value)}
          onBlur={() => { if (draft && !busy) void renameStyleDraft(draft, name).catch(error => { if (mounted.current) setNotice(errorText(error)); }); }} />
        {draft?.preview ? <div className={s.studioPreviewFrame}>
          <img src={draft.preview.imageUrl} alt="Ảnh mẫu phong cách" />
        </div> :
          <div className={s.studioEmptyPreview}><Sparkles size={28} /><p>Ảnh mẫu sẽ xuất hiện khi bạn mô tả phong cách.</p></div>}
        <div className={s.studioPreviewCaption}><span>Ảnh mẫu phong cách</span>
          <button type="button" disabled={busy || !draft?.design} onClick={() => draft && void action(() => regenerateStyle(draft))}><RefreshCw size={13} />Tạo lại</button>
        </div>
        {draft?.design && <>
          <div className={s.studioPalette}><h4>Bảng màu</h4><div aria-label="Bảng màu phong cách">{draft.design.palette.map((color, index) =>
            <span key={index} style={{ backgroundColor: color.hex }} title={`${color.name}: ${color.hex}`} aria-label={color.hex} />)}</div></div>
          <div className={s.studioTraits}><h4>Đặc điểm phong cách</h4><dl>{Object.entries(draft.design.traits).map(([label, value]) =>
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></div>
          <fieldset className={s.studioCapabilities} disabled={busy}>
            <legend>Khả năng khi tạo video</legend>
            <label>Character Kit <select value={capabilities.character_kit}
              onChange={event => setCapabilities({ ...capabilities, character_kit: event.target.value as StyleCapabilities["character_kit"] })}>
              <option value="image">Pose và chuyển động từ kit</option><option value="none">Không dùng</option>
            </select></label>
            <label>Nhân vật ngoài Kit <select value={capabilities.other_characters}
              onChange={event => setCapabilities({ ...capabilities, other_characters: event.target.value as StyleCapabilities["other_characters"] })}>
              <option value="both">Ảnh hoặc code</option><option value="image">Ảnh</option>
              <option value="code">Code</option><option value="none">Không dùng</option>
            </select></label>
            <label>Chuyển động <select value={capabilities.motion}
              onChange={event => setCapabilities({ ...capabilities, motion: event.target.value as StyleCapabilities["motion"] })}>
              <option value="image_and_code">Ảnh và code</option><option value="code">Code</option>
            </select></label>
            <label><input type="checkbox" checked={capabilities.illustrations}
              onChange={event => setCapabilities({ ...capabilities, illustrations: event.target.checked })} /> Ảnh minh họa</label>
            <label><input type="checkbox" checked={capabilities.reference_images}
              onChange={event => setCapabilities({ ...capabilities, reference_images: event.target.checked })} /> Ảnh tham chiếu</label>
            {capabilityError && <p role="alert">{capabilityError}</p>}
          </fieldset>
        </>}
      </section>
    </div>
    <footer className={s.studioFooter}><div>
      <button type="button" className={s.studioCancel} onClick={onClose}>Đóng</button>
      <button type="button" className={s.studioSave} disabled={busy || !!capabilityError || !name.trim() || draft?.status !== "succeeded" || draft.preview?.revision !== draft.revision}
        onClick={() => void save()}><Save size={15} />{submitting ? "Đang xử lý…" : "Lưu phong cách"}</button>
    </div></footer>
  </dialog>;
}
