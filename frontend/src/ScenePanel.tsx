import { useId, useState } from "react";
import { ChevronDown, ChevronUp, Clock3, Pencil, Sparkles } from "lucide-react";
import { Modal, SectionHeading } from "./components";
import { safeSourceUrl, usesRevisedScript, type ProjectDraft } from "./types";
import { isPhaseEditPreview, previewMatchesSource, previewNeedsUpdate } from "./previewState";
import s from "./Studio.module.css";

export default function ScenePanel({ project, selectedId, onSelect, locked = false, revisionBusy = false,
  revisionError, onRevise, onRebuild, onReloadLatest }: {
  project: ProjectDraft;
  selectedId: string;
  onSelect: (id: string) => void;
  locked?: boolean;
  revisionBusy?: boolean;
  revisionError?: string;
  onRevise?: (instruction: string) => void;
  onRebuild?: () => void;
  onReloadLatest?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [edit, setEdit] = useState(false);
  const [instruction, setInstruction] = useState("");
  const contentId = useId();
  const resolved = previewMatchesSource(project) || isPhaseEditPreview(project) ? project.snapshot : undefined;
  const durationOf = (id: string, fallback: number) => resolved?.phases.find(p => p.id === id)?.duration ?? fallback;
  const total = project.scenes.reduce((sum, scene) => sum + durationOf(scene.id, scene.duration), 0);
  const estimated = !resolved && project.scenes.some(scene => scene.voiceover || scene.duration_status === "estimated");
  const research = project.scriptReview?.research;
  const warnings = project.scriptReview?.warnings ?? [];
  const canEdit = !!project.scriptId && !!onRevise && !locked && !revisionBusy;
  const needsRebuild = !project.snapshot || previewNeedsUpdate(project);
  function openEdit() { setInstruction(""); setEdit(true); }
  return (
    <section className={s.embeddedScript} id="kich-ban">
      <SectionHeading
        title="Dựng kịch bản từ câu chuyện của bạn"
        subtitle="Đọc nội dung và hình ảnh dự kiến của từng cảnh."
        action={<div className={s.scriptHeadingActions}>
          {onRevise && <button type="button" className={s.secondarySmall} disabled={!canEdit}
            onClick={() => openEdit()}><Pencil size={14} /> Sửa đổi kịch bản</button>}
          <button
            type="button"
            className={s.scriptToggle}
            aria-label={expanded ? "Thu gọn kịch bản" : "Mở rộng kịch bản"}
            title={expanded ? "Thu gọn kịch bản" : "Mở rộng kịch bản"}
            aria-expanded={expanded}
            aria-controls={contentId}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
          </button>
        </div>}
      />
      <div id={contentId} hidden={!expanded}>
        <div className={s.demoNote}>
          <Sparkles size={15} />
          <span>{project.scriptId
            ? "Kịch bản đã được AI phân tích. Bảng dưới đây trích từ bản JSON chi tiết. "
            : "Đang xem kịch bản từ bản nháp đã lưu. "}
            {onRevise ? "AI sẽ dựa vào toàn bộ kịch bản để xác định các cảnh cần sửa và giữ diễn biến nhất quán." : "Phiên bản hiện tại chỉ hỗ trợ xem kịch bản."}
          </span>
        </div>
        {revisionBusy && <p className={s.scriptStatus} role="status">Đang sửa kịch bản… Bạn có thể chuyển dự án hoặc tải lại trang.</p>}
        {revisionError && <div className={s.warning} role="alert"><span>{revisionError}</span>
          {revisionError.includes("đã thay đổi") && onReloadLatest && <button type="button" className={s.secondarySmall}
            disabled={locked || revisionBusy} onClick={onReloadLatest}>Nạp kịch bản mới nhất</button>}
        </div>}
        {project.scriptRevision && <div className={s.scriptRevisionActions}>
          <span>{!usesRevisedScript(project) ? "Nội dung đầu vào đã thay đổi. Bấm Tạo để tạo từ nội dung mới."
            : needsRebuild ? "Kịch bản đã được sửa. Dựng lại video để áp dụng nội dung mới." : "Video đang dùng kịch bản đã sửa."}</span>
          {onRebuild && needsRebuild && usesRevisedScript(project) && <button type="button" className={s.secondarySmall} disabled={locked || revisionBusy}
            onClick={onRebuild}>Tạo video từ kịch bản đã sửa</button>}
        </div>}
        {(warnings.length > 0 || (research && research.status !== "not_required")) && (
          <details className={s.scriptReview}>
            <summary>Nguồn tham khảo và cảnh báo{warnings.length > 0 ? ` (${warnings.length})` : ""}</summary>
            {warnings.length > 0 && <ul>{warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
            {research?.status === "unverified" && <p>Nội dung chưa được kiểm chứng bằng nguồn web.</p>}
            {research?.status === "sources_reported" && <>
              <p>Nguồn do AI cung cấp, chưa được hệ thống xác minh độc lập.</p>
              <ul>{research.sources.map((source, index) => <li key={index}>
                {safeSourceUrl(source.url)
                  ? <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>
                  : <span>{source.title}</span>}
                <ul>{source.claims.map((claim, i) => <li key={i}>{claim}</li>)}</ul>
              </li>)}</ul>
            </>}
          </details>
        )}
        <div className={s.scriptLayout}>
          <div className={s.sceneList}>
            <div className={s.tableHeading}>
              <span>CẢNH</span><span>THUYẾT MINH &amp; HÌNH ẢNH</span><span>{estimated ? "ƯỚC TÍNH" : "GIÂY"}</span>
            </div>
            {project.scenes.map((scene, index) => (
              <div key={scene.id} className={`${s.sceneRow} ${selectedId === scene.id ? s.activeRow : ""}`}>
                <button className={s.sceneNumber}
                  aria-label={`Chọn cảnh ${index + 1}: ${scene.name}`}
                  aria-pressed={selectedId === scene.id}
                  onClick={() => onSelect(scene.id)}>
                  {String(index + 1).padStart(2, "0")}
                </button>
                <div className={s.sceneCopy}>
                  <strong>{scene.name}</strong>
                  <p>{scene.voiceover || scene.narration}</p>
                  <small>{scene.description}</small>
                  {!!scene.annotations?.length && <div className={s.sceneAnnotations}>
                    <span>Chú giải trên màn hình</span>
                    <ul>{scene.annotations.map((note, i) => <li key={i}>{note.text}</li>)}</ul>
                  </div>}
                </div>
                <span className={s.duration}>{Number(durationOf(scene.id, scene.duration).toFixed(2))}s</span>
              </div>
            ))}
            <div className={s.tableFooter}>
              <span><Clock3 size={14} /> {estimated ? "Ước tính " : ""}{Number(total.toFixed(2))} giây · {project.scenes.length} cảnh</span>
            </div>
          </div>
        </div>
      </div>
      {edit && <Modal title="Sửa đổi kịch bản" onClose={() => setEdit(false)}>
        <form className={s.scriptRevisionForm} onSubmit={event => {
          event.preventDefault();
          if (!canEdit || !instruction.trim()) return;
          onRevise?.(instruction.trim()); setEdit(false); setExpanded(true);
        }}>
          <label htmlFor={`${contentId}-instruction`}>Bạn muốn thay đổi điều gì?</label>
          <textarea id={`${contentId}-instruction`} autoFocus rows={5} maxLength={10000} required
            placeholder="Ví dụ: Cho nhân vật tỉnh dậy ở giữa video và tiếp tục làm việc đến hết câu chuyện."
            value={instruction} onChange={event => setInstruction(event.target.value)} />
          <p>AI sẽ xác định các cảnh cần sửa và đồng bộ diễn biến giữa các cảnh liên quan. Bản sửa sẽ cập nhật kịch bản trước. Video được dựng lại khi bạn bấm Tạo.</p>
          <button type="submit" className={s.primary} disabled={!canEdit || !instruction.trim()}>Áp dụng sửa đổi</button>
        </form>
      </Modal>}
    </section>
  );
}
