import { api } from "./services";

export const CHARACTER_LIBRARY_ID = "shared";

export interface KitImage {
  id: string;
  outputId?: string;
  presetId?: string;
  outputs?: KitImage[];
  animation?: KitAnimation;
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

const base = (styleId: string) => `/api/styles/${encodeURIComponent(styleId)}/kits`;
export const listKits = (styleId: string, origin: "upload" | "ai" = "upload") =>
  api<{ kits: KitImage[] }>(`${base(styleId)}?origin=${origin}`);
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

type KitStatus = 'uploaded' | 'queued' | 'running' | 'master_ready' | 'review_passed' | 'needs_revision' | 'failed' | 'interrupted' | 'unsupported';
export interface KitAnimation {
  id?: string;
  name: string;
  description: string;
  status: KitStatus;
  sprite: string;
  manifest: string;
  loop: boolean;
  frames: { presetId: string; name: string; image: string; durationMs: number }[];
}
