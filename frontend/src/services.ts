import type {
  ProjectDraft,
  ExportConfig,
  RenderJob,
  VideoJob,
  ProjectState,
} from "./types";
import { usesRevisedScript } from "./types";
import type { ReferenceImage } from "./referenceImages";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(
      path,
      body === undefined
        ? undefined
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          },
    );
  } catch {
    throw new Error(
      "Không kết nối được máy chủ. Hãy kiểm tra API Python đang chạy và thử lại.",
    );
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new ApiError(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d) => d.msg).join(" · ")
          : "Máy chủ không thể xử lý yêu cầu. Hãy thử lại.",
      response.status,
    );
  }
  return data as T;
}

export const uploadImage = (projectId: string, image: ReferenceImage, dataUrl: string) =>
  api<{ id: string; number: number; kind: string; sha256: string }>("/api/images", {
    projectId, number: image.number, kind: image.kind || "reference", filename: image.name, dataUrl,
  });
export const createVideoJob = (p: ProjectDraft, images: ReferenceImage[]) =>
  api<VideoJob>("/api/videos", {
    projectId: p.id, content: p.sourceContent, categoryId: p.categoryId, styleId: p.styleId,
    images: images.map((image) => ({ number: image.number, kind: image.kind || "reference", imageId: image.serverId })),
    ...(usesRevisedScript({ ...p, referenceImages: images }) ? { scriptId: p.scriptId } : {}),
  });
export const getVideoJob = (id: string) => api<VideoJob>(`/api/videos/${id}`);
export const getProjectState = (projectId: string) =>
  api<ProjectState>(`/api/projects/${encodeURIComponent(projectId)}/state`);
export const cancelVideoJob = (id: string) => api<VideoJob>(`/api/videos/${id}/cancel`, {});
export const scriptStages: Record<string, string> = {
  queued: "Đang chờ tạo kịch bản…",
  validating: "AI đang kiểm tra nội dung…",
  classifying: "AI đang phân loại văn bản…",
  researching: "AI đang nghiên cứu chủ đề và tổng hợp nguồn…",
  designing: "AI đang thiết kế cấu tạo và chuyển động 3D…",
  generating: "AI đang tạo kịch bản…",
  normalizing: "Đang chuẩn hóa chú giải và ước tính thời lượng…",
  saving: "Đang lưu kịch bản…",
};
export const exportVideo = (snapshotId: string, config: ExportConfig) =>
  api<RenderJob>("/api/exports", { snapshotId, config });
export const getRenderJob = (id: string) => api<RenderJob>(`/api/exports/${id}`);
