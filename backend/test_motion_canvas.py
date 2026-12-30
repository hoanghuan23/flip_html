"""Motion Canvas contract, retry/cache behaviour and real browser integration. No paid AI."""
import contextlib
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import motion_canvas_motion as mc
from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import completed_snapshot, GraphicsJobManager, restore_motion_canvas_pages
from backend.jobs import JobManager
from backend.models import GraphicsRequest, ScriptRequest, VideoRequest
from backend.scripts import ScriptJobManager, project_script
from backend.test_scripts import screenplay
from generate_kurzge import build_preview
from render_hyperframes import collect_scenes, prepare_project
from render_style import load_render_context, render_engine_for_style, script_planning_rules

CODE = (mc.ENGINE_ROOT / 'examples/adapter.tsx').read_text(encoding='utf-8')


def short_script(two=False):
    script = screenplay()
    script['assets'][0].update(render_mode='code', render_reason='Simple cloud geometry.')
    script['phases'][0]['duration'] = 1.25
    script['phases'][0]['actions'][0]['end'] = 1.25
    script['total_duration'] = 1.25
    if two:
        phase = copy.deepcopy(script['phases'][0])
        phase.update(id=2, name='Cảnh thứ hai')
        script['phases'].append(phase)
        script['total_duration'] = 2.5
    return script


def fake_compile(code, duration, output, **kwargs):
    filename = 'motion-canvas-' + hashlib.sha256(code.encode()).hexdigest()[:24] + '.js'
    path = output / 'assets' / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)
    return {'bundle': 'assets/' + filename}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.context = load_render_context('data-visualization')
        self.compile = patch.object(mc, 'compile_scene', side_effect=fake_compile).start()
        self.check = patch.object(mc, 'check_page', return_value={'passed': True}).start()
        self.addCleanup(patch.stopall)

    def build(self, request, script=None, **kwargs):
        return build_preview(script or short_script(), self.output, request, style_context=self.context, **kwargs)

    def test_bad_response_compile_and_runtime_diagnostics_drive_repairs(self):
        request = Mock(side_effect=['not json', json.dumps({'code': CODE}), json.dumps({'code': CODE})])
        self.compile.side_effect = [ValueError('TS2322: wrong type'), fake_compile(CODE, 1.25, self.output)]
        self.build(request)
        self.assertEqual(request.call_count, 3)
        self.assertIn('TS2322', request.call_args.args[0])
        self.assertTrue((self.output / 'phase_1.response_3.txt').is_file())
        self.assertTrue((self.output / 'phase_1.check.json').is_file())
        self.check.side_effect = [ValueError('runtime failed'), {'passed': True}]
        self.compile.side_effect = fake_compile
        request = Mock(return_value=json.dumps({'code': CODE}))
        self.build(request, redo=True)
        self.assertEqual(request.call_count, 2)
        self.assertIn('runtime failed', request.call_args.args[0])

    def test_fresh_ai_rebuild_uses_prior_diagnostics_and_passes_full_checks(self):
        request = Mock(side_effect=['bad'] * 3 + [json.dumps({'code': CODE})])
        self.build(request)
        self.assertIn('REBUILD THIS SCENE FROM SCRATCH', request.call_args.args[0])
        self.assertIn('Attempt 3:', request.call_args.args[0])
        self.assertTrue(self.check.call_args.kwargs['motion'])
        report = json.loads((self.output / 'phase_1.check.json').read_text())
        self.assertNotIn('fallback', report['renderDecisions'])

    def test_bad_responses_stop_after_four_attempts(self):
        request = Mock(return_value='bad')
        with self.assertRaisesRegex(ValueError, 'Phase 1.*4 lượt.*Không tìm thấy JSON'):
            self.build(request, short_script(two=True))
        self.assertEqual(request.call_count, 4)
        self.compile.assert_not_called()
        self.check.assert_not_called()
        self.assertFalse((self.output / 'phase_1.html').exists())
        self.assertFalse((self.output / 'prompts/phase_2.txt').exists())

    def test_motion_only_failure_keeps_all_checks_and_fails(self):
        script = short_script()
        second = copy.deepcopy(script['phases'][0]['actions'][0])
        second['from']['y'], second['to']['y'] = 440, 540
        script['phases'][0]['actions'].append(second)
        checks = mc.motion_checks(script, 1)
        diagnostic = 'no visible geometric motion'
        error = mc.SceneCheckError(mc.VERSION, {
            'errors': [diagnostic], 'motionReports': [{**checks[0], 'passed': False, 'error': diagnostic}]})
        self.check.side_effect = [error] * 4 + [{'passed': True}]
        request = Mock(return_value=json.dumps({'code': CODE}))
        with self.assertRaisesRegex(ValueError, 'Phase 1.*4 lượt.*no visible geometric motion'):
            self.build(request, script)
        self.assertEqual(request.call_count, 4)
        self.assertEqual(self.compile.call_count, 4)
        self.assertEqual(self.check.call_count, 4)
        self.assertTrue(all(call.kwargs['motion'] == checks for call in self.check.call_args_list))
        self.assertFalse((self.output / 'phase_1.html').exists())

    def test_failed_phase_leaves_first_phase_valid_and_can_resume(self):
        script = short_script(two=True)
        request = Mock(return_value=json.dumps({'code': CODE}))
        self.check.side_effect = [{'passed': True}] + [ValueError('Browser unavailable')] * 4
        with self.assertRaisesRegex(ValueError, 'Phase 2.*4 lượt.*Browser unavailable'):
            self.build(request, script)
        self.assertEqual(request.call_count, 5)
        self.assertTrue((self.output / 'phase_1.html').is_file())
        self.assertFalse((self.output / 'phase_2.html').exists())
        self.check.side_effect = None
        request = Mock(return_value=json.dumps({'code': CODE}))
        fingerprint = self.build(request, script)
        self.assertEqual(request.call_count, 1)
        self.assertIn('PREVIOUS VALIDATED SCENE CODE', request.call_args.args[0])
        self.assertIn('RESUME THE FAILED SCENE', request.call_args.args[0])
        self.assertIn('Browser unavailable', request.call_args.args[0])
        mc.validate_published(self.output, script, fingerprint, self.context)
        self.build(request, script)
        self.assertEqual(request.call_count, 1)

    def test_resumed_visual_failure_still_gets_one_repair_in_the_new_run(self):
        from cartoon_review import VisualReviewMismatch
        error = VisualReviewMismatch('Thiếu nội dung trang đầu.', b'board')
        self.check.side_effect = [error, error]
        request = Mock(return_value=json.dumps({'code': CODE}))
        with patch.object(mc, 'reference_options', return_value={'supported': False, 'enabled': False}):
            with self.assertRaises(VisualReviewMismatch):
                self.build(request)
            self.assertEqual(request.call_count, 2)
            self.check.side_effect = [error, {'passed': True}]
            request.reset_mock()
            self.build(request)
        self.assertEqual(request.call_count, 2)
        self.assertIn('RESUME THE FAILED SCENE', request.call_args_list[0].args[0])
        self.assertIn('Thiếu nội dung trang đầu.', request.call_args_list[1].args[0])
        self.assertTrue((self.output / 'phase_1.html').is_file())

    def test_retry_after_upgrade_rechecks_completed_phase_and_uses_legacy_error_for_failed_phase(self):
        script = short_script(two=True)
        request = Mock(side_effect=[json.dumps({'code': CODE})] + ['bad'] * 4)
        with self.assertRaisesRegex(ValueError, 'Phase 2.*4 lượt'):
            self.build(request, script)
        (self.output / 'prompts/phase_2_repair.json').unlink()
        self.check.reset_mock(side_effect=True)
        request = Mock(return_value=json.dumps({'code': CODE}))
        with patch.object(mc, 'runtime_fingerprint', return_value='upgraded-runtime'):
            self.build(request, script)
        request.assert_called_once()
        self.assertIn('RESUME THE FAILED SCENE', request.call_args.args[0])
        self.assertIn('Không tìm thấy JSON', request.call_args.args[0])
        self.assertEqual(self.check.call_count, 2)

    def test_runtime_fix_resumes_phase_three_without_redrafting_completed_phases(self):
        script = short_script(two=True)
        phase = copy.deepcopy(script['phases'][1])
        phase.update(id=3, name='Cảnh thứ ba')
        script['phases'].append(phase)
        script['total_duration'] = 3.75
        request = Mock(side_effect=[json.dumps({'code': CODE})] * 2 + ['bad'] * 4)
        with self.assertRaisesRegex(ValueError, 'Phase 3.*4 lượt'):
            self.build(request, script)
        original = [(self.output / f'phase_{i}.tsx').read_bytes() for i in (1, 2)]
        self.compile.reset_mock()
        self.check.reset_mock()
        request = Mock(return_value=json.dumps({'code': CODE}))
        with patch.object(mc, 'runtime_fingerprint', return_value='fixed-phase-resources'):
            fingerprint = self.build(request, script)
            mc.validate_published(self.output, script, fingerprint, self.context)
        request.assert_called_once()
        self.assertIn('RESUME THE FAILED SCENE', request.call_args.args[0])
        self.assertEqual(self.compile.call_count, 3)
        self.assertEqual(self.check.call_count, 3)
        self.assertEqual(original, [(self.output / f'phase_{i}.tsx').read_bytes() for i in (1, 2)])

    def test_phase_resources_include_character_images_only_for_selected_cues(self):
        script = short_script()
        phase = script['phases'][0]
        assets = [{'id': 'frame1', 'role': 'kit_media_frame'},
                  {'id': 'frame2', 'role': 'kit_media_frame'},
                  {'id': 'mouth', 'role': 'kit_media_mouth'}]
        images = {row['id']: 'image:' + row['id'] for row in assets}
        media = {'ACTOR': {'assetId': 'ACTOR', 'cues': {
            'pose1': {'frames': ['frame1']},
            'pose2': {'frames': ['frame2'], 'speech': {'patches': [{'images': ['mouth']}]}}}}}
        resources = mc.phase_resources(script, phase, self.context, assets, images, media)
        self.assertTrue(resources['code_only'])
        self.assertEqual(resources['assets'], {})
        self.assertEqual(resources['media'], {})
        phase['character_media'] = [{'assetId': 'ACTOR', 'media_id': 'pose2'}]
        resources = mc.phase_resources(script, phase, self.context, assets, images, media)
        self.assertEqual(resources['assets'], {'frame2': 'image:frame2', 'mouth': 'image:mouth'})
        self.assertEqual(set(resources['media']['ACTOR']['cues']), {'pose2'})

    def test_tampered_source_or_bundle_invalidates_cache_and_publication(self):
        request = Mock(return_value=json.dumps({'code': CODE}))
        script = short_script()
        fingerprint = self.build(request, script)
        saved = json.loads((self.output / 'phase_1.scene.json').read_text())
        (self.output / saved['bundle']).write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            mc.validate_published(self.output, script, fingerprint, self.context)
        self.build(request, script)
        self.assertEqual(request.call_count, 2)
        (self.output / 'phase_1.tsx').write_text('different code')
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            mc.validate_published(self.output, script, fingerprint, self.context)

    def test_changed_screenplay_invalidates_previous_phase(self):
        request = Mock(return_value=json.dumps({'code': CODE}))
        self.build(request)
        script = short_script()
        script['phases'][0]['description'] += ' Mưa bắt đầu.'
        self.build(request, script)
        self.assertEqual(request.call_count, 2)

    def test_publication_restores_edited_wrappers_and_resume_reuses_validated_scenes(self):
        storage = self.output
        job_id = 'c' * 32
        self.output = resolve_output(storage / 'previews', job_id)
        script = short_script(two=True)
        request = Mock(return_value=json.dumps({'code': CODE}))
        fingerprint = self.build(request, script)
        canonical = (self.output / 'phase_1.html').read_text()
        formatted = canonical.replace('<html', '\n<html').replace('<script>', '\n<script>')
        (self.output / 'phase_1.html').write_text(formatted)
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            mc.validate_published(self.output, script, fingerprint, self.context)
        snapshot = completed_snapshot(storage, {'id': job_id, 'config': {'styleId': 'data-visualization'}},
                                      fingerprint, completed=2)
        self.assertEqual(len(snapshot['phases']), 2)
        self.assertEqual((self.output / 'phase_1.html').read_text(), canonical)
        backups = list(self.output.glob('phase_1.html.edited-*.bak'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), formatted)
        mc.validate_published(self.output, script, fingerprint, self.context)
        self.build(request, script)
        self.assertEqual(request.call_count, 2, 'Both cached phases must survive HTML formatting')

    def test_wrapper_recovery_rejects_changed_source_bundle_or_runtime(self):
        script = short_script()
        for changed in ('source', 'bundle', 'runtime'):
            with self.subTest(changed=changed):
                fingerprint = self.build(Mock(return_value=json.dumps({'code': CODE})), script, redo=True)
                saved = json.loads((self.output / 'phase_1.scene.json').read_text())
                page = self.output / 'phase_1.html'
                formatted = page.read_text().replace('<head>', '<head>\n')
                page.write_text(formatted)
                if changed == 'source':
                    (self.output / 'phase_1.tsx').write_text('changed code')
                elif changed == 'bundle':
                    (self.output / saved['bundle']).write_text('changed bundle')
                with patch.object(mc, 'runtime_fingerprint', return_value='different') if changed == 'runtime' else contextlib.nullcontext():
                    restored = restore_motion_canvas_pages(self.output, script, fingerprint, self.context)
                self.assertEqual(restored, [])
                self.assertEqual(page.read_text(), formatted)

    def test_full_publication_rebuilds_short_missing_or_malformed_playlist_without_ai(self):
        from generate_kurzge import write_index
        storage = self.output
        job_id = 'd' * 32
        self.output = resolve_output(storage / 'previews', job_id)
        script = short_script(two=True)
        request = Mock(return_value=json.dumps({'code': CODE}))
        fingerprint = self.build(request, script)
        playlist = self.output / 'index.html'
        for state in ('short', 'missing', 'malformed'):
            with self.subTest(state=state):
                if state == 'short':
                    write_index({**script, 'phases': script['phases'][:1]}, self.output, fingerprint)
                elif state == 'missing':
                    playlist.unlink()
                else:
                    playlist.write_text('<script type="application/json" id="data">invalid</script>')
                snapshot = completed_snapshot(storage, {'id': job_id, 'config': {'styleId': 'data-visualization'}}, fingerprint)
                self.assertTrue(snapshot['complete'])
                self.assertEqual(len(snapshot['phases']), 2)
                self.assertIn('phase_2.html', playlist.read_text())
                self.assertTrue((self.output / 'snapshot.json').is_file())
        self.assertEqual(request.call_count, 2)
        self.assertEqual(self.compile.call_count, 2)

    def test_playlist_recovery_requires_all_scenes_to_pass_validation(self):
        storage = self.output
        job_id = 'e' * 32
        self.output = resolve_output(storage / 'previews', job_id)
        script = short_script(two=True)
        fingerprint = self.build(Mock(return_value=json.dumps({'code': CODE})), script)
        saved = json.loads((self.output / 'phase_2.scene.json').read_text())
        (self.output / saved['bundle']).write_text('changed bundle')
        playlist = self.output / 'index.html'
        playlist.write_text('invalid playlist')
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            completed_snapshot(storage, {'id': job_id, 'config': {'styleId': 'data-visualization'}}, fingerprint)
        self.assertEqual(playlist.read_text(), 'invalid playlist')
        self.assertFalse((self.output / 'snapshot.json').exists())

    def test_plan_only_never_calls_ai_compile_browser_or_image_generation(self):
        request = Mock(side_effect=AssertionError('Must not call AI'))
        self.build(request, plan_only=True)
        request.assert_not_called()
        self.compile.assert_not_called()
        self.check.assert_not_called()
        self.assertTrue((self.output / 'prompts/phase_1.txt').is_file())

    def test_data_visualization_uses_chart_style_and_motion_canvas_engine(self):
        self.context = load_render_context('data-visualization')
        self.assertEqual(render_engine_for_style(self.context['id']), 'motion-canvas')
        self.assertEqual(self.context['preset']['background'], '#141824')
        rules = script_planning_rules(self.context['id'])
        self.assertIn(mc.SCRIPT_RULES, rules)
        self.assertIn(self.context['planning_rules'], rules)
        request = Mock(return_value=json.dumps({'code': CODE}))
        with patch('image_asset_generator.ImageAssetGenerator.generate', side_effect=AssertionError('No images')):
            fingerprint = self.build(request)
        prompt = request.call_args.args[0]
        self.assertIn(self.context['skill'], prompt)
        self.assertIn(self.context['engine_skill'], prompt)
        self.assertNotIn(self.context['references']['charts.md'], prompt)
        self.compile.assert_called_once()
        mc.validate_published(self.output, short_script(), fingerprint, self.context)
        self.assertEqual(json.loads((self.output / 'assets.meta.json').read_text())['renderer'], mc.VERSION)


    def test_direct_graphics_request_skips_stills_and_rejects_saved_uploads(self):
        storage = self.output / 'storage'
        source = resolve_output(storage / 'scripts', 'a' * 32)
        source.mkdir(parents=True)
        (source / 'job.json').write_text(json.dumps({'status': 'succeeded', 'projectId': 'code-test'}))
        (source / 'kich_ban.json').write_text(json.dumps(short_script()))
        manager = GraphicsJobManager(storage)
        try:
            request = GraphicsRequest(projectId='code-test', scriptId='a' * 32, categoryId='all_styles', styleId='data-visualization')
            with patch.object(manager.executor, 'submit'):
                job = manager.create(request)
            self.assertEqual(job['renderer'], mc.VERSION)
            self.assertNotIn('workflow', job)
            self.assertNotIn('previews', job)
            manager.update(job['id'], status='failed')
        finally:
            manager.close()

    def test_style_does_not_override_png_or_overlay_choices_before_compile(self):
        script = short_script()
        script['assets'][0].update(render_mode='png', illustration_number=1)
        script['phases'][0]['illustration_events'] = [{'operation': 'show', 'number': 1, 'time': 0}]
        from backend.test_png_motion_canvas import fixture_png
        for style in ('character-cartoon', 'data-visualization'):
            with self.subTest(style=style), patch('png_assets.uploaded_background') as supplied, \
                    patch.object(mc, 'illustration_overlays', return_value=[]) as overlays:
                supplied.return_value = fixture_png(self.output / 'supplied.png')
                self.context = load_render_context(style)
                self.compile.reset_mock()
                request = Mock(return_value=json.dumps({'code': CODE}))
                fingerprint = self.build(request, script, redo=True)
                self.assertIn('CLOUD', self.compile.call_args.kwargs['assets'])
                overlays.assert_called_once()
                prompt = request.call_args.args[0]
                self.assertIn('AVAILABLE PNG ASSETS', prompt)
                self.assertIn('"render_mode": "png"', prompt)
                self.assertIn('"illustration_events"', prompt)
                mc.validate_published(self.output, script, fingerprint, self.context)

    def test_api_models_accept_uploads_for_all_registered_styles(self):
        images = [{'number': 1, 'kind': 'reference', 'imageId': 'a' * 32}]
        for style in ('character-cartoon', 'data-visualization'):
            for cls, extra in [(ScriptRequest, {}), (VideoRequest, {'categoryId': 'all_styles'})]:
                with self.subTest(style=style, cls=cls):
                    request = cls(projectId='code-test', content='Vẽ một hình tròn', styleId=style, images=images, **extra)
                    self.assertEqual(len(request.images), 1)


class CompilerTests(unittest.TestCase):
    def test_svg_none_only_converts_literal_paint_attributes(self):
        code = """import {makeScene2D, Path, Txt} from '@motion-canvas/2d';
export default makeScene2D(function* (view) {
  view.add(<Path data="M0 0 L10 10" fill={'none'} stroke="#123456" />);
  view.add(<Txt text="none" stroke="none" />);
});"""
        with tempfile.TemporaryDirectory() as directory:
            compiled = mc.compile_scene(code, 1, Path(directory), code_only=True)
            expected = code.replace("fill={'none'}", "fill={null}").replace('stroke="none"', 'stroke={null}')
            self.assertEqual(compiled['normalizedCode'], expected)

    def test_duplicate_explicit_and_automatic_subject_keys_have_actionable_diagnostics(self):
        prefix = """import {Node, makeScene2D} from '@motion-canvas/2d';
import {KitMedia as Actor, characterMedia as definition} from '@flip/media';
export default makeScene2D(function* (view) { view.add("""
        actor = '<Actor media={definition("CROWD")}/>'
        cases = [prefix + '<Node key="subject:CROWD">' + actor + '</Node>); });',
                 prefix + '<Node>' + actor * 2 + '</Node>); });',
                 prefix + '<Node key="same"><Node key={"same"}/></Node>); });']
        valid = prefix + '<Actor media={definition("CROWD")}>' + \
            '<Actor key="crowd:CROWD:2" media={definition("CROWD")}/></Actor>); });'
        script = """import {validateSource} from './skills/render-engine/motion-canvas/toolchain/build.mjs';
const [cases, valid] = JSON.parse(process.argv[1]);
for (const code of cases) {
  let error;
  try {validateSource(code, {}, false, {CROWD:{}})} catch (e) {error = e}
  if (!error?.message.includes('Duplicated node key:') || !error.message.includes('unique explicit key'))
    throw Error('Missing duplicate-key repair guidance: ' + error);
}
validateSource(valid, {}, false, {CROWD:{}});
"""
        result = subprocess.run(['node', '--input-type=module', '-e', script, json.dumps([cases, valid])],
                                cwd=mc.ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_code_only_policy_rejects_image_imports_including_aliases(self):
        cases = [CODE.replace('Circle,', 'Img as Raster, Circle,'),
                 "import {asset as picture} from '@flip/assets';\n" + CODE]
        script = "import {validateSource} from './skills/render-engine/motion-canvas/toolchain/build.mjs';\n" + \
            "for(const code of JSON.parse(process.argv[1])) {let rejected=false;try{validateSource(code,{},true)}catch{rejected=true}if(!rejected)throw Error('Accepted image import')};validateSource(" + json.dumps(CODE) + ',{},true);'
        result = subprocess.run(['node', '--input-type=module', '-e', script, json.dumps(cases)], cwd=mc.ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ast_rejects_unsupported_imports_globals_resources_and_module_state(self):
        cases = [
            "import x from 'node:fs'; export default x;",
            CODE.replace('view.fill', 'window.alert'),
            CODE.replace('view.fill', 'Math.random'),
            CODE.replace("'#0f172a'", "'https://example.com/image.png'"),
            CODE.replace('Circle,', 'SVG,'),
            'const state = [];\n' + CODE,
            CODE.replace("const dot =", "const leak = import('node:fs'); const dot ="),
        ]
        script = "import {validateSource} from './skills/render-engine/motion-canvas/toolchain/build.mjs';\n" + \
            "const cases=JSON.parse(process.argv[1]);for(const code of cases){let failed=false;try{validateSource(code)}catch{failed=true}if(!failed)throw Error('Accepted unsupported code')};validateSource(" + json.dumps(CODE) + ');'
        result = subprocess.run(['node', '--input-type=module', '-e', script, json.dumps(cases)], cwd=mc.ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_real_typescript_compiler_reports_type_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'TS2322'):
                mc.compile_scene(CODE.replace('const dot =', 'const invalid: number = "wrong"; const dot ='), 1.25, Path(directory))


class BrowserIntegrationTests(unittest.TestCase):
    def test_text_bounds_reject_cropped_heading_and_card_overflow(self):
        # Reproduce the centre/left-anchor confusion in the GDP preview using
        # real font measurements, then verify the correctly anchored layout.
        code = """import {makeScene2D, Rect, Txt} from '@motion-canvas/2d';
import {waitFor} from '@motion-canvas/core';
export default makeScene2D(function* (view) {
  view.fill('#141824');
  view.add(<Txt key="heading" x={-824} y={-414} text="Tăng trưởng GDP 2025"
    fontFamily="Inter" fontSize={58} fill="white" HEADING_ANCHOR />);
  view.add(<Rect x={300} width={500} height={300} fill="#18243A">
    <Txt key="value" x={-205} text="8,02%" fontFamily="Inter"
      fontSize={100} fill="white" VALUE_ANCHOR />
  </Rect>);
  view.add(<Txt x={-1000} opacity={0} text="hidden" />);
  yield* waitFor(1);
});"""
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            for valid in (False, True):
                with self.subTest(valid=valid):
                    source = code.replace('HEADING_ANCHOR', 'offset={[-1,0]} textAlign="left"' if valid else '')
                    source = source.replace('VALUE_ANCHOR', 'offset={[-1,0]} textAlign="left"' if valid else '')
                    compiled = mc.compile_scene(source, 1, output, code_only=True)
                    page = mc.scene_page({'name': 'Text layout', 'duration': 1}, compiled['bundle'], 'test')
                    report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                                         payload={'html': page, 'root': str(output), 'duration': 1})
                    self.assertEqual(report['passed'], valid, report['errors'])
                    self.assertTrue(any(row['checked'] == 2 for row in report['textLayoutReports']))
                    if not valid:
                        self.assertTrue(any('outside the canvas' in error for error in report['errors']))
                        self.assertTrue(any('Rect container' in error for error in report['errors']))

    def test_real_code_narration_timing_seek_fps_and_export_assets(self):
        import wave
        script = short_script()
        script['phases'][0]['voiceover'] = 'Đồ họa được dựng bằng code.'
        def narration(script, output, cache, progress):
            path = output / 'assets/audio/voice.wav'
            path.parent.mkdir(parents=True)
            with wave.open(str(path), 'wb') as audio:
                audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                audio.writeframes(bytes(20000))
            script['phases'][0]['audio'] = {'src': 'assets/audio/voice.wav', 'duration': 1.25,
                                         'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            job_id = 'b' * 32
            output = resolve_output(storage / 'previews', job_id)
            context = load_render_context('data-visualization')
            with patch('backend.narration.prepare_narration', side_effect=narration), \
                    patch('image_asset_generator.ImageAssetGenerator.generate', side_effect=AssertionError('No images')):
                fingerprint = build_preview(script, output, lambda _: json.dumps({'code': CODE}), style_context=context)
            report = json.loads((output / 'phase_1.check.json').read_text())
            self.assertTrue(report['passed'])
            self.assertGreater(len({sample['hash'] for sample in report['samples']}), 1)
            page = (output / 'phase_1.html').read_text()
            result = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                                 payload={'html': page, 'root': str(output), 'duration': 1.25, 'fpses': [24, 30, 60]})
            self.assertTrue(result['passed'], result)
            snapshot = completed_snapshot(storage, {'id': job_id, 'config': {'styleId': 'data-visualization'}}, fingerprint)
            self.assertEqual(snapshot['renderer'], mc.VERSION)
            self.assertIn('audio', snapshot['phases'][0])
            for fps in (24, 30, 60):
                scenes = collect_scenes([output])
                self.assertEqual(scenes[0].kind, 'motion-canvas')
                project = storage / f'export-{fps}'
                manifest = prepare_project(scenes, project, fps)
                self.assertEqual(manifest['audio'], 'voiceover')
                self.assertTrue(list((project / 'assets/previews/source-001/assets').glob('motion-canvas-*.js')))
                self.assertFalse(list(project.rglob('*.tsx')))
                if fps == 30:
                    exported_root = project / 'assets/previews/source-001'
                    exported = mc.check_page((exported_root / 'phase_1.html').read_text(), script['phases'][0], exported_root,
                                             motion=mc.motion_checks(script, 1))
                    self.assertEqual([sample['hash'] for sample in exported['samples']],
                                     [sample['hash'] for sample in report['samples']],
                                     'Export must preserve Motion Canvas DOM measurements and rendered pixels')

    def test_one_click_real_worker_skips_png_review_and_reaches_export(self):
        requests = []
        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(self.path)
                self.rfile.read(int(self.headers['Content-Length']))
                if self.path != '/generate':
                    self.send_error(500, 'Image API must not be called')
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'success': True, 'result': json.dumps({'code': CODE})}).encode())
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        def create_script(manager, job_id):
            script = short_script(two=True)
            (manager.root / job_id / 'kich_ban.json').write_text(json.dumps(script))
            manager.update(job_id, status='succeeded', result=project_script(script))
        def export(manager, job_id):
            job = manager.read(job_id)
            prepare_project(collect_scenes([resolve_output(manager.storage / 'previews', job['snapshotId'])]), manager.jobs / job_id / 'project', 30)
            (manager.jobs / job_id / 'video.mp4').write_bytes(b'export-fixture')
            manager.update(job_id, status='succeeded', result={'videoUrl': f'/api/exports/{job_id}/video'})
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {'CODEX_API_URL': f'http://127.0.0.1:{server.server_port}/generate',
                    'CODEX_API_TOKEN': 'fixture-only', 'CODEX_MODEL': 'fixture',
                    'IMAGE_API_BASE_URL': f'http://127.0.0.1:{server.server_port}/forbidden-images'}), \
                patch.object(ScriptJobManager, 'run', create_script), patch.object(JobManager, 'render', export), \
                patch.object(GraphicsJobManager, 'confirm', side_effect=AssertionError('No PNG review')), \
                TestClient(create_app(Path(directory))) as client:
            response = client.post('/api/videos', json={'projectId': 'motion-one-click', 'content': 'Vẽ biểu đồ.',
                'categoryId': 'all_styles', 'styleId': 'data-visualization'})
            self.assertEqual(response.status_code, 202, response.text)
            deadline = time.monotonic() + 100
            result = response.json()
            while time.monotonic() < deadline:
                result = client.get('/api/videos/' + result['id']).json()
                if result['status'] not in ('queued', 'running'):
                    break
                time.sleep(.05)
            if result['status'] != 'succeeded':
                logs = [p.read_text() for p in Path(directory).glob('graphics/*/worker.log')]
                self.fail(str(result) + '\n' + '\n'.join(logs))
            self.assertEqual(result['graphics']['result']['renderer'], mc.VERSION)
            self.assertEqual(len(result['graphics']['result']['phases']), 2)
            self.assertEqual(result['graphics']['completed'], 2)
            self.assertEqual(result['graphics']['total'], 2)
            self.assertEqual(requests, ['/generate', '/generate'])
            self.assertTrue(all(not row['assets'] for row in result['graphics'].get('previews', [])))
            self.assertEqual(client.get(result['graphics']['result']['phases'][0]['url']).status_code, 200)
            self.assertEqual(client.get(result['export']['result']['videoUrl']).status_code, 200)
