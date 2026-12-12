"use strict";

const $ = selector => document.querySelector(selector);
const busyStates = new Set(["queued", "running"]);
const statusLabels = {
  queued: "Đang chờ", running: "Đang xử lý", master_ready: "Dáng chuẩn sẵn sàng",
  review_passed: "Đã qua kiểm tra", needs_revision: "Cần chỉnh sửa",
  awaiting_visual_review: "Chờ xem hình", failed: "Có lỗi", interrupted: "Đã gián đoạn", unsupported: "Ảnh chưa phù hợp",
};
const presetLabels = {
  front_happy: "Cười nhẹ", front_neutral: "Trung tính", front_sad: "Buồn", front_angry: "Giận",
  front_surprised: "Ngạc nhiên", front_think: "Suy nghĩ", front_wave_right: "Vẫy chào",
  front_point_right: "Chỉ tay", front_excited: "Ăn mừng",
};
const viewLabels = {front: "Trước", back: "Sau", left: "Trái", right: "Phải"};
const selectedFiles = new Map(), previewUrls = new Map();
let currentJob = null, currentId = null;
let selectedTab = "master", sending = false, pollTimer = null, history = [], resultSignature = null;
let chatSignature = null, chatJobId = null, baseSignature = null;
const chatDrafts = new Map(), chatBases = new Map();
const deletingIds = new Set(), deletedIds = new Set();

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function notice(selector, message) {
  $(selector).textContent = message || "";
  $(selector).hidden = !message;
}

async function api(url, data, method = data === undefined ? "GET" : "POST") {
  let response;
  try {
    response = await fetch(url, data === undefined ? {method} : {
      method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
    });
  } catch {
    throw new Error("Không kết nối được server. Kiểm tra server còn chạy rồi bấm Làm mới.");
  }
  if (method === "DELETE" && response.status === 405) {
    throw new Error("Server đang chạy bản cũ, chưa hỗ trợ xóa. Hãy khởi động lại Character Kit Lab rồi thử lại.");
  }
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof value.detail === "string" ? value.detail : "Yêu cầu chưa thực hiện được. Hãy thử lại.");
  return value;
}

function estimate() {
  $("#request-estimate").textContent = "Tạo dáng chuẩn trước, sau đó mô tả tư thế hoặc chuyển động trong chat.";
  $("#submit-button").textContent = sending ? "Đang tải ảnh lên…" : "Tạo dáng chuẩn";
  $("#submit-button").disabled = !selectedFiles.has("front") || sending;
}

function clearFile(view) {
  if (previewUrls.has(view)) URL.revokeObjectURL(previewUrls.get(view));
  selectedFiles.delete(view); previewUrls.delete(view);
  const slot = document.querySelector(`.view-slot[data-view="${view}"]`);
  slot.querySelector("input").value = "";
  const preview = slot.querySelector(".input-preview");
  preview.hidden = true; preview.removeAttribute("src");
  slot.querySelector(".upload-empty").hidden = false;
  slot.querySelector(".drop-zone").classList.remove("has-file");
  slot.querySelector(".file-info").hidden = true;
  estimate();
}

function chooseFile(view, file) {
  if (!file || sending) return;
  notice("#upload-error", "");
  if (!file.size || file.size > 5 * 1024 * 1024) {
    notice("#upload-error", `Ảnh góc ${viewLabels[view].toLowerCase()} phải có dữ liệu và không quá 5 MB.`);
    return;
  }
  if (!/\.(png|jpe?g|webp)$/i.test(file.name) && !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
    notice("#upload-error", "Hãy chọn ảnh PNG, JPG hoặc WEBP.");
    return;
  }
  if (previewUrls.has(view)) URL.revokeObjectURL(previewUrls.get(view));
  selectedFiles.set(view, file);
  const url = URL.createObjectURL(file);
  previewUrls.set(view, url);
  const slot = document.querySelector(`.view-slot[data-view="${view}"]`);
  const preview = slot.querySelector(".input-preview");
  preview.src = url; preview.hidden = false;
  slot.querySelector(".upload-empty").hidden = true;
  slot.querySelector(".drop-zone").classList.add("has-file");
  slot.querySelector(".file-info").hidden = false;
  const name = slot.querySelector(".file-name");
  name.textContent = file.name; name.title = file.name;
  if (view === "front" && !$("#character-name").value.trim()) $("#character-name").value = file.name.replace(/\.[^.]+$/, "").slice(0, 80);
  estimate();
}

for (const slot of document.querySelectorAll(".view-slot")) {
  const view = slot.dataset.view, input = slot.querySelector("input"), drop = slot.querySelector(".drop-zone");
  input.addEventListener("change", () => chooseFile(view, input.files[0]));
  slot.querySelector(".remove-file").addEventListener("click", () => { if (!sending) clearFile(view); });
  drop.addEventListener("keydown", event => {
    if (event.target === drop && ["Enter", " "].includes(event.key)) { event.preventDefault(); input.click(); }
  });
  for (const name of ["dragenter", "dragover"]) {
    drop.addEventListener(name, event => { event.preventDefault(); if (!sending) drop.classList.add("drag-over"); });
  }
  for (const name of ["dragleave", "drop"]) {
    drop.addEventListener(name, event => { event.preventDefault(); drop.classList.remove("drag-over"); });
  }
  drop.addEventListener("drop", event => {
    if (sending) return;
    if (event.dataTransfer.files.length !== 1) return notice("#upload-error", "Mỗi góc nhìn nhận một ảnh. Hãy kéo ảnh vào đúng ô trước, sau, trái hoặc phải.");
    chooseFile(view, event.dataTransfer.files[0]);
  });
  slot.querySelector(".input-preview").addEventListener("error", () => {
    clearFile(view);
    notice("#upload-error", `Không xem được ảnh góc ${viewLabels[view].toLowerCase()}. Hãy chọn ảnh PNG, JPG hoặc WEBP hợp lệ.`);
  });
}

function disableUploads(disabled) {
  document.querySelectorAll(".view-slot input, .remove-file").forEach(node => { node.disabled = disabled; });
  document.querySelectorAll(".view-slot .drop-zone").forEach(node => node.setAttribute("aria-disabled", String(disabled)));
}

function dataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const extension = file.name.split(".").pop().toLowerCase();
      const mime = {jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp"}[extension] || file.type;
      resolve(`data:${mime};base64,${String(reader.result).split(",")[1]}`);
    };
    reader.onerror = () => reject(new Error("Không đọc được tệp ảnh."));
    reader.readAsDataURL(file);
  });
}

$("#upload-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!selectedFiles.has("front") || sending) return;
  sending = true;
  disableUploads(true);
  estimate(); notice("#upload-error", "");
  try {
    const job = await api("/api/jobs", {
      images: await Promise.all(Object.keys(viewLabels).filter(view => selectedFiles.has(view)).map(async view => ({
        view, filename: selectedFiles.get(view).name, dataUrl: await dataUrl(selectedFiles.get(view)),
      }))), name: $("#character-name").value.trim(),
      stage: "master",
    });
    selectedTab = "master";
    selectJob(job);
    loadHistory();
    if (window.innerWidth < 760) $("#job-panel").scrollIntoView({behavior: "smooth", block: "start"});
  } catch (error) {
    notice("#upload-error", error.message);
  } finally {
    sending = false; disableUploads(false); estimate();
  }
});

function saveCurrent(id) {
  try {
    if (id) localStorage.setItem("character-kit-lab-active", id);
    else localStorage.removeItem("character-kit-lab-active");
  } catch { /* Storage may be disabled. */ }
}

function selectJob(job) {
  clearTimeout(pollTimer);
  currentId = job.id;
  currentJob = job;
  saveCurrent(job.id);
  render(); renderHistory();
  if (busyStates.has(job.status)) pollTimer = setTimeout(() => loadJob(job.id), 1200);
}

async function loadJob(id) {
  currentId = id;
  clearTimeout(pollTimer);
  try {
    const job = await api(`/api/jobs/${id}`);
    if (currentId !== id) return;
    notice("#global-error", "");
    selectJob(job);
    if (!busyStates.has(job.status)) loadHistory();
  } catch (error) {
    if (currentId !== id) return;
    notice("#global-error", error.message);
    pollTimer = setTimeout(() => loadJob(id), 4000);
  }
}

async function loadHistory() {
  try {
    history = (await api("/api/jobs")).jobs.filter(item => !deletedIds.has(item.id));
    renderHistory();
  } catch (error) { notice("#global-error", error.message); }
}

function renderHistory() {
  $("#history").replaceChildren();
  if (!history.length) return $("#history").append(el("p", "muted", "Các lượt thử của bạn sẽ được lưu ở đây."));
  for (const item of history) {
    const row = el("div", "history-row" + (item.id === currentId ? " active" : ""));
    row.dataset.jobId = item.id;
    const button = el("button", "history-item" + (item.id === currentId ? " active" : ""));
    button.type = "button";
    button.setAttribute("aria-pressed", String(item.id === currentId));
    const image = el("img", "history-thumb");
    image.src = `/api/jobs/${item.id}/source`; image.alt = ""; image.loading = "lazy";
    const text = el("span");
    const status = currentJob?.id === item.id ? currentJob.status : item.status;
    text.append(el("strong", "", item.name), el("small", "", statusLabels[status] || status));
    button.append(image, text);
    button.addEventListener("click", () => { selectedTab = "master"; loadJob(item.id); });
    const remove = el("button", "history-delete", deletingIds.has(item.id) ? "Đang xóa…" : "Xóa");
    remove.type = "button";
    remove.setAttribute("aria-label", `Xóa lượt thử: ${item.name}`);
    remove.disabled = busyStates.has(status) || deletingIds.has(item.id) || sending;
    remove.title = busyStates.has(status) ? "Chờ xử lý xong để xóa" : "Xóa ảnh, preset và chat của lượt thử này";
    remove.addEventListener("click", () => deleteJob(item));
    row.append(button, remove);
    $("#history").append(row);
  }
}

async function deleteJob(item) {
  const status = currentJob?.id === item.id ? currentJob.status : item.status;
  if (sending || deletingIds.has(item.id) || busyStates.has(status)) return;
  notice("#history-error", "");
  deletingIds.add(item.id);
  renderHistory();
  try {
    await api(`/api/jobs/${item.id}`, undefined, "DELETE");
    deletedIds.add(item.id);
    history = history.filter(row => row.id !== item.id);
    chatDrafts.delete(item.id); chatBases.delete(item.id);
    notice("#global-error", "");
    if (currentId === item.id) {
      clearTimeout(pollTimer);
      currentId = null; currentJob = null;
      resultSignature = null; chatSignature = null; chatJobId = null; baseSignature = null;
      saveCurrent(null);
      render();
      if (history.length) await loadJob(history[0].id);
    }
    await loadHistory();
  } catch (error) {
    notice("#history-error", error.message);
    await loadHistory();
  } finally {
    deletingIds.delete(item.id);
    renderHistory();
  }
}
$("#refresh-history").addEventListener("click", () => { loadHistory(); if (currentId) loadJob(currentId); });

function action(text, handler, primary = false) {
  const button = el("button", primary ? "primary" : "secondary", text);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

async function resumeJob(regenerate = [], stage = "all") {
  if (!currentJob || busyStates.has(currentJob.status) || sending) return;
  const id = currentJob.id;
  sending = true;
  render(); estimate();
  try {
    const job = await api(`/api/jobs/${id}/resume`, {stage, regenerate});
    if (currentId === id) selectJob(job);
    await loadHistory();
  } catch (error) { notice("#global-error", error.message); }
  finally { sending = false; render(); estimate(); }
}

function render() {
  const job = currentJob;
  if (!job) {
    $("#empty-state").hidden = false;
    $("#job-panel").hidden = true; $("#chat-panel").hidden = true;
    $("#result-content").replaceChildren(); $("#chat-messages").replaceChildren();
    $("#chat-input").value = "";
    return;
  }
  $("#empty-state").hidden = true; $("#job-panel").hidden = false;
  $("#job-panel").setAttribute("aria-busy", String(busyStates.has(job.status)));
  $("#job-title").textContent = job.name;
  const count = job.presets?.length || 0;
  $("#job-subtitle").textContent = `Ảnh nhân vật · ${count} tư thế · ${new Date(job.createdAt).toLocaleString("vi-VN", {hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit"})}`;
  const badge = $("#job-status");
  badge.textContent = statusLabels[job.status] || job.status;
  badge.className = "status-badge" + (job.status === "review_passed" ? " good" : ["failed", "unsupported"].includes(job.status) ? " bad" : ["needs_revision", "interrupted"].includes(job.status) ? " pending" : "");
  const events = job.events || [];
  const lastEvent = events.at(-1)?.message;
  const numbered = events.map(event => Number(event.message.match(/^(\d)\./)?.[1]) || 0);
  const currentStep = Math.max(0, ...numbered);
  const cycle = events.some(event => /sprite sheet|Cắt khung|Kiểm tra chu kỳ/.test(event.message));
  const steps = job.workKind === "chat" ? cycle ? ["Mô tả", "Sprite sheet", "Cắt khung", "Kiểm tra"] : ["Mô tả", "Tạo ảnh", "Kiểm tra"] : ["Phân tích ảnh", "Dáng chuẩn"];
  $("#progress-steps").replaceChildren(...steps.map((label, index) => {
    const done = index + 1 < currentStep || ["review_passed", "master_ready", "awaiting_visual_review"].includes(job.status);
    const node = el("li", done ? "done" : index + 1 === currentStep && job.status === "running" ? "active" : "");
    node.append(el("div", "step-track"), el("span", "", label));
    return node;
  }));
  $("#current-event").textContent = job.status === "queued" ? "Đang chờ xử lý. Mỗi lần xử lý một yêu cầu." : lastEvent || "";
  notice("#job-error", job.error);
  const messages = {
    master_ready: "Dáng chuẩn đã sẵn sàng. Mô tả tư thế hoặc chuyển động bạn muốn trong chat.",
    needs_revision: "Ảnh cần chỉnh sửa. Xem nhận xét rồi mô tả điều cần sửa trong chat.",
    review_passed: "Kết quả đã qua kiểm tra tự động. Hãy xem lại nhân vật và chuyển động trước khi sử dụng.",
    awaiting_visual_review: "Các ảnh đã xuất, cần kiểm tra chất lượng bằng mắt.",
  };
  notice("#job-notice", messages[job.status]);
  $("#job-actions").replaceChildren();
  if (!busyStates.has(job.status) && job.status !== "unsupported") {
    if (job.status === "master_ready") {
      $("#job-actions").append(action("Tạo lại dáng chuẩn", () => resumeJob(["master"], "master")));
    } else if (["failed", "interrupted"].includes(job.status)) {
      $("#job-actions").append(action("Chạy tiếp", () => resumeJob([], job.stage), true));
    }
    const config = job.files.find(file => file.file === "character_presets.json");
    if (config) {
      const link = el("a", "secondary", "Tải preset JSON"); link.href = config.url; link.download = "character_presets.json";
      $("#job-actions").append(link);
    }
    if (job.canChat) $("#job-actions").append(action("Chat tạo tư thế", () => {
      $("#chat-panel").scrollIntoView({behavior: "smooth", block: "start"});
      $("#chat-input").focus({preventScroll: true});
    }));
  }
  $("#job-actions").querySelectorAll("button").forEach(button => { button.disabled = sending; });
  document.querySelectorAll("[data-tab]").forEach(button => {
    button.setAttribute("aria-selected", String(button.dataset.tab === selectedTab));
    button.tabIndex = button.dataset.tab === selectedTab ? 0 : -1;
  });
  $("#result-content").setAttribute("aria-labelledby", `tab-${selectedTab}`);
  const signature = JSON.stringify([job.id, job.status, job.updatedAt, job.files, selectedTab, sending]);
  if (signature !== resultSignature) { resultSignature = signature; renderResults(); }
  renderChat();
}

function imageCard(label, url, regenerate) {
  const figure = el("figure", "image-card");
  const art = el("div", "art");
  const link = el("a"); link.href = url; link.target = "_blank"; link.rel = "noopener";
  link.setAttribute("aria-label", `Xem ảnh lớn: ${label}`);
  const image = el("img"); image.src = url; image.alt = label; image.loading = "lazy";
  link.append(image); art.append(link);
  const caption = el("figcaption"); caption.append(el("span", "", label));
  if (regenerate && !busyStates.has(currentJob.status) && currentJob.status !== "unsupported") {
    const button = el("button", "text-button", "Tạo lại"); button.type = "button"; button.disabled = sending;
    button.setAttribute("aria-label", `Tạo lại ${label}`);
    button.addEventListener("click", () => resumeJob([regenerate], regenerate === "master" && currentJob.stage === "master" ? "master" : "all"));
    caption.append(button);
  }
  figure.append(art, caption);
  return figure;
}

function renderResults() {
  const job = currentJob, content = $("#result-content");
  content.replaceChildren();
  if (selectedTab === "master") {
    const grid = el("div", "image-grid");
    if (job.sourceImages?.length) {
      for (const source of job.sourceImages) grid.append(imageCard(`Ảnh gốc · ${viewLabels[source.view] || source.view}`, source.url));
    } else grid.append(imageCard("Ảnh gốc", job.sourceUrl));
    const master = job.files.find(file => file.file === "master.png");
    if (master) grid.append(imageCard("Dáng chuẩn", master.url + "?v=" + encodeURIComponent(job.updatedAt), "master"));
    else grid.append(el("div", "placeholder", "Dáng chuẩn sẽ xuất hiện ở đây sau khi xử lý ảnh."));
    content.append(grid);
  } else if (selectedTab === "presets") {
    const files = job.files.filter(file => file.kind === "preview");
    if (!files.length) return content.append(el("p", "empty-message", "Mô tả tư thế hoặc chuyển động trong chat để tạo ảnh."));
    const grid = el("div", "image-grid");
    for (const file of files) {
      const key = file.file.split("/").at(-1).replace(/\.png$/, "");
      const label = job.presets?.find(preset => preset.id === key)?.name || presetLabels[key] || key;
      grid.append(imageCard(label, file.url + "?v=" + encodeURIComponent(job.updatedAt)));
    }
    content.append(grid);
  } else {
    const report = job.report;
    if (!report) return content.append(el("p", "empty-message", "Báo cáo sẽ được cập nhật khi xử lý ảnh."));
    content.append(el("p", "report-summary", report.visual_review?.summary || report.identity?.reason || "Đang kiểm tra ảnh và chuyển động."));
    if (report.identity?.description) content.append(el("p", "muted", report.identity.description));
    const issues = [...(report.visual_review?.issues || []), ...(report.image_checks || []), ...(report.cycle_checks || [])];
    for (const [key, value] of Object.entries(report.parts || {})) {
      for (const issue of value.checks || []) issues.push({...issue, target: key});
    }
    for (const issue of issues) {
      const node = el("div", "issue");
      node.append(el("strong", "", `${issue.severity === "error" ? "Cần sửa" : "Lưu ý"} · ${partLabels[issue.target] || issue.target}`), el("span", "", issue.detail));
      content.append(node);
    }
    const details = el("details", "report-details");
    details.append(el("summary", "", "Xem JSON báo cáo"), el("pre", "", JSON.stringify(report, null, 2)));
    content.append(details);
  }
}

function cyclePlayer(animation) {
  const wrapper = el("div", "cycle-player");
  const viewport = el("div", "cycle-viewport");
  viewport.style.aspectRatio = `${animation.canvas[0]} / ${animation.canvas[1]}`;
  const sprite = el("img", "cycle-sprite");
  sprite.src = animation.sprite; sprite.alt = animation.name || "Xem chuyển động nhân vật";
  sprite.style.width = `${animation.columns * 100}%`;
  sprite.style.height = `${animation.rows * 100}%`;
  viewport.append(sprite);
  const count = animation.frames.length;
  const loop = animation.loop !== false;
  const poses = animation.frames.map((frame, index) => ({
    offset: index / count,
    transform: `translate(${-frame.rect[0] / (animation.columns * animation.canvas[0]) * 100}%, ${-frame.rect[1] / (animation.rows * animation.canvas[1]) * 100}%)`,
    easing: "steps(1, end)",
  }));
  const keyframes = [...poses, {offset: 1, transform: loop ? poses[0].transform : poses.at(-1).transform}];
  const playback = sprite.animate(keyframes, {
    duration: count / animation.fps * 1000, iterations: loop ? Infinity : 1, fill: "forwards",
  });
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) playback.pause();
  const controls = el("div", "cycle-controls");
  const play = el("button", "secondary"); play.type = "button";
  const sync = () => {
    const running = playback.playState === "running";
    play.textContent = running ? "Tạm dừng" : playback.playState === "finished" ? "Phát lại" : loop ? "Phát lặp" : "Phát";
    play.setAttribute("aria-pressed", String(running));
  };
  sync();
  playback.onfinish = sync;
  play.addEventListener("click", () => {
    if (playback.playState === "running") playback.pause();
    else {
      if (playback.playState === "finished") playback.currentTime = 0;
      playback.play();
    }
    sync();
  });
  const speed = el("select", "cycle-speed"); speed.setAttribute("aria-label", "Tốc độ phát chuyển động");
  for (const fps of [6, 8, 10, 12, 15, 18]) {
    const option = el("option", "", `${fps} khung/giây`); option.value = String(fps);
    speed.append(option);
  }
  speed.value = String(animation.fps);
  speed.addEventListener("change", () => playback.updatePlaybackRate(Number(speed.value) / animation.fps));
  controls.append(play, speed);
  wrapper.append(viewport, controls);
  const downloads = el("div", "cycle-downloads");
  for (const [label, url, filename] of [["Tải sprite sheet", animation.sprite, "motion-sprites.png"],
      ["Tải thứ tự khung hình", animation.manifest, "motion-animation.json"]]) {
    const link = el("a", "text-button", label); link.href = url; link.download = filename;
    downloads.append(link);
  }
  wrapper.append(downloads);
  return wrapper;
}

function renderChat() {
  const job = currentJob;
  const changedJob = chatJobId !== job.id;
  $("#chat-panel").hidden = false;
  $("#chat-heading").textContent = `Chat với AI · ${job.name}`;
  if (chatJobId !== job.id) {
    chatJobId = job.id;
    $("#chat-input").value = chatDrafts.get(job.id) || "";
    notice("#chat-error", "");
  }
  const bases = JSON.stringify([job.id, job.presets]);
  if (bases !== baseSignature) {
    baseSignature = bases;
    $("#chat-base").replaceChildren(el("option", "", "Tự chọn theo cuộc trò chuyện"));
    $("#chat-base").firstChild.value = "";
    for (const preset of job.presets || []) {
      const option = el("option", "", presetLabels[preset.id] || preset.name);
      option.value = preset.id;
      $("#chat-base").append(option);
    }
    $("#chat-base").value = chatBases.get(job.id) || "";
    if ($("#chat-base").selectedIndex < 0) $("#chat-base").value = "";
  }
  const busy = busyStates.has(job.status) || sending;
  $("#chat-base").disabled = busy || !job.canChat;
  $("#chat-input").disabled = !job.canChat;
  $("#chat-send").disabled = busy || !job.canChat || !$("#chat-input").value.trim();
  $("#chat-send").textContent = busy ? "Đang xử lý…" : "Gửi mô tả";
  $("#chat-hint").textContent = !job.canChat ? "Tạo dáng chuẩn trước để AI có ảnh tham chiếu của nhân vật."
    : busy ? "Đang xử lý nhân vật. Bạn có thể soạn mô tả tiếp theo trong lúc chờ."
    : "Mô tả tư thế hoặc chuyển động bất kỳ; AI chọn 2–12 khung phù hợp. Enter để gửi.";
  document.querySelectorAll("[data-suggestion]").forEach(button => { button.disabled = !job.canChat; });
  const signature = JSON.stringify([job.id, job.chat, job.status, job.events?.at(-1)]);
  if (signature === chatSignature) return;
  chatSignature = signature;
  const log = $("#chat-messages");
  const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
  log.getAnimations({subtree: true}).forEach(animation => animation.cancel());
  log.replaceChildren();
  if (!job.chat?.length) {
    log.append(el("p", "chat-welcome", "Bạn muốn nhân vật thể hiện điều gì? Ví dụ: “Mặt ngạc nhiên, tay phải che miệng” hoặc “Giữ dáng này, cười vui hơn”."));
  }
  for (const message of job.chat || []) {
    const row = el("article", "chat-message " + message.role);
    const label = el("span", "chat-role", message.role === "user" ? "Bạn" : "AI");
    const bubble = el("div", "chat-bubble");
    bubble.append(el("p", "", message.text));
    if (["queued", "running"].includes(message.status)) {
      bubble.append(el("p", "chat-working", job.events?.at(-1)?.message || "Đang chờ xử lý…"));
    }
    if (message.animation) {
      bubble.append(cyclePlayer(message.animation));
      bubble.append(el("p", "chat-review", message.status === "needs_revision"
        ? "Chuyển động cần chỉnh sửa: " + (message.review?.summary || "Kiểm tra các pha và chuyển tiếp giữa khung hình.")
        : (message.review?.summary || "Đã lưu chuyển động. Xem phát để kiểm tra.")));
      for (const issue of message.cycleChecks || []) {
        bubble.append(el("p", "chat-review", `Khung ${issue.target}: ${issue.detail}`));
      }
      const frames = el("div", "cycle-frames");
      for (const frame of message.animation.frames) {
        const card = imageCard(`${frame.index + 1}. ${frame.name}`, frame.image);
        if (frame.status === "needs_revision") card.append(el("p", "chat-review", "Khung này cần chỉnh sửa."));
        const use = el("button", "text-button", "Dùng khung này làm tham chiếu"); use.type = "button";
        use.addEventListener("click", () => {
          chatBases.set(job.id, frame.presetId); $("#chat-base").value = frame.presetId;
          $("#chat-input").focus();
        });
        card.append(use); frames.append(card);
      }
      bubble.append(frames);
    } else if (message.image) {
      const result = imageCard(message.name || "Preset mới", message.image);
      result.classList.add("chat-result");
      bubble.append(result);
      bubble.append(el("p", "chat-review", message.status === "needs_revision"
        ? "Cần chỉnh sửa: " + (message.review?.summary || "Xem báo cáo để điều chỉnh.")
        : "Đã lưu preset. Bạn có thể mô tả tiếp để chỉnh sửa từ tư thế này."));
      const use = el("button", "text-button", "Dùng tư thế này làm tham chiếu");
      use.type = "button";
      use.addEventListener("click", () => {
        chatBases.set(job.id, message.presetId);
        $("#chat-base").value = message.presetId;
        $("#chat-input").focus();
      });
      bubble.append(use);
    }
    row.append(label, bubble); log.append(row);
  }
  if (follow || changedJob) log.scrollTop = log.scrollHeight;
}

$("#chat-input").addEventListener("input", () => {
  if (currentJob) { chatDrafts.set(currentJob.id, $("#chat-input").value); renderChat(); }
});
$("#chat-base").addEventListener("change", () => {
  if (currentJob) chatBases.set(currentJob.id, $("#chat-base").value);
});
document.querySelectorAll("[data-suggestion]").forEach(button => button.addEventListener("click", () => {
  $("#chat-input").value = button.dataset.suggestion;
  if (currentJob) chatDrafts.set(currentJob.id, $("#chat-input").value);
  renderChat(); $("#chat-input").focus();
}));
$("#chat-input").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!$("#chat-send").disabled) $("#chat-form").requestSubmit();
  }
});
$("#chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!currentJob || !currentJob.canChat || busyStates.has(currentJob.status) || sending) return;
  const text = $("#chat-input").value.trim();
  if (!text) return;
  const id = currentJob.id;
  const basePresetId = $("#chat-base").value || null;
  sending = true; render(); estimate(); notice("#chat-error", "");
  try {
    const job = await api(`/api/jobs/${id}/chat`, {text, basePresetId});
    chatDrafts.set(id, "");
    if (currentId === id) {
      $("#chat-input").value = "";
      selectJob(job);
      $("#chat-messages").scrollTop = $("#chat-messages").scrollHeight;
    }
    loadHistory();
  } catch (error) {
    if (currentId === id) notice("#chat-error", error.message);
  } finally { sending = false; render(); estimate(); }
});

document.querySelectorAll("[data-tab]").forEach(button => {
  button.addEventListener("click", () => { selectedTab = button.dataset.tab; render(); });
  button.addEventListener("keydown", event => {
    const tabs = [...document.querySelectorAll("[data-tab]")];
    let index = tabs.indexOf(button);
    if (event.key === "ArrowRight") index = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") index = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") index = 0;
    else if (event.key === "End") index = tabs.length - 1;
    else return;
    event.preventDefault(); selectedTab = tabs[index].dataset.tab; render(); tabs[index].focus();
  });
});

async function initialize() {
  estimate(); await loadHistory();
  let previous;
  try { previous = localStorage.getItem("character-kit-lab-active"); } catch { /* Optional. */ }
  const job = history.find(row => row.id === previous) || history[0];
  if (job) loadJob(job.id);
}
initialize();
