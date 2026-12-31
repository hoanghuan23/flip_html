import { useEffect, useRef, useState } from "react";
import { Play, Pause, Film, CheckCircle2, AlertCircle, Sparkles, Images } from "lucide-react";
import { SectionHeading, timeLabel } from "./components";
import { type ProjectDraft } from "./types";
import s from "./Studio.module.css";
import { PhaseUsage, StageUsage, TokenSummary } from "./TokenUsage";
import ExportControls, { type ExportState } from "./ExportControls";
import { styles, useStyleCatalog } from "./styleConfig";
import { isCompiledPreview, previewNeedsUpdate } from "./previewState";
import { exportBlockReason } from "./useExportJobs";
import SkillImprovementChat from "./SkillImprovementChat";
import { getStyle } from "./styleCatalog";
import ProjectChat from "./ProjectChat";
import type { ProjectChatState } from "./useProjectChat";
import pc from "./ProjectChat.module.css";

export default function PreviewPanel({ project, previewBusy, status, exporting, onExport, queued = false,
  chat, chatDisabledReason }: {
  project: ProjectDraft;
  previewBusy: boolean;
  status?: string;
  exporting: ExportState;
  onExport?: () => void;
  queued?: boolean;
  chat?: ProjectChatState;
  chatDisabledReason?: string;
}) {
  useStyleCatalog();
  const snapshot = project.snapshot;
  const [phaseIndex, setPhaseIndex] = useState(0);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [frameLoaded, setFrameLoaded] = useState(false);
  const [frameError, setFrameError] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [skillChatOpen, setSkillChatOpen] = useState(false);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const musicRef = useRef<HTMLAudioElement>(null);
  const [audioReady, setAudioReady] = useState(false);
  const stale = previewNeedsUpdate(project);
  const phase = snapshot?.phases[phaseIndex] || snapshot?.phases[0];
  const legacyAgent = !!snapshot && !snapshot.agentFirst &&
    (snapshot.renderer === "motion-canvas" || snapshot.renderer === "three-js" || !!snapshot.tokenUsage?.agent_first);
  const agentPreview = snapshot?.agentFirst || legacyAgent;
  const motionPreview = !agentPreview && isCompiledPreview(snapshot?.renderer);
  const phasePreviewUrl = phase && agentPreview
    ? phase.url.replace(/\/phase_([1-9]\d*)\.html$/, "/preview_phase_$1.html")
    : phase?.url;
  const audioDuration = phase?.audio?.duration ?? 0;
  const music = snapshot?.music;
  // The music runs through the whole video: a phase starts where the previous ones end.
  const phaseOffset = (snapshot?.phases ?? []).slice(0, phaseIndex).reduce((sum, item) => sum + item.duration, 0);
  const inNarration = time < audioDuration;
  const codeOnly = snapshot?.assetMode === "code";
  const aiPreview = motionPreview || !!snapshot?.agentFirst;
  const editing = !!chat?.busy;
  const supportsImprovement = styles.some(style => style.id === (snapshot?.styleId ?? project.styleId)) &&
    (!snapshot || motionPreview || !!snapshot.agentFirst);
  const assets = (snapshot?.assets ?? []).filter(asset => /\.(png|jpe?g|webp|gif|svg)$/i.test(asset.url));
  const skillBlocked = !snapshot || snapshot.complete === false || !snapshot.phases.length
    ? "Cần có bản HTML animation hoàn chỉnh để cải tiến Skill."
    : previewBusy ? "Chờ quá trình tạo video hoàn tất."
    : editing ? "Chờ AI chỉnh sửa xong." : undefined;

  useEffect(() => {
    setPlaying(false); setTime(0); setPhaseIndex(0);
    setSkillChatOpen(false);
  }, [project.id]);
  useEffect(() => {
    setPlaying(false); setTime(0);
    setPhaseIndex(value => Math.min(value, Math.max(0, (snapshot?.phases.length || 1) - 1)));
  }, [snapshot?.id]);
  useEffect(() => {
    setFrameLoaded(false); setFrameError(""); setPlaying(false); setTime(0);
    if (motionPreview && !previewOpen) return;
    const timer = motionPreview ? window.setTimeout(() => {
      setFrameError("Cảnh tải quá lâu. Hãy tạo lại đồ họa."); setPlaying(false);
    }, 30000) : undefined;
    const receive = (event: MessageEvent) => {
      if (event.source !== frameRef.current?.contentWindow) return;
      if (event.data?.type === "preview-ready") { window.clearTimeout(timer); setFrameLoaded(true); }
      if (event.data?.type === "preview-error") {
        window.clearTimeout(timer); setFrameError(String(event.data.message)); setPlaying(false); setFrameLoaded(false);
      }
    };
    window.addEventListener("message", receive);
    return () => { window.clearTimeout(timer); window.removeEventListener("message", receive); };
  }, [phasePreviewUrl, motionPreview, motionPreview && previewOpen]);
  useEffect(() => {
    // Audio can finish preloading while the animation details are folded.
    // Opening the iframe must not discard that already-fired canplay event.
    const audio = audioRef.current;
    setAudioReady(!!audio && audio.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA);
  }, [phase?.url, phase?.audio?.url]);
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    if (playing && inNarration) void audio.play().catch(() => {
      setFrameError("Không phát được thuyết minh. Bấm phát để thử lại."); setPlaying(false);
    });
    else audio.pause();
    return () => audio.pause();
  }, [playing, inNarration, phase?.url]);
  function syncMusic(at: number) {
    const track = musicRef.current;
    if (!track || !music) return;
    track.volume = music.volume;
    if (track.duration > 0) track.currentTime = (phaseOffset + at) % track.duration;
  }
  useEffect(() => {
    const track = musicRef.current;
    if (!track) return;
    if (playing) {
      syncMusic(time);
      void track.play().catch(() => {});  // Music is optional: the voice still plays.
    } else track.pause();
    return () => track.pause();
  }, [playing, phase?.url, music?.url]);
  useEffect(() => {
    if (!phase || !playing) return;
    let frame = 0, last = performance.now();
    function tick(now: number) {
      const delta = Math.min((now - last) / 1000, .1);
      last = now;
      const audio = audioRef.current;
      setTime((value) => Math.min(phase!.duration,
        audio && !audio.ended && value < audioDuration ? audio.currentTime : value + delta));
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [phase?.url, phase?.duration, audioDuration, playing]);
  useEffect(() => {
    if (phase && time >= phase.duration) setPlaying(false);
  }, [time, phase]);
  useEffect(() => {
    if (frameLoaded) frameRef.current?.contentWindow?.postMessage({ t: time }, "*");
  }, [time, frameLoaded]);

  function choosePhase(index: number) {
    audioRef.current?.pause();
    setPhaseIndex(index); setTime(0); setPlaying(false);
  }
  function openPhase(id: string) {
    const index = snapshot?.phases.findIndex(item => item.id === id) ?? -1;
    if (index < 0) return;
    choosePhase(index); setPreviewOpen(true);
    document.getElementById("xem-truoc-html")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function seek(value: number) {
    if (audioRef.current) audioRef.current.currentTime = Math.min(value, phase?.audio?.duration || value);
    syncMusic(value);
    setTime(value);
  }

  return (
    <section className={s.card} id="xem-truoc">
      <SectionHeading number={3} title="Video của bạn"
        subtitle="Video MP4 sẽ tự xuất hiện tại đây khi quá trình tạo hoàn tất."
        action={snapshot && <span className={stale ? s.warningBadge : s.successBadge}>
          {stale ? <AlertCircle size={13} /> : <CheckCircle2 size={13} />}
          {stale ? "Cần cập nhật preview" : `${snapshot.phases.length}/${snapshot.totalPhases ?? snapshot.phases.length} phase sẵn sàng`}
        </span>}
      />
      {previewBusy && <p className={s.scriptStatus} role="status">{status || "Đang tạo đồ họa…"}{!queued && " Phase nào hoàn tất sẽ hiển thị ngay tại đây."}</p>}
      {!codeOnly && <StageUsage label="Sinh ảnh PNG" usage={project.tokenUsage?.images} />}
      {stale && <div className={s.warning}>
        <AlertCircle size={17} />
        <span>Kịch bản hoặc phong cách đã thay đổi. Bản preview này thuộc phiên bản trước. Bấm “Tạo” ở mục 2 để cập nhật.</span>
      </div>}
      {legacyAgent && <p className={s.warning}>
        <AlertCircle size={17} />Bản xem trước cũ có thể thiếu ảnh trong gói đã lưu. Khi mở lại, trình phát chỉ điều chỉnh kích thước hiển thị.
      </p>}
      {snapshot?.phases.some(item => item.fallback) && <div className={s.warning}>
        <AlertCircle size={17} />
        <span>Các cảnh {snapshot.phases.flatMap((item, index) => item.fallback ? [index + 1] : []).join(", ")} dùng
          chuyển động giản lược hoặc ảnh minh họa để video có thể xuất đầy đủ.</span>
      </div>}
      {snapshot?.phases.some(item => item.visualReview === "needs_review") && <div className={s.warning}>
        <span>Cần xem lại hình ảnh ở cảnh {snapshot.phases.flatMap(
          (item, index) => item.visualReview === "needs_review" ? [index + 1] : []).join(", ")}.</span>
      </div>}
      {!snapshot ? <div className={s.emptyPreview}>
        <div className={s.emptyIcon}><Play size={28} strokeWidth={1.3} /></div>
        <h3>Sân khấu đang chờ câu chuyện của bạn</h3>
        <p>Nhập nội dung, chọn phong cách rồi bấm “Tạo” ở mục 2.</p>
        <span className={s.outlineBadge}>HTML PREVIEW · 1920 × 1080</span>
      </div> : <details id="xem-truoc-html" className={s.animationDetails} open={previewOpen}
        onToggle={(event) => setPreviewOpen(event.currentTarget.open)}>
        <summary>Xem HTML animation theo cảnh</summary>
        <div className={s.playerLayout}>
          <div className={s.phaseList} aria-label="Danh sách phase">
            {snapshot.phases.map((item, index) => <button key={item.id}
              className={`${s.phaseButton} ${phaseIndex === index ? s.activePhase : ""}`}
              aria-pressed={phaseIndex === index} onClick={() => choosePhase(index)}>
              <div className={s.phaseThumb}><Film size={24} /><span>{String(index + 1).padStart(2, "0")}</span></div>
              <div><strong>Phase {index + 1}</strong><small>{item.name}</small><span>{Number(item.duration.toFixed(2))}s</span>
                {item.fallback && <small>{item.fallback === "storyboard" ? "Cảnh minh họa" : "Chuyển động giản lược"}</small>}
              </div>
              {phaseIndex === index && <span className={s.phaseDot} />}
            </button>)}
          </div>
          <div className={s.playerColumn}>
            <div className={s.playerStage}>
              {phase && phasePreviewUrl && (!motionPreview || previewOpen) && <iframe key={phasePreviewUrl} ref={frameRef} src={phasePreviewUrl} sandbox="allow-scripts"
                title={`Xem trước ${phase.name}`} onLoad={() => {
                  if (motionPreview) frameRef.current?.contentWindow?.postMessage({type:"preview-probe"}, "*");
                  else setFrameLoaded(true);
                }}
                onError={() => setFrameError("Không tải được animation. Hãy tạo lại đồ họa ở mục 2.")} />}
              {frameError && <div className={s.playerError}>{frameError}</div>}
              <span className={s.playerBadge}>{snapshot.renderer === "three-js-v1" ? "THREE.JS" :
                motionPreview ? "MOTION CANVAS" : "PREVIEW ĐÃ LƯU"}</span>
            </div>
            {phase?.audio && <audio key={phase.url} ref={audioRef} src={phase.audio.url} preload="auto"
              onCanPlay={() => setAudioReady(true)} onError={() => {
                setPlaying(false); setAudioReady(false); setFrameError("Không tải được audio thuyết minh. Hãy tạo lại đồ họa.");
              }} />}
            {music && <audio ref={musicRef} src={music.url} loop preload="auto" />}
            {<div className={s.transport}>
              <button className={s.playButton} aria-label={playing ? "Tạm dừng preview" : "Phát preview"}
                disabled={!frameLoaded || (!!phase?.audio && !audioReady)} onClick={() => {
                  setFrameError("");
                  if (phase && time >= phase.duration) seek(0);
                  setPlaying(!playing);
                }}>{playing ? <Pause size={18} fill="currentColor" /> : <Play size={18} fill="currentColor" />}</button>
              <input type="range" min="0" max={phase?.duration || 1} step="0.01" value={time}
                disabled={!frameLoaded || (!!phase?.audio && !audioReady)} aria-label="Tua preview" onChange={(event) => seek(Number(event.target.value))} />
              <output>{timeLabel(time)} <span>/ {timeLabel(phase?.duration || 0)}</span></output>
            </div>}
          </div>
        </div>
        <div className={s.previewDisclaimer}><Film size={14} />
          {aiPreview ? "Hình ảnh và animation được AI tạo từ kịch bản và phong cách đã chọn. " : "Preview từ phiên bản trước. "}
          <>HTML animation giữ thời lượng từng phase{snapshot.phases.some(p => p.audio) ? " và giọng thuyết minh" : ""}{
            music ? `, nhạc nền “${music.name}”.` : snapshot.phases.some(p => p.audio) ? "." : ", không có âm thanh."}</>
        </div>
      </details>}
      {assets.length > 0 && <details className={s.animationDetails}>
        <summary><Images size={15} /> Ảnh đồ họa AI đã tạo ({assets.length})</summary>
        <div className={pc.assets}>
          {assets.map(asset => <figure key={asset.url}>
            <a href={asset.url} target="_blank" rel="noopener noreferrer"><img src={asset.url} alt={asset.label || asset.path} loading="lazy" /></a>
            <figcaption>{asset.label || asset.path.split("/").pop()}{asset.phaseId &&
              <button type="button" onClick={() => openPhase(asset.phaseId!)}>Phase {
                (snapshot!.phases.findIndex(item => item.id === asset.phaseId) + 1) || asset.phaseId}</button>}</figcaption>
          </figure>)}
        </div>
      </details>}
      {chat && snapshot && <ProjectChat chat={chat} phases={snapshot.phases} currentPhaseId={phase?.id}
        onOpenPhase={openPhase} disabledReason={chatDisabledReason} />}
      <ExportControls key={project.id} project={project} exporting={exporting} onExport={onExport}
        beforeExportAction={supportsImprovement && <button type="button" className={s.secondary} disabled={!!skillBlocked}
          title={skillBlocked} aria-haspopup="dialog" onClick={() => { setPlaying(false); setSkillChatOpen(true); }}>
          <Sparkles size={16} />Cải tiến phong cách
        </button>}
        disabledReason={previewBusy ? "Chờ quá trình tạo video hoàn tất trước khi xuất lại."
          : editing ? "Chờ AI chỉnh sửa xong trước khi xuất video." : exportBlockReason(project)} />
      {skillChatOpen && supportsImprovement && snapshot && <SkillImprovementChat key={`${project.id}-${snapshot.rootSnapshotId ?? snapshot.id}`}
        projectId={project.id} snapshotId={snapshot.id}
        styleName={getStyle(snapshot.styleId ?? project.styleId).name} disabledReason={skillBlocked}
        onClose={() => setSkillChatOpen(false)} />}
      {snapshot && phase ? <PhaseUsage phaseId={phase.id} label={`Phase ${phaseIndex + 1} — ${phase.name}`}
        codeOnly={codeOnly} usage={stale ? snapshot.tokenUsage : { ...snapshot.tokenUsage, ...project.tokenUsage }} /> :
        <StageUsage label="Preview HTML animation" usage={project.tokenUsage?.animation} codeOnly={codeOnly} />}
      <TokenSummary usage={project.tokenUsage} codeOnly={codeOnly} queued={queued} />
    </section>
  );
}
