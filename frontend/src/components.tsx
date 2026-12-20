import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { X, CircleCheck, Plus, Sparkles, Square, Image as ImageIcon, Expand, ChevronUp, ChevronDown } from "lucide-react";
import { type StyleId, type CategoryId, type GraphicsJob, type Scene } from "./types";
import { StageUsage } from "./TokenUsage";
import type { TokenUsage } from "./types";
import { getStyle } from "./styleCatalog";
import { categories, useStyleCatalog } from "./styleConfig";
import StyleStudio from "./StyleStudio";
import CharacterKitPanel from "./CharacterKitPanel";
import type { ReferenceImage } from "./referenceImages";
import { phaseGalleryImages } from "./phaseImages";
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

function PhaseStillPreviews({ scenes, job, referenceImages }: {
  scenes: Scene[]; job?: GraphicsJob; referenceImages: ReferenceImage[];
}) {
  const [expanded, setExpanded] = useState(true);
  const contentId = useId();
  const [openedId, setOpenedId] = useState<string>();
  const previews = job?.previews ?? [];
  const galleries = scenes.map((scene) => {
    const preview = previews.find((phase) => phase.id === scene.id);
    return { ...scene, complete: preview?.complete,
      assets: phaseGalleryImages(scene, preview?.assets ?? [], referenceImages) };
  });
  const opened = galleries.flatMap((phase) => phase.assets.map((asset) => ({ phase, asset })))
    .find(({ phase, asset }) => JSON.stringify([phase.id, asset.id]) === openedId);
  const generating = job?.status === "running" && ["stills", "images"].includes(job.stage);
  const completed = previews.filter((phase) => phase.complete).length;
  const categories: Record<string, string> = {
    background: "Background", character: "Nhân vật", prop: "Đồ vật", object: "Đồ vật", effect: "Hiệu ứng",
    illustration: "Chú giải",
  };
  useEffect(() => setOpenedId(undefined), [job?.id]);
  if (!galleries.some(phase => phase.assets.length) && !(generating && job.total > 0)) return null;
  return <div className={s.phaseStills}>
    <div className={s.phaseStillsHeading}>
      <div>
        <h3>Ảnh PNG theo phase</h3>
        <p>Ảnh sẽ tự hiển thị ngay khi tạo xong. Bấm vào ảnh để xem kích thước lớn.</p>
      </div>
      <div className={s.phaseStillsActions}>
        <span role="status">{completed}/{scenes.length} phase đủ ảnh</span>
        <button type="button" className={s.scriptToggle}
          aria-label={expanded ? "Thu gọn ảnh PNG theo phase" : "Mở rộng ảnh PNG theo phase"}
          title={expanded ? "Thu gọn ảnh PNG theo phase" : "Mở rộng ảnh PNG theo phase"}
          aria-expanded={expanded} aria-controls={contentId}
          onClick={() => setExpanded((value) => !value)}>
          {expanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
        </button>
      </div>
    </div>
    <div id={contentId} hidden={!expanded}>
      <div className={s.phaseAssetGroups} aria-label="Ảnh PNG thành phần theo phase">
        {galleries.map((phase, index) => <section key={phase.id} className={s.phaseAssetGroup} aria-label={`Phase ${index + 1}: ${phase.name}`}>
          <div className={s.phaseAssetHeading}>
            <h4><strong>Phase {index + 1}</strong> · {phase.name}</h4>
            <span>{phase.complete ? (phase.assets.length ? "Đủ ảnh" : "Không có ảnh PNG") : generating ? "Đang tạo ảnh…" : "Chưa đủ ảnh"}</span>
          </div>
          <div className={s.phaseStillsGrid}>
            {phase.assets.map((asset) => <button key={asset.id} type="button" className={s.phaseStillCard}
              onClick={() => setOpenedId(JSON.stringify([phase.id, asset.id]))}
              aria-label={`Phóng to ${asset.name}${asset.pose === "default" ? "" : ` · ${asset.pose}`} · Phase ${index + 1}`}>
              <span className={`${s.phaseStillImage} ${asset.transparent ? s.transparentImage : ""}`}>
                <img src={asset.url} alt={`${asset.name}${asset.pose === "default" ? "" : ` · ${asset.pose}`}`} loading="lazy" />
                <Expand size={16} className={s.phaseStillExpand} />
              </span>
              <span className={s.phaseStillCaption}>
                <small>{categories[asset.category] ?? "Thành phần"} · {asset.uploaded ? "Ảnh tải lên" : "PNG"}</small>
                <strong>{asset.name}</strong>
                {asset.pose !== "default" && <span title={asset.pose}>{asset.pose}</span>}
              </span>
            </button>)}
            {!phase.complete && <div className={s.phaseAssetPending}>
              {generating ? <Sparkles size={22} className={s.spin} /> : <ImageIcon size={22} />}
              <span>{generating ? "Các PNG sẽ xuất hiện khi tạo xong" : "Chưa có đủ ảnh PNG thành phần"}</span>
            </div>}
          </div>
        </section>)}
      </div>
      {opened && <Modal wide title={`Phase ${scenes.findIndex((scene) => scene.id === opened.phase.id) + 1} · ${opened.asset.name}`} onClose={() => setOpenedId(undefined)}>
        {opened.asset.pose !== "default" && <p>{opened.asset.pose}</p>}
        <img className={`${s.phaseStillFull} ${opened.asset.transparent ? s.transparentImage : ""}`} src={opened.asset.url} alt={opened.asset.name} />
      </Modal>}
    </div>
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
  referenceImages = [],
  usage,
  stopping = false,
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
  referenceImages?: ReferenceImage[];
  usage?: TokenUsage;
  stopping?: boolean;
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
      {hasScript && scenes.length > 0 && <PhaseStillPreviews scenes={scenes} job={graphicsJob} referenceImages={referenceImages} />}
      {!hasScript && <p className={s.scriptStatus}>Nhập nội dung ở mục 1, chọn phong cách và bấm Tạo để bắt đầu.</p>}
      {status && <p className={s.scriptStatus} role={statusError ? "alert" : "status"}>{status}</p>}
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
          {stopping ? "Đang dừng…" : busy ? "Dừng" : "Tạo"}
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
