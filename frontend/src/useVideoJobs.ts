import { useEffect, useRef, useState } from "react";
import { ApiError, createVideoJob, getVideoJob, scriptStages, uploadImage } from "./services";
import { useStudio } from "./store";
import type { ProjectDraft, VideoJob } from "./types";

const graphicsStages: Record<string, string> = {
  queued: "Đang chờ tạo đồ họa…", preparing: "Đang chuẩn bị đồ họa…",
  stills: "AI đang tạo ảnh…", images: "AI đang tạo ảnh…",
  awaiting_confirmation: "Đang chuyển sang dựng animation…",
  narration: "Đang tạo thuyết minh…", synchronizing: "Đang đồng bộ lời đọc…",
  phases: "AI đang dựng HTML animation…", checking: "Đang kiểm tra animation…",
};

export function useVideoJobs(notify: (message: string, error?: boolean) => void) {
  const { state, dispatch } = useStudio();
  const current = state.projects.find((p) => p.id === state.activeId)!;
  const stateRef = useRef(state);
  stateRef.current = state;
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Record<string, VideoJob>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const pendingKey = JSON.stringify(state.projects
    .filter((p) => p.videoJobId && !["succeeded", "failed"].includes(jobs[p.videoJobId]?.status))
    .map((p) => ({ projectId: p.id, jobId: p.videoJobId! })));

  useEffect(() => {
    const pending: { projectId: string; jobId: string }[] = JSON.parse(pendingKey);
    if (!pending.length) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await Promise.all(pending.map(async ({ projectId, jobId }) => {
        try {
          const job = await getVideoJob(jobId);
          const project = stateRef.current.projects.find((p) => p.id === projectId);
          if (cancelled || project?.videoJobId !== jobId) return;
          setJobs((values) => ({ ...values, [jobId]: job }));
          setErrors((values) => ({ ...values, [projectId]: "" }));
          const patch: Partial<ProjectDraft> = {};
          if (job.script?.status === "succeeded" && job.script.result) {
            const result = job.script.result;
            Object.assign(patch, { scriptId: job.script.id, scenes: result.scenes,
              scriptReview: { input_type: result.input_type, research: result.research, warnings: result.warnings },
              ...(project.title === "Dự án chưa đặt tên" ? { title: result.title } : {}),
            });
          }
          if (job.script?.tokenUsage || job.graphics?.tokenUsage) {
            patch.tokenUsage = { ...job.script?.tokenUsage, ...job.graphics?.tokenUsage };
          }
          if (job.graphics) patch.graphicsPreviewId = job.graphics.id;
          if (job.graphics?.result) patch.snapshot = job.graphics.result;
          if (job.export) patch.jobId = job.export.id;
          dispatch({ type: "patch", id: projectId, patch });
          if (stateRef.current.activeId === projectId) {
            if (job.status === "failed") notify(job.error || "Không thể hoàn tất video. Bấm Tạo để thử lại.", true);
            if (job.status === "succeeded") {
              notify("Video MP4 đã sẵn sàng.");
              document.getElementById("xem-truoc")?.scrollIntoView({ behavior: "smooth", block: "start" });
            }
          }
        } catch (error) {
          if (cancelled || stateRef.current.projects.find((p) => p.id === projectId)?.videoJobId !== jobId) return;
          if (error instanceof ApiError && error.status === 404) {
            dispatch({ type: "patch", id: projectId, patch: { videoJobId: undefined } });
          }
          setErrors((values) => ({ ...values, [projectId]: error instanceof ApiError && error.status === 404
            ? error.message : "Tạm mất kết nối. Đang tự kết nối lại để theo dõi video…" }));
        }
      }));
      if (!cancelled) timer = setTimeout(() => void poll(), 1500);
    }
    void poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [pendingKey, dispatch, notify]);

  const job = current.videoJobId ? jobs[current.videoJobId] : undefined;
  const busy = startingIds.includes(current.id) || (!!current.videoJobId && (!job || ["queued", "running"].includes(job.status)));
  const error = errors[current.id] || (job?.status === "failed" ? job.error : "");
  const graphics = job?.graphics;
  const progress = graphics?.total ? ` · ${graphics.completed}/${graphics.total}` : "";
  const status = error || (busy ? job?.stage === "graphics"
    ? `${graphicsStages[graphics?.stage || "queued"] || "Đang hoàn tất đồ họa…"}${progress}`
    : job?.stage === "export" ? "Đang xuất video MP4…"
    : scriptStages[job?.script?.stage || "queued"] || "Đang tạo kịch bản…"
    : job?.status === "succeeded" ? "Video MP4 đã sẵn sàng." : "");

  async function create() {
    const project = current;
    if (busy || !project.sourceContent.trim() || starting.current.has(project.id)) return;
    starting.current.add(project.id);
    setStartingIds((ids) => [...ids, project.id]);
    setErrors((values) => ({ ...values, [project.id]: "" }));
    try {
      const images = await Promise.all((project.referenceImages || []).map(async (image) =>
        image.serverId ? image : { ...image, serverId: (await uploadImage(project.id, image, image.dataUrl)).id }));
      dispatch({ type: "patch", id: project.id, patch: { referenceImages: images } });
      const result = await createVideoJob(project, images);
      setJobs((values) => { const next = { ...values }; delete next[result.id]; return next; });
      dispatch({ type: "patch", id: project.id, patch: {
        videoJobId: result.id, referenceImages: images, scriptId: undefined, scriptJobId: undefined,
        graphicsJobId: undefined, graphicsPreviewId: undefined, jobId: undefined,
        snapshot: undefined, scenes: [], scriptReview: undefined, tokenUsage: {}, messages: [],
      } });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Không thể bắt đầu tạo video.";
      setErrors((values) => ({ ...values, [project.id]: message }));
      if (stateRef.current.activeId === project.id) notify(message, true);
    } finally {
      starting.current.delete(project.id);
      setStartingIds((ids) => ids.filter((id) => id !== project.id));
    }
  }

  return { busy, status, error: !!error, create, graphics,
    exporting: { job: job?.export, busy: busy && job?.stage === "export", error: job?.stage === "export" ? error || undefined : undefined },
  };
}
