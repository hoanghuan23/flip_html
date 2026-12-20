import { useEffect, useRef, useState } from "react";
import { Pencil, Plus, X } from "lucide-react";
import { Modal, errorText } from "./components";
import { readReferenceImage, type ReferenceImage } from "./referenceImages";
import type { useAnimationEdits } from "./useAnimationEdits";
import s from "./Studio.module.css";

export default function AnimationEditControl({ edit, disabled }: {
  edit: ReturnType<typeof useAnimationEdits>;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [images, setImages] = useState<ReferenceImage[]>([]);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const files = useRef<HTMLInputElement>(null);
  const requestId = useRef<string>("");
  const resultId = edit.job?.resultSnapshotId;

  useEffect(() => {
    if (!resultId) return;
    setOpen(false);
    setInstruction("");
    setImages([]);
    setError("");
    requestId.current = "";
  }, [resultId]);

  async function addFiles(list: FileList) {
    const selected = Array.from(list);
    if (images.length + selected.length > 4) {
      setError("Bạn có thể đính kèm tối đa 4 ảnh tham chiếu.");
      return;
    }
    setReading(true);
    setError("");
    try {
      const incoming = await Promise.all(selected.map(readReferenceImage));
      requestId.current = "";
      setImages((saved) => [...saved, ...incoming]);
    } catch (error) {
      setError(errorText(error));
    } finally {
      setReading(false);
    }
  }

  async function submit() {
    if (!instruction.trim() || edit.busy || reading || disabled) return;
    setError("");
    if (!requestId.current || edit.job?.status === "failed" || (edit.job?.status === "succeeded" && !edit.job.resultSnapshotId)) {
      requestId.current = crypto.randomUUID();
    }
    try {
      await edit.send(instruction, images, requestId.current);
      setOpen(false);
    } catch (error) {
      setError(errorText(error));
    }
  }

  return <>
    <button type="button" className={s.secondary} disabled={disabled || edit.busy}
      aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <Pencil size={16} /> Chỉnh sửa animation
    </button>
    {edit.status && <p className={s.scriptStatus} role={edit.job?.error ? "alert" : "status"}>{edit.status}</p>}
    {open && <Modal title="Chỉnh sửa animation" onClose={() => setOpen(false)}>
      <form className={s.animationEditForm} onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <label className={s.fieldLabel} htmlFor="animation-edit-instruction">Bạn muốn thay đổi gì?</label>
        <textarea id="animation-edit-instruction" maxLength={6000} rows={5} value={instruction}
          placeholder="Ví dụ thay chiếc ô tô trong video theo ảnh mẫu…" disabled={edit.busy}
          onChange={(event) => { requestId.current = ""; setInstruction(event.target.value); }} />
        {images.length > 0 && <div className={s.animationEditImages}>
          {images.map((image) => <figure className={s.referenceThumbnail} key={image.id}>
            <img src={image.dataUrl} alt={image.name} />
            <figcaption>{image.name}</figcaption>
            <button type="button" disabled={edit.busy || reading} aria-label={`Bỏ ảnh ${image.name}`}
              onClick={() => { requestId.current = ""; setImages((saved) => saved.filter((row) => row.id !== image.id)); }}>
              <X size={14} />
            </button>
          </figure>)}
        </div>}
        <input ref={files} type="file" hidden multiple accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
          onChange={(event) => { if (event.target.files?.length) void addFiles(event.target.files); event.target.value = ""; }} />
        <div className={s.animationEditActions}>
          <button type="button" className={s.secondary} disabled={edit.busy || reading || images.length >= 4}
            onClick={() => files.current?.click()}><Plus size={16} /> {reading ? "Đang đọc ảnh…" : "Thêm ảnh tham chiếu"}</button>
          <button className={s.primary} disabled={disabled || edit.busy || reading || !instruction.trim()}>Gửi yêu cầu</button>
        </div>
        {error && <p className={s.scriptStatus} role="alert">{error}</p>}
      </form>
    </Modal>}
  </>;
}
