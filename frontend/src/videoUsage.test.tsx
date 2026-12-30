import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { newProject, type ProjectDraft, type TokenUsage, type VideoJob } from "./types";
import { videoUsage } from "./videoUsage";
import { TokenSummary } from "./TokenUsage";
import { StylePicker } from "./components";

const counts: TokenUsage = { input_tokens: 120, output_tokens: 30, cached_input_tokens: 80,
  total_tokens: 150, requests: 1, unknown_requests: 0 };
const project: ProjectDraft = { ...newProject(), videoJobId: "a".repeat(32), tokenUsage: {} };
const job: VideoJob = { id: project.videoJobId!, projectId: project.id,
  categoryId: project.categoryId, styleId: project.styleId, status: "running", stage: "graphics", error: null,
  script: { id: "b".repeat(32), projectId: project.id, status: "succeeded", stage: "completed", error: null,
    result: null, tokenUsage: { script: counts } },
  graphics: { id: "c".repeat(32), projectId: project.id, status: "running", stage: "compiling", completed: 0, total: 1,
    error: null, result: null, tokenUsage: { images: counts, animation: counts } },
};

it("replaces a provisional thread total with its checkpoint allocation", () => {
  const summary = { script: { ...counts, checkpoint: true }, animation: { ...counts, checkpoint: true, requests: 0 } };
  const next = videoUsage({ ...project, tokenUsage: { agent_first: counts } },
    { ...job, graphics: { ...job.graphics!, tokenUsage: summary } });
  expect(next).toEqual(summary);
  const html = renderToStaticMarkup(<TokenSummary usage={next}/>);
  expect(html).toContain(">300<");
  expect(html).toContain("mốc công bố");
  expect(html).not.toContain("chưa phân bổ");
  const fallback = renderToStaticMarkup(<TokenSummary usage={{ agent_first: counts }}/>);
  expect(fallback).toContain("Thiếu mốc đo");
  expect(fallback).not.toContain("Tạo kịch bản");
});

it("handles a new draft before any video job exists", () => {
  expect(videoUsage(newProject())).toBeUndefined();
});

it("shows live counters when the persisted draft is empty without counting polls twice", () => {
  const first = videoUsage(project, job);
  expect(first).toEqual({ script: counts, images: counts, animation: counts });
  const next = videoUsage({ ...project, tokenUsage: first }, job);
  expect(next).toEqual(first);
  const html = renderToStaticMarkup(<TokenSummary usage={next} />);
  expect(html).toContain(">450<");
  expect(html).toContain("Tổng pipeline");
});

it("retains measured stages while a response omits them and ignores another project's job", () => {
  const saved = { ...project, tokenUsage: { script: counts, images: counts } };
  expect(videoUsage(saved, { ...job, script: undefined, graphics: undefined })).toEqual(saved.tokenUsage);
  expect(videoUsage(project, { ...job, projectId: "other-project" })).toBeUndefined();
  expect(videoUsage(project, { ...job, id: "d".repeat(32) })).toBeUndefined();
});

it("replaces an older stage with the API's latest absolute counter", () => {
  const latest = { ...counts, output_tokens: 80, total_tokens: 200 };
  const response = { ...job, graphics: { ...job.graphics!, tokenUsage: { images: latest } } };
  expect(videoUsage({ ...project, tokenUsage: { images: counts } }, response)?.images).toEqual(latest);
});

it("explains why queued jobs have no token data and allows stopping them", () => {
  const html = renderToStaticMarkup(<TokenSummary queued usage={{}} />);
  expect(html).toContain("chưa phát sinh lượt gọi AI");
  expect(renderToStaticMarkup(<TokenSummary queued usage={{ script: counts }} />))
    .not.toContain("chưa phát sinh lượt gọi AI");
  const picker = renderToStaticMarkup(<StylePicker projectId={project.id} categoryId={project.categoryId} value={project.styleId}
    onCategoryChange={() => {}} onChange={() => {}} onGenerate={() => {}}
    busy canGenerate hasScript={false} />);
  const stopButton = picker.match(/<button[^>]*title="Dừng tác vụ tạo video đang chạy"[^>]*>[\s\S]*?<\/button>/)?.[0];
  expect(stopButton).toContain("Dừng");
  expect(stopButton).not.toContain("disabled");
});

it("keeps Stop available while busy even if generation inputs are unavailable", () => {
  const picker = renderToStaticMarkup(<StylePicker projectId={project.id} categoryId={project.categoryId} value={project.styleId}
    onCategoryChange={() => {}} onChange={() => {}} onGenerate={() => {}}
    busy canGenerate={false} hasScript={false} />);
  const stopButton = picker.match(/<button[^>]*title="Dừng tác vụ tạo video đang chạy"[^>]*>[\s\S]*?<\/button>/)?.[0];
  expect(stopButton).toContain("Dừng");
  expect(stopButton).not.toContain("disabled");
});

it("disables repeated clicks while cancellation is pending", () => {
  const picker = renderToStaticMarkup(<StylePicker projectId={project.id} categoryId={project.categoryId} value={project.styleId}
    onCategoryChange={() => {}} onChange={() => {}} onGenerate={() => {}}
    busy stopping canGenerate hasScript={false} />);
  const stopButton = picker.match(/<button[^>]*title="Dừng tác vụ tạo video đang chạy"[^>]*>[\s\S]*?<\/button>/)?.[0];
  expect(stopButton).toContain("Đang dừng…");
  expect(stopButton).toContain("disabled");
});
