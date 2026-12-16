import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./services";
import { useStudio } from "./store";
import { scriptSourceSignature, type ProjectDraft, type ScriptJob, type ScriptRevisionRequest } from "./types";

export function revisionResult(project: ProjectDraft, job: ScriptJob): Partial<ProjectDraft> | undefined {
  const pending = project.pendingScriptRevision;
  if (!pending || job.projectId !== project.id || job.baseScriptId !== pending.baseScriptId ||
      project.scriptId !== pending.baseScriptId || scriptSourceSignature(project) !== pending.sourceSignature ||
      job.status !== "succeeded" || !job.result || typeof job.result.sourceContent !== "string") return;
  const result = job.result;
  const sourceContent = result.sourceContent!;
  return { scriptId: job.id, sourceContent, scenes: result.scenes,
    scriptReview: { input_type: result.input_type, research: result.research, warnings: result.warnings },
    scriptRevision: { parentId: job.baseScriptId, sourceSignature: scriptSourceSignature({ ...project, sourceContent }) },
    pendingScriptRevision: undefined, videoJobId: undefined, scriptJobId: undefined, graphicsJobId: undefined,
    graphicsPreviewId: undefined, phaseEditSessionId: undefined, phaseEditBusy: false,
    tokenUsage: { ...project.tokenUsage, ...job.tokenUsage },
  };
}

export function useScriptRevisions(notify: (text: string, error?: boolean) => void) {
  const { state, dispatch } = useStudio();
  const stateRef = useRef(state); stateRef.current = state;
  const [errors, setErrors] = useState<Record<string, string>>({});
  const submitting = useRef(new Set<string>());
  const pendingKey = JSON.stringify(state.projects.filter(p => p.pendingScriptRevision)
    .map(p => ({ id: p.id, pending: p.pendingScriptRevision! })));
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const entries: { id: string; pending: NonNullable<ProjectDraft["pendingScriptRevision"]> }[] = JSON.parse(pendingKey);
    if (!entries.length) return;
    async function poll() {
      await Promise.all(entries.map(async ({ id, pending }) => {
        const guard = { scriptId: pending.baseScriptId, requestId: pending.requestId, sourceSignature: pending.sourceSignature };
        const fail = (message: string) => {
          dispatch({ type: "patch", id, guard: { requestId: pending.requestId }, patch: { pendingScriptRevision: undefined } });
          setErrors(values => ({ ...values, [id]: message }));
          if (stateRef.current.activeId === id) notify(message, true);
        };
        try {
          const { jobId, sourceSignature: _signature, ...request } = pending;
          const job = jobId ? await api<ScriptJob>(`/api/scripts/${jobId}`)
            : await api<ScriptJob>("/api/script-revisions", request);
          if (stopped) return;
          const project = stateRef.current.projects.find(p => p.id === id);
          if (!project || project.pendingScriptRevision?.requestId !== pending.requestId) return;
          if (project.scriptId !== pending.baseScriptId || scriptSourceSignature(project) !== pending.sourceSignature) {
            fail("Nội dung đã thay đổi trong lúc sửa. Kết quả sửa chưa được áp dụng."); return;
          }
          setErrors(values => ({ ...values, [id]: "" }));
          if (job.status === "succeeded") {
            const patch = revisionResult(project, job);
            if (!patch) { fail("Bản sửa không có dữ liệu hợp lệ. Hãy thử lại."); return; }
            dispatch({ type: "patch", id, guard, patch });
            if (stateRef.current.activeId === id) notify("Đã cập nhật kịch bản. Bấm “Tạo video từ kịch bản đã sửa” để dựng lại.");
          } else if (["failed", "rejected", "cancelled"].includes(job.status)) {
            fail(job.error || "Không thể sửa kịch bản. Bản hiện tại được giữ nguyên.");
          } else if (!jobId) {
            dispatch({ type: "patch", id, guard, patch: { pendingScriptRevision: { ...pending, jobId: job.id } } });
          }
        } catch (reason) {
          if (stopped) return;
          if (reason instanceof ApiError && reason.status < 500) fail(reason.message);
          else setErrors(values => ({ ...values, [id]: "Tạm mất kết nối. Đang kết nối lại để theo dõi sửa kịch bản…" }));
        }
      }));
      if (!stopped) timer = setTimeout(() => void poll(), 1500);
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [pendingKey, dispatch, notify]);

  function send(instruction: string, sceneId?: string, operation: "edit" | "undo" = "edit") {
    const project = stateRef.current.projects.find(p => p.id === stateRef.current.activeId)!;
    if (!project.scriptId || project.pendingScriptRevision || submitting.current.has(project.id)) return;
    submitting.current.add(project.id);
    const request: ScriptRevisionRequest = { projectId: project.id, baseScriptId: project.scriptId,
      requestId: crypto.randomUUID().replaceAll("-", ""), instruction, operation,
      scope: sceneId ? "scene" : "all", ...(sceneId ? { sceneId } : {}) };
    setErrors(values => ({ ...values, [project.id]: "" }));
    dispatch({ type: "patch", id: project.id, patch: {
      pendingScriptRevision: { ...request, sourceSignature: scriptSourceSignature(project) },
      videoJobId: undefined,
    } });
    submitting.current.delete(project.id);
  }
  async function reloadLatest() {
    const project = stateRef.current.projects.find(p => p.id === stateRef.current.activeId)!;
    if (project.pendingScriptRevision) return;
    try {
      const data = await api<{ projects: ProjectDraft[] }>("/api/projects");
      const latest = data.projects.find(p => p.id === project.id);
      if (!latest?.scriptId) throw new Error("Không tìm thấy kịch bản mới nhất trên máy chủ.");
      dispatch({ type: "patch", id: project.id, guard: { scriptId: project.scriptId,
        sourceSignature: scriptSourceSignature(project) }, patch: {
        scriptId: latest.scriptId, sourceContent: latest.sourceContent, scenes: latest.scenes,
        scriptReview: latest.scriptReview, scriptRevision: latest.scriptRevision,
        referenceImages: latest.referenceImages, pendingScriptRevision: latest.pendingScriptRevision,
        videoJobId: undefined, phaseEditSessionId: undefined, phaseEditBusy: false,
      } });
      setErrors(values => ({ ...values, [project.id]: "" }));
    } catch (reason) {
      if (stateRef.current.activeId === project.id) notify(reason instanceof Error ? reason.message : "Không tải được kịch bản.", true);
    }
  }
  const current = state.projects.find(p => p.id === state.activeId)!;
  return { busy: !!current.pendingScriptRevision, error: errors[current.id] || "",
    send, reloadLatest, undo: () => send("Hoàn tác lần sửa gần nhất", undefined, "undo") };
}
