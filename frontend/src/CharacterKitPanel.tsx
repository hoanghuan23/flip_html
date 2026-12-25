import { useEffect, useId, useRef, useState } from "react";
import { CloudUpload, Pencil, Plus, X } from "lucide-react";
import { CHARACTER_LIBRARY_ID, deleteKit, listKits, renameKit, uploadKit, type KitImage } from "./characterKitApi";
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
  const mutation = useRef(false);
  const [kits, setKits] = useState<KitImage[]>([]);
  const [aiKits, setAiKits] = useState<KitImage[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [editingKit, setEditingKit] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const [preview, setPreview] = useState<KitImage>();
  const uploadDisabled = loading || busy || !styleId;

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    setError("");
    async function load() {
      const [uploadsResult, generatedResult] = await Promise.allSettled([
        listKits(styleId), listKits(styleId, "ai"),
      ]);
      if (!active) return;
      if (uploadsResult.status === "fulfilled") setKits(uploadsResult.value.kits);
      if (generatedResult.status === "fulfilled") setAiKits(generatedResult.value.kits);
      const failure = uploadsResult.status === "rejected" ? uploadsResult.reason
        : generatedResult.status === "rejected" ? generatedResult.reason : undefined;
      if (failure) { setError(errorText(failure)); setLoadFailed(true); }
      setLoading(false);
    }
    void load();
    return () => { active = false; };
  }, [styleId, retry]);

  async function uploadFiles(files: File[]) {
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
      } else {
        setKits(current => current.filter(item => item.id !== kit.id));
        setAiKits(current => current.filter(item => item.id !== kit.id));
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

  const renderCard = (kit: KitImage) => (
    <article key={cardId(kit)} data-kit-id={kit.id} data-output-id={kit.outputId} className={`${k.card} ${kit.outputId ? k.aiCard : ""}`} aria-label={kit.name}>
      <div className={k.preview}>
        <button type="button" className={k.libraryPreviewTrigger} aria-label={`Xem lớn ảnh ${kit.name}`}
          aria-haspopup="dialog" onClick={() => setPreview(kit)}>
          <KitThumbnail kit={kit} />
        </button>
        <button type="button" className={k.deleteButton} disabled={busy || editingKit === cardId(kit)}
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
          <button type="button" className={k.renameButton} disabled={busy} aria-label={`Đổi tên kit ${kit.name}`}
            title="Đổi tên kit" onClick={() => setEditingKit(cardId(kit))}>
            <Pencil size={13} strokeWidth={1.7} aria-hidden="true" />
          </button>
        </>}
      </div>
      <p>{kit.animation ? `${kit.animation.frames.length} khung PNG`
        : `${kit.outputId ? "Ảnh tĩnh · " : ""}${kit.format.toUpperCase()}`} · {Math.max(1, Math.round(kit.size / 1024))} KB</p>
    </article>
  );

  return (
    <section className={k.panel} aria-labelledby={headingId} aria-busy={loading || busy}>
      <div className={s.headingLeft}>
        <span className={s.stepNumber}>2b</span>
        <div>
          <h3 id={headingId}>Bộ kit nhân vật &amp; đồ vật</h3>
          <p>Tải ảnh nhân vật lên và lưu vào thư viện dùng chung cho mọi phong cách đồ họa.</p>
        </div>
      </div>
      <input ref={fileInput} className={k.fileInput} type="file" multiple
        accept=".png,.jpg,.jpeg,.svg,.webp,image/png,image/jpeg,image/svg+xml,image/webp"
        aria-label="Chọn ảnh cho bộ kit" disabled={uploadDisabled}
        onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          void uploadFiles(files);
        }} />
      <div className={k.kitWorkspace}>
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
        {loading && <p className={k.message} role="status">Đang tải thư viện ảnh…</p>}
        {error && <p className={`${k.message} ${k.error}`} role="alert">{error}</p>}
        {loadFailed && <button type="button" className={s.categoryButton} onClick={() => setRetry(value => value + 1)}>Tải lại thư viện</button>}
        {status && <p className={k.message} role="status">{status}</p>}
      </div>
      <div className={k.libraryHeader}>
        <strong>Ảnh trong bộ kit <span>{kits.length}</span></strong>
        <div className={k.filters} role="group" aria-label="Lọc bộ kit">
          <button type="button" aria-pressed="true" className={`${s.categoryButton} ${s.activeCategory}`}>Tất cả</button>
        </div>
      </div>
      {!loading && !loadFailed && !kits.length && <p className={k.message}>Chưa có ảnh trong bộ kit. Tải ảnh lên để bắt đầu.</p>}
      <div className={k.grid}>{kits.map(renderCard)}</div>
      <CharacterKitLibrary key={styleId} characters={aiKits} loading={loading}
        failed={loadFailed} renderCard={renderCard} />
      {preview && <KitImagePreview src={preview.imageUrl} alt={preview.name} animation={preview.animation}
        onClose={() => setPreview(undefined)} />}
    </section>
  );
}
