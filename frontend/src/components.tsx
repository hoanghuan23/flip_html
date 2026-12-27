import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { X, CircleCheck, Plus, Sparkles, Square, Expand, ChevronUp, ChevronDown } from "lucide-react";
import { type StyleId, type CategoryId, type GraphicsJob, type Scene } from "./types";
import { StageUsage } from "./TokenUsage";
import { CharacterProgressPanel } from "./CharacterProgress";
import type { TokenUsage } from "./types";
import { getStyle } from "./styleCatalog";
import { categories, useStyleCatalog } from "./styleConfig";
import StyleStudio from "./StyleStudio";
import CharacterKitPanel from "./CharacterKitPanel";
import type { ReferenceImage } from "./referenceImages";
import { galleryImages } from "./phaseImages";
import s from "./Studio.module.css";

export function SectionHeading({
  number,
  title,
  subtitle,
  action,
}: {
  number?: number;
  title: string;
  subtitle: string;
  action?: ReactNode;
}) {
  const Heading = number === undefined ? "h3" : "h2";
  return (
    <div className={s.sectionHeading}>
      <div className={s.headingLeft}>
        {number !== undefined && (
          <span className={s.stepNumber}>
            {number.toString().padStart(2, "0")}
          </span>
        )}
        <div>
          <Heading>{title}</Heading>
          <p>{subtitle}</p>
        </div>
      </div>
      {action}
    </div>
  );
}
export function Modal({
  title,
  children,
  onClose,
  drawer = false,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  drawer?: boolean;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog
      .querySelector<HTMLInputElement>("input:not([type=file]),textarea,select")
      ?.focus();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={drawer ? s.drawer : `${s.modal} ${wide ? s.wideModal : ""}`}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          const r = e.currentTarget.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            onClose();
        }
      }}
      aria-label={title}
    >
      <div className={s.modalHead}>
        <h2>{title}</h2>
        <button className={s.iconButton} aria-label="Đóng" onClick={onClose}>
          <X size={20} />
        </button>
      </div>
      {children}
    </dialog>
  );
}

function ImageGallery({ scenes, job, imagePreviews, referenceImages }: {
  scenes: Scene[]; job?: GraphicsJob; imagePreviews?: GraphicsJob["previews"]; referenceImages: ReferenceImage[];
}) {
  const [expanded, setExpanded] = useState(true);
  const contentId = useId();
  const [openedUrl, setOpenedUrl] = useState<string>();
  const images = galleryImages(scenes, (imagePreviews ?? job?.previews)?.flatMap((phase) => phase.assets) ?? [], referenceImages);
  const opened = images.find((image) => image.url === openedUrl);
  const generating = job?.status === "running" && ["stills", "images"].includes(job.stage) && job.completed < job.total;
  const categories: Record<string, string> = {
    background: "Background", character: "Nhân vật", prop: "Đồ vật", object: "Đồ vật", effect: "Hiệu ứng",
    illustration: "Chú giải",
  };
  useEffect(() => setOpenedUrl(undefined), [job?.id, imagePreviews]);
  if (!images.length && !generating) return null;
  return <div className={s.imageGallery}>
    <div className={s.imageGalleryHeading}>
      <h3>Ảnh thành phần</h3>
      <div className={s.imageGalleryActions}>
        <span role="status">{images.length} ảnh</span>
        <button type="button" className={s.scriptToggle}
          aria-label={expanded ? "Thu gọn ảnh thành phần" : "Mở rộng ảnh thành phần"}
          title={expanded ? "Thu gọn ảnh thành phần" : "Mở rộng ảnh thành phần"}
          aria-expanded={expanded} aria-controls={contentId}
          onClick={() => setExpanded((value) => !value)}>
          {expanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
        </button>
      </div>
    </div>
    <div id={contentId} hidden={!expanded}>
      <div className={s.imageGalleryGrid}>
        {images.map((image) => {
          const label = image.pose === "default" ? image.name : `${image.name} · ${image.pose}`;
          return <button key={image.url} type="button" className={s.imageGalleryCard}
            onClick={() => setOpenedUrl(image.url)} aria-label={`Phóng to ${label}`}>
            <span className={`${s.imageGalleryThumbnail} ${image.transparent ? s.transparentImage : ""}`}>
              <img src={image.url} alt={label} loading="lazy" />
              <Expand size={16} className={s.imageGalleryExpand} aria-hidden="true" />
            </span>
            <span className={s.imageGalleryCaption}>
              <small>{categories[image.category] ?? "Thành phần"} · {image.uploaded ? "Ảnh tải lên" : "PNG"}</small>
              <strong>{image.name}</strong>
              {image.pose !== "default" && <span title={image.pose}>{image.pose}</span>}
            </span>
          </button>;
        })}
        {generating && <div className={s.imageGalleryPending}>
          <Sparkles size={22} className={s.spin} aria-hidden="true" />
          <span>Đang tạo ảnh…</span>
        </div>}
      </div>
    </div>
    {opened && expanded && <Modal wide title={opened.name} onClose={() => setOpenedUrl(undefined)}>
      {opened.pose !== "default" && <p>{opened.pose}</p>}
      <img className={`${s.imageGalleryFull} ${opened.transparent ? s.transparentImage : ""}`} src={opened.url} alt={opened.name} />
    </Modal>}
  </div>;
}

export function StylePicker({
  projectId,
  categoryId,
  onCategoryChange,
  value,
  onChange,
  onGenerate,
  busy,
  canGenerate,
  hasScript,
  status,
  statusError,
  scenes = [],
  graphicsJob,
  imagePreviews,
  referenceImages = [],
  usage,
  stopping = false,
  canRetry = false,
  locked = false,
}: {
  projectId: string;
  categoryId: CategoryId;
  onCategoryChange: (id: CategoryId) => void;
  value: StyleId;
  onChange: (id: StyleId) => void;
  onGenerate: () => void;
  busy: boolean;
  locked?: boolean;
  canGenerate: boolean;
  hasScript: boolean;
  status?: string;
  statusError?: boolean;
  scenes?: Scene[];
  graphicsJob?: GraphicsJob;
  imagePreviews?: GraphicsJob["previews"];
  referenceImages?: ReferenceImage[];
  usage?: TokenUsage;
  stopping?: boolean;
  canRetry?: boolean;
}) {
  const [studioOpen, setStudioOpen] = useState(false);
  const [editingStyleId, setEditingStyleId] = useState<string>();
  useStyleCatalog();
  const category = categories.find((p) => p.id === categoryId);
  const availableStyles = [...new Set(category?.allowedStyles ?? [])].map(getStyle);
  return (
    <section className={s.card} id="phong-cach">
      <SectionHeading
        number={2}
        title="Nhóm chủ đề & phong cách đồ họa"
        subtitle="Chọn phong cách đồ họa cho video của bạn."
      />
      <div className={s.categorySection}>
        <p className={s.fieldLabel} id="category-heading">
          Nhóm chủ đề
        </p>
        <div
          className={s.categoryList}
          role="group"
          aria-labelledby="category-heading"
        >
          {categories.map((item) => (
            <button
              key={item.id}
              className={`${s.categoryButton} ${item.id === categoryId ? s.activeCategory : ""}`}
              disabled={busy || locked}
              aria-pressed={item.id === categoryId}
              onClick={() => onCategoryChange(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
      <div className={s.styleLayout}>
        <div className={s.styleList}>
          {!availableStyles.length && (
            <p className={s.scriptStatus}>
              Chưa có cấu hình phong cách.
            </p>
          )}
          <div className={s.styleGrid} role="group" aria-label="Phong cách đồ họa">
            {availableStyles.map((style) => (
              <div key={style.id} className={s.styleCardGroup}><button
                key={style.id}
                type="button"
                className={`${s.styleCard} ${style.id === value ? s.selected : ""}`}
                disabled={busy || locked}
                aria-label={style.name}
                aria-pressed={style.id === value}
                onClick={() => onChange(style.id)}
              >
                {style.previewUrl && <img className={s.styleThumbnail} src={style.previewUrl} alt="" />}
                <span className={s.styleCardTitle}>
                  {style.name}
                  {style.id === value && <CircleCheck size={16} aria-hidden="true" />}
                </span>
                <span className={s.styleDescription}>{style.description}</span>
              </button>
              {style.user_created && <button type="button" className={s.styleEditButton} disabled={busy || locked}
                aria-label={`Chỉnh sửa phong cách ${style.name}`} onClick={() => { setEditingStyleId(style.id); setStudioOpen(true); }}>Chỉnh sửa</button>}
              </div>
            ))}
            <button type="button" className={s.createStyleCard} disabled={busy || locked}
              onClick={() => { setEditingStyleId(undefined); setStudioOpen(true); }} aria-haspopup="dialog">
              <Plus size={28} strokeWidth={1.7} aria-hidden="true" />
              <span>Tạo phong cách mới</span>
              <p>Trò chuyện với AI để thiết kế phong cách của riêng bạn</p>
            </button>
          </div>
        </div>
      </div>
      <CharacterKitPanel />
      {studioOpen && <StyleStudio projectId={projectId} categoryId={categoryId} sourceStyleId={editingStyleId}
        onClose={() => setStudioOpen(false)}
        onSave={(styleId) => { onChange(styleId); setStudioOpen(false); }} />}
      {hasScript && scenes.length > 0 && <ImageGallery scenes={scenes} job={graphicsJob}
        imagePreviews={imagePreviews} referenceImages={referenceImages} />}
      {!hasScript && <p className={s.scriptStatus}>Nhập nội dung ở mục 1, chọn phong cách và bấm Tạo để bắt đầu.</p>}
      {status && <p className={s.scriptStatus} role={statusError ? "alert" : "status"}>{status}</p>}
      {graphicsJob?.characterProgress && !stopping &&
        (graphicsJob.status === "running" || graphicsJob.status === "failed") &&
        graphicsJob.characterProgress.stage !== "done" &&
        <CharacterProgressPanel data={graphicsJob.characterProgress} />}
      <StageUsage label="Ảnh PNG thành phần" usage={usage} />
      <div className={`${s.sectionFooter} ${s.styleFooter}`}>
        <button
          className={s.primary}
          disabled={locked || stopping || (!busy && (!canGenerate || !(category?.allowedStyles ?? []).includes(value)))}
          onClick={onGenerate}
          aria-busy={busy}
          title={busy ? "Dừng tác vụ tạo video đang chạy" : undefined}
        >
          {busy ? <Square size={17} /> : <Sparkles size={17} />}
          {stopping ? "Đang dừng…" : busy ? "Dừng" : canRetry ? "Tạo lại" : "Tạo"}
        </button>
      </div>
    </section>
  );
}
export function timeLabel(seconds: number) {
  return `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60)
    .toString()
    .padStart(2, "0")}`;
}
export function errorText(error: unknown) {
  return error instanceof Error ? error.message : "Đã có lỗi. Hãy thử lại.";
}
