import { useEffect, useId, useRef, useState } from "react";
import { Pencil, Upload } from "lucide-react";
import { listKits, renameKit, uploadKit, type KitImage } from "./characterKitApi";
import s from "./Studio.module.css";
import k from "./CharacterKitPanel.module.css";

const errorText = (error: unknown) => error instanceof Error ? error.message : "Không thể lưu bộ kit. Hãy thử lại.";

export default function CharacterKitPanel({ styleId, styleName }: { styleId: string; styleName: string }) {
  const headingId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const mutation = useRef(false);
  const [kits, setKits] = useState<KitImage[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [editingKit, setEditingKit] = useState<string>();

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

  async function uploadFiles(files: File[]) {
    if (!files.length || mutation.current) return;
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

  return (
    <section className={k.panel} aria-labelledby={headingId} aria-busy={loading || busy}>
      <div className={s.headingLeft}>
        <span className={s.stepNumber}>2b</span>
        <div>
          <h3 id={headingId}>Bộ kit nhân vật &amp; đồ vật</h3>
          <p>Bộ ảnh riêng của phong cách {styleName}. Tải ảnh lên để lưu vào bộ kit này.</p>
        </div>
      </div>
      <div className={k.filters} role="group" aria-label="Lọc bộ kit">
        <button type="button" aria-pressed="true" className={`${s.categoryButton} ${s.activeCategory}`}>Tất cả</button>
      </div>
      {loading && <p className={k.message} role="status">Đang tải bộ kit…</p>}
      {error && <p className={`${k.message} ${k.error}`} role="alert">{error}</p>}
      {loadFailed && <button type="button" className={s.categoryButton} onClick={() => setRetry(value => value + 1)}>Tải lại bộ kit</button>}
      {!loading && !loadFailed && !kits.length && <p className={k.message}>Chưa có ảnh trong bộ kit của phong cách này.</p>}
      <input ref={fileInput} className={k.fileInput} type="file" multiple
        accept=".png,.jpg,.jpeg,.svg,.webp,image/png,image/jpeg,image/svg+xml,image/webp"
        aria-label="Chọn ảnh cho bộ kit" disabled={loading || busy || loadFailed || !styleId}
        onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          void uploadFiles(files);
        }} />
      <div className={k.grid}>
        {kits.map(kit => (
          <article key={kit.id} className={k.card} aria-label={kit.name}>
            <div className={k.preview}>
              <img src={kit.imageUrl} alt={kit.name} loading="lazy" />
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
        <button type="button" className={k.createCard} disabled={loading || busy || loadFailed || !styleId}
          onClick={() => fileInput.current?.click()}>
          <Upload size={22} strokeWidth={1.7} aria-hidden="true" />
          <span>{busy ? "Đang lưu…" : "Tải ảnh lên"}</span>
          <p>PNG, JPG, SVG, WEBP<br />Chọn nhiều ảnh · Tối đa 5 MB/ảnh</p>
        </button>
      </div>
      {status && <p className={k.message} role="status">{status}</p>}
    </section>
  );
}
