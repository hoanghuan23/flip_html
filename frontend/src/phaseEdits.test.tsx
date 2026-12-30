import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import PreviewPanel from "./PreviewPanel";
import ExportControls from "./ExportControls";
import { newProject, parseDraft, signature, type RenderJob } from "./types";
import { exportBlockReason } from "./useExportJobs";
import { TokenSummary } from "./TokenUsage";
import { previewMatchesSource, previewNeedsUpdate } from "./previewState";
import { styleRevision } from "./styleConfig";

const project = newProject();
project.scriptId = "b".repeat(32);
project.snapshot = { id: "a".repeat(32), revision: "c".repeat(64), projectId: project.id,
  sourceSignature: signature(project), duration: 2, width: 1920, height: 1080,
  phases: [{ id: "1", name: "Cảnh một", duration: 2, url: "/phase.html" }] };
const sessionId = "d".repeat(32);

it("loads the UI wrapper for Agent scenes and keeps the raw phase URL for export", () => {
  const url = `/api/previews/${project.snapshot!.id}/phase_2.html`;
  const snapshot = { ...project.snapshot!, renderer: "motion-canvas", phases: [{ ...project.snapshot!.phases[0], url }] };
  const html = renderToStaticMarkup(<PreviewPanel project={{ ...project, snapshot }} previewBusy={false} exporting={{busy: false}}/>);
  expect(html).toContain(url.replace("/phase_2", "/preview_phase_2"));
  expect(snapshot.phases[0].url).toBe(url);
});

it("keeps phase playback available without phase-local editing controls", () => {
  const html = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{busy: false}}/>);
  expect(html).toContain("Xem HTML animation theo cảnh");
  expect(html).toContain("Cảnh một");
  expect(html).not.toContain("Sửa phase này");
  expect(html).not.toContain("Xóa phase này");
  expect(html).not.toContain("Tạo lại animation");
  expect(html).not.toContain("Chat với AI");
});

it("preserves the last successful video during a failed re-export and marks pending changes", () => {
  const previous: RenderJob = { id: "e".repeat(32), snapshotId: "f".repeat(32), status: "succeeded", stage: "complete",
    createdAt: "2026-12-09", config: { filename: "old.mp4", fps: 30, quality: "delivery" }, duration: 2, width: 1920, height: 1080,
    error: null, result: { videoUrl: "/old.mp4", downloadUrl: "/download", bytes: 500 } };
  const html = renderToStaticMarkup(<ExportControls project={project} exporting={{busy: false,
    lastSuccessful: previous, job: { ...previous, id: "f".repeat(32), status: "failed", result: null, error: "Render failed" } }}/>);
  expect(html).toContain('src="/old.mp4"'); expect(html).toContain("Có chỉnh sửa chưa xuất video");
  expect(html).toContain("Render failed");
});

it("restores workspace IDs and absolute edit usage without allowing export during an edit", () => {
  const counts = {input_tokens: 20, output_tokens: 5, cached_input_tokens: 0, total_tokens: 25, requests: 1, unknown_requests: 0};
  const draft = parseDraft({ ...project, phaseEditSessionId: sessionId, phaseEditBusy: true,
    lastSuccessfulExportId: "e".repeat(32), tokenUsage: { phase_edits: counts } });
  expect(draft.phaseEditSessionId).toBe(sessionId);
  expect(draft.lastSuccessfulExportId).toBe("e".repeat(32));
  expect(draft.tokenUsage?.phase_edits).toEqual(counts);
  expect(exportBlockReason({ ...project, phaseEditBusy: true })).toContain("Chờ sửa phase");
  expect(renderToStaticMarkup(<TokenSummary usage={draft.tokenUsage}/>)).toContain("Sửa HTML animation (chat)");
});

it("keeps a completed phase edit ready and exportable with its saved source and style", () => {
  const edited = { ...project, phaseEditSessionId: sessionId, snapshot: {
    ...project.snapshot!, editSessionId: sessionId, rootSnapshotId: project.snapshot!.id,
    styleId: project.styleId, styleRevision: styleRevision(project.styleId) - 1,
  }};
  // Generation controls can differ from the frozen revision currently being edited.
  edited.scriptId = "f".repeat(32);
  edited.styleId = "art-svg";
  expect(previewNeedsUpdate(edited)).toBe(false);
  expect(exportBlockReason(edited)).toBeUndefined();
  const html = renderToStaticMarkup(<PreviewPanel project={edited} previewBusy={false}
    exporting={{busy: false}} onExport={() => {}}/>);
  expect(html).not.toContain("Kịch bản hoặc phong cách đã thay đổi");
  expect(html).not.toContain("Cần cập nhật preview");
  expect(html).not.toContain("cập nhật preview trước khi");
  expect(html).not.toContain("Sửa phase này");
  const exportButton = html.match(/<button[^>]*aria-busy="false"[^>]*>[\s\S]*?Xuất video<\/button>/)?.[0];
  expect(exportButton).toBeTruthy();
  expect(exportButton).not.toContain('disabled=""');
  expect(exportBlockReason({...edited, phaseEditBusy: true})).toContain("Chờ sửa phase");
  expect(exportBlockReason({...edited, snapshot: {...edited.snapshot, complete: false}})).toContain("Chờ bản preview");
});

it("does not treat an unrelated edit session as the current rendered revision", () => {
  const edited = {...project, phaseEditSessionId: "e".repeat(32), snapshot: {
    ...project.snapshot!, editSessionId: sessionId, rootSnapshotId: project.snapshot!.id,
    styleRevision: styleRevision(project.styleId) - 1,
  }};
  expect(previewNeedsUpdate(edited)).toBe(true);
  expect(exportBlockReason(edited)).toContain("cập nhật preview");
});

it("compares source fields independently of JSON formatting and still detects new generation inputs", () => {
  const snapshot = {...project.snapshot!, sourceSignature: JSON.stringify({
    styleId: project.styleId, categoryId: project.categoryId, scriptId: project.scriptId, projectId: project.id,
  }, null, 2)};
  expect(exportBlockReason({...project, snapshot})).toBeUndefined();
  expect(exportBlockReason({...project, snapshot, scriptId: "f".repeat(32)})).toContain("cập nhật preview");
});

it("accepts legacy Agent-first snapshots that predate sourceSignature", () => {
  const legacy = { ...project.snapshot!, categoryId: project.categoryId, styleId: project.styleId,
    scriptId: project.scriptId,
    sourceSignature: undefined };
  const restored = { ...project, snapshot: legacy };
  expect(previewMatchesSource(restored)).toBe(true);
  expect(previewNeedsUpdate(restored)).toBe(false);
});
