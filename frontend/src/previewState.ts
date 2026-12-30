import {scriptSourceSignature, type ProjectDraft} from "./types";
import {restoreCategory, styleRevision} from "./styleConfig";

/** Signatures describe inputs; JSON formatting/key order does not change them. */
export function previewMatchesSource(project: ProjectDraft, snapshot = project.snapshot): boolean {
  if (!snapshot) return false;
  // Agent-first snapshots created before sourceSignature was added still carry
  // the canonical identity fields directly on the snapshot.
  if (typeof snapshot.sourceSignature !== "string") {
    return snapshot.projectId === project.id && snapshot.scriptId === project.scriptId &&
      restoreCategory(snapshot.categoryId) === project.categoryId && snapshot.styleId === project.styleId;
  }
  try {
    const source = JSON.parse(snapshot.sourceSignature);
    return !!source && typeof source === "object" && !Array.isArray(source) &&
      source.projectId === project.id && source.scriptId === project.scriptId &&
      restoreCategory(source.categoryId) === project.categoryId && source.styleId === project.styleId;
  } catch {
    return false;
  }
}

export function isPhaseEditPreview(project: ProjectDraft, snapshot = project.snapshot): boolean {
  if (!snapshot) return false;
  return snapshot.projectId === project.id && (!project.scriptRevision || snapshot.scriptId === project.scriptId) &&
    !!snapshot.editSessionId && !!snapshot.rootSnapshotId &&
    (!project.phaseEditSessionId || project.phaseEditSessionId === snapshot.editSessionId);
}

export function previewNeedsUpdate(project: ProjectDraft): boolean {
  const snapshot = project.snapshot;
  if (!snapshot) return false;
  if (project.scriptRevision && (snapshot.scriptId !== project.scriptId ||
      project.scriptRevision.sourceSignature !== scriptSourceSignature(project))) return true;
  // A phase edit is a standalone rendered revision, exported with its saved
  // screenplay/style even when the generation controls now point elsewhere.
  if (isPhaseEditPreview(project, snapshot)) return false;
  if (!previewMatchesSource(project, snapshot)) return true;
  // Older snapshots predate style revisions. Keep their saved render usable.
  return snapshot.styleRevision != null && snapshot.styleRevision !== styleRevision(snapshot.styleId ?? project.styleId);
}
export function isCompiledPreview(renderer?: string) {
  return !!renderer && (renderer.startsWith("motion-canvas-") || renderer === "three-js-v1");
}
