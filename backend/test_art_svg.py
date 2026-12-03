"""Art SVG validation, real Chrome frames, and persistent one-click routing; no paid AI."""
import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import art_svg_motion as art
from backend.app import create_app
from backend.graphics import completed_snapshot
from backend.jobs import JobManager
from backend.scripts import ScriptJobManager, project_script
from backend.test_scripts import screenplay
from generate_kurzge import build_preview
from render_hyperframes import collect_scenes, prepare_project
from render_style import load_render_context


def cloud_scene(duration=7.25):
    return {'svg': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"><path d="M50 850 H1870" fill="none" stroke="currentColor"/></svg>',
            'actors': [{'id': 'cloud', 'asset': 'CLOUD', 'rig': 'custom', 'x': 200, 'y': 300,
                        'svg': '<svg xmlns="http://www.w3.org/2000/svg"><path id="outline" d="M-60 0 Q-90 -35 -40 -40 Q-30 -90 25 -55 Q90 -50 65 0Z" fill="#fdfcf8" stroke="currentColor" stroke-width="2"/></svg>'}],
            'tracks': [{'target': 'cloud', 'property': 'x', 'keyframes': [[0, 200], [duration, 1200]]}]}


class SceneValidationTests(unittest.TestCase):
    def test_whole_svg_wrapper_fade_matches_script_opacity_anchors(self):
        script = screenplay()
        phase = script['phases'][0]
        phase['actions'].append({'target': 'CLOUD', 'type': 'fade',
                                 'from': {'opacity': 0}, 'to': {'opacity': 1},
                                 'start': .3, 'end': 2})
        scene = cloud_scene()
        scene['actors'][0]['svg'] = scene['actors'][0]['svg'].replace(
            '<path id="outline"', '<g id="whole-cloud" opacity="0"><path id="outline"').replace('</svg>', '</g></svg>')
        scene['tracks'].append({'target': 'whole-cloud', 'property': 'opacity',
                                'keyframes': [[0, 0], [.3, 0], [2, 1], [7.25, 1]]})
        validated = art.validate_scene(scene, phase, script['assets'])
        actor = validated['actors'][0]
        for t, expected in ((.3, 0), (1.15, .5), (2, 1)):
            self.assertAlmostEqual(art.sample_actor_property(actor, validated['tracks'], 'opacity', t), expected)

        # A separate painted sibling makes the same track a partial fade.
        partial = copy.deepcopy(scene)
        partial['actors'][0]['svg'] = partial['actors'][0]['svg'].replace(
            '</svg>', '<circle cx="0" cy="0" r="4" fill="gold"/></svg>')
        with self.assertRaisesRegex(ValueError, r'cloud\.opacity.*t=0\.3s.*cần 0, thực tế 1'):
            art.validate_scene(partial, phase, script['assets'])

    def test_opacity_sampling_multiplies_ancestors_and_does_not_apply_outer_svg_attributes(self):
        actor = {'id': 'sample', 'svg': '<svg xmlns="http://www.w3.org/2000/svg" opacity="0">'
                 '<defs><circle id="unused" r="2"/></defs><g opacity="25%"><g id="all">'
                 '<circle r="5"/><path d="M0 0H10"/></g></g></svg>'}
        tracks = [{'target': 'sample', 'property': 'opacity', 'keyframes': [[0, .8], [2, .8]]},
                  {'target': 'all', 'property': 'opacity', 'keyframes': [[0, 0], [2, 1]]}]
        self.assertAlmostEqual(art.sample_actor_property(actor, tracks, 'opacity', 1), .1)
        self.assertAlmostEqual(art.sample_actor_property(actor, tracks, 'opacity', 2), .2)

    def test_action_mismatch_identifies_actor_property_time_and_values(self):
        script = screenplay()
        scene = cloud_scene()
        scene['tracks'][0]['keyframes'][-1][1] = 900
        with self.assertRaisesRegex(ValueError, r'cloud\.x tại t=7\.25s.*cần 1200, thực tế 900'):
            art.validate_scene(scene, script['phases'][0], script['assets'])

    def test_custom_people_are_allowed_with_complete_anatomy_for_any_outfit(self):
        fixture = json.loads((art.ENGINE_ROOT / 'examples/construction.json').read_text())
        for name in ('Bác sĩ', 'Người công nhân', 'Nhân vật ngoài hành tinh'):
            assets = copy.deepcopy(fixture['script']['assets'])
            assets[0]['name'] = name
            art.validate_scene(fixture['scenes'][0], fixture['script']['phases'][0], assets)

    def test_missing_duplicate_or_foreign_body_parts_are_rejected(self):
        fixture = json.loads((art.ENGINE_ROOT / 'examples/construction.json').read_text())
        for change in (lambda a: a.pop('head'), lambda a: a.update(head='not-present'),
                       lambda a: a.update(head=a['torso']), lambda a: a.update(hidden=['head'])):
            scene = copy.deepcopy(fixture['scenes'][0])
            change(scene['actors'][0]['anatomy'])
            with self.subTest(scene=scene), self.assertRaises(ValueError):
                art.validate_scene(scene, fixture['script']['phases'][0], fixture['script']['assets'])

    def test_internal_rotation_requires_a_valid_local_pivot(self):
        fixture = json.loads((art.ENGINE_ROOT / 'examples/construction.json').read_text())
        for pivot in (None, [0], ['wrong', 0], [float('inf'), 0]):
            scene = copy.deepcopy(fixture['scenes'][0])
            scene['tracks'][0]['pivot'] = pivot
            with self.subTest(pivot=pivot), self.assertRaises(ValueError):
                art.validate_scene(scene, fixture['script']['phases'][0], fixture['script']['assets'])

    def test_accepts_fenced_json_and_trailing_commas_without_changing_svg_text(self):
        scene = cloud_scene()
        scene['svg'] = scene['svg'].replace('</svg>', '<text>Giữ nguyên ,} ,] và "dấu nháy"</text></svg>')
        raw = json.dumps(scene, ensure_ascii=False)
        raw = raw.replace('[[0, 200], [7.25, 1200]]', '[[0, 200,], [7.25, 1200,],]')
        raw = raw[:-1] + ',}'
        parsed = art.parse_scene_response('\ufeff```json\n' + raw + '\n```')
        self.assertEqual(parsed, scene)
        art.validate_scene(parsed, screenplay()['phases'][0], screenplay()['assets'])

    def test_does_not_guess_missing_values_or_execute_expressions(self):
        for raw in ('{"actors": [,]}', '{"actors":,}', '{"x": 200 + 1}',
                    '{"svg": "unfinished', '{"actors": [1,,]}'):
            with self.subTest(raw=raw), self.assertRaises(json.JSONDecodeError):
                art.parse_scene_response(raw)

    def test_scene_response_size_is_limited_before_parsing(self):
        with self.assertRaisesRegex(ValueError, 'quá lớn'):
            art.parse_scene_response(' ' * 1_000_001)

    def test_rejects_executable_svg_external_resources_and_ambiguous_ids(self):
        for content in ('<script>alert(1)</script>', '<image href="https://example.org/a.png"/>',
                        '<path onload="alert(1)"/>', '<style>path{fill:red}</style>',
                        '<path style="fill:red"/>', '<use href="https://example.org/#a"/>',
                        '<rect fill="url(https://example.org/a)"/>', '<path id="a"/><path id="a"/>',
                        '<g id="art-runtime-stage"/>', '<use href="#missing"/>'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                art.safe_svg('<svg xmlns="http://www.w3.org/2000/svg">' + content + '</svg>')

    def test_rejects_invalid_tracks_missing_assets_and_nonfinite_data(self):
        for change in (
            lambda s: s.update(actors=[]),
            lambda s: s['actors'][0].update(id=['wrong']),
            lambda s: s['actors'][0].update(asset=[]),
            lambda s: s['actors'][0].update(scale=float('nan')),
            lambda s: s['actors'][0].update(direction=True),
            lambda s: s['tracks'][0].update(property='innerHTML'),
            lambda s: s['tracks'][0].update(target='missing'),
            lambda s: s.update(tracks=[]),
            lambda s: s['tracks'][0].update(keyframes=[[1, 1], [0, 0]]),
            lambda s: s['tracks'][0].update(keyframes=[[0, 0], [8, 1]]),
            lambda s: s['tracks'].append(copy.deepcopy(s['tracks'][0])),
            lambda s: s.update(dayNight={'from': 0, 'to': 'night'}),
        ):
            scene = cloud_scene()
            change(scene)
            with self.subTest(scene=scene), self.assertRaises(ValueError):
                art.validate_scene(scene, screenplay()['phases'][0], screenplay()['assets'])

    def test_accepts_local_gradients_and_rejects_incompatible_path_morphs(self):
        scene = cloud_scene()
        scene['tracks'].append({'target': 'outline', 'property': 'd', 'keyframes': [[0, 'M0 0 L10 10'], [7.25, 'M10 0 L20 10']]})
        art.validate_scene(scene, screenplay()['phases'][0], screenplay()['assets'])
        scene['tracks'][-1]['keyframes'][1][1] = 'M10 0 Q20 10 0 0'
        with self.assertRaisesRegex(ValueError, 'cùng lệnh'):
            art.validate_scene(scene, screenplay()['phases'][0], screenplay()['assets'])
        art.safe_svg('<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="sky"><stop offset="0" stop-color="#fff"/></linearGradient></defs><rect fill="url(#sky)"/></svg>')


class BrowserAndExportTests(unittest.TestCase):
    def test_published_html_accepts_formatted_render_at_assignment(self):
        script = screenplay()
        context = load_render_context('art-svg')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            fingerprint = build_preview(script, output, lambda _: json.dumps(cloud_scene()),
                                        style_context=context)
            path = output / 'phase_1.html'
            formatted = path.read_text().replace('window.renderAt=', 'window.renderAt =\n')
            path.write_text(formatted)
            art.validate_published(output, script, fingerprint, context)
            self.assertEqual(path.read_text(), formatted)
            self.assertTrue(json.loads((output / 'phase_1.check.json').read_text())['passed'])

    def test_unused_continuity_actor_can_remain_explicitly_hidden(self):
        script = screenplay()
        script['assets'].append({'id': 'NET', 'name': 'Net', 'category': 'object'})
        scene = cloud_scene()
        scene['actors'].append({'id': 'net', 'asset': 'NET', 'rig': 'custom',
                                'x': -5000, 'y': 0,
                                'svg': '<svg xmlns="http://www.w3.org/2000/svg"><circle r="10"/></svg>'})
        scene['tracks'].append({'target': 'net', 'property': 'opacity',
                                'keyframes': [[0, 0], [7.25, 0]]})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            build_preview(script, output, lambda _: json.dumps(scene),
                          style_context=load_render_context('art-svg'))
            self.assertTrue(json.loads((output / 'phase_1.check.json').read_text())['passed'])

        # A scripted subject cannot disappear behind the continuity exception.
        script['phases'][0]['actions'].append({'target': 'NET', 'type': 'move',
                                              'from': {'x': -5000}, 'to': {'x': -5000},
                                              'start': 0, 'end': 7.25})
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'Actor never visible in canvas: net'):
                build_preview(script, Path(directory), lambda _: json.dumps(scene),
                              style_context=load_render_context('art-svg'))

        # Visible/unspecified optional actors outside the canvas remain errors.
        script['phases'][0]['actions'].pop()
        for keys in (None, [[0, 0], [7.25, 1]]):
            candidate = copy.deepcopy(scene)
            if keys is None:
                candidate['tracks'].pop()
            else:
                candidate['tracks'][-1]['keyframes'] = keys
            with self.subTest(keys=keys), tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, 'Actor never visible in canvas: net'):
                    build_preview(script, Path(directory), lambda _: json.dumps(candidate),
                                  style_context=load_render_context('art-svg'))

    def test_custom_person_and_joint_rotation_support_repeatable_day_night_seeks(self):
        fixture = json.loads((art.ENGINE_ROOT / 'examples/construction.json').read_text())
        scene = fixture['scenes'][0]
        scene['dayNight'] = {'from': .5, 'to': .85}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'preview'
            build_preview(fixture['script'], output, lambda _: json.dumps(scene),
                          style_context=load_render_context('art-svg'))
            report = json.loads((output / 'phase_1.check.json').read_text())
            self.assertTrue(report['passed'], report)
            self.assertEqual(report['actors'], 1)
            self.assertEqual(report['jointRotations'], 1)
            self.assertEqual(report['visualReview'], 'requires_frame_inspection')
            project = Path(directory) / 'export'
            manifest = prepare_project(collect_scenes([output]), project, 30)
            self.assertEqual(manifest['duration'], 4)

    def test_empty_head_geometry_cannot_pass_by_declaring_an_anatomy_id(self):
        import xml.etree.ElementTree as ET
        fixture = json.loads((art.ENGINE_ROOT / 'examples/construction.json').read_text())
        scene = fixture['scenes'][0]
        root = ET.fromstring(scene['actors'][0]['svg'])
        head = next(n for n in root.iter() if n.get('id') == scene['actors'][0]['anatomy']['head'])
        head.clear()
        head.set('id', scene['actors'][0]['anatomy']['head'])
        scene['actors'][0]['svg'] = ET.tostring(root, encoding='unicode')
        request = Mock(return_value=json.dumps(scene))
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'Human part has no visible geometry'):
                build_preview(fixture['script'], Path(directory), request,
                              style_context=load_render_context('art-svg'))
            self.assertEqual(request.call_count, 3)

    def test_json_retry_receives_rejected_response_and_saves_each_attempt(self):
        good = json.dumps(cloud_scene(), ensure_ascii=False)
        bad = good.replace('"x": 200', '"x": 200 + 1', 1)
        request = Mock(side_effect=[bad, good])
        with tempfile.TemporaryDirectory() as directory, patch.object(art, 'check_page'), \
                patch.object(art, 'runtime_bundle', return_value='assets/runtime.js'):
            output = Path(directory)
            build_preview(screenplay(), output, request, style_context=load_render_context('art-svg'))
            self.assertEqual(request.call_count, 2)
            retry = request.call_args.args[0]
            self.assertIn(bad, retry)
            self.assertIn('Đoạn gần lỗi', retry)
            self.assertIn('COMPLETE corrected scene JSON', retry)
            self.assertEqual((output / 'prompts/phase_1_response_1.txt').read_text(), bad)
            self.assertEqual((output / 'prompts/phase_1_response_2.txt').read_text(), good)
            self.assertEqual((output / 'prompts/phase_1_request_2.txt').read_text(), retry)
            self.assertTrue((output / 'phase_1.html').is_file())

    def test_unrecoverable_json_reports_saved_response_and_only_retries_three_times(self):
        bad = '{"svg": "unfinished'
        request = Mock(return_value=bad)
        with tempfile.TemporaryDirectory() as directory, patch.object(art, 'check_page') as check, \
                patch.object(art, 'runtime_bundle', return_value='assets/runtime.js'):
            output = Path(directory)
            with self.assertRaisesRegex(ValueError, r'Phase 1:.*3 lần thử.*phase_1_response_3.txt'):
                build_preview(screenplay(), output, request, style_context=load_render_context('art-svg'))
            self.assertEqual(request.call_count, 3)
            self.assertEqual(request.call_args.args[0].count('PREVIOUS INVALID RESPONSE:'), 1)
            self.assertEqual((output / 'prompts/phase_1_response_3.txt').read_text(), bad)
            self.assertIn('JSON cảnh không hợp lệ', (output / 'prompts/phase_1_error_3.txt').read_text())
            self.assertFalse((output / 'phase_1.scene.json').exists())
            self.assertFalse((output / 'phase_1.html').exists())
            check.assert_not_called()

    def test_trailing_comma_is_recovered_without_another_ai_request(self):
        raw = json.dumps(cloud_scene())[:-1] + ',}'
        request = Mock(return_value=raw)
        with tempfile.TemporaryDirectory() as directory, patch.object(art, 'check_page'), \
                patch.object(art, 'runtime_bundle', return_value='assets/runtime.js'):
            output = Path(directory)
            build_preview(screenplay(), output, request, style_context=load_render_context('art-svg'))
            request.assert_called_once()
            self.assertEqual((output / 'prompts/phase_1_response_1.txt').read_text(), raw)
            self.assertTrue((output / 'phase_1.html').is_file())

    def test_branch_reference_uses_the_requested_earlier_scene(self):
        script = screenplay()
        script['phases'] = [dict(copy.deepcopy(script['phases'][0]), id=i, branch_from=1 if i == 3 else None) for i in (1, 2, 3)]
        script['total_duration'] = 21.75
        scenes = [cloud_scene() for _ in range(3)]
        scenes[0]['actors'][0]['svg'] = scenes[0]['actors'][0]['svg'].replace('#fdfcf8', '#788899')
        scenes[1]['actors'][0]['svg'] = scenes[1]['actors'][0]['svg'].replace('#fdfcf8', '#996655')
        request = Mock(side_effect=[json.dumps(s) for s in scenes])
        with tempfile.TemporaryDirectory() as directory, patch.object(art, 'check_page'):
            build_preview(script, Path(directory), request, style_context=load_render_context('art-svg'))
        previous, _ = json.JSONDecoder().raw_decode(request.call_args_list[2].args[0].split('PREVIOUS SCENE (reuse established identities/scale where relevant):\n')[1])
        self.assertIn('#788899', previous['actors'][0]['svg'])
        self.assertNotIn('#996655', previous['actors'][0]['svg'])

    def test_builds_validates_and_resumes_without_images_or_intermediate_confirmation(self):
        script = screenplay()
        bad = cloud_scene()
        bad['actors'] = []
        request = Mock(side_effect=[json.dumps(bad), json.dumps(cloud_scene())])
        with tempfile.TemporaryDirectory() as directory, patch('image_asset_generator.urlopen', side_effect=AssertionError('Must not generate PNG')):
            storage = Path(directory)
            output = storage / 'previews' / ('a' * 32)
            context = load_render_context('art-svg')
            fingerprint = build_preview(script, output, request, style_context=context)
            self.assertEqual(request.call_count, 2)
            self.assertIn('FIX THIS VALIDATION ERROR', request.call_args.args[0])
            self.assertEqual(build_preview(script, output, request, style_context=context), fingerprint)
            self.assertEqual(request.call_count, 2)
            config = {'projectId': 'svg-test', 'scriptId': 'b' * 32, 'categoryId': 'education_entertainment', 'styleId': 'art-svg'}
            snapshot = completed_snapshot(storage, {'id': output.name, 'config': config}, fingerprint)
            self.assertEqual(snapshot['renderer'], art.VERSION)
            self.assertTrue(snapshot['complete'])
            page = (output / 'phase_1.html').read_text()
            index = (output / 'index.html').read_text()
            self.assertNotIn('type="range"', page + index)
            self.assertNotIn('<button', page + index)
            self.assertFalse(list(output.glob('assets/*.png')))
            scenes = collect_scenes([output])
            self.assertEqual(scenes[0].kind, 'svg')
            self.assertEqual(scenes[0].preview_root, output)
            project = storage / 'hyperframes'
            prepare_project(scenes, project, 30)
            runtime = next((output / 'assets').glob('art-svg-*.js'))
            self.assertEqual((project / 'assets/previews/source-001/assets' / runtime.name).read_bytes(), runtime.read_bytes())

    def test_browser_failure_does_not_request_the_same_scene_again(self):
        with tempfile.TemporaryDirectory() as directory:
            request = Mock(return_value=json.dumps(cloud_scene()))
            with patch.object(art, 'check_page', side_effect=art.BrowserCheckError('Chrome unavailable')):
                with self.assertRaises(art.BrowserCheckError):
                    build_preview(screenplay(), Path(directory), request, style_context=load_render_context('art-svg'))
            self.assertEqual(request.call_count, 1)
            build_preview(screenplay(), Path(directory), request, style_context=load_render_context('art-svg'))
            self.assertEqual(request.call_count, 1)

    def test_custom_shapes_and_day_night_support_arbitrary_frame_order(self):
        fixture = json.loads((art.ENGINE_ROOT / 'examples/river-street.json').read_text())
        fixture['scenes'][0]['dayNight'] = {'from': .5, 'to': .85}
        with tempfile.TemporaryDirectory() as directory:
            build_preview(fixture['script'], Path(directory), lambda _: json.dumps(fixture['scenes'][0]),
                          style_context=load_render_context('art-svg'))
            report = json.loads((Path(directory) / 'phase_1.check.json').read_text())
            self.assertTrue(report['passed'], report)
            self.assertEqual(report['actors'], 5)

    def test_uploaded_background_and_voiceover_reach_export_without_redrawing(self):
        import wave
        from PIL import Image
        script = screenplay()
        script['phases'][0].update(voiceover='Mây trôi.', background_image=1)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'previews' / ('b' * 32)
            output.mkdir(parents=True)
            uploaded = output / 'assets/illustrations/source.png'
            uploaded.parent.mkdir(parents=True)
            Image.new('RGB', (32, 24), '#b0c5ce').save(uploaded)
            (output / 'references.json').write_text(json.dumps([{'number': 1, 'kind': 'illustration', 'src': 'assets/illustrations/source.png'}]))
            def narration(script, output, cache, progress):
                audio = output / 'assets/audio/voice.wav'
                audio.parent.mkdir(parents=True)
                with wave.open(str(audio), 'wb') as wav:
                    wav.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                    wav.writeframes(bytes(16000))
                script['phases'][0]['audio'] = {'src': 'assets/audio/voice.wav', 'duration': 1}
            with patch('backend.narration.prepare_narration', side_effect=narration):
                build_preview(script, output, lambda _: json.dumps(cloud_scene()), style_context=load_render_context('art-svg'))
            page = (output / 'phase_1.html').read_text()
            self.assertIn('data:image/png;base64,', page)
            project = Path(directory) / 'hyperframes'
            manifest = prepare_project(collect_scenes([output]), project, 30)
            self.assertEqual(manifest['audio'], 'voiceover')
            self.assertIn('<audio ', (project / 'index.html').read_text())


class OneClickArtSVGTests(unittest.TestCase):
    def test_cli_uses_art_svg_sizes_when_generating_from_text(self):
        import generate_kurzge as cli
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.txt'
            source.write_text('Một người đi bộ.', encoding='utf-8')
            with patch('sys.argv', ['generate_kurzge.py', '--input', str(source), '--output', str(Path(directory) / 'preview'), '--style', 'art-svg']), \
                    patch.object(cli, 'generate_script', return_value=screenplay()) as generate, \
                    patch.object(cli, 'build_preview'), patch('builtins.print'):
                cli.main()
            self.assertEqual(generate.call_args.kwargs['prompt_suffix'], art.SCRIPT_RULES)

    def test_selected_style_reaches_script_worker_before_sizes_are_planned(self):
        import plant_kurzge as planner
        from backend.models import ScriptRequest
        from backend.script_worker import run_script
        with tempfile.TemporaryDirectory() as directory:
            manager = ScriptJobManager(Path(directory))
            try:
                with patch.object(manager.executor, 'submit'):
                    job = manager.create(ScriptRequest(projectId='art-planning', content='Một người đi bộ.', styleId='art-svg'))
                with patch.multiple(planner, API_URL='fixture', API_KEY='fixture', MODEL='fixture'), \
                        patch.object(planner, 'generate_script', return_value=screenplay()) as generate, \
                        patch('backend.script_worker.emit'):
                    run_script(manager.root / job['id'])
                self.assertEqual(generate.call_args.kwargs['prompt_suffix'], art.SCRIPT_RULES)
                self.assertTrue((manager.root / job['id'] / 'kich_ban.json').is_file())
            finally:
                manager.close()

    def test_real_graphics_worker_skips_png_confirmation_then_exports(self):
        requests = []
        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, payload))
                if self.path != '/generate':
                    self.send_error(500, 'Image API must not be called')
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'success': True, 'result': json.dumps(cloud_scene())}).encode())
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        def create_script(manager, job_id):
            script = screenplay()
            (manager.root / job_id / 'kich_ban.json').write_text(json.dumps(script))
            manager.update(job_id, status='succeeded', result=project_script(script))
        exports = []
        def render(manager, job_id):
            job = manager.read(job_id)
            exports.append(job)
            prepare_project(collect_scenes([manager.storage / 'previews' / job['snapshotId']]), manager.jobs / job_id / 'project', 30)
            (manager.jobs / job_id / 'video.mp4').write_bytes(b'export-fixture')
            manager.update(job_id, status='succeeded', result={'videoUrl': f'/api/exports/{job_id}/video', 'downloadUrl': f'/api/exports/{job_id}/download', 'bytes': 14})
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {'CODEX_API_URL': f'http://127.0.0.1:{server.server_port}/generate',
                    'CODEX_API_TOKEN': 'fixture-only', 'CODEX_MODEL': 'fixture',
                    'IMAGE_API_BASE_URL': f'http://127.0.0.1:{server.server_port}/forbidden-images'}), \
                patch.object(ScriptJobManager, 'run', create_script), patch.object(JobManager, 'render', render), \
                patch('backend.graphics.GraphicsJobManager.confirm', side_effect=AssertionError('No confirmation in Art SVG')), \
                TestClient(create_app(Path(directory))) as client:
            payload = {'projectId': 'svg-one-click', 'content': 'Mây trôi qua phố.', 'categoryId': 'education_entertainment', 'styleId': 'art-svg'}
            response = client.post('/api/videos', json=payload)
            self.assertEqual(response.status_code, 202, response.text)
            job_id = response.json()['id']
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                result = client.get('/api/videos/' + job_id).json()
                if result['status'] not in ('queued', 'running'):
                    break
                time.sleep(.05)
            if result['status'] != 'succeeded':
                logs = [p.read_text() for p in Path(directory).glob('graphics/*/worker.log')]
                self.fail(str(result) + '\n' + '\n'.join(logs))
            self.assertEqual(result['graphics']['result']['renderer'], art.VERSION)
            self.assertNotIn('previews', result['graphics'])
            self.assertEqual(len(requests), 1)
            self.assertEqual(len(exports), 1)
            self.assertEqual(client.get(result['export']['result']['videoUrl']).status_code, 200)


if __name__ == '__main__':
    unittest.main()
