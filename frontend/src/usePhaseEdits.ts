import { useEffect, useRef } from "react";
import { api, ApiError } from "./services";
import { useStudio } from "./store";
import { type PipelineUsage, type PreviewSnapshot, type ProjectDraft } from "./types";
import { previewMatchesSource } from "./previewState";

interface SavedPhaseEdit {
  id: string;
  projectId: string;
  snapshotIds: string[];
  snapshot: PreviewSnapshot;
  status: "idle" | "queued" | "running" | "succeeded" | "failed";
  tokenUsage: PipelineUsage;
}

/** Reconnect saved preview edits, including jobs accepted before phase editing was retired. */
export function useSavedPhaseEdits(project: ProjectDraft) {
  const { dispatch } = useStudio();
  const projectRef = useRef(project);
  projectRef.current = project;
  const sessionId = project.phaseEditSessionId ?? project.snapshot?.editSessionId;

  useEffect(() => {
    if (!sessionId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api<SavedPhaseEdit>(`/api/phase-edits/${sessionId}`);
        const current = projectRef.current;
        if (stopped || current.id !== value.projectId || current.pendingScriptRevision ||
            (current.scriptRevision && value.snapshot.scriptId !== current.scriptId)) return;
        const continuingEdit = value.snapshotIds.includes(current.snapshot?.id || "") &&
          (current.phaseEditSessionId === value.id || current.snapshot?.editSessionId === value.id);
        if ((!previewMatchesSource(current, value.snapshot) && !continuingEdit) ||
            (!value.snapshotIds.includes(current.snapshot?.id || "") && current.phaseEditSessionId !== value.id)) return;
        const busy = value.status === "queued" || value.status === "running";
        dispatch({ type: "patch", id: current.id, patch: {
          phaseEditSessionId: value.id, phaseEditBusy: busy, snapshot: value.snapshot,
          tokenUsage: { ...current.tokenUsage, ...value.tokenUsage },
        } });
        if (busy) timer = setTimeout(() => void poll(), 1500);
      } catch (reason) {
        if (stopped) return;
        if (reason instanceof ApiError && reason.status === 404) {
          dispatch({ type: "patch", id: project.id, patch: { phaseEditSessionId: undefined, phaseEditBusy: false } });
        } else if (!(reason instanceof ApiError) || reason.status >= 500) {
          timer = setTimeout(() => void poll(), 3000);
        }
      }
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [project.id, sessionId, dispatch]);
}
