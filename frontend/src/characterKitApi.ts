export const CHARACTER_LIBRARY_ID = "shared";
export const CHARACTER_LIBRARY_UPDATED = "character-library-updated";

import { api } from "./services";

export interface KitImage {
  id: string;
  outputId?: string;
  presetId?: string;
  outputs?: KitImage[];
  framing?: { width: number; height: number; bounds: [number, number, number, number] };
  origin?: "upload" | "reference" | "ai" | "local";
  styleId: string;
  name: string;
  filename: string;
  folder?: string;
  format: string;
  size: number;
  createdAt: string;
  imageUrl: string;
}

export interface KitSession {
  id: string;
  name: string;
  createdAt: string;
  status: KitStatus;
}

const base = (styleId: string) => `/api/styles/${encodeURIComponent(styleId)}/kits`;
export const listKits = (styleId: string, origin: "upload" | "ai" = "upload") =>
  api<{ kits: KitImage[] }>(`${base(styleId)}?origin=${origin}`);
export const listKitSessions = (styleId: string) =>
  api<{ sessions: KitSession[] }>(`/api/styles/${encodeURIComponent(styleId)}/kit-sessions`);
export const renameKit = (styleId: string, kitId: string, name: string, outputId?: string) =>
  api<KitImage>(`${base(styleId)}/${encodeURIComponent(kitId)}${outputId ? `/outputs/${encodeURIComponent(outputId)}` : ''}/name`, { name });
export const deleteKit = (styleId: string, kitId: string, outputId?: string) =>
  api<{ id: string }>(`${base(styleId)}/${encodeURIComponent(kitId)}${outputId ? `/outputs/${encodeURIComponent(outputId)}` : ''}/delete`, {});

const formats: Record<string, string> = {
  png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", svg: "image/svg+xml",
};
async function imagePayload(file: File) {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  const mime = formats[extension] ?? (Object.values(formats).includes(file.type) ? file.type : undefined);
  if (!mime) throw new Error("Chỉ nhận ảnh PNG, JPG, SVG hoặc WEBP.");
  if (!file.size || file.size > 5 * 1024 * 1024) throw new Error("Ảnh phải có dữ liệu và không quá 5 MB.");
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(`data:${mime};base64,${String(reader.result).split(",")[1]}`);
    reader.onerror = () => reject(new Error("Không đọc được ảnh. Hãy chọn lại tệp."));
    reader.onabort = () => reject(new Error("Đã hủy đọc ảnh."));
    reader.readAsDataURL(file);
  });
  return { filename: file.name, dataUrl };
}

export async function uploadKit(styleId: string, file: File): Promise<KitImage> {
  return api<KitImage>(base(styleId), await imagePayload(file));
}
export function validateReference(file: File) {
  const extension = file.name.split('.').pop()?.toLowerCase() ?? '';
  if (!['png', 'jpg', 'jpeg', 'webp'].includes(extension)) throw new Error('Ảnh tham chiếu nhận PNG, JPG hoặc WEBP.');
  if (!file.size || file.size > 5 * 1024 * 1024) throw new Error('Ảnh phải có dữ liệu và không quá 5 MB.');
}
export async function uploadReference(styleId: string, file: File): Promise<KitImage> {
  validateReference(file);
  return api<KitImage>(`/api/styles/${encodeURIComponent(styleId)}/kit-references`, await imagePayload(file));
}

export type KitStatus = 'uploaded' | 'queued' | 'running' | 'master_ready' | 'review_passed' | 'needs_revision' | 'failed' | 'interrupted' | 'unsupported';
export interface KitPreset {
  id: string;
  name: string;
  description: string;
  view: string;
  status: KitStatus;
  imageUrl: string;
}
export interface KitAnimation {
  id?: string;
  name: string;
  description: string;
  status: KitStatus;
  sprite: string;
  manifest: string;
  gif?: string;
  loop: boolean;
  frames: { presetId: string; name: string; image: string; durationMs: number }[];
}
export interface KitMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  status?: KitStatus | 'succeeded';
  presetId?: string;
  image?: string;
  animation?: KitAnimation;
  review?: { summary: string; issues: { severity: string; detail: string }[] };
  cycleChecks?: { detail: string }[];
}
export interface KitDetail {
  kit: KitImage;
  reference: KitImage | null;
  status: KitStatus;
  error: string | null;
  events: { at: string; message: string }[];
  canChat: boolean;
  canResume: boolean;
  configUrl: string | null;
  chat: KitMessage[];
  presets: KitPreset[];
  animations: KitAnimation[];
}
export const isKitWorking = (status?: string) => status === 'queued' || status === 'running';
const itemBase = (styleId: string, kitId: string) => `${base(styleId)}/${encodeURIComponent(kitId)}`;
export const getKit = (styleId: string, kitId: string, signal?: AbortSignal) =>
  fetch(itemBase(styleId, kitId), { signal }).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Không thể tải nhân vật.');
    return data as KitDetail;
  });
export const chatKit = (styleId: string, kitId: string, text: string, basePresetId?: string) =>
  api<KitDetail>(`${itemBase(styleId, kitId)}/chat`, { text, basePresetId: basePresetId || null });
export const resumeKit = (styleId: string, kitId: string) =>
  api<KitDetail>(`${itemBase(styleId, kitId)}/resume`, {});
