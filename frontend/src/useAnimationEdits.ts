import { useEffect, useRef, useState } from "react";
import { api, ApiError, getProjectState, uploadImage } from "./services";
import type { ReferenceImage } from "./referenceImages";
import { previewNeedsUpdate } from "./previewState";
import { useStudio } from "./store";
import { scriptSourceSignature, type AnimationEditJob, type ProjectDraft, type ProjectState } from "./types";

const stages: Record<string, string> = {
  queued: "Đang chờ chỉnh sửa animation…", analyzing: "Đang phân tích kịch bản và animation…",
  images: "Đang cập nhật ảnh thành phần…", narration: "Đang cập nhật lời đọc…",
  compiling: "Đang dựng các đoạn cần sửa…", checking: "Đang kiểm tra animation…", saving: "Đang lưu bản chỉnh sửa…",
};

const active = (edit?: AnimationEditJob | null) => edit?.status === "queued" || edit?.status === "running";

export function animationEditPatch(project: ProjectDraft, value: ProjectState): Partial<ProjectDraft> | undefined {
  const { animationEdit: job, preview, script } = value;
  if (value.projectId !== project.id || job?.status !== "succeeded" || !preview || !script?.result ||
      !script.baseScriptId || !project.snapshot || project.snapshot.id !== job.baseSnapshotId ||
      job.resultSnapshotId !== preview.id || preview.scriptId !== script.id || project.pendingScriptRevision ||
      project.scriptId !== script.baseScriptId || previewNeedsUpdate(project)) return;
  const result = script.result;
  return {
    snapshot: preview, scriptId: script.id, scenes: result.scenes,
    ...(preview.scriptTitleChanged ? { title: result.title } : {}),
    scriptReview: { input_type: result.input_type, research: result.research, warnings: result.warnings },
    scriptRevision: { parentId: script.baseScriptId, sourceSignature: scriptSourceSignature(project) },
    videoJobId: undefined, graphicsJobId: undefined, graphicsPreviewId: undefined, scriptJobId: undefined,
    phaseEditSessionId: undefined, phaseEditBusy: false, jobId: undefined,
    lastSuccessfulExportId: value.lastSuccessfulExport?.id ?? project.lastSuccessfulExportId,
    tokenUsage: { ...project.tokenUsage, ...preview.tokenUsage },
  };
}

export function useAnimationEdits(project: ProjectDraft) {
  const { dispatch } = useStudio();
  const current = useRef(project);
  current.current = project;
  const uploads = useRef(new Map<string, string>());
  const submitting = useRef(new Set<string>());
  const [pending, setPending] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Record<string, AnimationEditJob | null>>({});
  const [refresh, setRefresh] = useState(0);
  const snapshotId = project.snapshot?.id;
  const projectId = project.id;

  useEffect(() => {
    if (!snapshotId) return;
    let disposed = false;
    let polling = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      if (disposed || polling) return;
      polling = true;
      clearTimeout(timer);
      try {
        const value = await getProjectState(projectId);
        if (disposed || current.current.id !== projectId || value.projectId !== projectId) return;
        const job = value.animationEdit;
        setJobs((values) => ({ ...values, [projectId]: job ?? null }));
        const patch = animationEditPatch(current.current, value);
        if (patch && job) dispatch({ type: "patch", id: projectId, guard: { snapshotId: job.baseSnapshotId }, patch });
        if (active(job)) timer = setTimeout(() => void poll(), 1500);
      } catch (error) {
        if (!disposed && (!(error instanceof ApiError) || error.status >= 500)) {
          timer = setTimeout(() => void poll(), 3000);
        }
      } finally {
        polling = false;
      }
    }
    const onFocus = () => void poll();
    window.addEventListener("focus", onFocus);
    void poll();
    return () => { disposed = true; clearTimeout(timer); window.removeEventListener("focus", onFocus); };
  }, [projectId, snapshotId, refresh, dispatch]);

  const latest = jobs[projectId];
  const job = latest && (latest.baseSnapshotId === snapshotId || latest.resultSnapshotId === snapshotId) ? latest : undefined;
  const busy = pending.includes(projectId) || active(job);

  async function send(instruction: string, images: ReferenceImage[], requestId: string) {
    if (!snapshotId || busy || submitting.current.has(projectId)) return;
    submitting.current.add(projectId);
    setPending((ids) => [...ids, projectId]);
    try {
      const referenceImageIds = await Promise.all(images.map(async (image, index) => {
        const key = `${projectId}:${image.id}:${index}`;
        const saved = uploads.current.get(key);
        if (saved) return saved;
        const result = await uploadImage(projectId, { ...image, kind: "reference", number: index + 1 }, image.dataUrl);
        uploads.current.set(key, result.id);
        return result.id;
      }));
      const result = await api<AnimationEditJob>("/api/animation-edits", {
        projectId, baseSnapshotId: snapshotId, requestId, instruction: instruction.trim(), referenceImageIds,
      });
      setJobs((values) => ({ ...values, [projectId]: result }));
    } finally {
      submitting.current.delete(projectId);
      setPending((ids) => ids.filter((id) => id !== projectId));
      setRefresh((value) => value + 1);
    }
  }

  const status = pending.includes(projectId) ? "Đang gửi yêu cầu chỉnh sửa…" :
    active(job) ? stages[job!.stage] ?? "Đang chỉnh sửa animation…" : job?.error || job?.message;
  return { busy, status, job, send };
}
