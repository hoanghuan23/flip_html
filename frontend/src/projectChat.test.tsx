import { afterEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import ProjectChat from "./ProjectChat";
import PreviewPanel from "./PreviewPanel";
import ExportControls from "./ExportControls";
import { getConversation, sendPhaseEdit, sendScriptEdit } from "./projectChatApi";
import type { ProjectChatState } from "./useProjectChat";
import { newProject, signature, type RenderJob } from "./types";
import { restoreProject } from "./store";
import { previewNeedsUpdate } from "./previewState";

const project = newProject();
project.scriptId = "b".repeat(32);
project.videoJobId = "v".repeat(32);
project.snapshot = { id: "a".repeat(32), revision: "1", projectId: project.id, agentFirst: true, complete: true,
  sourceSignature: signature(project), styleId: project.styleId, duration: 4, width: 1920, height: 1080,
  phases: [{ id: "1", name: "Mở đầu", duration: 2, url: "/api/previews/a/phase_1.html" },
    { id: "2", name: "Kết", duration: 2, url: "/api/previews/a/phase_2.html" }],
  assets: [{ path: "assets/map.png", url: "/api/previews/a/assets/map.png", label: "Bản đồ", phaseId: "2" }] };

const chat = (patch: Partial<ProjectChatState> = {}): ProjectChatState => ({
  mode: "html", setMode: () => undefined, messages: [], busy: false, status: "", error: "", available: true,
  send: async () => undefined, cancel: async () => undefined, ...patch,
});

afterEach(() => vi.unstubAllGlobals());

function stubFetch(data: unknown) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(data), { status: 200 }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

it("posts both chat modes to the project edit endpoints", async () => {
  const fetch = stubFetch({ id: "op", status: "queued" });
  await sendPhaseEdit("p 1", "chữ to hơn", "2");
  await sendScriptEdit("p 1", "rút ngắn cảnh 3");
  const calls = fetch.mock.calls as unknown as [string, RequestInit][];
  expect(calls[0][0]).toBe("/api/projects/p%201/phase-edits");
  expect(JSON.parse(String(calls[0][1].body))).toEqual({ message: "chữ to hơn", currentPhaseId: "2" });
  expect(calls[1][0]).toBe("/api/projects/p%201/script-edits");
  expect(JSON.parse(String(calls[1][1].body))).toEqual({ message: "rút ngắn cảnh 3" });
});

it("orders the merged conversation of every edit operation by time", async () => {
  stubFetch({ html: { messages: [
    { id: "2", role: "assistant", text: "Đã sửa", createdAt: "2026-12-30T10:00:02" },
    { id: "1", role: "user", text: "Sửa", createdAt: "2026-12-30T10:00:01" },
  ] } });
  const value = await getConversation("p");
  expect(value.html.messages.map((item) => item.id)).toEqual(["1", "2"]);
  expect(value.script.messages).toEqual([]);
});

it("shows replies with links to the edited phases and the phase used as context", () => {
  const html = renderToStaticMarkup(<ProjectChat chat={chat({ messages: [
    { id: "1", role: "user", text: "Biểu đồ chậm lại" },
    { id: "2", role: "assistant", text: "Đã làm chậm biểu đồ.", phaseIds: ["2", "2"] },
  ] })} phases={project.snapshot!.phases} currentPhaseId="1" />);
  expect(html).toContain("Sửa kịch bản &amp; phân cảnh");
  expect(html).toContain("Sửa dựng HTML");
  expect(html).toContain("Đã làm chậm biểu đồ.");
  expect(html.match(/Xem Phase 2/g)).toHaveLength(1);
  expect(html).toContain("Đang xem Phase 1 — Mở đầu");
});

it("locks the chat while the AI edits and explains why sending is disabled", () => {
  const busy = renderToStaticMarkup(<ProjectChat chat={chat({ busy: true, status: "AI đang sửa…" })} phases={[]} />);
  expect(busy).toContain("AI đang sửa…");
  expect(busy).toContain("Dừng");
  const blocked = renderToStaticMarkup(<ProjectChat chat={chat({ available: false })} phases={[]} />);
  expect(blocked).toContain("Cần có video hoàn chỉnh trước khi chỉnh sửa.");
});

it("shows the AI image gallery, the chat and style improvement for agent-first videos", () => {
  const html = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{ busy: false }}
    chat={chat()} />);
  expect(html).toContain("Ảnh đồ họa AI đã tạo (1)");
  expect(html).toContain('src="/api/previews/a/assets/map.png"');
  expect(html).toContain("Chat với AI");
  expect(html).toContain("Cải tiến phong cách");
});

it("offers a new MP4 export once the edited HTML is newer than the last video", () => {
  const previous: RenderJob = { id: "e".repeat(32), snapshotId: "f".repeat(32), status: "succeeded", stage: "complete",
    createdAt: "2026-12-30", config: { filename: "old.mp4", fps: 30, quality: "delivery" }, duration: 4, width: 1920,
    height: 1080, error: null, result: { videoUrl: "/old.mp4", downloadUrl: "/download", bytes: 500 } };
  const stale = renderToStaticMarkup(<ExportControls project={project} exporting={{ busy: false, lastSuccessful: previous }}
    onExport={() => undefined} />);
  expect(stale).toContain("Xuất MP4 mới");
  const current = renderToStaticMarkup(<ExportControls project={project}
    exporting={{ busy: false, lastSuccessful: { ...previous, snapshotId: project.snapshot!.id } }} onExport={() => undefined} />);
  expect(current).not.toContain("Xuất MP4 mới");
});

it("keeps previews current when restoring a project from the removed category", () => {
  const draft = { ...newProject(), scriptId: "b".repeat(32), categoryId: "education_entertainment" };
  const snapshot = { id: "d".repeat(32), projectId: draft.id, scriptId: draft.scriptId,
    sourceSignature: signature(draft), revision: "v1", duration: 3, width: 1920, height: 1080, phases: [] };
  const restored = restoreProject({ ...draft, snapshot });
  expect(restored.categoryId).toBe("all_styles");
  expect(previewNeedsUpdate(restored)).toBe(false);
});

it("shows per-operation chat edit tokens from the edited snapshot, not the cached creation job", async () => {
  const { videoUsage } = await import("./videoUsage");
  const { TokenSummary } = await import("./TokenUsage");
  const row = (input: number) => ({ input_tokens: input, output_tokens: 10, cached_input_tokens: 0, total_tokens: input + 10,
    requests: 1, unknown_requests: 0 });
  const creation = { script: { ...row(100), checkpoint: true }, animation: row(200) };
  const edited = { ...creation, script_edits: row(30), phase_edits: row(40) };
  const job = { id: project.videoJobId!, projectId: project.id, status: "succeeded",
    graphics: { result: { ...project.snapshot!, id: "old", tokenUsage: creation } } } as unknown as import("./types").VideoJob;
  const usage = videoUsage({ ...project, snapshot: { ...project.snapshot!, tokenUsage: edited } }, job);
  expect(usage?.script_edits?.input_tokens).toBe(30);
  expect(usage?.phase_edits?.input_tokens).toBe(40);
  const html = renderToStaticMarkup(<TokenSummary usage={usage} />);
  expect(html).toContain("Sửa kịch bản (chat)");
  expect(html).toContain("Sửa HTML animation (chat)");
});
