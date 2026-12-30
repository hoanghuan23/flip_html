import { afterEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StudioProvider, useStudio, reducer, restoreProject, type State } from "./store";
import { newProject, type PreviewSnapshot } from "./types";

afterEach(() => vi.unstubAllGlobals());

function RestoredAudio() {
  const { state } = useStudio();
  return <span>{state.projects[0].snapshot?.phases[0].audio?.url}</span>;
}

describe("saved narration", () => {
  it.each(["wav", "mp3"])("restores %s audio using the local preview URL", (extension) => {
    const snapshotId = "a".repeat(32);
    const filename = `${"b".repeat(64)}.${extension}`;
    const project = {
      ...newProject(),
      snapshot: {
        id: snapshotId,
        phases: [{
          id: "1", duration: 2, url: "https://old.example/phase_1.html",
          audio: { url: `https://old.example/assets/audio/${filename}`, duration: 2 },
        }],
      },
    };
    vi.stubGlobal("localStorage", {
      getItem: () => JSON.stringify({ version: 1, projects: [project], activeId: project.id }),
    });
    const html = renderToStaticMarkup(<StudioProvider><RestoredAudio /></StudioProvider>);
    expect(html).toContain(`/api/previews/${snapshotId}/assets/audio/${filename}`);
    expect(html).not.toContain("old.example");
  });

  it("restores Agent phase audio using the published phase filename", () => {
    const snapshotId = "a".repeat(32);
    const project = {
      ...newProject(),
      snapshot: {
        id: snapshotId,
        phases: [{
          id: "1", duration: 2, url: "https://old.example/phase_1.html",
          audio: { url: "https://old.example/assets/audio/phase_1.wav", duration: 2 },
        }],
      },
    };
    vi.stubGlobal("localStorage", {
      getItem: () => JSON.stringify({ version: 1, projects: [project], activeId: project.id }),
    });
    const html = renderToStaticMarkup(<StudioProvider><RestoredAudio /></StudioProvider>);
    expect(html).toContain(`/api/previews/${snapshotId}/assets/audio/phase_1.wav`);
  });
});

describe("server project recovery", () => {
  const scriptId = "a".repeat(32), exportId = "b".repeat(32);
  const snapshot = { id: "c".repeat(32), phases: [] } as unknown as PreviewSnapshot;
  const saved = () => ({ ...newProject(), id: "old-project", scriptId,
    snapshot, jobId: exportId, lastSuccessfulExportId: exportId });
  const stateFor = (project = newProject()): State => ({ projects: [project], activeId: project.id, deletedIds: [] });

  it("adds missing projects once and keeps the currently open draft", () => {
    const state = stateFor();
    const recovered = reducer(state, { type: "recover", projects: [saved()] });
    expect(recovered.projects).toHaveLength(2);
    expect(recovered.activeId).toBe(state.activeId);
    expect(reducer(recovered, { type: "recover", projects: [saved()] }).projects).toHaveLength(2);
  });

  it("preserves browser edits while reconnecting matching preview and video", () => {
    const local = { ...saved(), title: "Tên đang sửa", sourceContent: "Nội dung mới",
      snapshot: undefined, jobId: undefined, lastSuccessfulExportId: undefined };
    const recovered = reducer(stateFor(local), { type: "recover", projects: [saved()] }).projects[0];
    expect(recovered.title).toBe(local.title);
    expect(recovered.sourceContent).toBe(local.sourceContent);
    expect(recovered.updatedAt).toBe(local.updatedAt);
    expect(recovered.snapshot).toEqual(snapshot);
    expect(recovered.jobId).toBe(exportId);
  });

  it("does not attach an old preview to a newer screenplay or overwrite a new export", () => {
    const local = { ...saved(), scriptId: "d".repeat(32), snapshot: undefined, jobId: "e".repeat(32) };
    const recovered = reducer(stateFor(local), { type: "recover", projects: [saved()] }).projects[0];
    expect(recovered.snapshot).toBeUndefined();
    expect(recovered.jobId).toBe(local.jobId);
  });

  it("reconnects the saved pipeline before a preview is available", () => {
    const local = { ...saved(), snapshot: undefined, jobId: undefined, lastSuccessfulExportId: undefined };
    const server = { ...local, videoJobId: "d".repeat(32), graphicsPreviewId: "e".repeat(32) };
    const recovered = reducer(stateFor(local), { type: "recover", projects: [server] }).projects[0];
    expect(recovered.videoJobId).toBe(server.videoJobId);
    expect(recovered.graphicsPreviewId).toBe(server.graphicsPreviewId);
    expect(recovered.scenes).toEqual(local.scenes);
  });

  it("does not reconnect an old pipeline over browser edits or another pipeline", () => {
    const server = { ...saved(), videoJobId: "d".repeat(32) };
    for (const change of [{ sourceContent: "Nội dung mới" }, { scriptId: "e".repeat(32) },
      { styleId: "pixel-art" }, { categoryId: "education_entertainment" }, { videoJobId: "f".repeat(32) }]) {
      const local = { ...saved(), ...change };
      const recovered = reducer(stateFor(local), { type: "recover", projects: [server] }).projects[0];
      expect(recovered.videoJobId).toBe(local.videoJobId);
    }
  });

  it("keeps deleted projects hidden after reload and recovery", () => {
    const deleted = reducer(stateFor(saved()), { type: "delete", id: "old-project" });
    const reloaded = JSON.parse(JSON.stringify(deleted));
    const recovered = reducer(reloaded, { type: "recover", projects: [saved()] });
    expect(recovered.projects.some(p => p.id === "old-project")).toBe(false);
    expect(recovered.deletedIds).toContain("old-project");
  });

  it("restores the server export link and original timestamp", () => {
    const project = { ...saved(), updatedAt: "2026-12-01T00:00:00Z" };
    expect(restoreProject(project).lastSuccessfulExportId).toBe(exportId);
    expect(restoreProject(project).updatedAt).toBe(project.updatedAt);
  });
});
