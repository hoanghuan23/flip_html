import { api } from "./services";

export type ChatMode = "script" | "html";

export interface ProjectChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  createdAt?: string;
  phaseIds?: string[];
  snapshotId?: string;
  pending?: boolean;
}

export interface ProjectOp {
  id: string;
  projectId: string;
  operationKind: ChatMode;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage?: string;
  error?: string | null;
  message?: string;
  reply?: { text?: string; phaseIds?: string[] } | null;
  snapshotId?: string | null;
  baseSnapshotId?: string | null;
  phaseIds?: string[];
  updatedAt?: string;
}

export interface Conversation {
  script: { messages: ProjectChatMessage[] };
  html: { messages: ProjectChatMessage[] };
}

export const emptyConversation = (): Conversation => ({ script: { messages: [] }, html: { messages: [] } });
export const isActiveOp = (op?: Pick<ProjectOp, "status"> | null) => !!op && (op.status === "queued" || op.status === "running");

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}`;

export const sendScriptEdit = (projectId: string, message: string) =>
  api<ProjectOp>(`${base(projectId)}/script-edits`, { message });
export const sendPhaseEdit = (projectId: string, message: string, currentPhaseId?: string) =>
  api<ProjectOp>(`${base(projectId)}/phase-edits`, { message, ...(currentPhaseId ? { currentPhaseId } : {}) });
export const getOp = (projectId: string, opId: string) =>
  api<ProjectOp>(`${base(projectId)}/ops/${encodeURIComponent(opId)}`);
export const cancelOp = (projectId: string, opId: string) =>
  api<ProjectOp>(`${base(projectId)}/ops/${encodeURIComponent(opId)}/cancel`, {});

const byTime = (a: ProjectChatMessage, b: ProjectChatMessage) => (a.createdAt || "").localeCompare(b.createdAt || "");
export async function getConversation(projectId: string): Promise<Conversation> {
  const data = await api<Partial<Conversation>>(`${base(projectId)}/conversation`);
  return {
    script: { messages: [...(data?.script?.messages ?? [])].sort(byTime) },
    html: { messages: [...(data?.html?.messages ?? [])].sort(byTime) },
  };
}
