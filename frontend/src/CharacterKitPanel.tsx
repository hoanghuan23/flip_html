import { useCallback, useEffect, useId, useRef, useState } from "react";
import { CloudUpload, Pencil, Plus, X } from "lucide-react";
import { deleteKit, getKit, listKits, renameKit, uploadKit, validateReference, type KitImage } from "./characterKitApi";
import CharacterKitChat from "./CharacterKitChat";
import CharacterKitLibrary from "./CharacterKitLibrary";
import KitThumbnail from "./KitThumbnail";
import s from "./Studio.module.css";
import k from "./CharacterKitPanel.module.css";

const errorText = (error: unknown) => error instanceof Error ? error.message : "Không thể lưu bộ kit. Hãy thử lại.";
const cardId = (kit: KitImage) => kit.outputId || kit.id;

export default function CharacterKitPanel({ styleId, styleName }: { styleId: string; styleName: string }) {
  const headingId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const mutation = useRef(false);
  const [kits, setKits] = useState<KitImage[]>([]);
  const [aiKits, setAiKits] = useState<KitImage[]>([]);
  const [reference, setReference] = useState<{ file: File; kit: KitImage }>();
  const [session, setSession] = useState<KitImage>();
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [editingKit, setEditingKit] = useState<string>();
  const [selectedKit, setSelectedKit] = useState<string>();
  const [selectedOutput, setSelectedOutput] = useState<string>();
  const [workingKit, setWorkingKit] = useState<string>();
  const [mode, setMode] = useState<"upload" | "ai">("ai");
  const [dragging, setDragging] = useState(false);
  const uploadDisabled = loading || busy || loadFailed || !styleId;

  function selectKit(id?: string, outputId?: string) {
    setReference(undefined);
    setSession(undefined);
    setSelectedKit(id);
    setSelectedOutput(outputId);
    try {
      if (id) localStorage.setItem(`character-kit-selected:${styleId}`, id);
      else localStorage.removeItem(`character-kit-selected:${styleId}`);
      if (outputId) localStorage.setItem(`character-kit-output:${styleId}`, outputId);
      else localStorage.removeItem(`character-kit-output:${styleId}`);
    } catch { /* Storage is optional. */ }
  }

  useEffect(() => () => {
    if (reference) URL.revokeObjectURL(reference.kit.imageUrl);
  }, [reference]);

  const openSession = useCallback((kit: KitImage) => {
    setReference(undefined);
    setSession(kit);
    setSelectedKit(kit.id);
    try { localStorage.setItem(`character-kit-selected:${styleId}`, kit.id); } catch { /* Optional. */ }
  }, [styleId]);

  const refreshGenerated = useCallback((kit: KitImage) => {
    openSession(kit);
    listKits(styleId, "ai").then(result => setAiKits(result.kits)).catch(error => setError(errorText(error)));
  }, [styleId, openSession]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    setError("");
    async function load() {
      try {
        const [uploads, generated] = await Promise.all([listKits(styleId), listKits(styleId, "ai")]);
        if (!active) return;
        setKits(uploads.kits);
        setAiKits(generated.kits);
        let saved: string | null = null;
        let savedOutput: string | null = null;
        try {
          saved = localStorage.getItem(`character-kit-selected:${styleId}`);
          savedOutput = localStorage.getItem(`character-kit-output:${styleId}`);
        } catch { /* Optional. */ }
        const found = [...generated.kits, ...uploads.kits].find(kit => kit.id === saved);
        if (saved && !found) {
          try {
            const detail = await getKit(styleId, saved);
            if (active) openSession(detail.kit);
            return;
          } catch { /* The old request may have been removed. */ }
        }
        if (active) selectKit(found?.id || generated.kits.at(-1)?.id,
          found?.outputs?.some(output => output.outputId === savedOutput) ? savedOutput! : undefined);
      } catch (error) {
        if (active) { setError(errorText(error)); setLoadFailed(true); }
      } finally { if (active) setLoading(false); }
    }
    void load();
    return () => { active = false; };
  }, [styleId, retry, openSession]);

  async function uploadFiles(files: File[]) {
    if (!files.length || uploadDisabled || mutation.current) return;
    if (mode === "ai") {
      const file = files.at(-1)!;
      try {
        validateReference(file);
        const kit: KitImage = { id: `local-${crypto.randomUUID()}`, origin: "local", styleId,
          name: file.name.replace(/\.[^.]+$/, ""), filename: file.name, format: file.name.split('.').at(-1) || 'png',
          size: file.size, createdAt: new Date().toISOString(), imageUrl: URL.createObjectURL(file) };
        setReference({ file, kit });
        setSession(undefined);
        setSelectedKit(undefined);
        setSelectedOutput(undefined);
        try { localStorage.removeItem(`character-kit-selected:${styleId}`); } catch { /* Optional. */ }
        setError("");
        setStatus("");
      } catch (error) { setError(errorText(error)); }
      return;
    }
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
          selectKit(kit.id);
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
      const saved = await renameKit(styleId, kit.id, name, kit.outputId);
      if (kit.outputId) {
        setAiKits(current => current.map(item => item.id === kit.id ? {
          ...item, outputs: item.outputs?.map(output => output.outputId === kit.outputId ? saved : output),
        } : item));
      } else {
        setKits(current => current.map(item => item.id === kit.id ? saved : item));
        setAiKits(current => current.map(item => item.id === kit.id ? { ...item, name: saved.name } : item));
        if (session?.id === kit.id) setSession({ ...session, name: saved.name });
      }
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
      await deleteKit(styleId, kit.id, kit.outputId);
      if (kit.outputId) {
        setAiKits(current => current.map(item => item.id === kit.id ? {
          ...item, outputs: item.outputs?.filter(output => output.outputId !== kit.outputId),
        } : item));
        if (selectedOutput === kit.outputId) selectKit(kit.id);
      } else {
        setKits(current => current.filter(item => item.id !== kit.id));
        setAiKits(current => current.filter(item => item.id !== kit.id));
        if (selectedKit === kit.id) selectKit(undefined);
      }
      setStatus(`Đã xóa ảnh ${kit.name} khỏi bộ kit.`);
    } catch (error) {
      setStatus("");
      setError(errorText(error));
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  }

  const outputs = aiKits.flatMap(kit => kit.outputs ?? [kit]);
  const activeKit = reference?.kit
    || outputs.find(kit => kit.id === selectedKit && kit.outputId === selectedOutput && !!selectedOutput)
    || (session?.id === selectedKit ? session : undefined)
    || outputs.filter(kit => kit.id === selectedKit).at(-1)
    || [...aiKits, ...kits].find(kit => kit.id === selectedKit);

  const renderCard = (kit: KitImage) => (
    <article key={cardId(kit)} data-kit-id={kit.id} data-output-id={kit.outputId} className={`${k.card} ${kit.outputId ? k.aiCard : ""}`} aria-label={kit.name}>
      <div className={k.preview}>
        <KitThumbnail kit={kit} />
        <button type="button" className={k.deleteButton} disabled={busy || editingKit === cardId(kit) || workingKit === kit.id}
          aria-label={`Xóa kit ${kit.name}`} title="Xóa ảnh khỏi bộ kit" onClick={() => void removeKit(kit)}>
          <X size={15} strokeWidth={1.8} aria-hidden="true" />
        </button>
      </div>
      <div className={k.nameRow}>
        {editingKit === cardId(kit) ? <input className={k.nameInput} autoFocus maxLength={80}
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
          <button type="button" className={k.renameButton} disabled={busy || workingKit === kit.id} aria-label={`Đổi tên kit ${kit.name}`}
            title="Đổi tên kit" onClick={() => setEditingKit(cardId(kit))}>
            <Pencil size={13} strokeWidth={1.7} aria-hidden="true" />
          </button>
        </>}
      </div>
      <button type="button" className={k.useKitButton} aria-pressed={kit.outputId
        ? activeKit?.id === kit.id && (selectedOutput ? selectedOutput === kit.outputId : activeKit?.imageUrl === kit.imageUrl)
        : activeKit?.id === kit.id}
        disabled={busy} onClick={() => { selectKit(kit.id, kit.outputId); setMode("ai"); }}>{mode === "ai" ? "Mở bộ kit" : "Dùng làm ảnh tham chiếu"}</button>
      <p>{kit.outputId ? kit.format === "gif" ? "GIF chuyển động · " : "Ảnh tĩnh · " : ""}{kit.format.toUpperCase()} · {Math.max(1, Math.round(kit.size / 1024))} KB</p>
    </article>
  );

  return (
    <section className={k.panel} aria-labelledby={headingId} aria-busy={loading || busy}>
      <div className={s.headingLeft}>
        <span className={s.stepNumber}>2b</span>
        <div>
          <h3 id={headingId}>Bộ kit nhân vật &amp; đồ vật</h3>
          <p>Tải lên tài nguyên có sẵn hoặc tạo mới bằng AI theo phong cách đã chọn.</p>
        </div>
      </div>
      <input ref={fileInput} className={k.fileInput} type="file" multiple={mode === "upload"}
        accept={mode === "ai" ? ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" : ".png,.jpg,.jpeg,.svg,.webp,image/png,image/jpeg,image/svg+xml,image/webp"}
        aria-label="Chọn ảnh cho bộ kit" disabled={uploadDisabled}
        onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          void uploadFiles(files);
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
          {aiKits.length > 1 && !reference && session?.origin !== "reference" && <div className={k.characterPicker}>
            <label>Đổi kit đã tạo
              <select aria-label="Đổi kit đã tạo" value={selectedKit || ""} disabled={loading || busy}
                onChange={event => selectKit(event.target.value || undefined)}>
                <option value="" disabled>Chọn một kit do AI tạo</option>
                {aiKits.map(kit => <option key={kit.id} value={kit.id}>{kit.name}</option>)}
              </select>
            </label>
            <p className={k.pickerHint}>Chọn kit khác để mở các tư thế và hội thoại đã lưu.</p>
          </div>}
          <CharacterKitChat key={activeKit?.id || "empty"} styleId={styleId} kit={activeKit} referenceFile={reference?.file}
            onSession={openSession} onSaved={refreshGenerated}
            onUpload={() => fileInput.current?.click()} uploadDisabled={uploadDisabled} onWorkingChange={setWorkingKit} />
        </div>
        {loading && <p className={k.message} role="status">Đang tải bộ kit…</p>}
        {error && <p className={`${k.message} ${k.error}`} role="alert">{error}</p>}
        {loadFailed && <button type="button" className={s.categoryButton} onClick={() => setRetry(value => value + 1)}>Tải lại bộ kit</button>}
        {status && <p className={k.message} role="status">{status}</p>}
      </div>
      {mode === "ai" ? <CharacterKitLibrary key={styleId} characters={aiKits} loading={loading}
        failed={loadFailed} renderCard={renderCard} /> : <>
        <div className={k.libraryHeader}>
          <strong>Ảnh trong bộ kit <span>{kits.length}</span></strong>
          <div className={k.filters} role="group" aria-label="Lọc bộ kit">
            <button type="button" aria-pressed="true" className={`${s.categoryButton} ${s.activeCategory}`}>Tất cả</button>
          </div>
        </div>
        {!loading && !loadFailed && !kits.length && <p className={k.message}>Chưa có ảnh trong bộ kit. Tải ảnh lên để bắt đầu.</p>}
        <div className={k.grid}>{kits.map(renderCard)}</div>
      </>}
    </section>
  );
}
