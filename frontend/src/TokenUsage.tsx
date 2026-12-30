import type { PipelineUsage, TokenCounts } from "./types";
import s from "./Studio.module.css";

const stages = [
  ["script", "Tạo kịch bản"],
  ["graphics", "Preview phong cách đồ họa (cũ)"],
  ["images", "Sinh ảnh đồ họa"],
  ["character_plan", "Lập kế hoạch nhân vật"],
  ["character_images", "Sinh ảnh nhân vật"],
  ["character_review", "Kiểm duyệt ảnh nhân vật"],
  ["animation", "Dựng HTML animation"],
  ["visual_review", "Kiểm duyệt animation"],
  ["script_edits", "Sửa kịch bản (chat)"],
  ["phase_edits", "Sửa HTML animation (chat)"],
  ["agent_first", "Tổng Agent-first (chưa phân bổ)"],
] as const;
const number = (value: number) => value.toLocaleString("vi-VN");

function count(usage: TokenCounts | undefined, field: "input_tokens" | "fresh_input_tokens" | "cached_input_tokens" | "output_tokens" | "total_tokens", partial = false) {
  if (!usage) return "—";
  if (usage.unknown_requests && usage.requests === usage.unknown_requests) return "Chưa có dữ liệu";
  const value = field === "fresh_input_tokens" ? usage.input_tokens - usage.cached_input_tokens : usage[field];
  return `${partial || usage.unknown_requests ? "≥ " : ""}${number(value)}`;
}

function metric(usage: TokenCounts | undefined, field: "model_steps" | "tool_calls" | "image_tool_calls") {
  if (usage?.checkpoint || usage?.[field] === undefined) return "—";
  const missing = usage[`unknown_${field}_requests`];
  if (usage.requests > 0 && missing === usage.requests) return "—";
  return `${missing ? "≥ " : ""}${number(usage[field])}`;
}

function sumUsage(rows: TokenCounts[]): TokenCounts | undefined {
  return rows.length ? rows.reduce((sum, row) => ({
    checkpoint: !!row.checkpoint || !!sum.checkpoint,
    input_tokens: sum.input_tokens + row.input_tokens,
    output_tokens: sum.output_tokens + row.output_tokens,
    cached_input_tokens: sum.cached_input_tokens + row.cached_input_tokens,
    total_tokens: sum.total_tokens + row.total_tokens,
    requests: sum.requests + row.requests,
    unknown_requests: sum.unknown_requests + row.unknown_requests,
    model_steps: (sum.model_steps || 0) + (row.model_steps || 0),
    tool_calls: (sum.tool_calls || 0) + (row.tool_calls || 0),
    image_tool_calls: (sum.image_tool_calls || 0) + (row.image_tool_calls || 0),
    unknown_tool_calls_requests: (sum.unknown_tool_calls_requests || 0) + (row.unknown_tool_calls_requests ?? (row.tool_calls === undefined ? row.requests : 0)),
    unknown_model_steps_requests: (sum.unknown_model_steps_requests || 0) + (row.unknown_model_steps_requests ?? (row.model_steps === undefined ? row.requests : 0)),
    unknown_image_tool_calls_requests: (sum.unknown_image_tool_calls_requests || 0) + (row.unknown_image_tool_calls_requests ?? (row.image_tool_calls === undefined ? row.requests : 0)),
  }), { input_tokens: 0, output_tokens: 0, cached_input_tokens: 0,
    total_tokens: 0, requests: 0, unknown_requests: 0 }) : undefined;
}

export function StageUsage({ label, usage, codeOnly = false }: { label: string; usage?: TokenCounts; codeOnly?: boolean }) {
  return <div className={s.stageUsage} aria-label={`Token ${label}`} aria-live="polite">
    <strong>Token · {label}</strong>
    <div><span>Input <b>{count(usage, "input_tokens")}</b></span>
      <span>Output <b>{count(usage, "output_tokens")}</b></span></div>
    {!usage ? <small>Chưa có dữ liệu token cho giai đoạn này.</small> :
      <small>{usage.checkpoint ? "Theo mốc công bố trong cùng phiên Agent" : `${number(usage.requests)} lượt gọi AI`}
        {usage.cached_input_tokens > 0 && ` · ${number(usage.cached_input_tokens)} input token từ cache`}
        {usage.unknown_requests > 0 && ` · ${usage.unknown_requests} lần chưa có số liệu`}
        {` · Bước model: ${metric(usage, "model_steps")}`}
        {` · Gọi công cụ: ${metric(usage, "tool_calls")}`}
        {!codeOnly && ` · Lần sinh ảnh: ${metric(usage, "image_tool_calls")}`}</small>}
  </div>;
}

export function PhaseUsage({ phaseId, label, usage, codeOnly = false }: { phaseId: string; label: string; usage?: PipelineUsage; codeOnly?: boolean }) {
  const phaseStages = stages.filter(([key]) => key !== "script" && key !== "agent_first" && (!codeOnly || key !== "images") && usage?.[key]);
  const rows = phaseStages.flatMap(([key]) => usage?.[key]?.phases?.[phaseId] ? [usage[key]!.phases![phaseId]] : []);
  const total = sumUsage(rows);
  const unattributed = phaseStages.some(([key]) => {
    const stage = usage?.[key];
    return stage && stage.requests > (stage.shared?.requests || 0) +
      Object.values(stage.phases || {}).reduce((sum, phase) => sum + phase.requests, 0);
  });
  const partial = unattributed || phaseStages.some(([key]) => usage?.[key] && !usage[key]!.phases?.[phaseId]);
  const shared = sumUsage(phaseStages.flatMap(([key]) => usage?.[key]?.shared ? [usage[key]!.shared!] : []));
  return <div className={s.stageUsage} aria-label={`Token ${label}`} aria-live="polite">
    <strong>Token · {label}</strong>
    <div><span>Input <b>{count(total, "input_tokens", partial)}</b></span>
      <span>Output <b>{count(total, "output_tokens", partial)}</b></span>
      <span>Tổng phase <b>{count(total, "total_tokens", partial)}</b></span></div>
    {total ? <>
      <div className={s.phaseUsageBreakdown}>{phaseStages.map(([key, name]) =>
        <span key={key}>{name} <b>{count(usage?.[key]?.phases?.[phaseId], "total_tokens")} token</b></span>)}</div>
      <small>{usage?.animation?.phases?.[phaseId]?.checkpoint ? "Theo mốc công bố cảnh" : `${number(total.requests)} lần gọi AI`}
        {total.cached_input_tokens > 0 && ` · ${number(total.cached_input_tokens)} input token từ cache`}
        {total.unknown_requests > 0 && ` · ${number(total.unknown_requests)} lần chưa có số liệu`}
        {partial && " · Chỉ gồm phần đã ghi nhận; dữ liệu cũ chưa tách đủ theo phase."}</small>
    </> : <small>Lượt tạo này chưa lưu token theo phase. Số liệu sẽ có ở lượt tạo mới.</small>}
    {!!shared?.requests && <small>Thư viện/tác vụ dùng chung cho các phase: {count(shared, "total_tokens")} token
      {` (Input ${count(shared, "input_tokens")} · Output ${count(shared, "output_tokens")})`}.
      Đã nằm trong tổng giai đoạn ở bảng dưới.</small>}
    {!usage?.animation?.phases?.[phaseId]?.checkpoint &&
      <small>{codeOnly ? "Token của phase dùng để sinh code animation; phần dùng chung được thống kê riêng." :
        "Token của phase gồm ảnh tĩnh và animation; phần dùng chung được thống kê riêng."}</small>}
  </div>;
}

export function TokenSummary({ usage, codeOnly = false, queued = false }: {
  usage?: PipelineUsage;
  codeOnly?: boolean;
  queued?: boolean;
}) {
  const aggregateAgent = !!usage?.agent_first;
  const checkpoint = !!usage?.script?.checkpoint;
  const visibleStages = stages.filter(([key]) => aggregateAgent || checkpoint ? !!usage?.[key] :
    key === "script" || key === "animation" || (!codeOnly && key === "images") || (key !== "images" && usage?.[key]));
  const rows = visibleStages.flatMap(([key]) => usage?.[key] ? [usage[key]!] : []);
  const total = sumUsage(rows);
  const incomplete = !aggregateAgent && !checkpoint && (!usage?.script || !usage?.animation || (!codeOnly && !(usage?.graphics || usage?.images)) || !!total?.unknown_requests);
  return <div className={s.tokenSummary}>
    <h3>Thống kê token AI</h3>
    {queued && !total?.requests && <p role="status">Video đang xếp hàng, chưa phát sinh lượt gọi AI. Token sẽ cập nhật khi tác vụ bắt đầu xử lý.</p>}
    <div className={s.tokenTableScroll}><table>
      <thead><tr><th scope="col">Giai đoạn</th><th scope="col">Input mới</th><th scope="col">Cached input</th><th scope="col">Output</th><th scope="col">Tổng token</th><th scope="col">Lượt gọi AI</th><th scope="col">Bước model</th><th scope="col">Gọi công cụ</th>{!codeOnly && <th scope="col">Lần sinh ảnh</th>}<th scope="col">Model và effort</th></tr></thead>
      <tbody>{visibleStages.map(([key, label]) => <tr key={key}>
        <th scope="row">{key === "agent_first" && checkpoint ? "Agent-first còn lại (chưa phân bổ)" : label}</th><td>{count(usage?.[key], "fresh_input_tokens")}</td>
        <td>{count(usage?.[key], "cached_input_tokens")}</td>
        <td>{count(usage?.[key], "output_tokens")}</td><td>{count(usage?.[key], "total_tokens")}</td>
        <td>{usage?.[key]?.checkpoint ? "—" : usage?.[key]?.requests ?? "—"}</td><td>{metric(usage?.[key], "model_steps")}</td>
        <td>{metric(usage?.[key], "tool_calls")}</td>{!codeOnly && <td>{metric(usage?.[key], "image_tool_calls")}</td>}
        <td>{Object.keys(usage?.[key]?.model_profiles || {}).join(", ") || "—"}</td>
      </tr>)}</tbody>
      <tfoot><tr><th scope="row">{incomplete ? "Tổng đã ghi nhận" : "Tổng pipeline"}</th>
        <td>{count(total, "fresh_input_tokens")}</td><td>{count(total, "cached_input_tokens")}</td><td>{count(total, "output_tokens")}</td><td>{count(total, "total_tokens")}</td>
        <td>{total?.requests ?? "—"}</td><td>{metric(total, "model_steps")}</td>
        <td>{metric(total, "tool_calls")}</td>{!codeOnly && <td>{metric(total, "image_tool_calls")}</td>}<td>—</td>
      </tr></tfoot>
    </table></div>
    <p>Tổng token bằng input mới + cached input + output.
      {!codeOnly && !checkpoint && !aggregateAgent && " Các lượt gọi mới ghi riêng từng công đoạn chuẩn bị ảnh nhân vật. Tổng cũ giữ nhóm đã lưu."}
      {checkpoint && " Token được tách theo mốc công bố kịch bản và từng cảnh trong cùng một phiên Agent. Mỗi khoảng có thể gồm nhiều loại công việc."}
      {aggregateAgent && !checkpoint && " Phiên Agent chỉ có số liệu tổng. Thiếu mốc đo để tách token tạo kịch bản và từng cảnh."}
      {incomplete && " Dấu ≥ chỉ phần token đã ghi nhận khi có lần gọi thiếu dữ liệu."}</p>
  </div>;
}
