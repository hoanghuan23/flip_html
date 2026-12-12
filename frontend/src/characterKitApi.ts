import { api } from "./services";

export interface KitImage {
  id: string;
  styleId: string;
  name: string;
  filename: string;
  format: string;
  size: number;
  createdAt: string;
  imageUrl: string;
}

const base = (styleId: string) => `/api/styles/${encodeURIComponent(styleId)}/kits`;
export const listKits = (styleId: string) => api<{ kits: KitImage[] }>(base(styleId));
export const renameKit = (styleId: string, kitId: string, name: string) =>
  api<KitImage>(`${base(styleId)}/${encodeURIComponent(kitId)}/name`, { name });
export const deleteKit = (styleId: string, kitId: string) =>
  api<{ id: string }>(`${base(styleId)}/${encodeURIComponent(kitId)}/delete`, {});

const formats: Record<string, string> = {
  png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", svg: "image/svg+xml",
};
export async function uploadKit(styleId: string, file: File): Promise<KitImage> {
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
  return api<KitImage>(base(styleId), { filename: file.name, dataUrl });
}
