import { describe, expect, it } from "vitest";
import { isPreviewSnapshot, newProject, parseDraft, sceneValid, signature } from "./types";
import { api, createVideoJob, getVideoJob } from "./services";
import { afterEach, vi } from "vitest";
import { defaultCategoryId, defaultStyleId, restoreStyle, styleForCategory } from "./styleConfig";

describe("draft and snapshot contracts", () => {
  it("does not treat an image-only graphics result as a playable snapshot", () => {
    expect(isPreviewSnapshot({ assets: [{ path: "a.png", url: "/a.png" }] })).toBe(false);
    expect(isPreviewSnapshot(null)).toBe(false);
    expect(isPreviewSnapshot({ id: "a".repeat(32) })).toBe(false);
    expect(isPreviewSnapshot({ id: "a".repeat(32), phases: [] })).toBe(true);
  });

  it("preserves saved IDs and keeps local images out of snapshot signatures", () => {
    const p = {...newProject(), categoryId: "3D", styleId: "3D-Motion-InFographic"};
    expect(parseDraft(p).styleId).toBe(p.styleId);
    for (const name of ["3D-Motion-Infographic", "3D-Motion_Infographic"])
      expect(restoreStyle(name)).toBe(name);
    const image = {id:"photo", name:"photo.png", number:7, dataUrl:"data:image/png;base64,aGVsbG8="};
    const before = signature({...p, referenceImages:[image]});
    expect(before).not.toContain("base64");
    expect(before).not.toContain("referenceImages");
    expect(signature(p)).toBe(before);
    expect(signature({...p, referenceImages:[{...image,dataUrl:"data:image/png;base64,Yg=="}]})).toBe(before);
    expect(signature({...p, referenceImages:[{...image,number:2}]})).toBe(before);
  });
  it("accepts only a versioned project shape with valid scenes", () => {
    const p = newProject();
    expect(parseDraft(p).title).toBe(p.title);
    expect(() =>
      parseDraft({ ...p, scenes: [{ id: "x", name: "Cảnh", duration: 0 }] }),
    ).toThrow();
    expect(() => parseDraft({ ...p, styleId: "../unknown" })).toThrow();
  });
  it("restores silent video scripts with empty voiceover", () => {
    const project = {
      ...newProject(),
      scriptReview: { input_type: "visual_script", research: { status: "not_required", sources: [] } },
      scenes: [{ id: "1", name: "Chạy trong rừng", narration: "Cảnh rượt đuổi",
        description: "Xeko chạy từ trái sang phải, gấu đen đuổi theo.",
        voiceover: "", annotations: [], duration: 6, duration_status: "estimated" }],
    };
    const restored = parseDraft(project);
    expect(restored.scriptReview?.input_type).toBe("visual_script");
    expect(restored.scenes[0].voiceover).toBe("");
    expect(sceneValid(restored.scenes[0])).toBe(true);
  });
  it("invalidates preview on renderable edits, preserving chat-only changes", () => {
    const p = newProject();
    expect(
      signature({ ...p, messages: [{ id: "x", role: "user", text: "Chào" }] }),
    ).toBe(signature(p));
    expect(signature({ ...p, styleId: "outlined-cartoon" })).not.toBe(
      signature(p),
    );
    expect(signature({ ...p, categoryId: "economy_finance" })).not.toBe(signature(p));
    expect(signature({ ...p, title: "Mới" })).toBe(signature(p));
    expect(signature({ ...p, scriptId: "a".repeat(32) })).not.toBe(signature(p));
    expect(
      sceneValid({
        id: "x",
        name: "Cảnh",
        narration: "",
        description: "",
        duration: NaN,
      }),
    ).toBe(false);
  });
  it("restores editable data without trusting URLs from an imported file", () => {
    const p = newProject();
    const imported = parseDraft({
      ...p,
      snapshot: { id: "bad", url: "https://invalid" },
      jobId: "bad",
    });
    expect(imported.snapshot).toBeUndefined();
    expect(imported.jobId).toBeUndefined();
  });
  it("restores reference images per project and rejects external or executable image URLs", () => {
    const p = newProject();
    const image = { id: "photo-1", name: "tham-khao.png", dataUrl: "data:image/png;base64,aGVsbG8=" };
    expect(parseDraft({ ...p, referenceImages: [image] }).referenceImages).toEqual([{ ...image, name: "image_1", number: 1 }]);
    expect(parseDraft(p).referenceImages).toBeUndefined();
    for (const dataUrl of ["https://untrusted/image.png", "javascript:alert(1)", "data:image/svg+xml;base64,aGVsbG8="]) {
      expect(() => parseDraft({ ...p, referenceImages: [{ ...image, dataUrl }] })).toThrow();
    }
    expect(() => parseDraft({ ...p, referenceImages: [image, image] })).toThrow();
    const images = Array.from({ length: 12 }, (_, i) => ({ ...image, id: String(i) }));
    expect(parseDraft({ ...p, referenceImages: images }).referenceImages).toEqual(images.map((image, i) => ({ ...image, name: `image_${i + 1}`, number: i + 1 })));
  });
  it("keeps image references stable after deletion and draft restoration", () => {
    const p = newProject();
    const image = { id: "photo-1", name: "anh.png", dataUrl: "data:image/png;base64,aGVsbG8=" };
    const legacy = parseDraft({ ...p, referenceImages: [image, { ...image, id: "photo-2" }, { ...image, id: "photo-3" }] });
    expect(legacy.referenceImages?.map((image) => image.number)).toEqual([1, 2, 3]);
    const restored = parseDraft({ ...legacy, referenceImages: legacy.referenceImages?.slice(0, 1) });
    expect(restored.referenceImages?.[0].number).toBe(1);
    expect(restored.lastReferenceImageNumber).toBe(3);
    expect(parseDraft({ ...restored, referenceImages: [] }).lastReferenceImageNumber).toBe(3);
    expect(() => parseDraft({ ...p, referenceImages: [{ ...image, number: 1 }, { ...image, id: "other", number: 1 }] })).toThrow();
  });
});
describe("category style configuration", () => {
  it("starts with the configured defaults and fills empty saved selections", () => {
    const project = newProject();
    expect(project.categoryId).toBe(defaultCategoryId);
    expect(project.styleId).toBe(defaultStyleId);
    expect(parseDraft({ ...project, categoryId: "", styleId: "" })).toMatchObject({
      categoryId: defaultCategoryId, styleId: defaultStyleId,
    });
    expect(styleForCategory("", "")).toBe("");
  });
  it("preserves scenes in older drafts with legacy visual presets", () => {
    const p = newProject();
    const scene = {
      id: "kept",
      name: "Cảnh cũ",
      narration: "Nội dung cũ",
      description: "",
      duration: 3,
    };
    const imported = parseDraft({
      ...p,
      categoryId: undefined,
      styleId: "cartoon",
      scenes: [scene],
    });
    expect(imported.styleId).toBe("cartoon");
    expect(imported.scenes).toEqual([scene]);
    expect(parseDraft({ ...p, categoryId: "all_styles", styleId: "flat" }).styleId).toBe("flat");
    expect(parseDraft({ ...p, categoryId: "education_entertainment", styleId: "art-svg", scenes: [scene] }))
      .toMatchObject({ categoryId: "all_styles", styleId: "art-svg", scenes: [scene] });
  });
});
describe("video API boundary", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("posts user content to the Python backend and polls its job", async () => {
    const project = { ...newProject(), sourceContent: "Ý tưởng của tôi" };
    const job = { id: "a".repeat(32), projectId: project.id, status: "queued", stage: "script", error: null };
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(job)));
    vi.stubGlobal("fetch", fetchMock);
    expect(await createVideoJob(project, [])).toEqual(job);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/videos");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      projectId: project.id, content: project.sourceContent, categoryId: project.categoryId,
      styleId: project.styleId, images: [],
    });
    expect(await getVideoJob(job.id)).toEqual(job);
    expect(fetchMock.mock.calls[1][0]).toBe(`/api/videos/${job.id}`);
  });
  it("reports a missing job and a network failure without demo fallback", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Không tìm thấy tác vụ" }), { status: 404 })));
    await expect(getVideoJob("a".repeat(32))).rejects.toThrow("Không tìm thấy tác vụ");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    await expect(api("/api/videos")).rejects.toThrow("Không kết nối được máy chủ");
  });
  it("keeps safe canonical references but never resumes imported pending jobs", () => {
    const p = newProject();
    const id = "b".repeat(32);
    expect(parseDraft({ ...p, scriptId: id, scriptJobId: id }).scriptId).toBe(id);
    expect(parseDraft({ ...p, scriptJobId: id }).scriptJobId).toBeUndefined();
    expect(parseDraft({ ...p, scriptId: "https://untrusted" }).scriptId).toBeUndefined();
  });
});

describe("video generation contract", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("submits uploaded image IDs without local image data or a stale script", async () => {
    const project = { ...newProject(), scriptId: "c".repeat(32), referenceImages: [
      {id: "local-photo", name: "photo.png", number: 1, serverId: "e".repeat(32), dataUrl: "data:image/png;base64,aGVsbG8="},
    ] };
    const job = { id: "d".repeat(32), projectId: project.id, status: "queued", stage: "script", error: null };
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(job)));
    vi.stubGlobal("fetch", fetchMock);
    expect(await createVideoJob(project, project.referenceImages)).toEqual(job);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      projectId: project.id, content: project.sourceContent, categoryId: project.categoryId, styleId: project.styleId,
      images: [{ number: 1, kind: "reference", imageId: project.referenceImages[0].serverId }],
    });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/videos");
  });
  it("does not resume graphics tasks supplied by imported draft JSON", () => {
    const project = { ...newProject(), graphicsJobId: "a".repeat(32), graphicsPreviewId: "b".repeat(32) };
    expect(parseDraft(project).graphicsJobId).toBeUndefined();
    expect(parseDraft(project).graphicsPreviewId).toBeUndefined();
  });
});
