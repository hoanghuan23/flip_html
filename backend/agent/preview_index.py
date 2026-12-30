"""Preview index generation shared by legacy and project agents."""
import html
import json
from pathlib import Path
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
