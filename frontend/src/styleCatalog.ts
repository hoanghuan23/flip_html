import { styles, type StyleId } from "./styleConfig";

const previews = import.meta.glob<string>(["../../skills/styles/*/*.png", "../../skills/render-engine/*/*.png"], {
  eager: true,
  query: "?url",
  import: "default",
});

export function getStyle(id: StyleId) {
  const configured = styles.find((style) => style.id === id);
  if (configured) return {
    ...configured,
    previewUrl: previews[`../../${configured.preview_path}`],
  };
  const name = id.replaceAll("-", " ");
  return {
    id,
    name: name.charAt(0).toUpperCase() + name.slice(1),
    description: "",
    previewUrl: undefined,
  };
}
