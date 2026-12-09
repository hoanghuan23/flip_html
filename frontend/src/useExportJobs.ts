import { useEffect, useRef, useState } from "react";
import { ApiError, exportVideo, getRenderJob } from "./services";
import { useStudio } from "./store";
import { signature, type ExportConfig, type ProjectDraft, type RenderJob } from "./types";
import { styleRevision } from "./styleConfig";

const finished = (job?: RenderJob) => !!job && ["succeeded", "failed", "cancelled"].includes(job.status);

export function exportBlockReason(project: ProjectDraft): string | undefined {
  const snapshot = project.snapshot;
  if (!snapshot) return "Tạo video để có bản preview trước khi xuất.";
  if (project.phaseEditBusy) return "Chờ sửa phase hoàn tất trước khi xuất video.";
  if (snapshot.complete === false || !snapshot.phases.length || project.scriptJobId || project.graphicsJobId)
    return "Chờ bản preview hoàn tất trước khi xuất video.";
  if (snapshot.sourceSignature !== signature(project) ||
      (snapshot.styleRevision ?? 1) !== styleRevision(snapshot.styleId ?? project.styleId))
    return "Bấm “Tạo” ở mục 2 để cập nhật preview trước khi xuất.";
}

export function useExportJobs(pipelineBusy = false, pipelineJob?: RenderJob) {
  const { state, dispatch } = useStudio();
  const current = state.projects.find((p) => p.id === state.activeId)!;
  const stateRef = useRef(state);
  stateRef.current = state;
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Record<string, RenderJob>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const pendingKey = JSON.stringify(state.projects.flatMap(p =>
    [...new Set([p.jobId, p.lastSuccessfulExportId])].filter((id): id is string =>
      !!id && id !== pipelineJob?.id && !finished(jobs[id])).map(jobId => ({ projectId: p.id, jobId }))));

  useEffect(() => {
    const pending: { projectId: string; jobId: string }[] = JSON.parse(pendingKey);
    if (!pending.length) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await Promise.all(pending.map(async ({ projectId, jobId }) => {
        try {
          const job = await getRenderJob(jobId);
          const project = stateRef.current.projects.find((p) => p.id === projectId);
          if (stopped || !project || (project.jobId !== jobId && project.lastSuccessfulExportId !== jobId)) return;
          setJobs((values) => ({ ...values, [jobId]: job }));
          setErrors((values) => ({ ...values, [projectId]: "" }));
        } catch (error) {
          const project = stateRef.current.projects.find((p) => p.id === projectId);
          if (stopped || !project || (project.jobId !== jobId && project.lastSuccessfulExportId !== jobId)) return;
          if (error instanceof ApiError && error.status === 404) {
            dispatch({ type: "patch", id: projectId, patch: {
              ...(project.jobId === jobId ? {jobId: undefined} : {}),
              ...(project.lastSuccessfulExportId === jobId ? {lastSuccessfulExportId: undefined} : {}),
            } });
            setErrors((values) => ({ ...values, [projectId]: error.message }));
          } else {
            setErrors((values) => ({ ...values, [projectId]: "Tạm mất kết nối. Đang tự kết nối lại để theo dõi xuất video…" }));
          }
        }
      }));
      if (!stopped) timer = setTimeout(() => void poll(), 1500);
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [pendingKey, dispatch]);

  const currentJobId = current.jobId;
  const job = currentJobId === pipelineJob?.id ? pipelineJob : currentJobId ? jobs[currentJobId] : undefined;
  const busy = startingIds.includes(current.id) || (!!currentJobId && !finished(job));
  const lastSuccessful = job?.status === "succeeded" ? job :
    current.lastSuccessfulExportId === pipelineJob?.id ? pipelineJob : current.lastSuccessfulExportId ? jobs[current.lastSuccessfulExportId] : undefined;
  useEffect(() => {
    if (job?.status === "succeeded" && job.id !== current.lastSuccessfulExportId)
      dispatch({ type: "patch", id: current.id, patch: { lastSuccessfulExportId: job.id } });
  }, [current.id, current.lastSuccessfulExportId, job?.id, job?.status, dispatch]);

  async function create(config: ExportConfig) {
    const project = current;
    if (pipelineBusy || busy || starting.current.has(project.id) || !project.snapshot || exportBlockReason(project)) return false;
    starting.current.add(project.id);
    setStartingIds((ids) => [...ids, project.id]);
    setErrors((values) => ({ ...values, [project.id]: "" }));
    try {
      const result = await exportVideo(project.snapshot.id, config);
      setJobs((values) => ({ ...values, [result.id]: result }));
      dispatch({ type: "patch", id: project.id, patch: { jobId: result.id, lastExportConfig: config } });
      return true;
    } catch (error) {
      setErrors((values) => ({ ...values, [project.id]: error instanceof Error ? error.message : "Không thể xuất video. Hãy thử lại." }));
      return false;
    } finally {
      starting.current.delete(project.id);
      setStartingIds((ids) => ids.filter((id) => id !== project.id));
    }
  }

  return { job, lastSuccessful, busy, starting: startingIds.includes(current.id), error: errors[current.id], create };
}
