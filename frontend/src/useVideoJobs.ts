import { useEffect, useRef, useState } from "react";
import { ApiError, cancelVideoJob, createVideoJob, getVideoJob, scriptStages, uploadImage } from "./services";
import { useStudio } from "./store";
import { restoreCategory } from "./styleConfig";
import { isPreviewSnapshot, usesRevisedScript, type ProjectDraft, type VideoJob } from "./types";
import { videoUsage } from "./videoUsage";
import { characterStatus } from "./CharacterProgress";

const graphicsStages: Record<string, string> = {
  queued: "Đang chờ tạo đồ họa…", preparing: "Đang chuẩn bị đồ họa…",
  stills: "AI đang tạo ảnh…", images: "AI đang tạo ảnh…",
  awaiting_confirmation: "Đang chuyển sang dựng animation…",
  narration: "Đang tạo thuyết minh…", synchronizing: "Đang đồng bộ lời đọc…",
  phases: "AI đang dựng HTML animation…", checking: "Đang kiểm tra animation…",
  compiling: "Đang biên dịch đồ họa…",
  repairing: "AI đang sửa lỗi animation của cảnh…",
  fallback: "Đang kiểm tra cảnh dự phòng để tiếp tục xuất video…",
};

export function useVideoJobs(notify: (message: string, error?: boolean) => void) {
  const { state, dispatch } = useStudio();
  const current = state.projects.find((p) => p.id === state.activeId)!;
  const stateRef = useRef(state);
  stateRef.current = state;
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<string[]>([]);
  const stopping = useRef(new Set<string>());
  const [stoppingIds, setStoppingIds] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Record<string, VideoJob>>({});
  const jobsRef = useRef(jobs);
  jobsRef.current = jobs;
  const [errors, setErrors] = useState<Record<string, string>>({});
  const pendingKey = JSON.stringify(state.projects
    .filter((p) => p.videoJobId && jobs[p.videoJobId]?.status !== "succeeded" && jobs[p.videoJobId]?.status !== "cancelled" &&
      (jobs[p.videoJobId]?.status !== "failed" || p.id === state.activeId))
    .map((p) => ({ projectId: p.id, jobId: p.videoJobId! })));

  useEffect(() => {
    const pending: { projectId: string; jobId: string }[] = JSON.parse(pendingKey);
    if (!pending.length) return;
    let cancelled = false;
    let polling = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      if (cancelled || polling) return;
      polling = true;
      const statuses = await Promise.all(pending.map(async ({ projectId, jobId }) => {
        try {
          const job = await getVideoJob(jobId);
          const project = stateRef.current.projects.find((p) => p.id === projectId);
          if (cancelled || project?.videoJobId !== jobId) return;
          const previousJob = jobsRef.current[jobId];
          // Polling can overlap a stop or a new attempt for the same job ID.
          if (previousJob?.status === "cancelled") return "cancelled";
          if (previousJob?.updatedAt && job.updatedAt && job.updatedAt < previousJob.updatedAt) return previousJob.status;
          const previousStatus = previousJob?.status;
          jobsRef.current = { ...jobsRef.current, [jobId]: job };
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
          const usage = videoUsage(project, job);
          if (usage) patch.tokenUsage = usage;
          if (job.graphics) patch.graphicsPreviewId = job.graphics.id;
          // assets-v1 jobs can carry an image-only result ({assets}) that is not a playable snapshot.
          if (isPreviewSnapshot(job.graphics?.result) && !project.phaseEditSessionId) patch.snapshot = job.graphics.result;
          // A manual export remains the latest result when this pipeline is polled again.
          if (job.export && (!project.jobId || project.jobId === job.export.id ||
              project.jobId === previousJob?.export?.id)) patch.jobId = job.export.id;
          dispatch({ type: "patch", id: projectId, guard: { videoJobId: jobId }, patch });
          if (stateRef.current.activeId === projectId && previousStatus !== job.status) {
            if (job.status === "failed") notify(job.error || "Không thể hoàn tất video. Bấm Tạo lại để tiếp tục.", true);
            if (job.status === "succeeded") {
              document.getElementById("xem-truoc")?.scrollIntoView({ behavior: "smooth", block: "start" });
            }
          }
          return job.status;
        } catch (error) {
          if (cancelled || stateRef.current.projects.find((p) => p.id === projectId)?.videoJobId !== jobId) return;
          if (error instanceof ApiError && error.status === 404) {
            dispatch({ type: "patch", id: projectId, patch: { videoJobId: undefined } });
          }
          setErrors((values) => ({ ...values, [projectId]: error instanceof ApiError && error.status === 404
            ? error.message : "Tạm mất kết nối. Đang tự kết nối lại để theo dõi video…" }));
        }
      }));
      polling = false;
      // A failed job may be resumed by the backend or a separate worker.
      // Recheck the open project quietly so a recovered MP4 appears in place.
      if (!cancelled) timer = setTimeout(() => void poll(), statuses.every(status => status === "failed") ? 10000 : 1500);
    }
    const refresh = () => {
      if (document.visibilityState === "hidden") return;
      clearTimeout(timer);
      void poll();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    void poll();
    return () => {
      cancelled = true; clearTimeout(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [pendingKey, dispatch, notify]);

  const job = current.videoJobId ? jobs[current.videoJobId] : undefined;
  const canRetry = job?.status === "failed" && job.styleId === current.styleId && restoreCategory(job.categoryId) === current.categoryId &&
    (!job.request || job.request.content === current.sourceContent);
  const queued = job?.status === "queued";
  const isStopping = stoppingIds.includes(current.id);
  const busy = isStopping || startingIds.includes(current.id) || (!!current.videoJobId && (!job || ["queued", "running"].includes(job.status)));
  const error = errors[current.id] || (job?.status === "failed" ? job.error : "");
  const graphics = job?.graphics;
  const progress = graphics?.total ? ` · ${graphics.completed}/${graphics.total}` : "";
  const status = isStopping ? "Đang dừng tạo video…" : error || (queued ? "Video đang xếp hàng, chưa bắt đầu tạo kịch bản…" : busy ? job?.stage === "graphics"
    ? characterStatus(graphics?.characterProgress) || `${graphicsStages[graphics?.stage || "queued"] || "Đang hoàn tất đồ họa…"}${progress}`
    : job?.stage === "export" ? "Đang xuất video MP4…"
    : scriptStages[job?.script?.stage || "queued"] || "Đang tạo kịch bản…"
    : job?.status === "cancelled" ? "Đã dừng tạo video. Bấm Tạo để bắt đầu lại." : "");

  function clearStopping(projectId: string) {
    stopping.current.delete(projectId);
    setStoppingIds((ids) => ids.filter((id) => id !== projectId));
  }

  async function stopJob(projectId: string, jobId: string) {
    const result = await cancelVideoJob(jobId);
    jobsRef.current = { ...jobsRef.current, [jobId]: result };
    setJobs((values) => ({ ...values, [jobId]: result }));
    setErrors((values) => ({ ...values, [projectId]: "" }));
    if (stateRef.current.activeId === projectId && result.status === "cancelled") notify("Đã dừng tạo video.");
  }

  async function cancel() {
    const project = current;
    if (stopping.current.has(project.id)) return;
    stopping.current.add(project.id);
    setStoppingIds((ids) => [...ids, project.id]);
    // Creation may still be uploading images or waiting for its POST response.
    // The create handler will stop before submission or cancel the returned ID.
    if (starting.current.has(project.id)) return;
    try {
      if (project.videoJobId) await stopJob(project.id, project.videoJobId);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Không thể dừng tạo video. Hãy thử lại.";
      setErrors((values) => ({ ...values, [project.id]: message }));
      if (stateRef.current.activeId === project.id) notify(message, true);
    } finally {
      clearStopping(project.id);
    }
  }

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
      if (stopping.current.has(project.id)) {
        if (stateRef.current.activeId === project.id) notify("Đã dừng tạo video.");
        return;
      }
      const result = await createVideoJob(project, images);
      const previousJob = jobsRef.current[project.videoJobId || ""];
      jobsRef.current = { ...jobsRef.current, [result.id]: result };
      const reuse = usesRevisedScript({ ...project, referenceImages: images });
      setJobs((values) => ({ ...values, [result.id]: result }));
      if (job?.id === result.id && job.status === "failed") {
        dispatch({ type: "patch", id: project.id, patch: { referenceImages: images } });
      } else dispatch({ type: "patch", id: project.id, patch: {
        videoJobId: result.id, referenceImages: images, scriptId: reuse ? project.scriptId : undefined, scriptJobId: undefined,
        scriptRevision: reuse ? project.scriptRevision : undefined,
        graphicsJobId: undefined, graphicsPreviewId: undefined, jobId: undefined,
        snapshot: reuse ? project.snapshot : undefined, scenes: reuse ? project.scenes : [], scriptReview: reuse ? project.scriptReview : undefined,
        phaseEditSessionId: undefined, phaseEditBusy: false,
        lastSuccessfulExportId: project.lastSuccessfulExportId || (previousJob?.export?.status === "succeeded"
          ? previousJob.export.id : undefined),
        tokenUsage: videoUsage({ ...project, videoJobId: result.id, tokenUsage: undefined, snapshot: undefined }, result) ?? {}, messages: [],
      } });
      if (stopping.current.has(project.id)) await stopJob(project.id, result.id);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Không thể bắt đầu tạo video.";
      setErrors((values) => ({ ...values, [project.id]: message }));
      if (stateRef.current.activeId === project.id) notify(message, true);
    } finally {
      starting.current.delete(project.id);
      setStartingIds((ids) => ids.filter((id) => id !== project.id));
      clearStopping(project.id);
    }
  }

  async function toggle() {
    if (stopping.current.has(current.id)) return;
    if (busy || starting.current.has(current.id)) await cancel();
    else await create();
  }

  return { busy, queued, stopping: isStopping, canRetry, status, error: !!error, create, toggle, graphics, tokenUsage: videoUsage(current, job),
    exporting: { job: job?.export, busy: busy && job?.stage === "export", error: job?.stage === "export" ? error || undefined : undefined },
  };
}
