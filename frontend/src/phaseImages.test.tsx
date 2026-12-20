import { describe, expect, it } from "vitest";
import { galleryImages } from "./phaseImages";
import type { ReferenceImage } from "./referenceImages";
import { type PhaseImage, type Scene } from "./types";

const scene: Scene = { id: "1", name: "Giới thiệu", narration: "", description: "Xeko đứng bên trái.",
  duration: 5, illustrationNumbers: [1, 2, 10] };
const references: ReferenceImage[] = [1, 2, 3, 10].map((number) => ({
  id: `upload-${number}`, name: `image_${number}`, number,
  kind: number === 2 ? "reference" : "illustration", dataUrl: `data:image/png;base64,${btoa(String(number))}`,
}));

describe("image gallery", () => {
  it("shows each PNG once across phases while keeping visually distinct poses", () => {
    const happy: PhaseImage = { id: "xeko", assetId: "xeko", name: "Xeko", category: "character",
      pose: "default", transparent: true, url: "/happy.png", width: 620, height: 620, sha256: "a".repeat(64) };
    const thinking: PhaseImage = { ...happy, id: "xeko--pose-2", pose: "Suy nghĩ, tay phải đặt gần cằm",
      url: "/thinking.png", sha256: "b".repeat(64) };
    const ghost: PhaseImage = { ...happy, id: "xeko--pose-4", pose: "Trang phục ma quái",
      url: "/ghost.png", sha256: "c".repeat(64) };
    const other: PhaseImage = { ...happy, id: "other", assetId: "other", name: "Nhân vật khác" };
    const assets = [happy, { ...happy, id: "xeko--pose-1", pose: "Vui vẻ, mỉm cười nhẹ" },
      thinking, { ...thinking, id: "xeko--pose-3", pose: "Suy nghĩ, tay phải gần cằm", url: "/thinking-alias.png" },
      ghost, other];
    expect(galleryImages([scene, { ...scene, id: "2" }], assets, []).map((image) => image.url))
      .toEqual(["/happy.png", "/thinking.png", "/ghost.png"]);
    expect(assets).toHaveLength(6);
  });

  it("gathers illustrations used by any scene before graphics generation", () => {
    const scenes = [{ ...scene, illustrationNumbers: [1, 2] }, { ...scene, id: "2", illustrationNumbers: [1, 10] }];
    const images = galleryImages(scenes, [], references);
    expect(images.map((image) => image.name)).toEqual(["@image_1", "@image_10"]);
    expect(images.every((image) => image.category === "illustration" && image.uploaded)).toBe(true);
    expect(galleryImages([{ ...scene, id: "2", illustrationNumbers: [] }], [], references)).toEqual([]);
  });

  it("keeps generated images and shows an uploaded background only once", () => {
    const background: PhaseImage = { id: "UPLOADED_BACKGROUND_1", assetId: "UPLOADED_BACKGROUND_1",
      illustrationNumber: 1, name: "Ảnh nền @image_1", category: "background", pose: "default",
      transparent: false, url: "/background.png", width: 100, height: 100, sha256: "a".repeat(64) };
    const images = galleryImages([scene], [background], references);
    expect(images.map((image) => image.name)).toEqual(["Ảnh nền @image_1", "@image_10"]);
    expect(images[0].url).toBe("/background.png");
    expect(galleryImages([scene], [{ ...background, illustrationNumber: undefined }], references)
      .map((image) => image.name)).toEqual(images.map((image) => image.name));
  });

  it("supports old descriptions and matches image numbers exactly", () => {
    const legacy = { ...scene, illustrationNumbers: undefined, description: "Hiện @image_10 rồi @image_10." };
    expect(galleryImages([legacy], [], references).map((image) => image.name)).toEqual(["@image_10"]);
    expect(galleryImages([{ ...legacy, illustrationNumbers: [] }], [], references)).toEqual([]);
    expect(galleryImages([scene], [], [])).toEqual([]);
  });
});
