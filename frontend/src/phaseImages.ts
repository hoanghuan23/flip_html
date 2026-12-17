import { numberReferenceImages, type ReferenceImage } from "./referenceImages";
import type { PhaseImage, Scene } from "./types";

export type PhaseGalleryImage = Pick<PhaseImage, "id" | "name" | "category" | "pose" | "transparent" | "url"> & {
  uploaded?: boolean;
};

export function phaseGalleryImages(scene: Scene, assets: PhaseImage[], references: ReferenceImage[]): PhaseGalleryImage[] {
  const seen = new Set<string>();
  const uniqueAssets = assets.filter((asset) => {
    // Pose aliases can share a PNG. Show each subject's artwork once per phase.
    const key = JSON.stringify([asset.assetId, asset.sha256 || asset.url]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  // Older drafts can still resolve explicit mentions in their visual description.
  const used = new Set(scene.illustrationNumbers ??
    [...scene.description.matchAll(/@image_([1-9][0-9]*)\b/g)].map((match) => Number(match[1])));
  const reviewed = new Set(assets.map((asset) => asset.illustrationNumber ??
    Number(/^UPLOADED_BACKGROUND_([1-9][0-9]*)$/.exec(asset.assetId)?.[1])));
  const uploads = numberReferenceImages(references)
    .filter((image) => image.kind === "illustration" && used.has(image.number) && !reviewed.has(image.number))
    .map((image) => ({
      id: `uploaded-illustration:${image.number}`, name: `@image_${image.number}`,
      category: "illustration", pose: "default", transparent: false, url: image.dataUrl, uploaded: true,
    }));
  return [...uniqueAssets, ...uploads];
}
