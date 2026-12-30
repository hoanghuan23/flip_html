import { useState, type ReactNode } from "react";
import { AlertCircle, CheckCircle2, Download, Film, LoaderCircle } from "lucide-react";
import type { ProjectDraft, RenderJob } from "./types";
import { previewNeedsUpdate } from "./previewState";
import s from "./Studio.module.css";

const stages: Record<string, string> = {
  queued: "Đang chờ xuất video…", preparing: "Đang chuẩn bị các cảnh…",
  checking: "Đang kiểm tra animation…", snapshotting: "Đang kiểm tra khung hình…",
  rendering: "Đang xuất MP4…", verifying: "Đang xác minh video…",
};

export interface ExportState { job?: RenderJob; lastSuccessful?: RenderJob; busy: boolean; error?: string }

export default function ExportControls({ project, exporting, onExport, disabledReason, beforeExportAction }: {
  project: ProjectDraft;
  exporting: ExportState;
  onExport?: () => void;
  disabledReason?: string;
  beforeExportAction?: ReactNode;
}) {
  const [videoError, setVideoError] = useState(false);
  const { job, busy, error } = exporting;
  const displayed = job?.status === "succeeded" ? job : exporting.lastSuccessful;
  const result = displayed?.status === "succeeded" ? displayed.result : null;
  const successful = displayed;
  const outdated = !!successful && (successful.snapshotId !== project.snapshot?.id || previewNeedsUpdate(project));
  return <>
    <div className={s.exportFooter}>
      <div><strong>Xuất video từ preview hiện tại</strong>
        <p>{disabledReason || "Xuất lại MP4 sau khi cập nhật preview."}</p></div>
      <div className={s.exportActions}>
        {beforeExportAction}
        <button type="button" className={s.primary} onClick={onExport}
          disabled={busy || !!disabledReason || !onExport} aria-busy={busy} title={disabledReason}>
          {busy ? <LoaderCircle size={17} className={s.spin} /> : <Film size={17} />}
          {busy ? "Đang xuất video…" : outdated ? "Xuất MP4 mới" : "Xuất video"}
        </button>
      </div>
    </div>
    {busy && <div className={s.renderProgress} role="status" aria-live="polite">
      <span className={s.renderIcon}><LoaderCircle size={24} className={s.spin} /></span>
      <div className={s.renderText}><strong>{stages[job?.stage || "queued"] || "Đang theo dõi xuất video…"}
        {typeof job?.progress === "number" ? ` ${Math.round(job.progress)}%` : ""}</strong>
        <p>Video đang được xuất. Bạn có thể chuyển dự án hoặc tải lại trang.</p>
        <progress className={s.renderBar} max={100} value={job?.progress ?? undefined} aria-label="Tiến độ xuất video" />
      </div>
    </div>}
    {(error || job?.status === "failed") && <div className={s.renderFailed} role="alert">
      <span className={s.renderIcon}><AlertCircle size={24} /></span>
      <div className={s.renderText}><strong>{busy ? "Đang kết nối lại" : "Chưa thể xuất video"}</strong>
        <p>{error || job?.error || "Không thể hoàn tất xuất video. Bấm Xuất video để thử lại."}</p></div>
    </div>}
    {result && successful && <div className={s.result}>
      <div className={s.resultHeading}>
        <CheckCircle2 className={s.resultIcon} size={25} />
        <div><h3>Video đã sẵn sàng</h3><p>{successful.config.filename}</p></div>
      </div>
      {outdated && <p className={s.resultNotice}>Có chỉnh sửa chưa xuất video. Video này được xuất từ bản preview trước của dự án. Bấm “Xuất MP4 mới” để xuất lại từ HTML đã sửa.</p>}
      <video key={successful.id} controls preload="metadata" src={result.videoUrl} aria-label="Video MP4 đã xuất"
        onError={() => setVideoError(true)} onLoadedMetadata={() => setVideoError(false)} />
      {videoError && <p className={s.resultNotice} role="alert">Không tải được video. Hãy thử tải MP4 hoặc bấm Xuất video để xuất lại.</p>}
      <div className={s.resultFooter}>
        <span>{successful.width} × {successful.height} · {successful.config.fps} FPS · {Number(successful.duration.toFixed(2))}s · {(result.bytes / 1024 / 1024).toFixed(1)} MB</span>
        <a className={s.primary} href={result.downloadUrl} download={successful.config.filename}><Download size={17} /> Tải MP4</a>
      </div>
    </div>}
  </>;
}
