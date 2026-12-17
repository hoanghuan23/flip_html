import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import PreviewPanel from "./PreviewPanel";
import PhaseChat from "./PhaseChat";
import ExportControls from "./ExportControls";
import { newProject, parseDraft, signature, type RenderJob } from "./types";
import type { PhaseEditing, PhaseEditSession } from "./usePhaseEdits";
import { exportBlockReason } from "./useExportJobs";
import { TokenSummary } from "./TokenUsage";
import { previewNeedsUpdate } from "./previewState";
import { styleRevision } from "./styleConfig";

const project = newProject();
project.scriptId = "b".repeat(32);
project.snapshot = { id: "a".repeat(32), revision: "c".repeat(64), projectId: project.id,
  sourceSignature: signature(project), duration: 2, width: 1920, height: 1080,
  phases: [{ id: "1", name: "Cảnh một", duration: 2, url: "/phase.html" }] };
const session: PhaseEditSession = { id: "d".repeat(32), projectId: project.id, rootSnapshotId: project.snapshot.id,
  snapshotIds: [project.snapshot.id], snapshot: project.snapshot, revision: 1, stage: "completed", status: "succeeded",
  error: null, tokenUsage: {}, threads: { "1": { messages: [{ id: "user", role: "user", text: "Sửa nền" }], history: [project.snapshot.id] } } };
const editing: PhaseEditing = { session, busy: false, error: "", unavailable: "", send: async () => true, undo: async () => true };
const editButton = (html: string) => html.match(/<button[^>]*>[^<]*<svg[\s\S]*?Sửa phase này<\/button>/)?.[0]?.split("<button").at(-1);

it("removes obsolete actions and unlocks the edit button only for an eligible session", () => {
  const render = (editor?: PhaseEditing) => renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{busy: false}} editing={editor}/>);
  const locked = render();
  expect(locked).not.toContain("Tạo lại animation"); expect(locked).not.toContain("Chat với AI");
  expect(editButton(locked)).toContain("disabled");
  expect(editButton(render(editing))).not.toContain("disabled");
  expect(editButton(render({ ...editing, busy: true }))).toContain("disabled");
});

it("shows phase-local text history and undo without image attachments", () => {
  const html = renderToStaticMarkup(<PhaseChat phaseId="1" phaseName="Cảnh một" time={1} editing={editing} onClose={() => {}}/>);
  expect(html).toContain("Sửa nền"); expect(html).not.toContain("Thêm ảnh");
  expect(html).not.toContain('type="file"');
  expect(html).not.toContain("<img");
  expect(html).toContain("Hoàn tác lần sửa gần nhất");
  const other = renderToStaticMarkup(<PhaseChat phaseId="2" phaseName="Cảnh hai" time={0} editing={editing} onClose={() => {}}/>);
  expect(other).not.toContain("Sửa nền"); expect(other).not.toContain('src="/ref.png"');
});

it("shows why editing is unavailable without requiring a tooltip", () => {
  const reason = "Preview này thiếu source hoặc tài nguyên hợp lệ.";
  const html = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{busy: false}}
    editing={{ ...editing, session: undefined, unavailable: reason }}/>);
  expect(html).toContain(`role="status">${reason}</p>`);
  expect(editButton(html)).toContain("disabled");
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
  const draft = parseDraft({ ...project, phaseEditSessionId: session.id, phaseEditBusy: true,
    lastSuccessfulExportId: "e".repeat(32), tokenUsage: { phase_edits: counts } });
  expect(draft.phaseEditSessionId).toBe(session.id);
  expect(draft.lastSuccessfulExportId).toBe("e".repeat(32));
  expect(draft.tokenUsage?.phase_edits).toEqual(counts);
  expect(exportBlockReason({ ...project, phaseEditBusy: true })).toContain("Chờ sửa phase");
  expect(renderToStaticMarkup(<TokenSummary usage={draft.tokenUsage}/>)).toContain("Chỉnh sửa phase");
});

it("keeps a completed phase edit ready and exportable with its saved source and style", () => {
  const edited = { ...project, phaseEditSessionId: session.id, snapshot: {
    ...project.snapshot!, editSessionId: session.id, rootSnapshotId: project.snapshot!.id,
    styleId: project.styleId, styleRevision: styleRevision(project.styleId) - 1,
  }};
  // Generation controls can differ from the frozen revision currently being edited.
  edited.scriptId = "f".repeat(32);
  edited.styleId = "art-svg";
  expect(previewNeedsUpdate(edited)).toBe(false);
  expect(exportBlockReason(edited)).toBeUndefined();
  const html = renderToStaticMarkup(<PreviewPanel project={edited} previewBusy={false}
    exporting={{busy: false}} onExport={() => {}} editing={{...editing, session: {...session, snapshot: edited.snapshot}}}/>);
  expect(html).not.toContain("Kịch bản hoặc phong cách đã thay đổi");
  expect(html).not.toContain("Cần cập nhật preview");
  expect(html).not.toContain("cập nhật preview trước khi");
  expect(editButton(html)).not.toContain("disabled");
  const exportButton = html.match(/<button[^>]*aria-busy="false"[^>]*>[\s\S]*?Xuất video<\/button>/)?.[0];
  expect(exportButton).toBeTruthy();
  expect(exportButton).not.toContain('disabled=""');
  expect(exportBlockReason({...edited, phaseEditBusy: true})).toContain("Chờ sửa phase");
  expect(exportBlockReason({...edited, snapshot: {...edited.snapshot, complete: false}})).toContain("Chờ bản preview");
});

it("does not treat an unrelated edit session as the current rendered revision", () => {
  const edited = {...project, phaseEditSessionId: "e".repeat(32), snapshot: {
    ...project.snapshot!, editSessionId: session.id, rootSnapshotId: project.snapshot!.id,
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
