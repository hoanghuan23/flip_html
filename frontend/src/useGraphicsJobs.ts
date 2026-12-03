import { useEffect, useRef, useState } from "react";
import { ApiError, confirmGraphicsJob, createGraphicsJob, getGraphicsJob } from "./services";
import { useStudio } from "./store";
import { signature, type GraphicsJob } from "./types";
import { renderEngineForStyle } from "./styleConfig";

const stages: Record<string, string> = {
  queued: "Đang chờ tạo đồ họa…",
  preparing: "Đang chuẩn bị kịch bản và phong cách…",
  narration: "Đang tạo thuyết minh",
  synchronizing: "Đang đồng bộ cảnh theo lời đọc…",
  images: "AI đang sinh hình ảnh",
  phases: "AI đang dựng animation",
  compiling: "Đang biên dịch đồ họa Motion Canvas…",
  checking: "Đang kiểm tra toàn bộ phase…",
  stills: "AI đang tạo PNG thành phần",
};

export function useGraphicsJobs(notify: (message: string, error?: boolean) => void) {
  const { state, dispatch } = useStudio();
  const current = state.projects.find((p) => p.id === state.activeId)!;
  const stateRef = useRef(state);
  stateRef.current = state;
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Record<string, GraphicsJob>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const scrollProject = useRef<string | undefined>(undefined);
  const pendingKey = JSON.stringify(state.projects.flatMap((p) => {
    const jobId = p.graphicsJobId || (p.graphicsPreviewId && !jobs[p.graphicsPreviewId] ? p.graphicsPreviewId : undefined);
    return jobId ? [{ projectId: p.id, jobId }] : [];
  }));
  const currentSignature = signature(current);
  useEffect(() => {
    setErrors((values) => ({ ...values, [current.id]: "" }));
  }, [current.id, currentSignature]);

  useEffect(() => {
    if (scrollProject.current === current.id && current.snapshot) {
      scrollProject.current = undefined;
      document.getElementById("xem-truoc")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [current.id, current.snapshot?.id]);

  useEffect(() => {
    const pending: { projectId: string; jobId: string }[] = JSON.parse(pendingKey);
    if (!pending.length) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await Promise.all(pending.map(async ({ projectId, jobId }) => {
        try {
          const job = await getGraphicsJob(jobId);
          if (stopped) return;
          const project = stateRef.current.projects.find((p) => p.id === projectId);
          if (!project || (project.graphicsJobId !== jobId && project.graphicsPreviewId !== jobId)) return;
          setJobs((values) => ({ ...values, [jobId]: job }));
          if (job.tokenUsage && job.sourceSignature === signature(project)) {
            dispatch({ type: "patch", id: projectId, patch: {
              tokenUsage: { script: project.tokenUsage?.script, ...job.tokenUsage },
            } });
          }
          setErrors((values) => ({ ...values, [projectId]: "" }));
          if (job.result?.phases.length && job.result.sourceSignature === signature(project) &&
              job.status !== "succeeded") {
            if (project.snapshot?.id !== job.result.id) scrollProject.current = projectId;
            dispatch({ type: "patch", id: projectId, patch: { snapshot: job.result } });
          }
          if (project.graphicsJobId !== jobId) {
            if (job.sourceSignature === signature(project)) {
              if (job.status === "queued" || job.status === "running") {
                dispatch({ type: "patch", id: projectId, patch: { graphicsJobId: jobId } });
              } else if (job.status === "succeeded" && job.result && project.snapshot?.id !== jobId) {
                dispatch({ type: "patch", id: projectId, patch: { snapshot: job.result } });
              }
            }
            return;
          }
          if (job.status === "succeeded" && job.result) {
            scrollProject.current = projectId;
            dispatch({ type: "patch", id: projectId, patch: {
              snapshot: job.result, graphicsJobId: undefined,
            } });
            if (stateRef.current.activeId === projectId) notify("Đã tạo xong toàn bộ animation. Bạn có thể xem ở mục 3.");
          } else if (job.status === "awaiting_confirmation") {
            dispatch({ type: "patch", id: projectId, patch: {
              graphicsJobId: undefined, graphicsPreviewId: jobId,
            } });
            if (stateRef.current.activeId === projectId) notify("Đã đủ PNG thành phần. Xem ảnh và xác nhận để tạo animation.");
          } else if (job.status === "failed") {
            const message = job.error || "Không thể tạo đồ họa. Hãy thử lại ở mục 2.";
            dispatch({ type: "patch", id: projectId, patch: { graphicsJobId: undefined } });
            setErrors((values) => ({ ...values, [projectId]: message }));
            if (stateRef.current.activeId === projectId) notify(message, true);
          }
        } catch (error) {
          if (stopped) return;
          const missing = error instanceof ApiError && error.status === 404;
          if (missing) dispatch({ type: "patch", id: projectId, patch: {
            graphicsJobId: undefined, graphicsPreviewId: undefined,
          } });
          setErrors((values) => ({ ...values, [projectId]: missing
            ? error.message
            : "Tạm mất kết nối. Đang tự kết nối lại để theo dõi đồ họa…" }));
        }
      }));
      if (!stopped) timer = setTimeout(() => void poll(), 1500);
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [pendingKey, dispatch, notify]);

  async function create() {
    const project = current;
    if (!project.scriptId || project.scriptJobId || project.graphicsJobId || starting.current.has(project.id)) return;
    starting.current.add(project.id);
    setStartingIds((ids) => [...ids, project.id]);
    setErrors((values) => ({ ...values, [project.id]: "" }));
    try {
      if (renderEngineForStyle(project.styleId) === "motion-canvas" && project.referenceImages?.length)
        throw new Error("Motion Canvas dựng toàn bộ bằng code. Hãy bỏ ảnh đính kèm trước khi tạo.");
      const job = ready && reviewJob ? await confirmGraphicsJob(reviewJob.id) : await createGraphicsJob(project);
      setJobs((values) => ({ ...values, [job.id]: job }));
      dispatch({ type: "patch", id: project.id, patch: { graphicsJobId: job.id, graphicsPreviewId: job.id,
        tokenUsage: { script: project.tokenUsage?.script, ...job.tokenUsage } } });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Không thể tạo đồ họa.";
      setErrors((values) => ({ ...values, [project.id]: message }));
      if (stateRef.current.activeId === project.id) notify(message, true);
    } finally {
      starting.current.delete(project.id);
      setStartingIds((ids) => ids.filter((id) => id !== project.id));
    }
  }

  const busy = !!current.graphicsJobId || startingIds.includes(current.id);
  const storedJob = jobs[current.graphicsJobId || current.graphicsPreviewId || ""];
  const reviewJob = storedJob?.sourceSignature === signature(current) ? storedJob : undefined;
  useEffect(() => {
    if (reviewJob?.tokenUsage && !current.scriptJobId) {
      dispatch({ type: "patch", id: current.id, patch: {
        tokenUsage: { script: current.tokenUsage?.script, ...reviewJob.tokenUsage },
      } });
    }
  }, [current.id, currentSignature, current.scriptJobId, reviewJob, dispatch]);
  const job = current.graphicsJobId ? storedJob : reviewJob;
  const ready = !!reviewJob && reviewJob.previews?.length === current.scenes.length &&
    reviewJob.previews.every((phase) => phase.complete && Array.isArray(phase.assets)) &&
    (reviewJob.status === "awaiting_confirmation" || (reviewJob.status === "failed" && !!reviewJob.confirmed));
  const progress = job && job.total > 0 ? ` · ${job.completed}/${job.total}` : "";
  const error = errors[current.id] || (job?.status === "failed" ? job.error : "");
  const status = error || (busy ? `${stages[job?.stage || "queued"] || "Đang xử lý…"}${progress}` :
    ready ? "Tất cả phase đã đủ PNG thành phần. Xác nhận để dựng animation từ các ảnh này." : "");
  return { busy, status, error: !!error, create, ready, reviewJob };
}
