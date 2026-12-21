import { useCallback, useEffect, useId, useRef, useState } from "react";
import { CloudUpload, MoreHorizontal, Pencil, Plus, X } from "lucide-react";
import { CHARACTER_LIBRARY_ID, CHARACTER_LIBRARY_UPDATED, deleteKit, getKit, listKits, listKitSessions, renameKit, uploadKit, uploadReference, validateReference, type KitImage, type KitSession } from "./characterKitApi";
import CharacterKitChat from "./CharacterKitChat";
import CharacterKitLibrary from "./CharacterKitLibrary";
import KitThumbnail from "./KitThumbnail";
import KitImagePreview from "./KitImagePreview";
import s from "./Studio.module.css";
import k from "./CharacterKitPanel.module.css";

const errorText = (error: unknown) => error instanceof Error ? error.message : "Không thể lưu bộ kit. Hãy thử lại.";
const cardId = (kit: KitImage) => kit.outputId || kit.id;

export default function CharacterKitPanel() {
  const styleId = CHARACTER_LIBRARY_ID;
  const headingId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const historyMenu = useRef<HTMLDetailsElement>(null);
  const historyRequest = useRef(0);
  const mutation = useRef(false);
  const [kits, setKits] = useState<KitImage[]>([]);
  const [aiKits, setAiKits] = useState<KitImage[]>([]);
  const [history, setHistory] = useState<KitSession[]>([]);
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
  const [preview, setPreview] = useState<KitImage>();
  const uploadDisabled = loading || busy || !styleId;

  function selectKit(id?: string, outputId?: string) {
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

  const refreshHistory = useCallback(() => {
    const request = ++historyRequest.current;
    listKitSessions(styleId).then(result => {
      if (request === historyRequest.current) setHistory(result.sessions);
    }).catch(error => setError(errorText(error)));
  }, [styleId]);

  const openSession = useCallback((kit: KitImage) => {
    setSession(kit);
    setSelectedKit(kit.id);
    setSelectedOutput(undefined);
    try {
      localStorage.setItem(`character-kit-selected:${styleId}`, kit.id);
      localStorage.removeItem(`character-kit-output:${styleId}`);
    } catch { /* Optional. */ }
    refreshHistory();
  }, [styleId, refreshHistory]);

  const refreshGenerated = useCallback((kit: KitImage) => {
    openSession(kit);
    listKits(styleId, "ai").then(result => setAiKits(result.kits)).catch(error => setError(errorText(error)));
  }, [styleId, openSession]);

  useEffect(() => {
    let active = true;
    function refresh() {
      listKits(styleId, "ai").then(result => {
        if (active) setAiKits(result.kits);
      }).catch(error => { if (active) setError(errorText(error)); });
    }
    window.addEventListener(CHARACTER_LIBRARY_UPDATED, refresh);
    return () => {
      active = false;
      window.removeEventListener(CHARACTER_LIBRARY_UPDATED, refresh);
    };
  }, [styleId]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    setError("");
    async function load() {
      try {
        const historyLoad = ++historyRequest.current;
        const [uploadsResult, generatedResult, historyResult] = await Promise.allSettled([
          listKits(styleId), listKits(styleId, "ai"), listKitSessions(styleId),
        ]);
        if (!active) return;
        const uploads = uploadsResult.status === "fulfilled" ? uploadsResult.value.kits : [];
        const generated = generatedResult.status === "fulfilled" ? generatedResult.value.kits : [];
        setKits(uploads);
        setAiKits(generated);
        if (historyResult.status === "fulfilled" && historyLoad === historyRequest.current)
          setHistory(historyResult.value.sessions);
        const failure = uploadsResult.status === "rejected" ? uploadsResult.reason
          : generatedResult.status === "rejected" ? generatedResult.reason
          : historyResult.status === "rejected" ? historyResult.reason : undefined;
        if (failure) { setError(errorText(failure)); setLoadFailed(true); }
        let saved: string | null = null;
        let savedOutput: string | null = null;
        try {
          saved = localStorage.getItem(`character-kit-selected:${styleId}`);
          savedOutput = localStorage.getItem(`character-kit-output:${styleId}`);
        } catch { /* Optional. */ }
        const found = [...generated, ...uploads].find(kit => kit.id === saved);
        if (saved && !found) {
          try {
            const detail = await getKit(styleId, saved);
            if (active) openSession(detail.kit);
            return;
          } catch { /* The old request may have been removed. */ }
        }
        if (active) selectKit(found?.id || generated.at(-1)?.id,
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
      mutation.current = true;
      setBusy(true);
      setError("");
      setStatus("Đang lưu ảnh gốc vào thư viện kit…");
      try {
        validateReference(file);
        const kit = await uploadReference(styleId, file);
        openSession(kit);
        const result = await listKits(styleId, "ai");
        setAiKits(result.kits);
        setStatus(`Đã lưu ${kit.name} - ảnh gốc vào thư viện kit.`);
      } catch (error) { setError(errorText(error)); setStatus(""); }
      finally { mutation.current = false; setBusy(false); }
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
      setStatus(uploaded ? `Đã tải ${uploaded} ảnh vào thư viện dùng chung.` : "");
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
        ++historyRequest.current;
        setHistory(current => current.filter(item => item.id !== kit.id));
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

  async function openHistory(id: string) {
    if (!id || mutation.current || id === selectedKit) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    try {
      const detail = await getKit(styleId, id);
      openSession(detail.kit);
    } catch (error) { setError(errorText(error)); }
    finally { mutation.current = false; setBusy(false); }
  }

  async function removeHistory(kit: KitImage) {
    historyMenu.current?.removeAttribute("open");
    if (mutation.current || workingKit === kit.id || !window.confirm(
      `Xóa nhân vật “${kit.name}” cùng toàn bộ ảnh tham chiếu, kết quả và lịch sử chat? Không thể hoàn tác.`)) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await deleteKit(styleId, kit.id);
      ++historyRequest.current;
      setHistory(current => current.filter(item => item.id !== kit.id));
      setAiKits(current => current.filter(item => item.id !== kit.id));
      setKits(current => current.filter(item => item.id !== kit.id));
      selectKit(undefined);
      setStatus(`Đã xóa nhân vật ${kit.name} và toàn bộ lịch sử chat.`);
    } catch (error) { setError(errorText(error)); }
    finally { mutation.current = false; setBusy(false); }
  }

  const outputs = aiKits.flatMap(kit => kit.outputs ?? [kit]);
  const activeKit = outputs.find(kit => kit.id === selectedKit && kit.outputId === selectedOutput && !!selectedOutput)
    || (session?.id === selectedKit ? session : undefined)
    || outputs.filter(kit => kit.id === selectedKit).at(-1)
    || [...aiKits, ...kits].find(kit => kit.id === selectedKit);
  const activeHistory = activeKit;

  const renderCard = (kit: KitImage) => (
    <article key={cardId(kit)} data-kit-id={kit.id} data-output-id={kit.outputId} className={`${k.card} ${kit.outputId ? k.aiCard : ""}`} aria-label={kit.name}>
      <div className={k.preview}>
        <button type="button" className={k.libraryPreviewTrigger} aria-label={`Xem lớn ảnh ${kit.name}`}
          aria-haspopup="dialog" onClick={() => setPreview(kit)}>
          <KitThumbnail kit={kit} />
        </button>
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
          <p>Thư viện nhân vật dùng chung cho mọi phong cách đồ họa. Tải ảnh có sẵn hoặc tạo tư thế, chuyển động bằng AI.</p>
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
          {(history.length > 0 || activeHistory) && <div className={k.characterPicker}>
            <div className={k.historyToolbar}>
              <label>Danh sách nhân vật
                <select aria-label="Danh sách nhân vật" value={selectedKit || ""} disabled={loading || busy}
                  onChange={event => event.target.value ? void openHistory(event.target.value) : selectKit(undefined)}>
                  <option value="">Chọn cuộc trò chuyện</option>
                  {activeHistory && !history.some(item => item.id === activeHistory.id)
                    && <option value={activeHistory.id}>{activeHistory.name}</option>}
                  {history.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
              </label>
              {activeHistory && <details ref={historyMenu} className={k.historyActions}
                onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}>
                <summary aria-label="Tùy chọn nhân vật" title="Tùy chọn nhân vật"><MoreHorizontal size={18} /></summary>
                <button type="button" disabled={busy || workingKit === activeHistory.id}
                  onClick={() => void removeHistory(activeHistory)}>Xóa nhân vật và toàn bộ lịch sử</button>
              </details>}
            </div>
          </div>}
          <CharacterKitChat key={activeKit?.id || "empty"} styleId={styleId} kit={activeKit} onSaved={refreshGenerated}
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
      {preview && <KitImagePreview src={preview.imageUrl} alt={preview.name} onClose={() => setPreview(undefined)} />}
    </section>
  );
}
