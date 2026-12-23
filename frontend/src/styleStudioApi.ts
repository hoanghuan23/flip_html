import { api } from "./services";
import type { StyleConfig, StyleEntry } from "./styleConfig";

export interface StudioImage { id: string; filename: string }
export interface StyleCapabilities {
  character_kit: "image" | "none";
  other_characters: "image" | "code" | "both" | "none";
  motion: "image_and_code" | "code";
  illustrations: boolean;
  reference_images: boolean;
}
export interface StyleDesign {
  name: string; description: string; asset_mode: "code" | "mixed"; reason: string;
  palette: { name: string; hex: string }[]; traits: Record<string, string>;
  capabilities?: StyleCapabilities | null;
}
export interface StylePreview { revision: number; imageUrl: string }
export interface StyleDraft {
  id: string; projectId: string; categoryId: string; sourceStyleId?: string;
  baseStyleRevision?: number | null;
  revision: number; status: "idle" | "queued" | "running" | "succeeded" | "failed";
  stage: string; error: string | null; displayName?: string;
  messages: { role: "assistant" | "user"; text: string; images: StudioImage[] }[];
  design: StyleDesign | null; preview: StylePreview | null;
}
export interface PendingStyleImage { filename: string; dataUrl: string }
export const openStyleDraft = (projectId: string, categoryId: string, sourceStyleId?: string, fresh = false) =>
  api<StyleDraft>("/api/style-drafts", { projectId, categoryId, sourceStyleId, fresh });
export const getStyleDraft = (id: string) => api<StyleDraft>(`/api/style-drafts/${id}`);
export const sendStyleMessage = (draft: StyleDraft, text: string, images: PendingStyleImage[]) =>
  api<StyleDraft>(`/api/style-drafts/${draft.id}/messages`, { revision: draft.revision, text, images });
export const regenerateStyle = (draft: StyleDraft) =>
  api<StyleDraft>(`/api/style-drafts/${draft.id}/regenerate`, { revision: draft.revision });
export const renameStyleDraft = (draft: StyleDraft, name: string) =>
  api<StyleDraft>(`/api/style-drafts/${draft.id}/name`, { revision: draft.revision, name });
export const saveStyleDraft = (draft: StyleDraft, name: string, capabilities: StyleCapabilities) =>
  api<{ style: StyleEntry; config: StyleConfig }>(`/api/style-drafts/${draft.id}/save`,
    { revision: draft.revision, baseStyleRevision: draft.baseStyleRevision ?? null, name, capabilities });
export const styleStages: Record<string, string> = {
  queued: "Đang chờ tạo phong cách…", analyzing: "AI đang phân tích phong cách…", planning: "AI đang chuẩn bị ảnh mẫu…",
  images: "AI đang tạo ảnh mẫu…", phases: "AI đang dựng animation…", compiling: "Đang biên dịch Motion Canvas…",
  checking: "Đang kiểm tra ảnh mẫu…", preparing: "Đang chuẩn bị preview…",
};
