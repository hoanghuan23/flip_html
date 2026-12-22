import { useCallback, useEffect, useRef, useState } from "react";
import {
  Aperture,
  FolderOpen,
  Check,
  Plus,
  Upload,
  Pencil,
  Trash2,
  ArrowRight,
  Sparkles,
  X,
  CircleHelp,
} from "lucide-react";
import { useStudio } from "./store";
import {
  defaultConfig,
  newProject,
  parseDraft,
  type ProjectDraft,
  type PreviewSnapshot,
} from "./types";
import { api, ApiError } from "./services";
import { Modal, errorText } from "./components";
import InputPanel from "./InputPanel";
import { StageUsage } from "./TokenUsage";
import { StylePicker } from "./components";
import { styleForCategory, refreshStyleConfig, useStyleCatalog } from "./styleConfig";
import ScenePanel from "./ScenePanel";
import PreviewPanel from "./PreviewPanel";
import s from "./Studio.module.css";
import { useVideoJobs } from "./useVideoJobs";
import { useExportJobs } from "./useExportJobs";
import { useSavedPhaseEdits } from "./usePhaseEdits";
import { useScriptRevisions } from "./useScriptRevisions";
import { useAnimationEdits } from "./useAnimationEdits";
import AnimationEditControl from "./AnimationEditControl";
import { isCompiledPreview, previewNeedsUpdate } from "./previewState";

export default function App() {
  useStyleCatalog();
  const { state, dispatch, saveStatus, recoveryStatus, refreshProjects } = useStudio();
  const project = state.projects.find((p) => p.id === state.activeId)!;
  const [toast, setToast] = useState<{ text: string; error: boolean }>();
  const notify = useCallback(
    (text: string, error = false) => setToast({ text, error }),
    [],
  );
  const patch = useCallback(
    (value: Partial<ProjectDraft>) =>
      dispatch({ type: "patch", id: project.id, patch: value }),
    [dispatch, project.id],
  );
  useEffect(() => {
    const refresh = () => { void refreshStyleConfig().catch(error => notify(errorText(error), true)); };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [notify]);
  const [projectsOpen, setProjectsOpen] = useState(false);
  const [readingFiles, setReadingFiles] = useState<Record<string, boolean>>({});
  const video = useVideoJobs(notify);
  const revisions = useScriptRevisions(notify);
  const animationEdit = useAnimationEdits(project);
  const editing = animationEdit.busy || !!project.phaseEditBusy;
  const exporting = useExportJobs(video.busy || revisions.busy || editing, video.exporting.job);
  const canEditAnimation = !!project.snapshot && isCompiledPreview(project.snapshot.renderer) &&
    project.snapshot.complete !== false && !!project.snapshot.phases.length;
  useSavedPhaseEdits(project);
  const [selectedId, setSelectedId] = useState("");
  const [deleteId, setDeleteId] = useState<string>();
  const [renameId, setRenameId] = useState<string>();
  const [renameText, setRenameText] = useState("");
  const importRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!toast || toast.error) return;
    const timer = setTimeout(() => setToast(undefined), 6500);
    return () => clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    setSelectedId("");
  }, [project.id]);
  useEffect(() => {
    if (!project.snapshot) return;
    let cancelled = false;
    api<PreviewSnapshot>(`/api/previews/${project.snapshot.id}`).catch((e) => {
      if (!cancelled && e instanceof ApiError && e.status === 404) {
        patch({ snapshot: undefined });
        notify(
          "Preview không còn trên máy chủ. Bấm Tạo để tạo lại video.",
          true,
        );
      }
    });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.snapshot?.id, patch, notify]);

  async function importDraft(file?: File) {
    if (!file) return;
    try {
      if (file.size > 5 * 1024 * 1024)
        throw new Error("File JSON tối đa 5 MB.");
      const data = JSON.parse(await file.text());
      if (data.version !== 1)
        throw new Error("Phiên bản bản nháp chưa được hỗ trợ.");
      const imported = parseDraft(data.project);
      dispatch({
        type: "add",
        project: {
          ...imported,
          id: crypto.randomUUID(),
          referenceImages: imported.referenceImages?.map(({ serverId: _serverId, ...image }) => image),
          snapshot: undefined,
          jobId: undefined,
          phaseEditSessionId: undefined, phaseEditBusy: false, lastSuccessfulExportId: undefined,
        },
      });
      setProjectsOpen(false);
      notify("Đã nhập bản nháp. Chọn phong cách và bấm Tạo để có video.");
    } catch (e) {
      notify(errorText(e), true);
    } finally {
      if (importRef.current) importRef.current.value = "";
    }
  }
  return (
    <>
      <header className={s.header}>
        <a href="#" className={s.brand} aria-label="AI Video Studio trang đầu">
          <span className={s.brandMark}>
            <Aperture size={23} />
          </span>
          <span>
            video<span className={s.brandLight}>studio</span>
            <small>AI</small>
          </span>
        </a>
        <nav className={s.nav} aria-label="Các bước tạo video">
          {[
            ["noi-dung", "Nội dung"],
            ["phong-cach", "Phong cách"],
            ["xem-truoc", "Video thành phẩm"],
          ].map(([id, label], i) => (
            <a href={`#${id}`} key={id}>
              <span>{i + 1}</span>
              {label}
            </a>
          ))}
        </nav>
        <button className={s.secondary} onClick={() => {
          setProjectsOpen(true);
          void refreshProjects();
        }}>
          <FolderOpen size={16} /> Dự án của tôi
        </button>
      </header>
      <main className={s.main}>
        <div className={s.breadcrumb}>
          KHÔNG GIAN SÁNG TẠO <span>/</span> DỰ ÁN MỚI
        </div>
        <div className={s.pageIntro}>
          <div>
            <div className={s.eyebrow}>
              <span /> TỪ Ý TƯỞNG ĐẾN CHUYỂN ĐỘNG
            </div>
            <h1>
              Câu chuyện của bạn.
              <br />
              <span>Thêm một chiều chuyển động.</span>
            </h1>
            <p>
              Viết điều bạn nghĩ. Chọn cách bạn kể. Phần còn lại, cùng làm nhé.
            </p>
          </div>
          <div className={s.introNote}>
            <span className={s.noteSpark}>
              <Sparkles size={22} />
            </span>
            <strong>
              Một không gian,
              <br />
              từ ý tưởng đến video.
            </strong>
            <span>
              Một nút tạo video hoàn chỉnh <ArrowRight size={15} />
            </span>
          </div>
        </div>
        <div className={s.projectBar}>
          <div>
            <span className={s.projectDot} />
            <input
              aria-label="Tên dự án"
              maxLength={160}
              value={project.title}
              onChange={(e) => patch({ title: e.target.value })}
              onBlur={() => {
                if (!project.title.trim())
                  patch({ title: "Dự án chưa đặt tên" });
              }}
            />
            <Pencil size={13} />
          </div>
          <span className={s.saveStatus}>
            <Check size={13} />
            {saveStatus}
          </span>
        </div>
        <InputPanel
          key={project.id}
          project={project}
          patch={patch}
          notify={notify}
          busy={video.busy || revisions.busy || editing}
          onReadingChange={(reading) => setReadingFiles((values) => ({ ...values, [project.id]: reading }))}
        >
          <StageUsage label="Tạo kịch bản" usage={video.tokenUsage?.script} />
          {project.scenes.length > 0 && (
            <ScenePanel
              key={`${project.id}-${project.videoJobId}`}
              project={project}
              selectedId={selectedId}
              onSelect={setSelectedId}
              locked={video.busy || editing || exporting.busy || !!readingFiles[project.id]}
              revisionBusy={revisions.busy}
              revisionError={revisions.error}
              onRevise={revisions.send}
              onRebuild={() => void video.create()}
              onReloadLatest={() => void revisions.reloadLatest()}
            />
          )}
        </InputPanel>
        <StylePicker
          projectId={project.id}
          key={`style-${project.id}-${project.videoJobId}`}
          categoryId={project.categoryId}
          onCategoryChange={(categoryId) =>
            patch({
              ...(categoryId !== project.categoryId ? { tokenUsage: { script: project.tokenUsage?.script } } : {}),
              categoryId,
              styleId: styleForCategory(categoryId, project.styleId),
            })
          }
          value={project.styleId}
          onChange={(styleId) => patch({ styleId, ...(styleId !== project.styleId ? { tokenUsage: { script: project.tokenUsage?.script } } : {}) })}
          busy={video.busy}
          stopping={video.stopping}
          canRetry={video.canRetry}
          locked={revisions.busy || editing || (exporting.busy && !video.busy)}
          canGenerate={!!project.sourceContent.trim() && !readingFiles[project.id] && !revisions.busy && !editing && !exporting.busy}
          hasScript={!!project.scriptId}
          status={video.status}
          statusError={video.error}
          scenes={project.scenes}
          graphicsJob={video.graphics}
          imagePreviews={video.busy ? undefined : project.snapshot?.imagePreviews}
          referenceImages={project.referenceImages}
          usage={video.tokenUsage?.images ?? video.tokenUsage?.graphics}
          onGenerate={() => void video.toggle()}
        />
        <PreviewPanel
          project={{ ...project, tokenUsage: video.tokenUsage }}
          exporting={exporting}
          animationEditing={animationEdit.busy}
          animationEditControl={canEditAnimation && <AnimationEditControl key={project.id} edit={animationEdit}
            disabled={video.busy || revisions.busy || exporting.busy || !!project.phaseEditBusy ||
              !!readingFiles[project.id] || previewNeedsUpdate(project)} />}
          onExport={() => !editing && void exporting.create({
            ...defaultConfig,
            filename: project.title.replace(/[/\\\u0000\r\n]/g, "-").trim().slice(0, 116).replace(/^\.+$/, "") || defaultConfig.filename,
          })}
          previewBusy={video.busy}
          queued={video.queued}
          status={video.status}
        />
        <footer className={s.pageFooter}>
          <span>
            <Aperture size={17} /> videostudio <small>AI</small>
          </span>
          <p>Được tạo từ ý tưởng. Được chuyển động bởi HyperFrames.</p>
          <span>
            <CircleHelp size={14} /> Local workspace · Kịch bản AI
          </span>
        </footer>
      </main>
      {toast && (
        <div
          role={toast.error ? "alert" : "status"}
          className={`${s.toast} ${toast.error ? s.toastError : ""}`}
        >
          {toast.error ? <CircleHelp size={18} /> : <Check size={18} />}
          <span>{toast.text}</span>
          <button
            aria-label="Đóng thông báo"
            onClick={() => setToast(undefined)}
          >
            <X size={16} />
          </button>
        </div>
      )}
      {projectsOpen && (
        <Modal
          title="Dự án của tôi"
          drawer
          onClose={() => {
            setProjectsOpen(false);
            setDeleteId(undefined);
            setRenameId(undefined);
          }}
        >
          <p className={s.drawerSub}>
            Những câu chuyện đang chờ bạn kể tiếp.
            <br />
            Bản nháp trên trình duyệt và kết quả đã lưu trên máy chủ.
          </p>
          {recoveryStatus === "loading" && <p role="status" className={s.drawerSub}>Đang tìm các kết quả đã lưu…</p>}
          {recoveryStatus === "error" && <p role="status" className={s.drawerSub}>
            Chưa tải được kết quả trên máy chủ.{" "}
            <button className={s.textButton} onClick={() => void refreshProjects()}>Thử lại</button>
          </p>}
          <button
            className={`${s.primary} ${s.fullWidth}`}
            onClick={() => {
              dispatch({ type: "add", project: newProject() });
              setProjectsOpen(false);
            }}
          >
            <Plus size={17} /> Bắt đầu dự án mới
          </button>
          <div className={s.projectList}>
            {state.projects.map((p) => (
              <div
                key={p.id}
                className={`${s.projectItem} ${p.id === project.id ? s.currentProject : ""}`}
              >
                {renameId === p.id ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (renameText.trim()) {
                        dispatch({
                          type: "patch",
                          id: p.id,
                          patch: { title: renameText.trim() },
                        });
                        setRenameId(undefined);
                      }
                    }}
                    className={s.renameForm}
                  >
                    <input
                      autoFocus
                      required
                      maxLength={160}
                      aria-label="Tên dự án mới"
                      value={renameText}
                      onChange={(e) => setRenameText(e.target.value)}
                    />
                    <button className={s.iconButton} aria-label="Lưu tên">
                      <Check size={16} />
                    </button>
                    <button
                      type="button"
                      className={s.iconButton}
                      aria-label="Hủy đổi tên"
                      onClick={() => setRenameId(undefined)}
                    >
                      <X size={16} />
                    </button>
                  </form>
                ) : (
                  <button
                    className={s.projectOpen}
                    onClick={() => {
                      dispatch({ type: "open", id: p.id });
                      setProjectsOpen(false);
                    }}
                  >
                    <strong>{p.title}</strong>
                    <small>
                      {p.scenes.length} cảnh ·{" "}
                      {new Date(p.updatedAt).toLocaleDateString("vi-VN")}
                      {p.lastSuccessfulExportId ? " · Đã xuất video" : p.snapshot ? " · Có preview" : ""}
                      {p.id === project.id ? " · Đang mở" : ""}
                    </small>
                  </button>
                )}
                <div className={s.buttonRow}>
                  {deleteId === p.id ? (
                    <>
                      <span className={s.deleteHint}>Xóa bản nháp?</span>
                      <button
                        className={s.deleteButton}
                        aria-label="Xác nhận xóa dự án"
                        onClick={() => {
                          dispatch({ type: "delete", id: p.id });
                          setDeleteId(undefined);
                        }}
                      >
                        <Check size={16} />
                      </button>
                      <button
                        className={s.iconButton}
                        aria-label="Hủy xóa"
                        onClick={() => setDeleteId(undefined)}
                      >
                        <X size={16} />
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        className={s.iconButton}
                        aria-label={`Đổi tên ${p.title}`}
                        onClick={() => {
                          setRenameId(p.id);
                          setRenameText(p.title);
                        }}
                      >
                        <Pencil size={15} />
                      </button>
                      <button
                        className={s.iconButton}
                        aria-label={`Xóa ${p.title}`}
                        onClick={() => setDeleteId(p.id)}
                      >
                        <Trash2 size={15} />
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className={s.draftActions}>
            <button
              className={s.secondary}
              onClick={() => importRef.current?.click()}
            >
              <Upload size={16} /> Nhập bản nháp JSON
            </button>
            <input
              hidden
              ref={importRef}
              type="file"
              accept=".json,application/json"
              onChange={(e) => void importDraft(e.target.files?.[0])}
            />
          </div>
        </Modal>
      )}
    </>
  );
}
