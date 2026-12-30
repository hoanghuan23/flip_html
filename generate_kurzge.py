"""Dựng video preview HTML từ kịch bản JSON.

API generate_image vẽ các asset PNG; Motion Canvas dựng hình học, chữ và animation.
Trình phát ghép các phase theo timeline, có Play/Pause và tua, không có phụ đề.

python generate_kurzge.py --script kich_ban.json --output preview
python generate_kurzge.py --input noi_dung.txt --output preview_moi
python generate_kurzge.py --resume --phase 2 --redo
python generate_kurzge.py --resume
"""

import argparse
import html
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from plant_kurzge import ROOT, generate_script, request_text, validate

WIDTH, HEIGHT = 1920, 1080
BACKGROUND = "#fdfcf8"

INDEX_HTML = """<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title><<TITLE>></title>
<style>
:root{--bg:#eef4fb;--fg:#12337a;--bar:#cfdcef;--btn:#12337a;--btnfg:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#0b1630;--fg:#dce8ff;--bar:#22345e;--btn:#4fb3e8;--btnfg:#08183a}}
body{box-sizing:border-box;min-height:100vh;margin:0;padding:16px;background:var(--bg);color:var(--fg);font-family:"Be Vietnam Pro",system-ui,sans-serif;display:flex;align-items:center;justify-content:center}
main{width:100%;max-width:960px}
.stage{position:relative;aspect-ratio:16/9;border-radius:16px;overflow:hidden;background:<<BACKGROUND>>}
.stage iframe{position:absolute;inset:0;width:100%;height:100%;border:0;visibility:hidden}
.ctl{display:flex;align-items:center;gap:12px;margin-top:12px}
button{font:inherit;font-weight:800;border:0;border-radius:999px;padding:8px 18px;background:var(--btn);color:var(--btnfg);cursor:pointer}
input[type=range]{flex:1}
output{min-width:95px;text-align:right;font-variant-numeric:tabular-nums}
button:focus-visible{outline:3px solid var(--fg);outline-offset:2px}
@media(max-width:480px){.ctl{gap:6px}button{padding:8px 12px}input[type=range]{min-width:0}output{font-size:.8rem;min-width:80px}}
</style></head><body><main>
<div class="stage" id="stage"></div>
<div class="ctl"><button id="play">Tạm dừng</button>
<input id="seek" type="range" min="0" max="<<TOTAL>>" step="0.01" value="0" aria-label="Thời gian">
<output id="clock"></output></div>
</main>
<script type="application/json" id="data"><<DATA>></script>
<script>
var phases=JSON.parse(document.getElementById("data").textContent);
var total=phases.reduce(function(s,p){return s+p.duration},0);
var stage=document.getElementById("stage"),btn=document.getElementById("play"),seek=document.getElementById("seek"),
clock=document.getElementById("clock");
var frames=phases.map(function(p){var f=document.createElement("iframe");f.setAttribute("sandbox",/^(motion-canvas|three-js)-/.test(p.renderer||"")?"allow-scripts":"allow-scripts allow-same-origin");f.title=p.title;stage.appendChild(f);return f});
var t=0,playing=!phases.some(function(p){return p.audio}),last=performance.now(),shown=-1,shownStart=0,visible=-1;
var audios=phases.map(function(p){if(!p.audio)return null;var a=new Audio(p.audio.src);a.preload="auto";return a});
btn.textContent=playing?"Tạm dừng":"Phát";
function inNarration(time){return audios[shown]&&time-shownStart<phases[shown].audio.duration}
function playAudio(){
  var a=audios[shown];
  if(!a)return;
  if(!playing||!inNarration(t)){a.pause();return}
  if(a.paused)a.play().catch(function(){playing=false;btn.textContent="Phát"});
}
function loadFrame(i){
  if(i<0||i>=frames.length||frames[i].dataset.loaded)return;
  frames[i].dataset.loaded="1";delete frames[i].dataset.ready;frames[i].src=phases[i].src;
}
function unloadFrame(f){
  f.src="about:blank";delete f.dataset.loaded;delete f.dataset.ready;
}
function render(){
  var acc=0,i=0;
  while(i<phases.length-1&&t>=acc+phases[i].duration){acc+=phases[i].duration;i++}
  if(i!==shown){
    frames.forEach(function(f,k){if(phases[k].renderer==="three-js-v1"&&k!==i&&k!==i-1&&f.dataset.loaded)unloadFrame(f)});
    audios.forEach(function(a){if(a)a.pause()});shown=i;shownStart=acc;loadFrame(i);if(audios[i])audios[i].currentTime=Math.min(t-acc,phases[i].audio.duration);playAudio()
  }
  var w=frames[i].contentWindow;if(w)w.postMessage({t:Math.min(t-acc,phases[i].duration)},"*");
  if(!phases[i].waitForReady||frames[i].dataset.ready){
    visible=i;frames.forEach(function(f,k){f.style.visibility=k===i?"visible":"hidden"});
  }else if(visible>=0&&visible===i-1){
    // Hold the outgoing map at its endpoint until the incoming map has tiles.
    frames[visible].contentWindow.postMessage({t:phases[visible].duration},"*");
  }else if(visible!==i){
    visible=-1;frames.forEach(function(f){f.style.visibility="hidden"});
  }
  frames.forEach(function(f,k){if(k!==visible&&f.dataset.loaded&&(Math.abs(k-i)>1||
    (phases[k].renderer==="three-js-v1"&&k!==i&&k!==i+1)))unloadFrame(f)});
  // Warm the next scene at its initial camera, while the current scene plays.
  if(phases[i+1]?.renderer!=="three-js-v1"||visible===i)loadFrame(i+1);
  seek.value=t;clock.textContent=t.toFixed(1)+" / "+total.toFixed(1)+" s";
}
function tick(now){var dt=(now-last)/1000;last=now;if(playing){var a=audios[shown];t=inNarration(t)&&!a.ended?shownStart+a.currentTime:t+dt;if(t>=total){t=total;playing=false;audios.forEach(function(a){if(a)a.pause()});btn.textContent="Phát"}}render();requestAnimationFrame(tick)}
btn.onclick=function(){if(t>=total)window.renderAt(0);playing=!playing;btn.textContent=playing?"Tạm dừng":"Phát";if(playing)playAudio();else audios.forEach(function(a){if(a)a.pause()})};
window.renderAt=function(value){t=Math.max(0,Math.min(total,value));render();var a=audios[shown];if(a)a.currentTime=Math.min(t-shownStart,phases[shown].audio.duration);playAudio()};
seek.oninput=function(){window.renderAt(parseFloat(seek.value));last=performance.now()};
frames.forEach(function(f){f.addEventListener("load",render)});
addEventListener("message",function(e){
  if(!e.data||e.data.type!=="preview-ready")return;
  var i=frames.findIndex(function(f){return f.contentWindow===e.source});
  if(i>=0&&frames[i].dataset.loaded){frames[i].dataset.ready="1";render()}
});
render();
requestAnimationFrame(tick);
</script></body></html>
"""


def write_index(script, output, fingerprint=None, *, phase_files=None):
    entries = []
    for index, phase in enumerate(script["phases"], 1):
        filename = phase_files[str(phase['id'])] if phase_files else f"phase_{index}.html"
        page_path = output / filename
        if page_path.is_file():
            page_source = page_path.read_text(encoding="utf-8")
            if fingerprint and f'data-fingerprint="{fingerprint}"' not in page_source:
                continue
            entries.append({"src": filename, "title": phase.get("name", f"Phase {index}"),
                            "duration": phase["duration"],
                            **next(({'renderer': kind, 'waitForReady': True} for kind in
                                    ('motion-canvas-v1', 'three-js-v1', 'map-motion-v1')
                                    if f'data-renderer="{kind}"' in page_source), {}),
                            **({'audio': phase['audio']} if phase.get('audio') else {})})
    if not entries:
        return None
    data = json.dumps(entries, ensure_ascii=False).replace("<", "\\u003c")
    total = sum(e["duration"] for e in entries)
    page = (INDEX_HTML.replace("<<TITLE>>", html.escape(script.get("title", "Video preview")))
            .replace("<<TOTAL>>", f"{total:g}").replace("<<DATA>>", data)
            .replace("<<BACKGROUND>>", BACKGROUND))
    path = output / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


def build_preview(script, output, request, *, style_context=None, on_progress=None,
                  resume=True, redo=False, phase_number=None, plan_only=False, renderer="auto"):
    """Dispatch using the captured style, including old snapshot contexts."""
    from render_engines import ENGINE_NAMES, engine_for_context
    from render_style import load_render_context
    if renderer not in ('auto', 'ai', *ENGINE_NAMES):
        raise ValueError('Renderer không hỗ trợ.')
    context = style_context or load_render_context('character-cartoon')
    if renderer in ENGINE_NAMES and renderer != context.get('render_engine', 'motion-canvas'):
        raise ValueError('Renderer không khớp phong cách đã chọn.')
    from cartoon_review import ArtworkReviewMismatch
    engine = engine_for_context(context)
    repaired = set()
    repair = {}
    while True:
        try:
            return engine.build_preview(script, Path(output), request, style_context=context, on_progress=on_progress,
                                        resume=resume, redo=redo, phase_number=phase_number, plan_only=plan_only, **repair)
        except ArtworkReviewMismatch as error:
            if error.asset_id in repaired:
                raise
            repaired.add(error.asset_id)
            repair = {'artwork_repair': (error.asset_id, error.detail)}
            resume, redo = True, False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--script", type=Path, help="File kịch bản JSON đã lưu.")
    sources.add_argument("--input", type=Path,
                         help="File nội dung: gọi AI sinh kịch bản và tự chọn thời lượng, sau đó dựng preview.")
    from render_engines import ENGINE_NAMES
    parser.add_argument("--renderer", choices=("auto", "ai", *ENGINE_NAMES), default="auto",
                        help="Chọn engine theo phong cách hoặc chỉ định engine tương ứng.")
    parser.add_argument("--style", help="ID lựa chọn trong config/style_config.json; bỏ qua để giữ cách chạy hiện có.")
    parser.add_argument("--plan-only", action="store_true", help="Chỉ lưu prompt ảnh và dàn cảnh, chưa gọi API.")
    sources.add_argument("--resume", action="store_true", help="Tiếp tục: dùng kịch bản và các phase đã vẽ trong output.")
    parser.add_argument("--redo", action="store_true", help="Vẽ lại cả phase đã có (dùng với --phase).")
    parser.add_argument("--phase", type=int, help="Chỉ dựng phase này (đánh số từ 1); bỏ qua để dựng tất cả.")
    parser.add_argument("--output", type=Path, default=ROOT / "preview")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if args.phase is not None and args.phase < 1:
        parser.error("--phase phải từ 1 trở lên.")
    script_path = output / "kich_ban.json"
    if output.exists() and any(output.iterdir()) and not args.resume:
        # Repeating the same command can reuse a matching local image cache.
        try:
            same_script = args.script is not None and json.loads(args.script.read_text(encoding="utf-8")) == json.loads(script_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            same_script = False
        if not same_script:
            parser.error(f"{output} đã có dữ liệu khác. Dùng --resume hoặc chọn --output khác.")
        args.resume = True
        print("Đã có cùng kịch bản trong output; tiếp tục và kiểm tra cache…", flush=True)
    source = script_path if args.resume else (args.input or args.script)
    if not source.is_file():
        parser.error(f"Không tìm thấy file: {source}.")
    from render_style import load_render_context
    config_path = output / 'render_config.json'
    style_context = (load_render_context(args.style) if args.style else
                     json.loads(config_path.read_text(encoding='utf-8')) if config_path.is_file() else load_render_context('character-cartoon'))
    content = source.read_text(encoding="utf-8")
    if args.input:
        print("Đang phân tích nội dung; AI tự quyết định thời lượng kịch bản…", flush=True)
        from render_style import script_planning_rules
        from style_capabilities import kit_enabled
        from character_media import bind_script, script_prompt, validate_motion_cues
        rules = script_planning_rules(style_context)
        kit_style = style_context['id'] if kit_enabled(style_context) else None
        import whiteboard
        host = whiteboard.presenter() if whiteboard.enabled(style_context) else None
        lesson = whiteboard.lesson_text(content, style_context)
        if kit_style:
            rules += script_prompt(lesson, kit_style)

        def validate_kit(candidate):
            if kit_style:
                try:
                    bind_script(candidate, lesson, kit_style, strict=True)
                    if host:
                        whiteboard.validate_plan(candidate, host)
                    validate_motion_cues(candidate)
                except ValueError as error:
                    return [str(error)]
            return []

        script = generate_script(content, prompt_suffix=rules, style_context=style_context,
                                 extra_validate=validate_kit)
        if host:
            whiteboard.apply_stage(script, host=host)
    else:
        script = json.loads(content)
    errors = validate(script, allow_empty_actions=isinstance(script, dict) and script.get('allow_static_phases') is True)
    if errors:
        raise ValueError("Kịch bản không hợp lệ:\n- " + "\n- ".join(errors))
    phases = script["phases"]
    if args.phase is not None and args.phase > len(phases):
        parser.error(f"Kịch bản chỉ có {len(phases)} phase.")
    output.mkdir(parents=True, exist_ok=True)
    if args.input:
        from image_asset_generator import atomic_write
        atomic_write(output / 'input.txt', content.encode('utf-8'))
    script_path.write_text(json.dumps(script, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{script.get('title', '')}: {len(phases)} phase, {sum(p['duration'] for p in phases):g} giây.", flush=True)

    build_preview(script, output, request_text, style_context=style_context,
                  resume=args.resume, redo=args.redo, phase_number=args.phase,
                  plan_only=args.plan_only, renderer=args.renderer)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(f"API trả HTTP {error.code}. Kiểm tra URL, khóa, model; chạy --resume để tiếp tục.")
    except (URLError, TimeoutError, ValueError, OSError) as error:
        raise SystemExit(f"Lỗi: {error}")
