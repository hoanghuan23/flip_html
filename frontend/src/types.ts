import {
  defaultCategoryId,
  defaultStyleId,
  restoreCategory,
  restoreStyle,
  styleForCategory,
  type CategoryId,
  type StyleId,
} from "./styleConfig";
import { numberReferenceImages, validReferenceImages, type ReferenceImage } from "./referenceImages";
export type { CategoryId, StyleId } from "./styleConfig";
export interface Annotation {
  text: string;
  target: string;
  action_index?: number | null;
  cue?: string | null;
}
export interface ScriptReview {
  input_type?: "general_script" | "visual_script" | "topic" | "detailed_script" | "legacy";
  research?: {
    status: "sources_reported" | "unverified" | "not_required";
    sources: { title: string; url: string; claims: string[] }[];
    summary?: string;
  };
  warnings?: string[];
}
export interface Scene {
  id: string;
  name: string;
  narration: string;
  description: string;
  duration: number;
  voiceover?: string;
  annotations?: Annotation[];
  duration_status?: "estimated";
  illustrationNumbers?: number[];
}
export interface TokenCounts {
  checkpoint?: boolean;
  input_tokens: number;
  output_tokens: number;
  cached_input_tokens: number;
  total_tokens: number;
  requests: number;
  unknown_requests: number;
  fresh_input_tokens?: number;
  model_steps?: number;
  tool_calls?: number;
  image_tool_calls?: number;
  unknown_model_steps_requests?: number;
  unknown_tool_calls_requests?: number;
  model_profiles?: Record<string, number>;
  unknown_image_tool_calls_requests?: number;
}
export interface TokenUsage extends TokenCounts {
  phases?: Record<string, TokenCounts>;
  shared?: TokenCounts;
}
export const pipelineStages = ["script", "graphics", "images", "character_plan", "character_images",
  "character_review", "animation", "visual_review", "script_edits", "phase_edits", "narration", "agent_first"] as const;
export type PipelineUsage = Partial<Record<typeof pipelineStages[number], TokenUsage>>;

function validTokenCounts(value: unknown): value is TokenCounts {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const row = value as TokenCounts;
  return (row.checkpoint === undefined || typeof row.checkpoint === "boolean") &&
    (["input_tokens", "output_tokens", "cached_input_tokens", "total_tokens", "requests", "unknown_requests"] as const)
    .every((field) => Number.isSafeInteger(row[field]) && row[field] >= 0) &&
    row.cached_input_tokens <= row.input_tokens && row.unknown_requests <= row.requests &&
    row.total_tokens === row.input_tokens + row.output_tokens &&
    (["fresh_input_tokens", "model_steps", "tool_calls", "image_tool_calls",
      "unknown_model_steps_requests", "unknown_tool_calls_requests", "unknown_image_tool_calls_requests"] as const)
      .every((field) => row[field] === undefined || (Number.isSafeInteger(row[field]) && row[field]! >= 0)) &&
    (row.model_profiles === undefined || (!!row.model_profiles && typeof row.model_profiles === "object" &&
      !Array.isArray(row.model_profiles) && Object.values(row.model_profiles)
        .every(count => Number.isSafeInteger(count) && count > 0))) &&
    (row.fresh_input_tokens === undefined || row.fresh_input_tokens === row.input_tokens - row.cached_input_tokens);
}

export function validTokenUsage(value: unknown): value is PipelineUsage {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  return Object.entries(value).every(([key, value]) => {
    const row = value as TokenUsage;
    return pipelineStages.some(stage => stage === key) && validTokenCounts(value) &&
    (row.shared === undefined || validTokenCounts(row.shared)) &&
    (row.phases === undefined || (!!row.phases && typeof row.phases === "object" && !Array.isArray(row.phases) &&
      Object.keys(row.phases).length <= 100 && Object.entries(row.phases).every(([id, phase]) =>
        !!id && id.length <= 100 && validTokenCounts(phase))));
  });
}

export interface ScriptJob {
  baseScriptId?: string;
  tokenUsage?: PipelineUsage;
  id: string;
  projectId: string;
  status: "queued" | "running" | "succeeded" | "rejected" | "failed" | "cancelled";
  stage: string;
  error: string | null;
  result: ({ title: string; scenes: Scene[]; sourceContent?: string } & ScriptReview) | null;
}
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}
export interface PreviewSnapshot {
  agentFirst?: boolean;
  baseSnapshotId?: string;
  scriptTitleChanged?: boolean;
  imagePreviews?: GraphicsJob["previews"];
  editSessionId?: string;
  rootSnapshotId?: string;
  styleRevision?: number;
  assetMode?: "code" | "mixed";
  complete?: boolean;
  totalPhases?: number;
  tokenUsage?: PipelineUsage;
  id: string;
  revision: string;
  projectId: string;
  duration: number;
  width: number;
  height: number;
  phases: { id: string; name: string; duration: number; url: string; audio?: {url: string; duration: number};
    fallback?: "limited_motion" | "storyboard"; visualReview?: "needs_review" }[];
  assets?: { path: string; url: string; kind?: string; label?: string; phaseId?: string }[];
  /** Background track looped under the narration; null when switched off. */
  music?: { id: string; name: string; url: string; volume: number } | null;
  sourceSignature?: string;
  scriptId?: string;
  categoryId?: CategoryId;
  styleId?: StyleId;
  renderer?: string;
}
/** A graphics result is only a playable snapshot once it has an ID and a phase list. */
export function isPreviewSnapshot(value: unknown): value is PreviewSnapshot {
  const snapshot = value as Partial<PreviewSnapshot> | null | undefined;
  return !!snapshot && typeof snapshot === "object" && typeof snapshot.id === "string" &&
    /^[a-f0-9]{32}$/.test(snapshot.id) && Array.isArray(snapshot.phases);
}
export interface CharacterTask {
  assetId: string;
  name: string;
  total: number;
  completed: number;
  generated: number;
  reused: number;
  step: "waiting" | "lookup" | "planning" | "generating" | "slicing" | "reviewing" | "repairing" | "done" | "failed";
  phase?: string | number;
  kind?: "pose" | "motion";
  frames?: number | null;
  retry?: boolean;
  startedAt?: string;
  timingsMs?: Record<string, number>;
}

export interface CharacterProgress {
  stage: "preparing" | "aligning" | "speech" | "done" | "failed";
  startedAt: string;
  elapsedMs: number;
  actors: CharacterTask[];
}

export interface GraphicsJob {
  characterProgress?: CharacterProgress;
  tokenUsage?: PipelineUsage;
  id: string;
  projectId: string;
  status: "queued" | "running" | "awaiting_confirmation" | "succeeded" | "failed" | "cancelled";
  stage: string;
  completed: number;
  total: number;
  error: string | null;
  result: PreviewSnapshot | null;
  sourceSignature?: string;
  confirmed?: boolean;
  previews?: { id: string; name: string; complete: boolean; assets: PhaseImage[] }[];
}
export interface PhaseImage {
  id: string;
  assetId: string;
  name: string;
  category: string;
  pose: string;
  transparent: boolean;
  url: string;
  width: number;
  height: number;
  sha256: string;
  illustrationNumber?: number;
}
export interface ExportConfig {
  filename: string;
  fps: 30;
  quality: "delivery";
}
export interface RenderJob {
  id: string;
  snapshotId: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage: string;
  createdAt: string;
  startedAt?: string;
  config: ExportConfig;
  duration: number;
  width: number;
  height: number;
  error: string | null;
  progress?: number | null;
  result: { videoUrl: string; downloadUrl: string; bytes: number } | null;
}
export interface VideoJob {
  id: string;
  updatedAt?: string;
  request?: { content: string };
  projectId: string;
  categoryId: CategoryId;
  styleId: StyleId;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage: "script" | "graphics" | "export" | "completed" | "failed" | "cancelled";
  error: string | null;
  script?: ScriptJob;
  graphics?: GraphicsJob;
  export?: RenderJob;
}
export interface ProjectTask {
  id: string;
  type: "video" | "script" | "graphics" | "export" | "phase_edit" | "animation_edit";
  status: string;
  stage: string | null;
  progress: number | null;
  error: string | null;
}
export interface ProjectState {
  projectId: string;
  activeTask: ProjectTask | null;
  activeTasks: ProjectTask[];
  video: VideoJob | null;
  script: ScriptJob | null;
  graphics: GraphicsJob | null;
  preview: PreviewSnapshot | null;
  export: (RenderJob & { fileAvailable: boolean }) | null;
  lastSuccessfulExport: (RenderJob & { fileAvailable: true }) | null;
  phaseEdit: {
    id: string;
    revision: number;
    status: string;
    stage: string;
    error: string | null;
    operation: { id: string; phaseId: string; baseSnapshotId: string } | null;
    tokenUsage: PipelineUsage | null;
  } | null;
  operation?: { id: string; projectId: string; operationKind: "script" | "html"; status: string; stage?: string;
    error?: string | null } | null;
  latestSnapshot?: PreviewSnapshot | null;
  exportStale?: boolean;
  error: string | null;
}
export interface ProjectDraft {
  scriptRevision?: { parentId: string; sourceSignature: string };
  phaseEditSessionId?: string;
  phaseEditBusy?: boolean;
  lastSuccessfulExportId?: string;
  tokenUsage?: PipelineUsage;
  id: string;
  title: string;
  sourceContent: string;
  sourceFilename?: string;
  referenceImages?: ReferenceImage[];
  lastReferenceImageNumber?: number;
  categoryId: CategoryId;
  styleId: StyleId;
  scenes: Scene[];
  scriptReview?: ScriptReview;
  messages: ChatMessage[];
  updatedAt: string;
  snapshot?: PreviewSnapshot;
  jobId?: string;
  scriptJobId?: string;
  scriptId?: string;
  graphicsJobId?: string;
  graphicsPreviewId?: string;
  videoJobId?: string;
}
export const scriptSourceSignature = (p: Pick<ProjectDraft, "sourceContent" | "referenceImages">) => JSON.stringify({
  content: p.sourceContent,
  images: (p.referenceImages ?? []).map(image => ({ number: image.number, kind: image.kind || "reference", imageId: image.serverId })),
});
export const usesRevisedScript = (p: ProjectDraft) => !!p.scriptId &&
  p.scriptRevision?.sourceSignature === scriptSourceSignature(p);
export const defaultConfig: ExportConfig = {
  filename: "video-cua-toi",
  fps: 30,
  quality: "delivery",
};
export const newProject = (): ProjectDraft => ({
  id: crypto.randomUUID(),
  title: "Dự án chưa đặt tên",
  sourceContent: "",
  categoryId: defaultCategoryId,
  styleId: styleForCategory(defaultCategoryId, defaultStyleId),
  scenes: [],
  messages: [],
  updatedAt: new Date().toISOString(),
});
export const previewInput = (p: ProjectDraft) => ({
  projectId: p.id,
  scriptId: p.scriptId,
  categoryId: p.categoryId,
  styleId: p.styleId,
});
export const signature = (p: ProjectDraft) => JSON.stringify(previewInput(p));

export function safeSourceUrl(value: unknown): value is string {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && !!url.hostname && !url.username && !url.password;
  } catch { return false; }
}

function annotationsValid(value: unknown): value is Annotation[] {
  return Array.isArray(value) && value.every((note) => note &&
    typeof note.text === "string" && !!note.text.trim() && note.text.length <= 200 &&
    typeof note.target === "string" && !!note.target.trim() &&
    (note.action_index == null || (Number.isSafeInteger(note.action_index) && note.action_index >= 0)) &&
    (note.cue == null || (typeof note.cue === "string" && !!note.cue.trim())));
}

function reviewValid(value: unknown): value is ScriptReview {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const review = value as ScriptReview;
  const research = review.research;
  return (review.input_type === undefined || ["general_script", "visual_script", "topic", "detailed_script", "legacy"].includes(review.input_type)) &&
    (review.warnings === undefined || (Array.isArray(review.warnings) && review.warnings.every((w) => typeof w === "string" && !!w.trim()))) &&
    (research === undefined || (!!research &&
      ["sources_reported", "unverified", "not_required"].includes(research.status) &&
      (research.summary === undefined || typeof research.summary === "string") &&
      Array.isArray(research.sources) &&
      (research.status === "sources_reported" ? research.sources.length > 0 : research.sources.length === 0) &&
      research.sources.every((source) => source && typeof source.title === "string" && !!source.title.trim() &&
        safeSourceUrl(source.url) && Array.isArray(source.claims) && source.claims.length > 0 &&
        source.claims.every((claim) => typeof claim === "string" && !!claim.trim()))));
}

export function sceneValid(s: Scene) {
  return (
    !!s.name.trim() &&
    s.name.length <= 160 &&
    s.narration.length <= 2000 &&
    (s.voiceover === undefined || (typeof s.voiceover === "string" && s.voiceover.length <= 10000)) &&
    (s.annotations === undefined || (annotationsValid(s.annotations) && s.annotations.every((note) =>
      !note.cue || !!s.voiceover?.includes(note.cue)))) &&
    (s.duration_status === undefined || s.duration_status === "estimated") &&
    (s.illustrationNumbers === undefined || (Array.isArray(s.illustrationNumbers) &&
      s.illustrationNumbers.length <= 100 && s.illustrationNumbers.every((number) =>
        Number.isSafeInteger(number) && number > 0 && number <= 10000) &&
      new Set(s.illustrationNumbers).size === s.illustrationNumbers.length)) &&
    s.description.length <= 3000 &&
    Number.isFinite(s.duration) &&
    s.duration > 0 &&
    s.duration <= 120
  );
}
export function parseDraft(value: unknown): ProjectDraft {
  if (!value || typeof value !== "object")
    throw new Error("Bản nháp không hợp lệ.");
  const p = value as ProjectDraft;
  const savedStyle = restoreStyle(p.styleId);
  const savedCategory = p.categoryId === undefined ? defaultCategoryId : restoreCategory(p.categoryId);
  const categoryId = savedCategory === "" ? defaultCategoryId : savedCategory;
  if (
    typeof p.id !== "string" ||
    !p.id ||
    typeof p.title !== "string" ||
    !p.title.trim() ||
    p.title.length > 160 ||
    typeof p.sourceContent !== "string" ||
    (p.scriptReview !== undefined && !reviewValid(p.scriptReview)) ||
    (p.referenceImages !== undefined && !validReferenceImages(p.referenceImages)) ||
    (p.lastReferenceImageNumber !== undefined &&
      (!Number.isSafeInteger(p.lastReferenceImageNumber) || p.lastReferenceImageNumber < 0)) ||
    savedStyle === undefined ||
    categoryId === undefined ||
    !Array.isArray(p.scenes) ||
    p.scenes.length > 100 ||
    !Array.isArray(p.messages) ||
    !p.messages.every(
      (m) =>
        m &&
        typeof m.id === "string" &&
        ["user", "assistant"].includes(m.role) &&
        typeof m.text === "string",
    ) ||
    !p.scenes.every(
      (s) =>
        s &&
        typeof s.id === "string" &&
        !!s.id &&
        s.id.length <= 100 &&
        typeof s.name === "string" &&
        typeof s.narration === "string" &&
        typeof s.description === "string" &&
        sceneValid(s),
    ) ||
    new Set(p.scenes.map((s) => s.id)).size !== p.scenes.length ||
    p.scenes.reduce((n, s) => n + s.duration, 0) > 1800
  )
    throw new Error("File JSON không đúng định dạng bản nháp AI Video Studio.");
  const referenceImages = p.referenceImages && numberReferenceImages(p.referenceImages);
  // Rebuild optional data explicitly; imported files never supply playable URLs.
  return {
    id: p.id,
    title: p.title,
    sourceContent: p.sourceContent,
    referenceImages: referenceImages?.map(({ id, name, dataUrl, number, kind, serverId }) => ({
      id, name, dataUrl, number, ...(kind ? { kind } : {}), ...(serverId ? { serverId } : {}),
    })),
    lastReferenceImageNumber: Math.max(p.lastReferenceImageNumber ?? 0,
      ...(referenceImages ?? []).map((image) => image.number)),
    scriptId:
      typeof p.scriptId === "string" && /^[a-f0-9]{32}$/.test(p.scriptId)
        ? p.scriptId : undefined,
    scriptRevision: p.scriptRevision && /^[a-f0-9]{32}$/.test(p.scriptRevision.parentId) &&
      typeof p.scriptRevision.sourceSignature === "string" ? p.scriptRevision : undefined,
    categoryId,
    // Fill previously empty selections while retaining nonempty legacy style IDs.
    styleId: savedStyle || styleForCategory(categoryId, defaultStyleId),
    scenes: p.scenes,
    scriptReview: p.scriptReview,
    tokenUsage: validTokenUsage(p.tokenUsage) ? p.tokenUsage : undefined,
    phaseEditSessionId: typeof p.phaseEditSessionId === "string" && /^[a-f0-9]{32}$/.test(p.phaseEditSessionId) ? p.phaseEditSessionId : undefined,
    phaseEditBusy: p.phaseEditBusy === true,
    lastSuccessfulExportId: typeof p.lastSuccessfulExportId === "string" && /^[a-f0-9]{32}$/.test(p.lastSuccessfulExportId) ? p.lastSuccessfulExportId : undefined,
    messages: p.messages,
    updatedAt: new Date().toISOString(),
    sourceFilename:
      typeof p.sourceFilename === "string" ? p.sourceFilename : undefined,
  };
}
