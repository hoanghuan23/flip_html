import { useState } from "react";
import { AlertCircle, CheckCircle2, Download, LoaderCircle } from "lucide-react";
import type { ProjectDraft, RenderJob } from "./types";
import s from "./Studio.module.css";

const stages: Record<string, string> = {
  queued: "Đang chờ xuất video…", preparing: "Đang chuẩn bị các cảnh…",
  checking: "Đang kiểm tra animation…", snapshotting: "Đang kiểm tra khung hình…",
  rendering: "Đang xuất MP4…", verifying: "Đang xác minh video…",
};

export interface ExportState { job?: RenderJob; busy: boolean; error?: string }

export default function ExportControls({ project, exporting }: {
  project: ProjectDraft;
  exporting: ExportState;
}) {
  const [videoError, setVideoError] = useState(false);
  const { job, busy, error } = exporting;
  const result = job?.status === "succeeded" ? job.result : null;
  return <>
    {busy && <div className={s.renderProgress} role="status" aria-live="polite">
      <span className={s.renderIcon}><LoaderCircle size={24} className={s.spin} /></span>
      <div className={s.renderText}><strong>{stages[job?.stage || "queued"] || "Đang theo dõi xuất video…"}
        {typeof job?.progress === "number" ? ` ${Math.round(job.progress)}%` : ""}</strong>
        <p>Video đang được xuất tự động. Bạn có thể chuyển dự án hoặc tải lại trang.</p>
        <progress className={s.renderBar} max={100} value={job?.progress ?? undefined} aria-label="Tiến độ xuất video" />
      </div>
    </div>}
    {(error || job?.status === "failed") && <div className={s.renderFailed} role="alert">
      <span className={s.renderIcon}><AlertCircle size={24} /></span>
      <div className={s.renderText}><strong>{busy ? "Đang kết nối lại" : "Chưa thể xuất video"}</strong>
        <p>{error || job?.error || "Không thể hoàn tất xuất video. Bấm Tạo để thử lại."}</p></div>
    </div>}
    {result && job && <div className={s.result}>
      <div className={s.resultHeading}>
        <CheckCircle2 className={s.resultIcon} size={25} />
        <div><h3>Video đã sẵn sàng</h3><p>{job.config.filename}</p></div>
      </div>
      {job.snapshotId !== project.snapshot?.id && <p className={s.resultNotice}>Video này được xuất từ bản preview trước của dự án.</p>}
      <video key={job.id} controls preload="metadata" src={result.videoUrl} aria-label="Video MP4 đã xuất"
        onError={() => setVideoError(true)} onLoadedMetadata={() => setVideoError(false)} />
      {videoError && <p className={s.resultNotice} role="alert">Không tải được video. Hãy thử tải MP4 hoặc bấm Tạo để tạo lại.</p>}
      <div className={s.resultFooter}>
        <span>{job.width} × {job.height} · {job.config.fps} FPS · {Number(job.duration.toFixed(2))}s · {(result.bytes / 1024 / 1024).toFixed(1)} MB</span>
        <a className={s.primary} href={result.downloadUrl} download={job.config.filename}><Download size={17} /> Tải MP4</a>
      </div>
    </div>}
  </>;
}
