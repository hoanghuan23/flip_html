import { numberReferenceImages, type ReferenceImage } from "./referenceImages";
import type { PhaseImage, Scene } from "./types";

type GalleryImage = Pick<PhaseImage, "name" | "category" | "pose" | "transparent" | "url"> & {
  uploaded?: boolean;
};

export function galleryImages(scenes: Scene[], assets: PhaseImage[], references: ReferenceImage[]): GalleryImage[] {
  const seen = new Set<string>();
  const firstOccurrence = (key: string) => {
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  };
  const uniqueAssets = assets.filter((asset) => firstOccurrence(asset.sha256 || asset.url));
  // Older drafts can still resolve explicit mentions in their visual description.
  const used = new Set(scenes.flatMap((scene) => scene.illustrationNumbers ??
    [...scene.description.matchAll(/@image_([1-9][0-9]*)\b/g)].map((match) => Number(match[1]))));
  const reviewed = new Set(assets.map((asset) => asset.illustrationNumber ??
    Number(/^UPLOADED_BACKGROUND_([1-9][0-9]*)$/.exec(asset.assetId)?.[1])));
  const uploads = numberReferenceImages(references)
    .filter((image) => image.kind === "illustration" && used.has(image.number) && !reviewed.has(image.number)
      && firstOccurrence(image.dataUrl))
    .map((image) => ({
      name: `@image_${image.number}`,
      category: "illustration", pose: "default", transparent: false, url: image.dataUrl, uploaded: true,
    }));
  return [...uniqueAssets, ...uploads];
}
