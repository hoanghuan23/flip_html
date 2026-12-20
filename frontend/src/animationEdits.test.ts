import { expect, it } from "vitest";
import { animationEditPatch } from "./useAnimationEdits";
import { newProject, signature, type PreviewSnapshot, type ProjectState } from "./types";

const scriptId = "a".repeat(32);
const nextScriptId = "b".repeat(32);
const originalId = "c".repeat(32);
const editedId = "d".repeat(32);
const project = { ...newProject(), scriptId, sourceContent: "Ô tô đi qua cầu", videoJobId: "e".repeat(32) };
const source: PreviewSnapshot = { id: originalId, projectId: project.id, scriptId, categoryId: project.categoryId,
  styleId: project.styleId, revision: "original", sourceSignature: signature(project), duration: 1, width: 1920, height: 1080,
  phases: [{ id: "1", name: "Qua cầu", duration: 1, url: "/original.html" }] };
const preview: PreviewSnapshot = { ...source, id: editedId, scriptId: nextScriptId,
  sourceSignature: signature({ ...project, scriptId: nextScriptId }), animationEditId: editedId,
  imagePreviews: [{ id: "1", name: "Qua cầu", complete: true, assets: [] }] };
const scene = { id: "1", name: "Qua cầu", description: "Ô tô đỏ đi qua cầu", narration: "", duration: 1 };
const state: ProjectState = { projectId: project.id, activeTask: null, activeTasks: [], video: null, graphics: null,
  animationEdit: { id: editedId, baseSnapshotId: originalId, status: "succeeded", stage: "completed", error: null,
    message: "Đã đổi ô tô", resultSnapshotId: editedId }, preview, phaseEdit: null, export: null, lastSuccessfulExport: null,
  error: null, script: { id: nextScriptId, baseScriptId: scriptId, projectId: project.id, error: null,
    status: "succeeded", stage: "completed", result: { title: "Qua cầu", scenes: [scene] } } };

it("applies the linked script, image gallery and preview as one project update", () => {
  const patch = animationEditPatch({ ...project, snapshot: source }, state);
  expect(patch).toMatchObject({ scriptId: nextScriptId, scenes: [scene], snapshot: preview });
  expect(patch).toHaveProperty("videoJobId", undefined);
});

it("keeps the current version on an edit failure or a stale response", () => {
  expect(animationEditPatch({ ...project, snapshot: source }, {
    ...state, animationEdit: { ...state.animationEdit!, status: "failed", error: "Sửa thất bại" },
  })).toBeUndefined();
  expect(animationEditPatch({ ...project, snapshot: { ...source, id: "newer" } }, state)).toBeUndefined();
  expect(animationEditPatch({ ...project, snapshot: source }, { ...state, preview: source })).toBeUndefined();
});
