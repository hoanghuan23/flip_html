import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./services";
import { useStudio } from "./store";
import { type PipelineUsage, type PreviewSnapshot, type ProjectDraft, type RenderJob } from "./types";
import { previewMatchesSource } from "./previewState";

export interface PendingPhaseImage { filename: string; dataUrl: string; useAs: "reference" | "asset" }
export interface PhaseChatImage { id: string; filename: string; url: string; useAs: "reference" | "asset" }
export interface PhaseMessage { id: string; role: "user" | "assistant"; text: string; images: PhaseChatImage[]; time?: number }
export interface PhaseEditSession {
  id: string; projectId: string; rootSnapshotId: string; snapshotIds: string[];
  snapshot: PreviewSnapshot; revision: number; stage: string; error: string | null;
  status: "idle" | "queued" | "running" | "succeeded" | "failed";
  threads: Record<string, { messages: PhaseMessage[]; history: string[] }>;
  tokenUsage: PipelineUsage;
}
export interface PhaseEditing {
  session?: PhaseEditSession; busy: boolean; error: string; unavailable: string;
  send: (phaseId: string, text: string, images: PendingPhaseImage[], time: number) => Promise<boolean>;
  undo: (phaseId: string) => Promise<boolean>;
}
const active = (value?: PhaseEditSession) => value?.status === "queued" || value?.status === "running";

export function usePhaseEdits(project: ProjectDraft, successfulExport?: RenderJob): PhaseEditing {
  const { dispatch } = useStudio();
  const [session, setSession] = useState<PhaseEditSession>();
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const projectRef = useRef(project); projectRef.current = project;
  const sessionRef = useRef(session); sessionRef.current = session;
  const inFlight = useRef(false);
  const retry = useRef<{ key: string; requestId: string } | undefined>(undefined);

  function accept(value: PhaseEditSession) {
    const current = projectRef.current;
    if (current.pendingScriptRevision || (current.scriptRevision && value.snapshot.scriptId !== current.scriptId)) return;
    const previous = sessionRef.current;
    if (previous?.id === value.id && value.revision < previous.revision) return;
    const continuingEdit = value.snapshotIds.includes(current.snapshot?.id || "") &&
      (current.phaseEditSessionId === value.id || current.snapshot?.editSessionId === value.id);
    if (value.projectId !== current.id || (!previewMatchesSource(current, value.snapshot) && !continuingEdit) ||
        (!value.snapshotIds.includes(current.snapshot?.id || "") && current.phaseEditSessionId !== value.id)) return;
    setSession(value); sessionRef.current = value;
    setUnavailable("");
    dispatch({ type: "patch", id: current.id, patch: { phaseEditSessionId: value.id, phaseEditBusy: active(value),
      snapshot: value.snapshot, tokenUsage: { ...current.tokenUsage, ...value.tokenUsage } } });
  }

  const eligibleExport = successfulExport?.status === "succeeded" &&
    successfulExport.snapshotId === (project.snapshot?.rootSnapshotId ?? project.snapshot?.id);
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    setSession(undefined); sessionRef.current = undefined;
    setError(""); setUnavailable(""); retry.current = undefined;
    if (!project.snapshot || (!project.phaseEditSessionId && !eligibleExport)) return;
    async function open() {
      try {
        const value = project.phaseEditSessionId
          ? await api<PhaseEditSession>(`/api/phase-edits/${project.phaseEditSessionId}`)
          : await api<PhaseEditSession>("/api/phase-edits", { projectId: project.id, snapshotId: project.snapshot!.id });
        if (!stopped) accept(value);
      } catch (reason) {
        if (stopped) return;
        const message = reason instanceof Error ? reason.message : "Không mở được phiên sửa.";
        setUnavailable(message);
        if (project.phaseEditSessionId && reason instanceof ApiError && reason.status === 404)
          dispatch({ type: "patch", id: project.id, patch: { phaseEditSessionId: undefined, phaseEditBusy: false } });
        else if (!(reason instanceof ApiError) || reason.status >= 500)
          timer = setTimeout(() => void open(), 3000);
      }
    }
    void open();
    return () => { stopped = true; clearTimeout(timer); };
    // Snapshot changes inside this workspace must not reset the chat or pending request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, project.phaseEditSessionId, eligibleExport]);

  useEffect(() => {
    if (!session || !active(session)) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api<PhaseEditSession>(`/api/phase-edits/${session!.id}`);
        if (stopped) return;
        accept(value); setError("");
        if (active(value)) timer = setTimeout(() => void poll(), 1500);
      } catch (reason) {
        if (stopped) return;
        setError(reason instanceof Error ? reason.message : "Tạm mất kết nối. Đang thử lại…");
        timer = setTimeout(() => void poll(), 3000);
      }
    }
    timer = setTimeout(() => void poll(), 500);
    return () => { stopped = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.id, session?.status]);

  async function perform(phaseId: string, payload: object, undo = false) {
    const current = sessionRef.current;
    if (!current || inFlight.current || active(current)) return false;
    inFlight.current = true; setSubmitting(true); setError("");
    const key = JSON.stringify([current.id, phaseId, current.revision, undo, payload]);
    const requestId = retry.current?.key === key ? retry.current.requestId : crypto.randomUUID().replaceAll("-", "");
    retry.current = { key, requestId };
    try {
      const value = await api<PhaseEditSession>(`/api/phase-edits/${current.id}/phases/${encodeURIComponent(phaseId)}/${undo ? "undo" : "messages"}`,
        { ...payload, revision: current.revision, requestId });
      if (projectRef.current.id === current.projectId) accept(value);
      retry.current = undefined;
      return true;
    } catch (reason) {
      if (projectRef.current.id !== current.projectId) return false;
      setError(reason instanceof Error ? reason.message : "Không gửi được yêu cầu.");
      if (reason instanceof ApiError && reason.status === 409) {
        retry.current = undefined;
        try { accept(await api<PhaseEditSession>(`/api/phase-edits/${current.id}`)); } catch { /* Retain the last good preview. */ }
      }
      return false;
    } finally { inFlight.current = false; setSubmitting(false); }
  }
  return { session, busy: submitting || active(session) || !!project.phaseEditBusy,
    error: error || session?.error || "", unavailable,
    send: (phaseId, text, images, time) => perform(phaseId, { text, images, time }),
    undo: phaseId => perform(phaseId, {}, true) };
}
