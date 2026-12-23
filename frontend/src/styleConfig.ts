import { useSyncExternalStore } from "react";

export type StyleId = string;
export type CategoryId = string;
export interface StyleEntry {
  id: StyleId;
  name: string;
  description: string;
  preview_path: string;
  skill_path: string;
  style_path: string;
  asset_mode?: "code" | "mixed";
  render_engine?: string;
  user_created?: boolean;
  revision?: number;
}
export interface StyleConfig {
  version: number;
  default_category: string;
  default_style: string;
  styles: StyleEntry[];
  categories: { id: string; label: string; allowed_styles: string[] }[];
}
// Hydrated from /api/style-config before the project store mounts.
export const styles: StyleEntry[] = [];
export const categories: { id: CategoryId; label: string; allowedStyles: StyleId[] }[] = [];
export let defaultCategoryId = "all_styles";
export let defaultStyleId = "character-cartoon";
let version = 0;
const listeners = new Set<() => void>();

export function applyStyleConfig(config: StyleConfig) {
  if (!Array.isArray(config.styles) || !Array.isArray(config.categories) ||
      !config.styles.some(style => style.id === config.default_style) ||
      !config.categories.some(category => category.id === config.default_category))
    throw new Error("Danh sách phong cách trên máy chủ không hợp lệ.");
  styles.splice(0, styles.length, ...config.styles);
  categories.splice(0, categories.length, ...config.categories.map(({ id, label, allowed_styles }) =>
    ({ id, label, allowedStyles: [...allowed_styles] })));
  defaultCategoryId = config.default_category;
  defaultStyleId = config.default_style;
  version += 1;
  listeners.forEach(listener => listener());
}
let pending: Promise<void> | undefined;
export function refreshStyleConfig(): Promise<void> {
  if (!pending) pending = (async () => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const config = await Promise.race([
        fetch("/api/style-config", { signal: controller.signal }).then(async response => {
          if (!response.ok) throw new Error("Không tải được danh sách phong cách từ máy chủ.");
          return await response.json() as StyleConfig;
        }),
        new Promise<never>((_, reject) => {
          timer = setTimeout(() => {
            reject(new Error("Máy chủ không phản hồi sau 10 giây. Hãy thử kết nối lại."));
            controller.abort();
          }, 10_000);
        }),
      ]);
      applyStyleConfig(config);
    } catch (error) {
      if (error instanceof TypeError)
        throw new Error("Không kết nối được máy chủ. Hãy kiểm tra API Python đang chạy và thử lại.");
      throw error;
    } finally { clearTimeout(timer); }
  })().finally(() => { pending = undefined; });
  return pending;
}
export function useStyleCatalog() {
  return useSyncExternalStore(listener => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => version, () => version);
}
export const styleRevision = (id: StyleId) => styles.find(style => style.id === id)?.revision ?? 1;
function savedId(value: unknown): string | undefined {
  return typeof value === "string" && /^[a-zA-Z0-9_-]*$/.test(value) ? value : undefined;
}
export function restoreCategory(value: unknown): CategoryId | undefined {
  return value === "education_entertainment" ? "all_styles" : savedId(value);
}
export const restoreStyle = savedId;
export function styleForCategory(categoryId: CategoryId, styleId: StyleId): StyleId {
  const category = categories.find(item => item.id === categoryId);
  if (!category || category.allowedStyles.includes(styleId)) return styleId;
  return category.allowedStyles[0] ?? "";
}
