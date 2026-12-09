import { describe, expect, it } from "vitest";
import { phaseGalleryImages } from "./phaseImages";
import type { ReferenceImage } from "./referenceImages";
import { type PhaseImage, type Scene } from "./types";

const scene: Scene = { id: "1", name: "Giới thiệu", narration: "", description: "Xeko đứng bên trái.",
  duration: 5, illustrationNumbers: [1, 2, 10] };
const references: ReferenceImage[] = [1, 2, 3, 10].map((number) => ({
  id: `upload-${number}`, name: `image_${number}`, number,
  kind: number === 2 ? "reference" : "illustration", dataUrl: "data:image/png;base64,YQ==",
}));

describe("phase gallery uploads", () => {
  it("shows assembled character artwork and preserves expandable painted parts", () => {
    const character: PhaseImage = {id:"BOY",assetId:"BOY",name:"Cậu bé",category:"character",
      pose:"rig:three_quarter_right",transparent:true,url:"/boy.png",width:768,height:1024,sha256:"a".repeat(64),
      parts:[{id:"BOY--head",name:"Đầu",url:"/head.png"}]};
    const [image]=phaseGalleryImages(scene,[character],[]);
    expect(image.pose).toBe("Tư thế chuẩn · ba phần tư phải");
    expect(image.parts).toEqual(character.parts);
  });
  it("shows shared pose PNGs once per phase while keeping different artwork and subjects", () => {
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
    expect(phaseGalleryImages(scene, assets, []).map((image) => image.id))
      .toEqual(["xeko", "xeko--pose-2", "xeko--pose-4", "other"]);
    // A repeated subject still belongs in another phase; source pose data stays intact.
    expect(phaseGalleryImages({ ...scene, id: "2" }, [happy], [])).toEqual([happy]);
    expect(assets).toHaveLength(6);
  });

  it("selects phase-local illustrations before graphics generation", () => {
    const images = phaseGalleryImages(scene, [], references);
    expect(images.map((image) => image.name)).toEqual(["@image_1", "@image_10"]);
    expect(images.every((image) => image.category === "illustration" && image.uploaded)).toBe(true);
    expect(phaseGalleryImages({ ...scene, id: "2", illustrationNumbers: [] }, [], references)).toEqual([]);
  });

  it("keeps generated images and shows an uploaded background only once", () => {
    const background: PhaseImage = { id: "UPLOADED_BACKGROUND_1", assetId: "UPLOADED_BACKGROUND_1",
      illustrationNumber: 1, name: "Ảnh nền @image_1", category: "background", pose: "default",
      transparent: false, url: "/background.png", width: 100, height: 100, sha256: "a".repeat(64) };
    const images = phaseGalleryImages(scene, [background], references);
    expect(images.map((image) => image.name)).toEqual(["Ảnh nền @image_1", "@image_10"]);
    expect(images[0].url).toBe("/background.png");
    expect(phaseGalleryImages(scene, [{ ...background, illustrationNumber: undefined }], references)
      .map((image) => image.name)).toEqual(images.map((image) => image.name));
  });

  it("supports old descriptions and matches image numbers exactly", () => {
    const legacy = { ...scene, illustrationNumbers: undefined, description: "Hiện @image_10 rồi @image_10." };
    expect(phaseGalleryImages(legacy, [], references).map((image) => image.name)).toEqual(["@image_10"]);
    expect(phaseGalleryImages({ ...legacy, illustrationNumbers: [] }, [], references)).toEqual([]);
    expect(phaseGalleryImages(scene, [], [])).toEqual([]);
  });
});
