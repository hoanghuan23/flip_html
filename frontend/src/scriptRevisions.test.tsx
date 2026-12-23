import { afterEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { newProject, scriptSourceSignature, signature, usesRevisedScript, type ScriptJob, type ScriptRevisionRequest } from "./types";
import { revisionResult } from "./useScriptRevisions";
import { reducer, restoreProject } from "./store";
import { exportBlockReason } from "./useExportJobs";
import { previewNeedsUpdate, isPhaseEditPreview } from "./previewState";
import { createVideoJob } from "./services";
import ExportControls from "./ExportControls";

afterEach(() => vi.unstubAllGlobals());
const baseId = "a".repeat(32), newId = "b".repeat(32);
function fixture() {
  const project = { ...newProject(), sourceContent: "Chó chạy.", scriptId: baseId };
  const request: ScriptRevisionRequest = { projectId: project.id, baseScriptId: baseId, requestId: "c".repeat(32),
    instruction: "Đổi chó thành mèo", scope: "all", operation: "edit" };
  const pending = { ...project, pendingScriptRevision: { ...request, sourceSignature: scriptSourceSignature(project) } };
  const job: ScriptJob = { id: newId, projectId: project.id, baseScriptId: baseId, status: "succeeded", stage: "completed",
    error: null, result: { title: "Mèo chạy", sourceContent: "Mèo chạy.", scenes: [{ id: "1", name: "Mèo chạy",
      narration: "Mèo chạy.", description: "Mèo chạy qua đường.", duration: 3 }] } };
  return { project: pending, job };
}

it("applies a revision atomically and retains the previous preview/export", () => {
  const { project, job } = fixture();
  const current = { ...project, videoJobId: "d".repeat(32), lastSuccessfulExportId: "e".repeat(32) };
  const updated = { ...current, ...revisionResult(current, job) };
  expect(updated.sourceContent).toBe("Mèo chạy.");
  expect(updated.scriptId).toBe(newId);
  expect(updated.videoJobId).toBeUndefined();
  expect(updated.lastSuccessfulExportId).toBe(current.lastSuccessfulExportId);
  expect(usesRevisedScript(updated)).toBe(true);
});

it("ignores late responses after another script, source edit, or project switch", () => {
  const { project, job } = fixture();
  expect(revisionResult({ ...project, scriptId: "f".repeat(32) }, job)).toBeUndefined();
  expect(revisionResult({ ...project, sourceContent: "Nội dung mới" }, job)).toBeUndefined();
  expect(revisionResult({ ...project, id: "other" }, job)).toBeUndefined();
  const updated = { ...project, ...revisionResult(project, job) };
  const state = { projects: [updated], activeId: project.id, deletedIds: [] };
  const afterOldPoll = reducer(state, { type: "patch", id: project.id, guard: { videoJobId: "d".repeat(32) },
    patch: { scriptId: baseId, sourceContent: "Chó chạy." } });
  expect(afterOldPoll.projects[0].scriptId).toBe(newId);
});

it("restores the durable revision request across reloads", () => {
  const { project } = fixture();
  expect(restoreProject(JSON.parse(JSON.stringify(project))).pendingScriptRevision).toEqual(project.pendingScriptRevision);
});

it("keeps previews current when restoring a project from the removed category", () => {
  const project = { ...newProject(), scriptId: baseId, categoryId: "education_entertainment" };
  const snapshot = { id: "d".repeat(32), projectId: project.id, scriptId: baseId,
    sourceSignature: signature(project), revision: "v1", duration: 3, width: 1920, height: 1080, phases: [] };
  const restored = restoreProject({ ...project, snapshot });
  expect(restored.categoryId).toBe("all_styles");
  expect(previewNeedsUpdate(restored)).toBe(false);
});

it("blocks exporting while revising and marks even an edited phase preview stale", () => {
  const { project, job } = fixture();
  const snapshot = { id: "d".repeat(32), projectId: project.id, scriptId: baseId,
    rootSnapshotId: "e".repeat(32), editSessionId: "f".repeat(32), sourceSignature: signature(project),
    revision: "v1", duration: 3, width: 1920, height: 1080,
    phases: [{ id: "1", name: "Chó", duration: 3, url: "/old.html" }] };
  expect(exportBlockReason({ ...project, snapshot })).toContain("Chờ sửa kịch bản");
  const updated = { ...project, snapshot, ...revisionResult(project, job) };
  expect(previewNeedsUpdate(updated)).toBe(true);
  expect(isPhaseEditPreview(updated)).toBe(false);
  expect(exportBlockReason(updated)).toContain("cập nhật preview");
});

it("starts the video with the saved script, and returns to source generation if input changes", async () => {
  const { project, job } = fixture();
  const updated = { ...project, ...revisionResult(project, job) };
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) });
  vi.stubGlobal("fetch", fetch);
  await createVideoJob(updated, []);
  expect(JSON.parse(fetch.mock.calls[0][1].body).scriptId).toBe(newId);
  await createVideoJob({ ...updated, sourceContent: "Câu chuyện mới" }, []);
  expect(JSON.parse(fetch.mock.calls[1][1].body).scriptId).toBeUndefined();
});

it("keeps the MP4 visible and labels it as a previous version before rebuilding", () => {
  const { project, job } = fixture();
  const updated = { ...project, ...revisionResult(project, job), snapshot: {
    id: "d".repeat(32), projectId: project.id, scriptId: baseId, sourceSignature: signature(project), revision: "v1",
    duration: 3, width: 1920, height: 1080, phases: [{ id: "1", name: "Chó", duration: 3, url: "/old.html" }],
  } };
  const html = renderToStaticMarkup(<ExportControls project={updated} exporting={{ busy: false, lastSuccessful: {
    id: "e".repeat(32), snapshotId: updated.snapshot.id, status: "succeeded", stage: "complete", createdAt: "2026-12-16",
    config: { filename: "old.mp4", fps: 30, quality: "delivery" }, duration: 3, width: 1920, height: 1080, error: null,
    result: { videoUrl: "/old.mp4", downloadUrl: "/download", bytes: 10 },
  } }} />);
  expect(html).toContain('src="/old.mp4"');
  expect(html).toContain("bản preview trước");
});
