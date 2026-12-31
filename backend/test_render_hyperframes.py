import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import render_hyperframes as render


class RenderHyperframesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def html_preview(self):
        root = self.root / "preview html"
        root.mkdir()
        entries = []
        for i, duration in enumerate((1.25, 2.5), 1):
            src = f"phase_{i}.html"
            (root / src).write_text(
                '<html><head></head><body><canvas width="1920" height="1080"></canvas>'
                f'<script>var D={duration};window.renderAt=function(t){{}};</script></body></html>',
                encoding="utf-8")
            entries.append({"src": src, "duration": duration, "title": f"Cảnh {i}"})
        (root / "index.html").write_text(
            '<script type="application/json" id="data">' + json.dumps(entries) + '</script>',
            encoding="utf-8")
        return root

    def png_preview(self):
        root = self.root / "preview_png"
        phase = root / "phase_1"
        phase.mkdir(parents=True)
        data = {"phase": {"duration": 3, "title": "PNG"}, "assets": []}
        (phase / "index.html").write_text(
            '<html><head></head><body><main><div id="stage"></div><button>Play</button></main>'
            '<script type="application/json" id="scene-data">' + json.dumps(data) +
            '</script><script src="script.js"></script></body></html>', encoding="utf-8")
        (phase / "script.js").write_text("window.renderAt=function(t){};", encoding="utf-8")
        (phase / "style.css").write_text(".stage{aspect-ratio:16/9}", encoding="utf-8")
        (root / "scene_plan.json").write_text(json.dumps({"phases": [data["phase"]]}), encoding="utf-8")
        assets = root / "assets"
        assets.mkdir()
        (assets / "sprite.png").write_bytes(b"fixture asset")
        (root / ".env").write_text("PRIVATE=do-not-copy", encoding="utf-8")
        return root

    def test_playlist_and_selected_phases_keep_requested_order(self):
        root = self.html_preview()
        all_scenes = render.collect_scenes([root / "index.html"])
        self.assertEqual([s.duration for s in all_scenes], [1.25, 2.5])
        selected = render.collect_scenes([root / "phase_2.html", root / "phase_1.html"])
        self.assertEqual([s.duration for s in selected], [2.5, 1.25])

    def test_export_uses_one_worker_for_html_and_motion_canvas(self):
        root = self.html_preview()
        for motion in (False, True):
            with self.subTest(motion=motion):
                scene = root / 'phase_1.html'
                if motion:
                    scene.write_text('<html><body><script type="application/json" id="scene-data">'
                                     '{"renderer":"motion-canvas-v1","phase":{"duration":1.25}}'
                                     '</script><script>window.renderAt=function(t){};</script></body></html>')
                with patch.object(render, 'run') as run, patch.object(render, 'verify_video'), \
                        patch.object(render.shutil, 'which', return_value='/bin/tool'), contextlib.redirect_stdout(io.StringIO()):
                    result = render.main(['--input', str(scene), '--output', str(self.root / f'video-{motion}.mp4'),
                                          '--hyperframes-command', 'fixture-cli'])
                self.assertEqual(result, 0)
                command = run.call_args_list[-1].args[0]
                self.assertEqual(command[command.index('--workers') + 1], '1')
                self.assertEqual(command[command.index('--fps') + 1], '30')
                self.assertEqual(command[command.index('--quality') + 1], 'delivery')

    def test_cli_rejects_removed_export_options(self):
        for option in (['--fps', '24'], ['--quality', 'draft']):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                render.main(['--input', 'preview', '--output', 'video.mp4', *option])
            self.assertEqual(error.exception.code, 2)

    def test_missing_phase_fails_instead_of_silently_shortening_video(self):
        root = self.html_preview()
        (root / "phase_2.html").unlink()
        with self.assertRaisesRegex(render.PreviewError, "Thiếu phase"):
            render.collect_scenes([root])

    def test_rejects_playlist_path_traversal(self):
        root = self.html_preview()
        (root / "index.html").write_text(
            '<script type="application/json" id="data">'
            '[{"src":"../outside.html","duration":1}]</script>', encoding="utf-8")
        with self.assertRaisesRegex(render.PreviewError, "ngoài thư mục"):
            render.collect_scenes([root])

    def test_mixed_project_copies_assets_and_hides_png_controls_without_changing_source(self):
        svg = self.html_preview()
        png = self.png_preview()
        original = (png / "phase_1/index.html").read_bytes()
        scenes = render.collect_scenes([svg, png])
        project = self.root / "movie"
        manifest = render.prepare_project(scenes, project, 30)
        self.assertEqual(manifest["duration"], 6.75)
        self.assertEqual([s["start"] for s in manifest["scenes"]], [0, 1.25, 3.75])
        self.assertEqual((png / "phase_1/index.html").read_bytes(), original)
        copied = project / "assets/previews/source-002"
        self.assertEqual((copied / "assets/sprite.png").read_bytes(), b"fixture asset")
        self.assertIn("hyperframes-export", (copied / "phase_1/index.html").read_text())
        self.assertFalse((copied / ".env").exists())
        scene_html = (project / "compositions/scene-003.html").read_text()
        self.assertIn("registerFrameSource", scene_html)
        self.assertIn("previewReady", scene_html)
        self.assertIn("win.renderAt(time)", scene_html)
        # Rebuild an owned project without deleting unrelated review files.
        (project / "review.md").write_text("keep", encoding="utf-8")
        render.prepare_project(scenes, project, 30)
        self.assertEqual((project / "review.md").read_text(), "keep")

    def test_refuses_writing_project_into_input_or_unrelated_directory(self):
        root = self.html_preview()
        scenes = render.collect_scenes([root])
        with self.assertRaises(render.PreviewError):
            render.prepare_project(scenes, root / "movie", 30)
        other = self.root / "other"
        other.mkdir()
        (other / "index.html").write_text("user work", encoding="utf-8")
        with self.assertRaises(render.PreviewError):
            render.prepare_project(scenes, other, 30)
        self.assertEqual((other / "index.html").read_text(), "user work")

    def test_html_stage_exports_full_frame_and_preserves_voiceover(self):
        root = self.root / "html_preview"
        root.mkdir()
        original = (
            '<html><head></head><body><main class="shell"><header>Title</header>'
            '<section><div class="stage"><div class="scene-caption">Caption</div></div>'
            '<nav>Controls</nav></section><div class="audio-direct">'
            '<audio controls src="voice.wav"></audio></div></main>'
            '<script>window.renderAt=function(t){};</script></body></html>')
        (root / "phase_1.html").write_text(original, encoding="utf-8")
        (root / "voice.wav").write_bytes(b"fixture audio")
        (root / "kich_ban.json").write_text(json.dumps({"phases": [{
            "duration": 3, "audio": {"src": "voice.wav", "duration": 2.5}}]}))
        scenes = render.collect_scenes([root])
        project = self.root / "html_movie"
        manifest = render.prepare_project(scenes, project, 30)
        copied = (project / "assets/previews/source-001/phase_1.html").read_text()
        self.assertIn('audio{display:none!important}', copied)
        self.assertIn('.stage{position:absolute!important;inset:0!important;', copied)
        self.assertIn(':not(:has(.stage))', copied)
        self.assertIn('<div class="scene-caption">Caption</div>', copied)
        self.assertEqual(manifest['audio'], 'voiceover')
        self.assertIn('id="scene-001-voiceover"', (project / 'index.html').read_text())
        self.assertEqual((project / 'assets/previews/source-001/voice.wav').read_bytes(), b'fixture audio')
        self.assertEqual((root / "phase_1.html").read_text(), original)

    def test_html_without_stage_only_hides_audio_ui(self):
        original = ('<html><head></head><body><svg viewBox="0 0 1920 1080">'
                    '<g class="artwork"></g></svg><audio controls></audio></body></html>')
        exported = render.export_source(original)
        self.assertIn('audio{display:none!important}', exported)
        self.assertNotIn('position:absolute', exported)
        self.assertIn('<g class="artwork"></g>', exported)

    def test_agent_motion_canvas_bundle_keeps_its_layout_frame_visible(self):
        # Agent-first phases have no scene-data; the bundle appends
        # #motion-canvas-2d-frame to <body> to measure layout outside #stage.
        original = ('<!doctype html><html><head><base href="assets/agent/phase_1/"></head><body>'
                    '<div id="stage"></div><script>window.renderAt=(s)=>window.__renderAt(s);</script>'
                    '<script src="assets/motion-canvas-abc.js"></script></body></html>')
        exported = render.export_source(original)
        css = exported.split('<style id="hyperframes-export">', 1)[1].split('</style>', 1)[0]
        hide = next(line for line in css.splitlines()
                    if line.startswith('body > ') and line.endswith('{display:none!important}'))
        selectors = hide[:-len('{display:none!important}')].split(',')
        self.assertEqual(len(selectors), 2)
        for selector in selectors:
            self.assertIn(':not(#motion-canvas-2d-frame)', selector)
            self.assertIn(':not(#stage)', selector)
        self.assertIn('#stage{position:absolute!important', css)
        self.assertIn('<script src="assets/motion-canvas-abc.js"></script>', exported)

    def test_inline_fonts_resolves_base_href_and_stays_inside_root(self):
        bundle = self.root / "assets" / "agent" / "phase_1"
        (bundle / "assets" / "fonts").mkdir(parents=True)
        (bundle / "assets" / "fonts" / "inter.woff2").write_bytes(b"wOF2")
        (self.root / "outside.woff2").write_bytes(b"x")
        page = ('<head><base href="assets/agent/phase_1/"><style>'
                "@font-face{src:url('assets/fonts/inter.woff2')}"
                '@font-face{src:url("../../../outside.woff2")}'
                "@font-face{src:url(https://cdn.example/x.woff2)}</style>")
        result = render.inline_fonts(page, self.root, bundle)
        self.assertIn("url('data:font/woff2;base64,d09GMg==')", result)
        self.assertIn('url("../../../outside.woff2")', result)
        self.assertIn("url(https://cdn.example/x.woff2)", result)

    def test_invalid_duration_and_empty_input(self):
        for value in (0, -1, float("nan"), float("inf"), True, None):
            with self.subTest(value=value), self.assertRaises(render.PreviewError):
                render.positive(value, "duration")
        with self.assertRaises(render.PreviewError):
            render.collect_scenes([])

    def test_prepare_only_cli_needs_no_external_tools(self):
        root = self.html_preview()
        with contextlib.redirect_stdout(io.StringIO()):
            result = render.main(["--input", str(root), "--output", str(self.root / "out.mp4"),
                                  "--prepare-only"])
        self.assertEqual(result, 0)
        self.assertTrue((self.root / "out_hyperframes/index.html").is_file())
        self.assertFalse((self.root / "out.mp4").exists())

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the frame bridge")
    def test_frame_bridge_checks_images_after_each_seek(self):
        scene = render.collect_scenes([self.html_preview()])[0]
        html = render.scene_html(scene, "scene-001", "phase_1.html", 30)
        script = html.split("<script>", 1)[1].split("</script>", 1)[0]
        harness = r'''
const vm = require('node:vm');
const assert = require('node:assert/strict');
const script = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
(async () => {
  let source = '', decoded = 0, load, bridge;
  const img = {complete:true, naturalWidth:0, currentSrc:'',
    getAttribute:name => name === 'src' ? source : null,
    decode:async () => { decoded++; img.complete=true; img.naturalWidth=100; }};
  const win = {previewReady:Promise.resolve(true),
    document:{fonts:{ready:Promise.resolve()}, images:[img]},
    renderAt:time => {
      if (time === 1) { source='ok.jpg'; img.complete=false; img.naturalWidth=0; }
      if (time === 2) { source='missing.jpg'; img.complete=true; img.naturalWidth=0; }
    }};
  const iframe = {contentWindow:win, addEventListener:(type,fn) => { if(type==='load') load=fn; }};
  const window = {__timelines:{}, __hyperframes:{registerFrameSource:value => { bridge=value; }}};
  vm.runInNewContext(script, {window, setTimeout, clearTimeout,
    document:{getElementById:() => iframe}, gsap:{timeline:() => ({to:() => {}})}});
  await load();
  await bridge.ready; // Empty initial image is a valid placeholder.
  await bridge.render(1);
  assert.equal(decoded, 1); // Decode the image that appeared during the seek.
  await assert.rejects(bridge.render(2), /Ảnh bị thiếu: missing.jpg/);
})().catch(error => { console.error(error); process.exitCode=1; });
'''
        result = subprocess.run(["node", "-e", harness], input=json.dumps(script),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
