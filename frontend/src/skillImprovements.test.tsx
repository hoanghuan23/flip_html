import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import PreviewPanel from "./PreviewPanel";
import { newProject, signature } from "./types";

function projectFor(styleId: string, renderer = "motion-canvas-v1") {
  const project = newProject();
  project.styleId = styleId; project.scriptId = "b".repeat(32);
  project.snapshot = {id: "a".repeat(32), revision: "c".repeat(64), projectId: project.id,
    styleId, renderer, complete: true, sourceSignature: signature(project),
    duration: 2, width: 1920, height: 1080,
    phases: [{id: "1", name: "Một", duration: 2, url: "/phase.html"}]};
  return project;
}
const render = (project: ReturnType<typeof projectFor>, busy = false) =>
  renderToStaticMarkup(<PreviewPanel project={project} previewBusy={busy} exporting={{busy: false}} />);
const trigger = (html: string) => html.match(/<button[^>]*aria-haspopup="dialog"[^>]*>[\s\S]*?Cải tiến Skill<\/button>/)?.[0];

it("limits learning to the three bundled Motion Canvas styles, using snapshot identity", () => {
  for (const id of ["character-cartoon", "art-svg", "data-visualization"]) {
    const project = projectFor(id);
    project.styleId = "3d-technical-animation"; // Generation controls do not choose the learning target.
    expect(trigger(render(project))).toBeTruthy();
  }
  expect(trigger(render(projectFor("3d-technical-animation", "three-motion-v2")))).toBeUndefined();
  expect(trigger(render(projectFor("mo-phong-giai-phau-y-khoa")))).toBeUndefined();
  expect(trigger(render(projectFor("art-svg", "three-motion-v2")))).toBeUndefined();
});

it("blocks learning for incomplete previews and active creation/editing", () => {
  const project = projectFor("art-svg");
  expect(trigger(render(project))).not.toContain("disabled");
  expect(trigger(render(project, true))).toContain("disabled");
  expect(trigger(render({...project, phaseEditBusy: true}))).toContain("disabled");
  expect(trigger(render({...project, snapshot: {...project.snapshot!, complete: false}}))).toContain("disabled");
});
