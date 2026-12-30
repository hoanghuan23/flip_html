import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import PreviewPanel from "./PreviewPanel";
import { newProject, signature } from "./types";
import type { ProjectChatState } from "./useProjectChat";

function projectFor(styleId: string, renderer = "motion-canvas-v1") {
  const project = newProject();
  project.styleId = styleId; project.scriptId = "b".repeat(32);
  project.snapshot = {id: "a".repeat(32), revision: "c".repeat(64), projectId: project.id,
    styleId, renderer, complete: true, sourceSignature: signature(project),
    duration: 2, width: 1920, height: 1080,
    phases: [{id: "1", name: "Một", duration: 2, url: "/phase.html"}]};
  return project;
}
const chat = (busy: boolean): ProjectChatState => ({ mode: "html", setMode: () => undefined, messages: [], busy,
  status: "", error: "", available: true, send: async () => undefined, cancel: async () => undefined });
const render = (project: ReturnType<typeof projectFor>, busy = false, editing = false) =>
  renderToStaticMarkup(<PreviewPanel project={project} previewBusy={busy} exporting={{busy: false}} chat={chat(editing)} />);
const trigger = (html: string) => html.match(/<button[^>]*aria-haspopup="dialog"[^>]*>[\s\S]*?Cải tiến phong cách<\/button>/)?.[0];

it("limits learning to the two bundled Motion Canvas styles, using snapshot identity", () => {
  for (const id of ["character-cartoon", "data-visualization"]) {
    const project = projectFor(id);
    project.styleId = "nguoi-que"; // Generation controls do not choose the learning target.
    expect(trigger(render(project))).toBeTruthy();
  }
  expect(trigger(render(projectFor("nguoi-que", "legacy-renderer-v1")))).toBeUndefined();
  expect(trigger(render(projectFor("mo-phong-giai-phau-y-khoa")))).toBeUndefined();
  expect(trigger(render(projectFor("data-visualization", "legacy-renderer-v1")))).toBeUndefined();
  const agent = projectFor("data-visualization", "hyperframes");
  agent.snapshot!.agentFirst = true;
  expect(trigger(render(agent))).toBeTruthy();
});

it("blocks learning for incomplete previews and active creation/editing", () => {
  const project = projectFor("data-visualization");
  expect(trigger(render(project))).not.toContain("disabled");
  expect(trigger(render(project, true))).toContain("disabled");
  expect(trigger(render(project, false, true))).toContain("disabled");
  expect(trigger(render({...project, snapshot: {...project.snapshot!, complete: false}}))).toContain("disabled");
});
