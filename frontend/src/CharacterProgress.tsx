import { useEffect, useState } from "react";
import type { CharacterProgress, CharacterTask } from "./types";
import s from "./CharacterProgress.module.css";

const labels = {
  waiting: "Đang chờ", lookup: "Tìm ảnh đã duyệt", planning: "Lập kế hoạch",
  generating: "Tạo ảnh tư thế", slicing: "Tách khung hình", reviewing: "Kiểm duyệt",
  repairing: "Sửa theo kết quả kiểm duyệt", done: "Hoàn tất", failed: "Gặp lỗi",
};

function describe(actor: CharacterTask) {
  if (actor.step === "done" || actor.step === "waiting") return labels[actor.step];
  const text = actor.step === "generating" && actor.kind === "motion"
    ? "Tạo chuyển động" + (actor.frames ? " " + actor.frames + " khung hình" : "")
    : labels[actor.step];
  return [actor.phase != null && "Cảnh " + actor.phase,
    actor.retry && actor.step !== "repairing" && "Lần sửa", text].filter(Boolean).join(" · ");
}

export function characterStatus(data?: CharacterProgress) {
  if (!data) return "";
  if (data.stage === "aligning") return "Đang căn chỉnh nhân vật…";
  if (data.stage === "speech") return "Đang đồng bộ khẩu hình với lời thoại…";
  if (data.stage !== "preparing") return "";
  const completed = data.actors.reduce((n, row) => n + row.completed, 0);
  const total = data.actors.reduce((n, row) => n + row.total, 0);
  return `Đang chuẩn bị nhân vật · ${completed}/${total} đoạn`;
}

export function CharacterProgressPanel({ data }: { data: CharacterProgress }) {
  const live = data.stage !== "done" && data.stage !== "failed";
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [live]);
  const elapsed = Math.floor((live ? Math.max(data.elapsedMs, now - Date.parse(data.startedAt)) : data.elapsedMs) / 1000);
  const reused = data.actors.reduce((n, row) => n + row.reused, 0);
  const generated = data.actors.reduce((n, row) => n + row.generated, 0);
  return <section className={s.panel} aria-label="Tiến độ nhân vật">
    {data.actors.map(actor => <div className={s.actor} key={actor.assetId}>
      <div><strong>{actor.name}</strong><span>{actor.completed}/{actor.total}</span></div>
      <progress aria-label={actor.name} value={actor.completed} max={actor.total} />
      <span>{describe(actor)}</span>
    </div>)}
    <footer>Đã dùng lại {reused} · Tạo mới {generated} · {Math.floor(elapsed / 60)} phút {elapsed % 60} giây</footer>
  </section>;
}
