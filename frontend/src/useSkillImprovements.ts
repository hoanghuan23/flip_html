import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./services";
import { refreshStyleConfig } from "./styleConfig";
import { CHARACTER_LIBRARY_UPDATED } from "./characterKitApi";
import type { TokenCounts } from "./types";

export const improvementStyles = new Set(["character-cartoon", "art-svg", "data-visualization"]);
export interface ImprovementItem {
  id: string; number: number; title: string; before: string; after: string; rule: string;
  phaseIds: string[]; evidence: string[]; verification: "source" | "limited";
  applied: boolean; appliedRevision?: number;
}
export interface MediaReviewItem {
  id: string; number: number; kind: "pose" | "motion"; name: string;
  characterName: string; previewUrl: string;
}
export interface ImprovementSession {
  id: string; projectId: string; snapshotId: string; rootSnapshotId: string;
  styleId: string; styleName: string; styleRevision: number; revision: number;
  status: "idle" | "queued" | "running" | "succeeded" | "failed"; stage: string;
  error: string | null; outdated?: boolean; publication?: string;
  mediaPublication?: string;
  mediaReview?: {id: string; snapshotId: string; items: MediaReviewItem[]};
  updatedAt: string;
  operation?: {mediaReview?: {id: string}};
  analysis: {id: string; snapshotId: string; items: ImprovementItem[]; warnings: string[]} | null;
  messages: {id: string; role: "user" | "assistant"; text: string; analysisId: string | null}[];
  tokenUsage: {skill_improvements?: TokenCounts};
}
export const improvementStages: Record<string, string> = {
  queued: "Đang chờ xử lý…", analyzing: "AI đang đối chiếu các thay đổi…",
  summarizing: "Đang tổng hợp quy tắc có thể tái sử dụng…", preparing: "Đang chuẩn bị cập nhật Skill…",
  saving: "Đang kiểm tra và lưu Skill…",
  saving_media: "Đang xử lý các mục bạn đã chọn…",
};
const active = (session?: ImprovementSession) => session?.status === "queued" || session?.status === "running";

export function useSkillImprovements(projectId: string, snapshotId: string) {
  const [session, setSession] = useState<ImprovementSession>();
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const sessionRef = useRef(session);
  const mounted = useRef(false);
  const inFlight = useRef(false);
  const publication = useRef<string | undefined>(undefined);
  const mediaPublication = useRef<string | undefined>(undefined);
  const retry = useRef<{key: string; requestId: string; revision: number} | undefined>(undefined);

  function accept(value: ImprovementSession) {
    if (!mounted.current) return;
    const previous = sessionRef.current;
    if (previous?.id === value.id && value.revision < previous.revision) return;
    if (previous?.id === value.id && previous.revision === value.revision && value.updatedAt < previous.updatedAt) return;
    sessionRef.current = value; setSession(value);
    if (value.mediaPublication && value.mediaPublication !== mediaPublication.current) {
      mediaPublication.current = value.mediaPublication;
      window.dispatchEvent(new Event(CHARACTER_LIBRARY_UPDATED));
    }
    if (value.publication && value.publication !== publication.current) {
      publication.current = value.publication;
      void refreshStyleConfig().catch(() => {
        if (mounted.current) setError("Skill đã lưu nhưng chưa tải lại được thư viện phong cách. Hãy mở lại khung chat.");
      });
    }
  }

  async function open() {
    setLoading(true); setError("");
    try { accept(await api<ImprovementSession>("/api/skill-improvements", {projectId, snapshotId})); }
    catch (reason) { if (mounted.current) setError(reason instanceof Error ? reason.message : "Không mở được phiên cải tiến Skill."); }
    finally { if (mounted.current) setLoading(false); }
  }

  useEffect(() => {
    mounted.current = true;
    void open();
    return () => { mounted.current = false; };
    // Parent remounts this workspace when switching video roots.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, snapshotId]);

  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api<ImprovementSession>(`/api/skill-improvements/${session!.id}`);
        if (!cancelled) { accept(value); setError(""); }
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : "Tạm mất kết nối. Đang thử lại…");
      }
      if (!cancelled) timer = setTimeout(() => void poll(), active(sessionRef.current) ? 1500 : 4000);
    }
    timer = setTimeout(() => void poll(), active(session) ? 500 : 4000);
    return () => { cancelled = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.id, session?.status]);

  async function perform(text?: string) {
    const current = sessionRef.current;
    if (!current || inFlight.current || active(current)) return false;
    inFlight.current = true; setSubmitting(true); setError("");
    const mediaReviewId = current.mediaReview?.items.length ? current.mediaReview.id : undefined;
    const key = JSON.stringify([current.id, current.analysis?.id, mediaReviewId, text]);
    const pending = retry.current?.key === key ? retry.current : {
      key, requestId: crypto.randomUUID().replaceAll("-", ""), revision: current.revision,
    };
    retry.current = pending;
    try {
      const value = await api<ImprovementSession>(`/api/skill-improvements/${current.id}/${text === undefined ? "reanalyze" : "messages"}`,
        {revision: pending.revision, requestId: pending.requestId,
          ...(text === undefined ? {} : {text, analysisId: current.analysis?.id, mediaReviewId})});
      accept(value); retry.current = undefined;
      return true;
    } catch (reason) {
      if (mounted.current) setError(reason instanceof Error ? reason.message : "Không gửi được yêu cầu.");
      if (reason instanceof ApiError && reason.status === 409) {
        retry.current = undefined;
        try { accept(await api<ImprovementSession>(`/api/skill-improvements/${current.id}`)); } catch { /* Keep the previous list. */ }
      }
      return false;
    } finally {
      inFlight.current = false;
      if (mounted.current) setSubmitting(false);
    }
  }

  return {session, loading, error: error || session?.error || "", busy: loading || submitting || active(session),
    send: (text: string) => perform(text), reanalyze: () => perform(), retryOpen: open};
}
