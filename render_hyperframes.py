#!/usr/bin/env python3
"""Ghép preview HTML thành một project HyperFrames và video MP4.

python3 render_hyperframes.py --input preview_samset --output videos/samset.mp4
python3 render_hyperframes.py --input preview_samset/phase_2.html \
    preview/phase_1/index.html --output videos/selected.mp4

Chỉ dùng thư viện chuẩn Python. Render cần Node.js >=22, HyperFrames >=0.9.33,
Chrome và FFmpeg. Không gọi AI, không sinh lại asset, không thêm âm thanh.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from urllib.parse import quote, unquote, urlsplit


HYPERFRAMES_VERSION = "0.9.33"
EXPORT_FPS = 30
EXPORT_QUALITY = "delivery"
MARKER = "flip_html.render_hyperframes.v1"


class PreviewError(ValueError):
    pass


class MetadataParser(HTMLParser):
    """Đọc JSON nhúng mà không chạy JavaScript của preview."""

    def __init__(self, source: str):
        super().__init__()
        self.blocks: dict[str, str] = {}
        self.block: str | None = None
        self.size: tuple[int, int] | None = None
        self.stage_selector: str | None = None
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "canvas" and attrs.get("id") == "scene":
            try:
                self.size = (int(attrs["width"]), int(attrs["height"]))
            except (KeyError, ValueError):
                pass
        if attrs.get("id") == "stage":
            self.stage_selector = "#stage"
        elif self.stage_selector is None and "stage" in attrs.get("class", "").split():
            self.stage_selector = ".stage"
        if tag == "script" and attrs.get("type") == "application/json":
            self.block = attrs.get("id", "")
            self.blocks[self.block] = ""

    def handle_data(self, data):
        if self.block is not None:
            self.blocks[self.block] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.block = None

    def data(self, key):
        try:
            return json.loads(self.blocks[key]) if key in self.blocks else None
        except json.JSONDecodeError as exc:
            raise PreviewError(f"JSON nhúng #{key} không hợp lệ: {exc}") from exc


@dataclass(frozen=True)
class Scene:
    path: Path
    preview_root: Path
    duration: float
    title: str
    size: tuple[int, int]
    kind: str
    audio_path: Path | None = None
    audio_duration: float = 0


def positive(value, label: str) -> float:
    try:
        result = float(value)
    except (ValueError, TypeError) as exc:
        raise PreviewError(f"{label} phải là số dương: {value!r}") from exc
    if isinstance(value, bool) or not math.isfinite(result) or result <= 0:
        raise PreviewError(f"{label} phải là số dương hữu hạn: {value!r}")
    return result


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreviewError(f"Không đọc được {path}: {exc}") from exc


def local_path(root: Path, src: str) -> Path:
    parts = urlsplit(src)
    if parts.scheme or parts.netloc or parts.query or parts.fragment:
        raise PreviewError(f"Preview phải là đường dẫn nội bộ: {src}")
    path = (root / unquote(parts.path)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise PreviewError(f"Preview nằm ngoài thư mục đầu vào: {src}")
    return path


def read_scene(path: Path, entry=None) -> Scene:
    if not path.is_file():
        raise PreviewError(f"Thiếu phase: {path}. Hãy sinh preview phase này trước.")
    source = path.read_text(encoding="utf-8")
    if not re.search(r"window\.renderAt\s*=", source):
        # Legacy PNG previews keep renderAt in script.js; scene wrappers expose it inline.
        script = path.parent / "script.js"
        if not script.is_file() or "window.renderAt" not in script.read_text(encoding="utf-8"):
            raise PreviewError(f"{path} không có window.renderAt(time).")
    meta = MetadataParser(source)
    data = meta.data("scene-data")
    has_metadata = isinstance(data, dict) and isinstance(data.get("phase"), dict)
    kind = ('three-js' if has_metadata and data.get('renderer') == 'three-js-v1'
            else 'motion-canvas' if has_metadata and data.get('renderer', '').startswith('motion-canvas-')
            else 'html' if has_metadata and data.get('renderer', '')
            else 'png' if has_metadata else 'html')
    is_png = kind == 'png'
    root = path.parent.parent if is_png else path.parent
    phase = data["phase"] if has_metadata else entry
    if not phase:
        match = re.fullmatch(r"phase_(\d+)\.html", path.name)
        script_path = root / "kich_ban.json"
        if match and script_path.is_file():
            phases = load_json(script_path).get("phases", [])
            index = int(match[1]) - 1
            if 0 <= index < len(phases):
                phase = phases[index]
        if not phase:
            duration = re.search(r"\b(?:var|let|const)\s+D\s*=\s*([\d.]+)", source)
            if duration:
                phase = {"duration": duration[1]}
    if not phase:
        raise PreviewError(f"Không tìm được thời lượng cho {path}.")
    duration = positive(phase.get("duration"), f"Thời lượng {path}")
    size = meta.size or (1920, 1080)
    if min(size) <= 0:
        raise PreviewError(f"Kích thước không hợp lệ trong {path}: {size}")
    audio = phase.get('audio')
    audio_path = local_path(root, audio['src']) if audio else None
    audio_duration = positive(audio['duration'], 'Thời lượng audio') if audio else 0
    if audio and (not audio_path.is_file() or audio_duration > duration + .01):
        raise PreviewError('Thiếu audio hoặc audio dài hơn cảnh.')
    return Scene(path, root, duration, str(phase.get("title", phase.get('name', path.stem))),
                 size, kind, audio_path, audio_duration)


def collect_scenes(inputs: list[Path]) -> list[Scene]:
    scenes = []
    for given in inputs:
        path = given.expanduser().resolve()
        if not path.exists():
            raise PreviewError(f"Không tìm thấy đầu vào: {path}")
        # index.html của thư mục preview là playlist, index trong phase là scene.
        index = path / "index.html" if path.is_dir() else path
        entries = None
        if index.is_file() and index.name == "index.html":
            entries = MetadataParser(index.read_text(encoding="utf-8")).data("data")
        if isinstance(entries, list) and entries:
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("src"), str):
                    raise PreviewError(f"Playlist không hợp lệ: {index}")
                scenes.append(read_scene(local_path(index.parent, entry["src"]), entry))
        elif path.is_dir() and (path / "scene_plan.json").is_file():
            plan = load_json(path / "scene_plan.json")
            for i, phase in enumerate(plan.get("phases", []), 1):
                scenes.append(read_scene(path / f"phase_{i}" / "index.html", phase))
        elif path.is_dir() and (path / "kich_ban.json").is_file():
            script = load_json(path / "kich_ban.json")
            for i, phase in enumerate(script.get("phases", []), 1):
                scenes.append(read_scene(path / f"phase_{i}.html", phase))
        elif index.is_file():
            scenes.append(read_scene(index))
        else:
            raise PreviewError(f"{path} không phải thư mục preview hoặc file phase HTML.")
    if not scenes:
        raise PreviewError("Không có phase nào trong các preview đã chọn.")
    return scenes


def number(value: float) -> str:
    return format(value, ".12g")


def script_json(value) -> str:
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def scene_html(scene: Scene, scene_id: str, src: str, fps: int) -> str:
    # Giữ runtime preview; chờ bản đồ và ảnh của mỗi thời điểm sẵn sàng
    # trước khi HyperFrames chụp frame tiếp theo.
    return f'''<template>
  <style>
    #root {{ position:absolute; inset:0; background:#000; overflow:hidden; }}
    iframe {{ position:absolute; border:0; width:100%; height:100%; }}
  </style>
  <div id="root" data-composition-id="{scene_id}" data-width="{scene.size[0]}" data-height="{scene.size[1]}">
    <iframe id="{scene_id}-preview" class="clip" data-start="0" data-duration="{number(scene.duration)}"
      data-track-index="1" title="{escape(scene.title, quote=True)}"></iframe>
  </div>
  <script>
    (() => {{
      const iframe = document.getElementById("{scene_id}-preview");
      const duration = {number(scene.duration)};
      const compiled = {str(scene.kind in ('motion-canvas', 'three-js')).lower()};
      const webgl = {str(scene.kind == 'three-js').lower()};
      const setTimer = window.__HF_VIRTUAL_TIME__?.originalSetTimeout || setTimeout;
      const clearTimer = window.__HF_VIRTUAL_TIME__?.originalClearTimeout || clearTimeout;
      let active;
      let signalReady;
      let requestId = 0;
      const requests = new Map();
      if (compiled) {{
        iframe.setAttribute("sandbox", "allow-scripts");
        window.addEventListener("message", event => {{
          if (event.source !== iframe.contentWindow) return;
          if (event.data?.type === "preview-ready") signalReady?.(null);
          if (event.data?.type === "preview-error") signalReady?.(new Error(event.data.message));
          if (event.data?.type !== "motion-rendered") return;
          const request = requests.get(event.data.id);
          if (!request) return;
          requests.delete(event.data.id);
          event.data.error ? request.reject(new Error(event.data.error)) : request.resolve();
        }});
      }}
      function loadCompiled() {{
        return active ??= new Promise((resolve, reject) => {{
          const timer = setTimer(() => signalReady?.(new Error("Không tải được cảnh animation sau 60 giây")), 60000);
          signalReady = error => {{
            clearTimer(timer);
            signalReady = undefined;
            error ? reject(error) : resolve();
          }};
          iframe.src = {script_json(src)};
        }});
      }}
      function renderWebGL(time) {{
        const pool = window.__flipWebGLFrames ??= {{scenes: new Map(), queue: Promise.resolve()}};
        const acquire = pool.queue.then(async () => {{
          pool.scenes.delete(iframe);
          if (pool.scenes.size >= 2) {{
            const [old, release] = pool.scenes.entries().next().value;
            pool.scenes.delete(old);
            await release();
          }}
          pool.scenes.set(iframe, () => {{
            active = undefined;
            return new Promise(resolve => {{
              const done = () => {{ clearTimer(timer); iframe.removeEventListener("load", done); resolve(); }};
              const timer = setTimer(done, 1000);
              iframe.addEventListener("load", done);
              iframe.src = "about:blank";
            }});
          }});
          await loadCompiled();
          await renderMotion(time);
        }});
        pool.queue = acquire.catch(() => {{}});
        return acquire;
      }}
      function renderMotion(time) {{
        return new Promise((resolve, reject) => {{
          const id = ++requestId;
          const timer = setTimer(() => {{requests.delete(id); reject(new Error("Animation frame timeout"));}}, 60000);
          requests.set(id, {{resolve: () => {{clearTimer(timer); resolve();}}, reject: error => {{clearTimer(timer); reject(error);}}}});
          iframe.contentWindow.postMessage({{type:"motion-render", id, t:time, fps:{fps}}}, "*");
        }});
      }}
      async function renderFrame(time) {{
        if (compiled) {{
          if (webgl) return renderWebGL(time);
          await loadCompiled();
          return renderMotion(time);
        }}
        const win = iframe.contentWindow;
        const frameResult = win.renderAt(time);
        if (frameResult && typeof frameResult.then === "function") await frameResult;
        for (const img of win.document.images) {{
          // Timeline overlays may start with an empty image placeholder.
          const source = img.currentSrc || img.getAttribute("src") || img.getAttribute("srcset");
          if (!source || !source.trim()) continue;
          if (!img.complete) await img.decode();
          if (!img.naturalWidth) throw new Error("Ảnh bị thiếu: " + source);
        }}
      }}
      // HyperFrames waits on every registered buildReady promise before its first seek.
      // Start 3D iframes only when a requested frame actually uses the clip.
      const ready = webgl ? Promise.resolve() : compiled ? loadCompiled().then(() => renderFrame(0)) : new Promise((resolve, reject) => {{
        iframe.addEventListener("error", () => reject(new Error("Không tải được preview")), {{once:true}});
        iframe.addEventListener("load", async () => {{
          try {{
            const win = iframe.contentWindow;
            if (typeof win.renderAt !== "function") throw new Error("Preview thiếu renderAt(time)");
            if (win.previewReady && await win.previewReady === false) throw new Error("Preview không tải được asset PNG");
            await win.document.fonts.ready;
            await renderFrame(0);
            resolve();
          }} catch (error) {{ reject(error); }}
        }}, {{once:true}});
        iframe.src = {script_json(src)};
      }});
      window.__hf = window.__hf || {{}};
      window.__hf.buildReady = window.__hf.buildReady || {{}};
      window.__hf.buildReady["{scene_id}"] = ready;
      window.__hyperframes.registerFrameSource({{
        element: iframe,
        ready,
        sourceRange: {{start:0, duration, fps:{fps}}},
        render: renderFrame
      }});
      const clock = {{time:0}};
      const tl = gsap.timeline({{paused:true}});
      tl.to(clock, {{time:duration, duration, ease:"none"}}, 0);
      window.__timelines["{scene_id}"] = tl;
    }})();
  </script>
</template>
'''


def export_source(source: str) -> str:
    """Chỉ thay bố cục bản sao xuất video, giữ runtime và preview gốc."""
    metadata = MetadataParser(source)
    data = metadata.data('scene-data')
    if isinstance(data, dict) and (data.get('renderer', '').startswith('motion-canvas-')
                                   or data.get('renderer') == 'three-js-v1'):
        # Motion Canvas measures shapes/text in an off-screen DOM tree outside #stage.
        # Hiding those nodes collapses every filled shape and text to zero size.
        # Its trusted page is already a full-frame canvas without playback UI.
        return source
    stage = metadata.stage_selector
    css = "audio{display:none!important}\n"
    if stage:
        # Giữ stage và toàn bộ lớp con (caption, artwork), ẩn các nhánh UI
        # ở mọi cấp wrapper. Không phụ thuộc loại renderer hay cấu trúc main.
        # Agent bundles of Motion Canvas carry no scene-data, but still measure
        # layout in #motion-canvas-2d-frame outside the stage: never hide it.
        keep = f':not({stage}):not(:has({stage})):not(#motion-canvas-2d-frame)'
        css += f"""
html,body{{margin:0!important;padding:0!important;width:100%;height:100%;overflow:hidden!important;background:#000!important}}
body :has({stage}){{position:static!important;margin:0!important;padding:0!important;width:100%!important;height:100%!important;min-height:0!important;max-width:none!important;border:0!important;box-shadow:none!important;transform:none!important}}
body > {keep},body :has({stage}) > {keep}{{display:none!important}}
{stage}{{position:absolute!important;inset:0!important;margin:0!important;padding:0!important;width:100%!important;height:100%!important;min-width:0!important;min-height:0!important;max-width:none!important;max-height:none!important;aspect-ratio:auto!important;border:0!important;border-radius:0!important;box-shadow:none!important;transform:none!important}}
"""
    style = '<style id="hyperframes-export">\n' + css + '</style>'
    if re.search(r"</head\s*>", source, re.IGNORECASE):
        return re.sub(r"</head\s*>", lambda match: style + match[0], source,
                      count=1, flags=re.IGNORECASE)
    return style + source


def prepare_music(source: Path, target: Path, duration: float, volume: float):
    """Loop the track over the whole video at background level, fading in and out."""
    if not source.is_file():
        raise PreviewError(f"Thiếu file nhạc nền {source.name}.")
    if not 0 < volume <= 1:
        raise PreviewError("Âm lượng nhạc nền phải trong khoảng (0, 1].")
    fade_out = min(2.5, duration / 3)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Cut by sample count: "-t" on a looped Opus input ends ~70 ms short and HyperFrames
    # would then shorten the slot. apad covers the tail if the loop stops early.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", str(source),
                    "-af", f"aresample=48000,apad,atrim=end_sample={round(duration * 48000)},volume={volume},"
                           f"afade=t=in:d={min(1.5, duration / 3):.3f},"
                           f"afade=t=out:st={duration - fade_out:.3f}:d={fade_out:.3f}",
                    "-ac", "2", str(target)], check=True, capture_output=True)


def prepare_project(scenes: list[Scene], project: Path, fps: int, music: Path | None = None,
                    music_volume: float = 0.2) -> dict:
    project = project.resolve()
    for scene in scenes:
        if project.is_relative_to(scene.preview_root) or scene.preview_root.is_relative_to(project):
            raise PreviewError("Project HyperFrames phải nằm ngoài các thư mục preview đầu vào.")
    manifest_path = project / "preview_manifest.json"
    if project.exists() and any(project.iterdir()):
        if not manifest_path.is_file() or load_json(manifest_path).get("generator") != MARKER:
            raise PreviewError(f"Thư mục {project} đã có dữ liệu khác. Chọn --project-dir mới.")
    project.mkdir(parents=True, exist_ok=True)
    (project / "compositions").mkdir(exist_ok=True)
    roots = {}
    rows, hosts = [], []
    has_audio = False
    start = 0.0
    for i, scene in enumerate(scenes, 1):
        scene_id = f"scene-{i:03d}"
        if scene.preview_root not in roots:
            dest = project / "assets" / "previews" / f"source-{len(roots) + 1:03d}"
            dest.mkdir(parents=True, exist_ok=True)
            # Chỉ sao chép media và file runtime, không chép .env hay prompt API.
            if (scene.preview_root / "assets").is_dir():
                shutil.copytree(scene.preview_root / "assets", dest / "assets", dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(".source", "*.meta.json", "*.txt"))
            for pattern in ("*.css", "*.js"):
                for item in scene.preview_root.glob(pattern):
                    shutil.copy2(item, dest / item.name)
            roots[scene.preview_root] = dest
        dest = roots[scene.preview_root]
        relative = scene.path.relative_to(scene.preview_root)
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if scene.kind == "png":
            for pattern in ("*.css", "*.js"):
                for item in scene.path.parent.glob(pattern):
                    shutil.copy2(item, target.parent / item.name)
        source = scene.path.read_text(encoding="utf-8")
        source = inline_fonts(export_source(source), scene.path.parent, scene.preview_root)
        target.write_text(source, encoding="utf-8")
        src = quote(target.relative_to(project).as_posix(), safe="/")
        (project / "compositions" / f"{scene_id}.html").write_text(
            scene_html(scene, scene_id, src, fps), encoding="utf-8")
        hosts.append(f'''    <div id="{scene_id}" class="clip" data-composition-id="{scene_id}"
      data-composition-src="compositions/{scene_id}.html" data-start="{number(start)}"
      data-duration="{number(scene.duration)}" data-track-index="1" data-track-kind="graphics"
      data-width="{scene.size[0]}" data-height="{scene.size[1]}"></div>''')
        if scene.audio_path:
            has_audio = True
            relative_audio = scene.audio_path.relative_to(scene.preview_root)
            audio_target = dest / relative_audio
            audio_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(scene.audio_path, audio_target)
            audio_src = quote(audio_target.relative_to(project).as_posix(), safe='/')
            hosts.append(f'    <audio id="{scene_id}-voiceover" class="clip" src="{audio_src}" '
                         f'data-start="{number(start)}" data-duration="{number(scene.audio_duration)}" '
                         'data-track-index="2" data-track-kind="audio" preload="auto"></audio>')
        rows.append({"id": scene_id, "source": str(scene.path), "title": scene.title,
                     "start": start, "duration": scene.duration, "kind": scene.kind})
        start = math.fsum([start, scene.duration])
    if music:
        # Ghép sẵn nhạc đủ thời lượng: HyperFrames chỉ cần phát một track nền.
        prepare_music(music, project / "assets" / "music.wav", start, music_volume)
        hosts.append(f'    <audio id="background-music" class="clip" src="assets/music.wav" data-start="0" '
                     f'data-duration="{number(start)}" data-track-index="3" data-track-kind="audio" '
                     'preload="auto"></audio>')
    width, height = scenes[0].size
    gsap = Path(__file__).resolve().parent / 'frontend/node_modules/gsap/dist/gsap.min.js'
    if gsap.is_file():
        (project / 'assets').mkdir(exist_ok=True)
        shutil.copy2(gsap, project / 'assets/gsap.min.js')
    else:
        raise PreviewError('Thiếu GSAP cục bộ. Chạy npm install trong frontend/.')
    html = f'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><title>Preview video</title>
<style>html,body{{margin:0;background:#000}}#root{{position:relative;width:{width}px;height:{height}px;overflow:hidden}}</style>
<script src="assets/gsap.min.js"></script>
</head><body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{number(start)}"
    data-width="{width}" data-height="{height}" data-fps="{fps}">
{chr(10).join(hosts)}
  </div>
  <script>
    window.__timelines = window.__timelines || {{}};
    const tl = gsap.timeline({{paused:true}});
    tl.to({{time:0}}, {{time:{number(start)},duration:{number(start)},ease:"none"}}, 0);
    window.__timelines.main = tl;
  </script>
</body></html>
'''
    (project / "index.html").write_text(html, encoding="utf-8")
    manifest = {"generator": MARKER, "hyperframes_version": HYPERFRAMES_VERSION,
                "duration": start, "fps": fps, "width": width, "height": height,
                "audio": "voiceover" if has_audio else "silent",
                "music": music.name if music else None, "scenes": rows}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


FONT_TYPES = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}
FONT_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+?)\1\s*\)""", re.IGNORECASE)
BASE_HREF = re.compile(r"""<base\s[^>]*href\s*=\s*(['"])([^'"]*)\1""", re.IGNORECASE)


def inline_fonts(source: str, directory: Path, root: Path, html: bool = True) -> str:
    """Nhúng font cục bộ thành data URL.

    Preview và export chạy phase trong iframe sandbox (origin "null"); trình duyệt
    tải @font-face theo chế độ CORS nên font qua URL bị chặn và
    document.fonts.load() báo "A network error occurred.", làm cảnh không bao giờ sẵn sàng.
    """
    if html and (base := BASE_HREF.search(source)):
        href = urlsplit(base[2])
        if not href.scheme and not href.netloc and not href.path.startswith("/"):
            directory = directory / unquote(href.path)
    root = root.resolve()

    def replace(match):
        url = urlsplit(match[2])
        mime = FONT_TYPES.get(Path(url.path).suffix.lower())
        if not mime or url.scheme or url.netloc or url.path.startswith("/"):
            return match[0]
        font = (directory / unquote(url.path)).resolve()
        if not font.is_relative_to(root) or not font.is_file():
            return match[0]
        return f"url('data:{mime};base64,{base64.b64encode(font.read_bytes()).decode()}')"

    return FONT_URL.sub(replace, source)


def run(command: list[str], cwd: Path):
    print("+ " + shlex.join(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def check_errors(project: Path) -> str:
    """Tóm tắt lỗi trong báo cáo check mới nhất để giao diện nêu đúng nguyên nhân."""
    reports = sorted((project / ".hyperframes/artifacts/checks").glob("*.json"), key=lambda p: p.stat().st_mtime)
    try:
        report = load_json(reports[-1])
    except (IndexError, OSError, ValueError):
        return ""
    messages = []
    for section in report.values():
        for finding in (section.get("findings") or []) if isinstance(section, dict) else []:
            if finding.get("severity") != "error":
                continue
            message = str(finding.get("message") or finding.get("code"))
            if finding.get("code") == "http_error" and finding.get("url"):
                # Chỉ nêu tên file: đường dẫn nội bộ không có ích cho người dùng.
                message = "không tải được " + unquote(urlsplit(finding["url"]).path).rsplit("/", 1)[-1]
            if message not in messages:
                messages.append(message)
    return "; ".join(messages[:3])[:500]


def verify_video(output: Path, duration: float, fps: int, width: int | None = None,
                 height: int | None = None, expected_audio: bool = False):
    if not output.is_file() or output.stat().st_size == 0:
        raise PreviewError(f"HyperFrames chưa tạo video hợp lệ: {output}")
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                             "-show_entries", "format=duration:stream=width,height,avg_frame_rate,codec_name",
                             "-of", "json", str(output)], check=True, capture_output=True, text=True)
    metadata = json.loads(result.stdout)
    actual = positive(metadata["format"]["duration"], "Thời lượng video")
    if abs(actual - duration) > 2 / fps + 0.01:
        raise PreviewError(f"Thời lượng MP4 {actual}s khác timeline {duration}s.")
    streams = metadata.get("streams", [])
    if not streams:
        raise PreviewError("MP4 không chứa luồng video.")
    video = streams[0]
    if width is not None and (video.get("width"), video.get("height")) != (width, height):
        raise PreviewError(f"Kích thước MP4 không khớp {width}×{height}.")
    rate = str(video.get("avg_frame_rate", "0/1")).split("/")
    try:
        actual_fps = float(rate[0]) / (float(rate[1]) if len(rate) == 2 else 1)
    except (ValueError, ZeroDivisionError):
        raise PreviewError("Không xác định được FPS của MP4.")
    if not math.isfinite(actual_fps) or abs(actual_fps - fps) > 0.01:
        raise PreviewError(f"FPS của MP4 {actual_fps:g} khác cấu hình {fps}.")
    if expected_audio:
        result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                                 '-show_entries', 'stream=codec_name,duration', '-of', 'json', str(output)],
                                check=True, capture_output=True, text=True)
        audio_streams = json.loads(result.stdout).get('streams', [])
        if not audio_streams or not audio_streams[0].get('codec_name'):
            raise PreviewError('MP4 thiếu luồng âm thanh thuyết minh.')
        audio_duration = positive(audio_streams[0].get('duration'), 'Thời lượng audio MP4')
        if abs(audio_duration - duration) > max(.15, 2 / fps):
            raise PreviewError('Thời lượng âm thanh MP4 không khớp timeline.')


def main(argv=None) -> int:
    # The Windows service shell may default to a legacy code page. Progress
    # messages include Vietnamese text and must not abort an otherwise valid export.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", "-i", type=Path, nargs="+", required=True,
                        help="Thư mục preview, playlist index.html hoặc từng phase; ghép đúng thứ tự nhập.")
    parser.add_argument("--output", "-o", type=Path, required=True, help="Video MP4 đầu ra.")
    parser.add_argument("--project-dir", type=Path, help="Mặc định: <output_stem>_hyperframes cạnh MP4.")
    parser.add_argument("--prepare-only", action="store_true", help="Chỉ tạo project, không cần Node/Chrome/FFmpeg.")
    parser.add_argument("--overwrite", action="store_true", help="Cho phép ghi đè MP4 đã có.")
    parser.add_argument("--music", type=Path, help="Nhạc nền lặp suốt video, đặt dưới giọng thuyết minh.")
    parser.add_argument("--music-volume", type=float, default=0.2, help="Hệ số âm lượng nhạc nền (0–1].")
    parser.add_argument("--hyperframes-command", default=f"npx --yes hyperframes@{HYPERFRAMES_VERSION}",
                        help="Lệnh CLI thay thế, ví dụ 'hyperframes' nếu đã cài local.")
    args = parser.parse_args(argv)
    try:
        output = args.output.expanduser().resolve()
        if output.suffix.lower() != ".mp4":
            raise PreviewError("--output phải có đuôi .mp4.")
        if output.exists() and not args.overwrite and not args.prepare_only:
            raise PreviewError(f"{output} đã tồn tại; dùng --overwrite để ghi đè.")
        scenes = collect_scenes(args.input)
        if any(output.is_relative_to(s.preview_root) for s in scenes):
            raise PreviewError("MP4 đầu ra phải nằm ngoài thư mục preview gốc.")
        project = (args.project_dir or output.with_name(output.stem + "_hyperframes")).expanduser().resolve()
        if not args.prepare_only:
            for tool in ("node", "ffmpeg", "ffprobe"):
                if not shutil.which(tool):
                    raise PreviewError(f"Thiếu {tool}. Cài Node.js >=22, Chrome và FFmpeg trước khi render.")
        manifest = prepare_project(scenes, project, EXPORT_FPS, args.music, args.music_volume)
        print(f"Project: {project}\n{len(scenes)} phase · {manifest['duration']:g}s · {EXPORT_FPS} fps", flush=True)
        if args.prepare_only:
            print("Đã tạo project. Bỏ --prepare-only để kiểm tra và xuất MP4.")
            return 0
        command = shlex.split(args.hyperframes_command)
        if not command:
            raise PreviewError("--hyperframes-command không được rỗng.")
        gpu_options = (["--no-browser-gpu"] if any(scene.kind == "three-js" for scene in scenes)
                       and os.getenv("VIDEO_SOFTWARE_WEBGL", "").lower() in ("1", "true") else [])
        try:
            run(command + ["check", "--json", *gpu_options], project)
        except subprocess.CalledProcessError as exc:
            if detail := check_errors(project):
                raise PreviewError(f"Preview không qua kiểm tra trước khi xuất: {detail}") from exc
            raise
        midpoints = ",".join(number(s["start"] + s["duration"] / 2) for s in manifest["scenes"])
        run(command + ["snapshot", "--at", midpoints, *gpu_options], project)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Each capture worker owns a Chrome instance and loads the full preview.
        # One worker also lets HyperFrames stream frames to the encoder instead
        # of retaining parallel captures, reducing peak RAM for every scene type.
        run(command + ["render", "--fps", str(EXPORT_FPS), "--quality", EXPORT_QUALITY,
                       "--workers", "1", "--output", str(output), *gpu_options], project)
        print("Xác minh MP4…", flush=True)
        verify_video(output, manifest["duration"], EXPORT_FPS, manifest["width"], manifest["height"],
                     expected_audio=manifest['audio'] == 'voiceover' or bool(manifest['music']))
        print(f"Video hoàn chỉnh: {output}")
        return 0
    except (PreviewError, OSError, subprocess.CalledProcessError, KeyError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
