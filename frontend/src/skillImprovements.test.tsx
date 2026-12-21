import { expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import PreviewPanel from "./PreviewPanel";
import SkillImprovementChat from "./SkillImprovementChat";
import * as improvements from "./useSkillImprovements";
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
    project.styleId = "nguoi-que"; // Generation controls do not choose the learning target.
    expect(trigger(render(project))).toBeTruthy();
  }
  expect(trigger(render(projectFor("nguoi-que", "legacy-renderer-v1")))).toBeUndefined();
  expect(trigger(render(projectFor("mo-phong-giai-phau-y-khoa")))).toBeUndefined();
  expect(trigger(render(projectFor("art-svg", "legacy-renderer-v1")))).toBeUndefined();
});

it("blocks learning for incomplete previews and active creation/editing", () => {
  const project = projectFor("art-svg");
  expect(trigger(render(project))).not.toContain("disabled");
  expect(trigger(render(project, true))).toContain("disabled");
  expect(trigger(render({...project, phaseEditBusy: true}))).toContain("disabled");
  expect(trigger(render({...project, snapshot: {...project.snapshot!, complete: false}}))).toContain("disabled");
});

it("shows both reviewed media previews and style findings in one chat", () => {
  const review = vi.spyOn(improvements, "useSkillImprovements").mockReturnValue({
    busy: false, loading: false, error: "", send: vi.fn(), reanalyze: vi.fn(), retryOpen: vi.fn(),
    session: {
      id: "session", projectId: "project", snapshotId: "snapshot", rootSnapshotId: "snapshot",
      styleId: "character-cartoon", styleName: "Character Cartoon", styleRevision: 1,
      revision: 1, status: "succeeded", stage: "completed", error: null, updatedAt: "now", tokenUsage: {},
      analysis: {id: "analysis", snapshotId: "snapshot", warnings: [], items: [{
        id: "style-item", number: 1, title: "Màu nền", before: "Vàng", after: "Trắng", rule: "Ưu tiên nền trắng.",
        phaseIds: ["1"], evidence: ["Đã đổi nền"], verification: "source", applied: false,
      }]},
      messages: [{id: "message", role: "assistant", text: "Đã phân tích phong cách.", analysisId: "analysis"}],
      mediaReview: {id: "review", snapshotId: "snapshot", items: [
        {id: "pose", kind: "pose", number: 1, name: "Đứng", characterName: "Lan", previewUrl: "/pose.png"},
        {id: "gif", kind: "motion", number: 1, name: "Vẫy tay", characterName: "Lan", previewUrl: "/motion.gif"},
      ]},
    },
  });
  try {
    const html = renderToStaticMarkup(<SkillImprovementChat projectId="project" snapshotId="snapshot"
      styleName="Character Cartoon" onClose={() => {}} />);
    expect(html).toContain("Có 1 tư thế tĩnh và 1 GIF đã qua kiểm tra.");
    expect(html).toContain('src="/pose.png"');
    expect(html).toContain('src="/motion.gif"');
    expect(html).toContain("Màu nền");
    expect(html).toContain("Cập nhật tất cả");
  } finally {
    review.mockRestore();
  }
});
