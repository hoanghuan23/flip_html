import { styles, type StyleId, type StyleEntry } from "./styleConfig";

export function getStyle(id: StyleId): Partial<StyleEntry> & Pick<StyleEntry, "id" | "name" | "description"> & { previewUrl?: string } {
  const configured = styles.find(style => style.id === id);
  if (configured) return { ...configured,
    previewUrl: `/api/styles/${encodeURIComponent(id)}/preview?revision=${configured.revision ?? 1}` };
  const name = id.replaceAll("-", " ");
  return { id, name: name.charAt(0).toUpperCase() + name.slice(1), description: "" };
}
