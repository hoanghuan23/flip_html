import { expect, it, vi, afterEach } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { applyStyleConfig, refreshStyleConfig, styles, categories, styleRevision, type StyleConfig } from "./styleConfig";
import { getStyle } from "./styleCatalog";
import { newProject, signature } from "./types";
import PreviewPanel from "./PreviewPanel";
import { sendStyleMessage, type StyleDraft } from "./styleStudioApi";
import seed from "../../config/style_config.json";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
const custom = { id: "my-style", name: "Phong cách mới", description: "Nét mảnh", asset_mode: "code" as const,
  preview_path: "skills/styles/my-style/preview_style.png", skill_path: "skills/styles/my-style/SKILL.md",
  style_path: "skills/styles/my-style/style.json", render_engine: "motion-canvas", user_created: true, revision: 1 };
function config(revision = 1, mode: "code" | "mixed" = "code"): StyleConfig {
  return { ...seed, styles: [...seed.styles, { ...custom, revision, asset_mode: mode }],
    categories: seed.categories.map(category => ({ ...category, allowed_styles: [...category.allowed_styles, custom.id] })) } as StyleConfig;
}

it("loads saved styles and thumbnail URLs from the running backend without a rebuild", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => config() }));
  await refreshStyleConfig();
  expect(styles.some(style => style.id === custom.id)).toBe(true);
  expect(categories.every(category => category.allowedStyles.includes(custom.id))).toBe(true);
  expect(getStyle(custom.id).previewUrl).toBe("/api/styles/my-style/preview?revision=1");
});

it("times out an unresponsive catalog request, aborts it and allows retry", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValueOnce({ ok: true, json: async () => config() });
  vi.stubGlobal("fetch", fetch);
  const first = refreshStyleConfig();
  expect(refreshStyleConfig()).toBe(first);
  expect(fetch).toHaveBeenCalledTimes(1);
  const failed = expect(first).rejects.toThrow("Máy chủ không phản hồi sau 10 giây");
  await vi.advanceTimersByTimeAsync(10_000);
  await failed;
  expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
  await refreshStyleConfig();
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(styles.some(style => style.id === custom.id)).toBe(true);
});

it("includes a stalled response body in the catalog timeout and ignores late results", async () => {
  vi.useFakeTimers();
  let finish!: (value: StyleConfig) => void;
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true,
    json: () => new Promise<StyleConfig>(resolve => { finish = resolve; }) }));
  const failed = expect(refreshStyleConfig()).rejects.toThrow("Máy chủ không phản hồi sau 10 giây");
  await vi.advanceTimersByTimeAsync(10_000);
  await failed;
  const previousRevision = styleRevision(custom.id);
  finish(config(previousRevision + 10));
  await Promise.resolve();
  await Promise.resolve();
  expect(styleRevision(custom.id)).toBe(previousRevision);
});

it("does not hide image usage based on a legacy code-only style", () => {
  applyStyleConfig(config());
  const project = newProject(); project.styleId = custom.id;
  const markup = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{ busy: false }} />);
  expect(markup).toContain("Sinh ảnh PNG");
});

it("marks old previews stale after editing a style and retains their recorded asset mode", () => {
  applyStyleConfig(config());
  const project = newProject(); project.styleId = custom.id;
  project.snapshot = { id: "a".repeat(32), revision: "old", projectId: project.id, duration: 6, width: 1920, height: 1080,
    sourceSignature: signature(project), styleId: custom.id, styleRevision: 1, assetMode: "code", renderer: "motion-canvas-v1",
    phases: [{ id: "1", name: "Cảnh mẫu", duration: 6, url: "/phase_1.html" }] };
  applyStyleConfig(config(2, "mixed"));
  expect(styleRevision(custom.id)).toBe(2);
  const markup = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{ busy: false }} />);
  expect(markup).toContain("Cần cập nhật preview");
  expect(markup).not.toContain("Sinh ảnh PNG");
});

it("sends reference images to the draft API with the expected revision", async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ revision: 4 }) });
  vi.stubGlobal("fetch", fetch);
  const image = { filename: "reference.png", dataUrl: "data:image/png;base64,aW1hZ2U=" };
  await sendStyleMessage({ id: "a".repeat(32), revision: 3 } as StyleDraft, "Màu nước", [image]);
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ revision: 3, text: "Màu nước", images: [image] });
});
