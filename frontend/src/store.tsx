import {
  createContext,
  useContext,
  useEffect,
  useReducer,
  useState,
  useCallback,
  useRef,
  type ReactNode,
} from "react";
import { newProject, parseDraft, scriptSourceSignature, type ProjectDraft } from "./types";
import { api } from "./services";

const KEY = "ai-video-studio:v1";
export interface State {
  projects: ProjectDraft[];
  activeId: string;
  deletedIds: string[];
}
type Action =
  | { type: "patch"; id: string; patch: Partial<ProjectDraft>;
      guard?: { videoJobId?: string; scriptId?: string; snapshotId?: string; requestId?: string; sourceSignature?: string } }
  | { type: "add"; project: ProjectDraft }
  | { type: "recover"; projects: ProjectDraft[] }
  | { type: "open" | "delete"; id: string };
export function restoreProject(p: ProjectDraft): ProjectDraft {
  const validated = parseDraft(p);
  const validId = (id?: string) => typeof id === "string" && /^[a-f0-9]{32}$/.test(id) ? id : undefined;
  return {
    ...validated,
    updatedAt: typeof p.updatedAt === "string" && Number.isFinite(Date.parse(p.updatedAt)) ? p.updatedAt : validated.updatedAt,
    videoJobId: validId(p.videoJobId), scriptJobId: validId(p.scriptJobId),
    graphicsJobId: validId(p.graphicsJobId), graphicsPreviewId: validId(p.graphicsPreviewId),
    jobId: validId(p.jobId),
    pendingScriptRevision: p.pendingScriptRevision &&
      p.pendingScriptRevision.projectId === validated.id && validId(p.pendingScriptRevision.baseScriptId) &&
      validId(p.pendingScriptRevision.requestId) && typeof p.pendingScriptRevision.instruction === "string" &&
      typeof p.pendingScriptRevision.sourceSignature === "string" &&
      ["all", "scene"].includes(p.pendingScriptRevision.scope) &&
      p.pendingScriptRevision.operation === "edit"
      ? { ...p.pendingScriptRevision, jobId: validId(p.pendingScriptRevision.jobId) } : undefined,
    snapshot: p.snapshot && validId(p.snapshot.id) && Array.isArray(p.snapshot.phases) ? {
      ...p.snapshot,
      phases: p.snapshot.phases.map((phase, i) => ({
        ...phase,
        url: `/api/previews/${p.snapshot!.id}/${phase.url?.match(/\/(phase_[1-9]\d*\.html)$/)?.[1] ?? `phase_${i + 1}.html`}`,
        audio: phase.audio && /\/assets\/audio\/(?:[a-f0-9]{64}|phase_[1-9][0-9]*)\.(?:mp3|wav|ogg)$/.test(phase.audio.url)
          ? { ...phase.audio, url: `/api/previews/${p.snapshot!.id}/assets/audio/${phase.audio.url.split("/").pop()}` }
          : undefined,
      })),
    } : undefined,
  };
}
function initial(): State {
  try {
    const stored = JSON.parse(localStorage.getItem(KEY) || "null");
    if (
      stored?.version === 1 &&
      Array.isArray(stored.projects) &&
      stored.projects.length
    ) {
      const projects = stored.projects.flatMap((p: ProjectDraft) => {
        try { return [restoreProject(p)]; } catch { return []; }
      });
      if (!projects.length) projects.push(newProject());
      return {
        projects,
        deletedIds: Array.isArray(stored.deletedIds) ? stored.deletedIds.filter((id: unknown) => typeof id === "string") : [],
        activeId: projects.some((p: ProjectDraft) => p.id === stored.activeId)
          ? stored.activeId
          : projects[0].id,
      };
    }
  } catch {
    /* Invalid or inaccessible browser storage starts a new project. */
  }
  const project = newProject();
  return { projects: [project], activeId: project.id, deletedIds: [] };
}
export function reducer(state: State, action: Action): State {
  if (action.type === "recover") {
    const projects = [...state.projects];
    for (const recovered of action.projects) {
      if (state.deletedIds.includes(recovered.id)) continue;
      const index = projects.findIndex(p => p.id === recovered.id);
      if (index === -1) { projects.push(recovered); continue; }
      const local = projects[index];
      // Preserve browser edits and current selection; only reconnect missing results.
      projects[index] = {
        ...local,
        ...(!local.videoJobId && recovered.videoJobId && local.scriptId &&
          local.scriptId === recovered.scriptId && local.sourceContent === recovered.sourceContent &&
          local.styleId === recovered.styleId && local.categoryId === recovered.categoryId
          ? { videoJobId: recovered.videoJobId,
            graphicsPreviewId: local.graphicsPreviewId || recovered.graphicsPreviewId } : {}),
        ...(!local.jobId && recovered.jobId ? { jobId: recovered.jobId } : {}),
        ...(!local.lastSuccessfulExportId && recovered.lastSuccessfulExportId
          ? { lastSuccessfulExportId: recovered.lastSuccessfulExportId } : {}),
        ...(!local.snapshot && local.scriptId === recovered.scriptId && local.scriptId &&
          local.styleId === recovered.styleId && local.categoryId === recovered.categoryId
          ? { snapshot: recovered.snapshot, graphicsPreviewId: local.graphicsPreviewId || recovered.graphicsPreviewId } : {}),
      };
    }
    return { ...state, projects };
  }
  if (action.type === "patch")
    return {
      ...state,
      projects: state.projects.map((p) =>
        p.id === action.id && (!action.guard ||
          ((action.guard.videoJobId === undefined || p.videoJobId === action.guard.videoJobId) &&
           (action.guard.scriptId === undefined || p.scriptId === action.guard.scriptId) &&
           (action.guard.snapshotId === undefined || p.snapshot?.id === action.guard.snapshotId) &&
           (action.guard.requestId === undefined || p.pendingScriptRevision?.requestId === action.guard.requestId) &&
           (action.guard.sourceSignature === undefined || scriptSourceSignature(p) === action.guard.sourceSignature)))
          ? { ...p, ...action.patch, updatedAt: new Date().toISOString() }
          : p,
      ),
    };
  if (action.type === "add")
    return {
      ...state,
      projects: [action.project, ...state.projects],
      activeId: action.project.id,
      deletedIds: state.deletedIds.filter(id => id !== action.project.id),
    };
  if (action.type === "open") return { ...state, activeId: action.id };
  const projects = state.projects.filter((p) => p.id !== action.id);
  const deletedIds = [...new Set([...state.deletedIds, action.id])];
  if (!projects.length) {
    const p = newProject();
    return { projects: [p], activeId: p.id, deletedIds };
  }
  return {
    projects,
    deletedIds,
    activeId: state.activeId === action.id ? projects[0].id : state.activeId,
  };
}
const Context = createContext<null | {
  state: State;
  dispatch: React.Dispatch<Action>;
  saveStatus: string;
  recoveryStatus: "loading" | "ready" | "error";
  refreshProjects: () => Promise<void>;
}>(null);
export function StudioProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, initial);
  const [saveStatus, setSaveStatus] = useState("Đang mở bản nháp");
  const [recoveryStatus, setRecoveryStatus] = useState<"loading" | "ready" | "error">("loading");
  const refreshing = useRef(false);
  const refreshProjects = useCallback(async () => {
    if (refreshing.current) return;
    refreshing.current = true;
    setRecoveryStatus("loading");
    try {
      const data = await api<{ projects: ProjectDraft[] }>("/api/projects");
      if (!Array.isArray(data.projects)) throw new Error("Invalid project library");
      const projects = data.projects.flatMap(p => {
        try { return [restoreProject(p)]; } catch { return []; }
      });
      dispatch({ type: "recover", projects });
      setRecoveryStatus("ready");
    } catch {
      setRecoveryStatus("error");
    } finally { refreshing.current = false; }
  }, []);
  useEffect(() => {
    void refreshProjects();
    const refresh = () => { void refreshProjects(); };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refreshProjects]);
  useEffect(() => {
    setSaveStatus("Đang lưu…");
    const persist = () => {
      try {
        localStorage.setItem(KEY, JSON.stringify({ version: 1, ...state }));
        setSaveStatus("Đã lưu trên trình duyệt");
      } catch {
        setSaveStatus("Không thể tự lưu bản nháp trên trình duyệt");
      }
    };
    const timer = setTimeout(persist, state.projects.some((p) => p.videoJobId || p.scriptJobId || p.graphicsJobId || p.jobId) ? 0 : 500);
    window.addEventListener("pagehide", persist);
    return () => { clearTimeout(timer); window.removeEventListener("pagehide", persist); };
  }, [state]);
  return (
    <Context.Provider value={{ state, dispatch, saveStatus, recoveryStatus, refreshProjects }}>
      {children}
    </Context.Provider>
  );
}
export function useStudio() {
  const value = useContext(Context);
  if (!value) throw new Error("Missing StudioProvider");
  return value;
}
