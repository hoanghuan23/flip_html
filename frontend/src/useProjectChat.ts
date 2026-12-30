import { useCallback, useEffect, useRef, useState } from "react";
import { getProjectState, getVideoJob } from "./services";
import { useStudio } from "./store";
import type { ProjectDraft } from "./types";
import {
  cancelOp, emptyConversation, getConversation, getOp, isActiveOp, sendPhaseEdit, sendScriptEdit,
  type ChatMode, type Conversation, type ProjectChatMessage, type ProjectOp,
} from "./projectChatApi";

const stages: Record<string, string> = {
  queued: "Đang chờ AI nhận yêu cầu…",
  agent: "AI đang sửa…",
};

export interface ProjectChatState {
  mode: ChatMode;
  setMode: (mode: ChatMode) => void;
  messages: ProjectChatMessage[];
  busy: boolean;
  status: string;
  error: string;
  available: boolean;
  send: (message: string, currentPhaseId?: string) => Promise<void>;
  cancel: () => Promise<void>;
}

/** One natural-language chat per project; both modes resume the same Codex thread on the server. */
export function useProjectChat(project: ProjectDraft, notify: (text: string, error?: boolean) => void): ProjectChatState {
  const { dispatch } = useStudio();
  const [mode, setMode] = useState<ChatMode>("html");
  const [conversation, setConversation] = useState<Conversation>(emptyConversation);
  const [op, setOp] = useState<ProjectOp>();
  const [pending, setPending] = useState<ProjectChatMessage>();
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const projectRef = useRef(project);
  projectRef.current = project;
  const available = !!project.videoJobId && !!project.snapshot && project.snapshot.complete !== false &&
    project.snapshot.phases.length > 0;

  const reload = useCallback(async (projectId: string) => {
    const value = await getConversation(projectId);
    if (projectRef.current.id === projectId) setConversation(value);
  }, []);

  useEffect(() => {
    let cancelled = false;
    setConversation(emptyConversation()); setOp(undefined); setPending(undefined); setError("");
    if (!project.videoJobId) return;
    void reload(project.id).catch(() => undefined);
    getProjectState(project.id).then((state) => {
      const current = state.operation as ProjectOp | null | undefined;
      if (!cancelled && current && isActiveOp(current)) { setOp(current); setMode(current.operationKind); }
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [project.id, project.videoJobId, reload]);

  const finish = useCallback(async (done: ProjectOp) => {
    const current = projectRef.current;
    if (current.id !== done.projectId) return;
    setPending(undefined);
    await reload(done.projectId).catch(() => undefined);
    if (done.status === "failed") { setError(done.error || "AI chưa sửa được. Hãy thử diễn đạt lại yêu cầu."); return; }
    if (done.status === "cancelled") { notify("Đã dừng chỉnh sửa."); return; }
    if (done.status !== "succeeded" || !done.snapshotId || !current.videoJobId) return;
    const job = await getVideoJob(current.videoJobId);
    const snapshot = job.graphics?.result;
    if (!snapshot) return;
    const script = job.script?.status === "succeeded" ? job.script : undefined;
    dispatch({ type: "patch", id: done.projectId, guard: { videoJobId: current.videoJobId }, patch: {
      snapshot, graphicsPreviewId: job.graphics?.id,
      ...(script?.result ? { scriptId: script.id, scenes: script.result.scenes } : {}),
    } });
    notify(done.operationKind === "script" ? "AI đã cập nhật kịch bản và các phase liên quan." : "AI đã cập nhật HTML animation.");
  }, [dispatch, notify, reload]);

  const activeId = isActiveOp(op) ? op!.id : "";
  useEffect(() => {
    if (!activeId || !op) return;
    const { projectId } = op;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await getOp(projectId, activeId);
        if (cancelled) return;
        setOp(next); setError("");
        if (isActiveOp(next)) timer = setTimeout(() => void poll(), 1500);
        else await finish(next);
      } catch {
        if (cancelled) return;
        setError("Tạm mất kết nối. Đang tự kết nối lại…");
        timer = setTimeout(() => void poll(), 3000);
      }
    }
    timer = setTimeout(() => void poll(), 1000);
    return () => { cancelled = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, finish]);

  const busy = sending || isActiveOp(op);
  const send = useCallback(async (message: string, currentPhaseId?: string) => {
    const text = message.trim();
    const current = projectRef.current;
    if (!text || busy || !available) return;
    setSending(true); setError("");
    setPending({ id: `pending-${Date.now()}`, role: "user", text, pending: true, createdAt: new Date().toISOString() });
    try {
      const started = mode === "script" ? await sendScriptEdit(current.id, text)
        : await sendPhaseEdit(current.id, text, currentPhaseId);
      if (projectRef.current.id === current.id) setOp(started);
    } catch (e) {
      setPending(undefined);
      setError(e instanceof Error ? e.message : "Không gửi được yêu cầu.");
    } finally {
      setSending(false);
    }
  }, [available, busy, mode]);

  const cancel = useCallback(async () => {
    if (!op || !isActiveOp(op)) return;
    try { setOp(await cancelOp(op.projectId, op.id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Không dừng được chỉnh sửa."); }
  }, [op]);

  const thread = op && isActiveOp(op) ? op.operationKind : mode;
  const messages = [...conversation[thread].messages];
  if (pending) messages.push(pending);
  const status = busy ? stages[op?.stage || "queued"] || "AI đang sửa…" : "";
  return { mode: thread, setMode: (value) => { if (!busy) setMode(value); }, messages, busy, status, error, available, send, cancel };
}
