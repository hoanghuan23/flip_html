"""Unit fixtures for the Agent-first video contract.

These tests deliberately stop at files and state transitions.  They never start
Codex, VieNeu, Chrome, HyperFrames, or an HTTP AI provider.
"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave
import os

from backend.agent.video_session import AgentVideoSession
from backend.models import VideoRequest
from backend.scripts import project_script
from backend.job_store import JobStore
from backend.jobs import JobManager
from backend.video_project import VideoProjectManager, normalize_agent_audio


def screenplay():
    return {
        'title': 'Vì sao có mưa?',
        'phases': [{'id': 1, 'name': 'Mây chuyển động', 'duration': 7.25,
                    'narration': 'Không khí ẩm tạo thành mây.',
                    'description': 'Mây xuất hiện và trôi qua bầu trời.'}],
    }


class AgentVideoFixtures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.database = patch.dict(os.environ, {'AGENT_DATABASE_URL': ''}, clear=False)
        self.database.start()
        self.addCleanup(self.database.stop)

    def session(self, progress=None):
        session = AgentVideoSession(
            {'operation': 'fixture'}, metrics=self.root / 'usage.json',
            workspace_root=self.root / 'workspace', output_root=self.root / 'preview',
            snapshot_id='a' * 32,
            job_config={'projectId': 'p', 'categoryId': 'all_styles', 'styleId': 'character-cartoon'},
            progress=progress,
        )
        session.prepare()
        # Every published phase needs request_tts narration; give each session a valid one.
        self.wav(session.root / 'voice.wav')
        self.register_tts(session, session.root / 'voice.wav')
        return session

    def wav(self, path, seconds=1.25):
        with wave.open(str(path), 'wb') as output:
            output.setparams((1, 2, 1000, 0, 'NONE', 'not compressed'))
            output.writeframes(b'\0\0' * int(seconds * 1000))

    def test_one_agent_thread_has_dynamic_tools_and_no_legacy_json_phase_contract(self):
        session = self.session()
        session.process = Mock()
        session.call = Mock(side_effect=lambda method, params: (
            {'thread': {'id': 'thread-1'}} if method == 'thread/start' else {}))
        session.send = Mock()
        with patch('backend.agent.video_session.cli.effort', return_value='medium'):
            session.start_turn({'model': 'fixture-model'})
        self.assertEqual(session.thread_id, 'thread-1')
        params = session.call.call_args.args[1]
        self.assertEqual(params['dynamicTools'], session.__class__.__module__ and __import__(
            'backend.agent.video_session', fromlist=['TOOLS']).TOOLS)
        self.assertIn('one coherent context', params['developerInstructions'])
        self.assertIn('Do not return phase code as JSON', params['developerInstructions'])
        self.assertIn('Golden Reference', params['developerInstructions'])
        self.assertIn('before each publish_phase', params['developerInstructions'])
        self.assertIn('character_assets', params['baseInstructions'])

    def voiced(self, session, args, name='voice.wav'):
        """Publish arguments with narration made the way request_tts makes it."""
        self.wav(session.root / name)
        self.register_tts(session, session.root / name)
        return dict(args, audio_path=name)

    def test_publish_phase_rejects_silent_draft(self):
        session = self.session()
        (session.root / 'one.html').write_text('<script>window.renderAt=t=>t;</script>')
        with self.assertRaisesRegex(ValueError, 'đã dựng xong'):
            session.publish_phase(dict(phase_id='one', name='Một', duration=2, html_path='one.html'))
        self.assertFalse((session.output_root / 'preview.json').exists())

    def register_tts(self, session, audio):
        """Record audio in the VieNeu cache the way request_tts does."""
        cache = self.root / 'audio_cache'
        cache.mkdir(exist_ok=True)
        session.audio_cache = lambda: cache
        digest = hashlib.sha256(audio.read_bytes()).hexdigest()
        (cache / f'{digest}.json').write_text(json.dumps({'sha256': digest}), encoding='utf-8')

    def test_publish_phase_rejects_narration_not_made_by_request_tts(self):
        session = self.session()
        session.audio_cache = lambda: self.root / 'audio_cache'
        (session.root / 'one.html').write_text('<script>window.renderAt=t=>t;</script>')
        self.wav(session.root / 'foreign.wav', 1.5)
        with self.assertRaisesRegex(ValueError, 'request_tts'):
            session.publish_phase(dict(phase_id='one', name='Một', duration=2,
                                       html_path='one.html', audio_path='foreign.wav'))
        self.assertFalse((session.output_root / 'phase_1.html').exists())
        # A renamed copy of genuine VieNeu output is still accepted.
        self.register_tts(session, session.root / 'foreign.wav')
        session.publish_phase(dict(phase_id='one', name='Một', duration=2,
                                   html_path='one.html', audio_path='foreign.wav'))

    def test_request_tts_failure_tells_agent_not_to_substitute_another_voice(self):
        session = self.session()
        with patch('backend.narration.synthesize', side_effect=ValueError('Chưa cài VieNeu trên máy chủ.')):
            with self.assertRaisesRegex(ValueError, 'Chưa cài VieNeu.*Không dùng nguồn giọng đọc khác'):
                session.tool({'_name': 'request_tts', 'text': 'Xin chào'})

    def test_request_tts_uses_vieneu_fixture_cache_and_measured_duration(self):
        audio = self.root / 'cache' / 'fixture.wav'
        audio.parent.mkdir()
        self.wav(audio, 1.25)
        calls = []
        with patch('backend.narration.synthesize', return_value=(audio, {
                'duration': 1.25, 'sha256': 'fixture', 'voice': 'Hải Đăng'})) as tts:
            session = self.session()
            result = session.tool({'_name': 'request_tts', 'text': 'Xin chào', 'voice': 'Hải Đăng'})
        tts.assert_called_once()
        self.assertEqual(result['duration'], 1.25)
        self.assertEqual(result['voice'], 'Hải Đăng')
        self.assertTrue((session.root / result['audio_path']).is_file())
        self.assertEqual(result['mouth_fps'], 30)
        self.assertEqual(len(result['mouth_states']), 38)
        self.assertEqual(set(result['mouth_states']), {'0'})

    def test_agent_selects_only_installed_renderer(self):
        session = self.session()
        self.assertEqual(session.tool({'_name': 'select_renderer', 'renderer': 'three-js'}),
                         {'renderer': 'three-js'})
        self.assertEqual(session.renderer, 'three-js')
        with self.assertRaisesRegex(ValueError, 'không được hỗ trợ'):
            session.tool({'_name': 'select_renderer', 'renderer': 'unknown'})

    def test_publish_each_phase_writes_preview_and_progress_event(self):
        events = []
        session = self.session(lambda *event: events.append(event))
        html = session.root / 'scene.html'
        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text('<script>window.renderAt=function(time){ return time; };</script>', encoding='utf-8')
        first = session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Một',
                              'html_path': 'scene.html', 'duration': 2})
        second = session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'two', 'name': 'Hai',
                               'html_path': 'scene.html', 'duration': 1.5})
        snapshot = json.loads((session.output_root / 'preview.json').read_text())
        self.assertEqual([p['id'] for p in snapshot['phases']], ['one', 'two'])
        self.assertEqual(snapshot['duration'], 3.5)
        self.assertEqual(first['preview_url'], '/api/previews/' + 'a' * 32 + '/phase_1.html')
        self.assertEqual(second['preview_url'], '/api/previews/' + 'a' * 32 + '/phase_2.html')
        self.assertEqual([event[0] for event in events], ['phases', 'phases'])

    def test_republishing_phase_id_replaces_preview_in_place(self):
        session = self.session()
        html = session.root / 'scene.html'
        html.write_text('<script>window.renderAt=function(time){};</script>', encoding='utf-8')
        session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Cũ',
                      'html_path': 'scene.html', 'duration': 2})
        session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'two', 'name': 'Hai',
                      'html_path': 'scene.html', 'duration': 1.5})
        session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Mới',
                      'html_path': 'scene.html', 'duration': 2.2})
        snapshot = json.loads((session.output_root / 'preview.json').read_text())
        self.assertEqual([(row['id'], row['name'], row['duration']) for row in snapshot['phases']],
                         [('one', 'Mới', 2.2), ('two', 'Hai', 1.5)])

    def test_publish_keeps_phase_source_and_html_edit_keeps_audio(self):
        session = self.session()
        (session.root / 'scene.html').write_text('<script>window.renderAt=function(t){};</script>', encoding='utf-8')
        (session.root / 'phase_1.tsx').write_text('const accent = "#ff9a3c";', encoding='utf-8')
        audio = {'src': 'assets/audio/phase_1.wav', 'url': '/x.wav', 'duration': 1.0, 'sha256': 'f' * 64}
        session.phases['one'] = {'id': 'one', 'name': 'Một', 'duration': 2, 'url': '/old', 'audio': audio}
        session.phase_order = ['one']; session.edit_mode = 'html'
        session.tool({'_name': 'publish_phase', 'phase_id': 'one', 'name': 'Một', 'html_path': 'scene.html',
                      'source_path': 'phase_1.tsx', 'duration': 2})
        row = session.phases['one']
        self.assertEqual(row['audio'], audio)
        self.assertEqual(row['source'], 'sources/phase_1.tsx')
        self.assertIn('#ff9a3c', (session.output_root / row['source']).read_text(encoding='utf-8'))
        with self.assertRaisesRegex(ValueError, 'source_path'):
            session.tool({'_name': 'publish_phase', 'phase_id': 'one', 'name': 'Một', 'html_path': 'scene.html',
                          'source_path': 'scene.wav', 'duration': 2})

    def test_publish_script_returns_ui_compatible_result_before_finish(self):
        published = []
        session = self.session()
        session.script_publish = lambda script, path: published.append(script) or {
            'title': script['title'], 'phases': len(script['phases'])}
        script = {'title': 'Bầu trời', 'phases': [{'id': 'phase1', 'duration': 2,
                                                   'narration': 'Ánh sáng đi qua khí quyển.'}]}
        path = session.root / 'kich_ban.json'
        path.write_text(json.dumps(script), encoding='utf-8')
        result = session.tool({'_name': 'publish_script', 'script_path': 'kich_ban.json'})
        self.assertEqual(result, {'accepted': True, 'title': 'Bầu trời', 'phases': 1})
        self.assertEqual(published[0]['phases'][0]['id'], 'phase1')

    def test_publish_phase_bundles_relative_css_and_rewrites_preview_base(self):
        session = self.session()
        html = session.root / 'phase' / 'index.html'
        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text('<html><head><link rel="stylesheet" href="common.css"></head>'
                        '<body><div class="art"></div><script>window.renderAt=function(t){};</script></body></html>',
                        encoding='utf-8')
        (html.parent / 'common.css').write_text('.art { color: red; }', encoding='utf-8')
        session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Một',
                      'html_path': 'phase/index.html', 'duration': 2})
        published = (session.output_root / 'phase_1.html').read_text(encoding='utf-8')
        self.assertIn('assets/agent/phase_1/', published)
        self.assertEqual((session.output_root / 'assets/agent/phase_1/common.css').read_text(),
                         '.art { color: red; }')

    def test_snapshot_exports_frontend_source_signature_and_agent_token_usage(self):
        session = self.session()
        session.metrics.write_text(json.dumps({'provider': 'codex-cli', 'usage': {
            'input_tokens': 100, 'cached_input_tokens': 40, 'output_tokens': 20}}), encoding='utf-8')
        session.write_snapshot(complete=False)
        snapshot = json.loads((session.output_root / 'preview.json').read_text(encoding='utf-8'))
        self.assertEqual(json.loads(snapshot['sourceSignature']), {
            'projectId': 'p', 'scriptId': None, 'categoryId': 'all_styles', 'styleId': 'character-cartoon'})
        self.assertEqual(snapshot['tokenUsage']['agent_first']['fresh_input_tokens'], 60)

    def test_agent_audio_is_normalized_to_published_phase_asset(self):
        output = self.root / 'published'
        audio = output / 'assets' / 'audio' / 'phase_1.wav'
        audio.parent.mkdir(parents=True)
        self.wav(audio, 1.25)
        script = {'phases': [{'id': 'one', 'duration': 1.25,
                              'audio': 'audio/original-agent-path.wav'}]}
        normalize_agent_audio(script, output)
        self.assertEqual(script['phases'][0]['audio']['src'], 'assets/audio/phase_1.wav')
        self.assertAlmostEqual(script['phases'][0]['audio']['duration'], 1.25)

    def test_agent_artifact_is_accepted_by_preview_edit_and_export_file_contracts(self):
        session = self.session()
        html = session.root / 'scene.html'
        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text('<html><script>var D=2;window.renderAt=function(time){};</script></html>', encoding='utf-8')
        session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Một',
                      'html_path': 'scene.html', 'duration': 2})
        script = screenplay()
        script['phases'][0]['duration'] = 2
        script_path = session.root / 'kich_ban.json'
        script_path.write_text(json.dumps(script), encoding='utf-8')
        self.assertTrue(session.tool({'_name': 'finish_video', 'script_path': 'kich_ban.json'})['accepted'])
        snapshot = session.snapshot()
        self.assertTrue(snapshot['complete'])
        self.assertEqual(snapshot['renderer'], 'motion-canvas')
        self.assertTrue((session.output_root / 'phase_1.html').is_file())
        from render_hyperframes import collect_scenes
        scenes = collect_scenes([session.output_root / 'phase_1.html'])
        self.assertEqual(len(scenes), 1)
        self.assertEqual(scenes[0].duration, 2)

    def test_publish_rejects_agent_html_without_render_at(self):
        session = self.session()
        html = session.root / 'invalid.html'
        html.write_text('<html><body>fixture</body></html>', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'renderAt'):
            session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Một',
                          'html_path': 'invalid.html', 'duration': 2})

    def test_wrong_native_size_is_rejected_before_publication(self):
        session = self.session()
        html = session.root / 'scene.html'
        html.write_text('<canvas id="scene" width="640" height="360"></canvas>'
                        '<script>window.renderAt=t=>t</script>')
        with self.assertRaisesRegex(ValueError, '1920'):
            session.publish_phase(dict(phase_id='one', name='Cảnh', duration=2, html_path=html.name))
        self.assertFalse((session.output_root / 'preview.json').exists())

    def test_publish_rejects_missing_local_asset_path_for_every_style(self):
        session = self.session()
        html = session.root / 'invalid-asset.html'
        html.write_text('<img src="missing.png"><script>window.renderAt=function(t){};</script>', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Không tìm thấy asset'):
            session.tool({'_name': 'publish_phase', 'audio_path': 'voice.wav', 'phase_id': 'one', 'name': 'Một',
                          'html_path': 'invalid-asset.html', 'duration': 2})

    def test_script_checkpoint_is_used_only_when_telemetry_has_a_later_remainder(self):
        session = self.session()
        session.script_publish = lambda script, path: {'title': script['title'], 'phases': 1}
        script = {'title': 'Bầu trời', 'phases': [{'id': 'one', 'duration': 2}]}
        path = session.root / 'kich_ban.json'
        path.write_text(json.dumps(script), encoding='utf-8')
        session.metrics.write_text(json.dumps({'provider': 'codex-cli', 'usage': {
            'input_tokens': 100, 'cached_input_tokens': 40, 'output_tokens': 20}}), encoding='utf-8')
        session.tool({'_name': 'publish_script', 'script_path': 'kich_ban.json'})
        session.metrics.write_text(json.dumps({'provider': 'codex-cli', 'usage': {
            'input_tokens': 150, 'cached_input_tokens': 60, 'output_tokens': 30}}), encoding='utf-8')
        session.write_snapshot(complete=False)
        usage = json.loads((session.output_root / 'preview.json').read_text())['tokenUsage']
        self.assertEqual(usage['script']['total_tokens'], 120)
        self.assertEqual(usage['agent_first']['total_tokens'], 60)

    def test_shared_workspace_assets_and_nested_css_survive_export(self):
        session = self.session()
        (session.root / 'phases').mkdir()
        (session.root / 'assets').mkdir()
        html = session.root / 'phases' / 'content.html'
        html.write_text('<head><link rel="stylesheet" href="scene.css"></head>'
                        '<script>window.renderAt=t=>t;</script>', encoding='utf-8')
        css = html.with_name('scene.css')
        css.write_text('body{background:url("../assets/sky%20blue.png?rev=1")}')
        args = dict(phase_id='a', name='Một', duration=2, html_path='phases/content.html', audio_path='voice.wav')
        with self.assertRaisesRegex(ValueError, 'asset'):
            session.publish_phase(args)
        (session.root / 'assets/sky blue.png').write_bytes(b'asset')
        session.publish_phase(args)
        page = (session.output_root / 'phase_1.html').read_text()
        self.assertIn('assets/agent/phase_1/phases/', page)
        self.assertNotIn('scale(', page)
        self.assertEqual((session.output_root / 'assets/agent/phase_1/assets/sky blue.png').read_bytes(), b'asset')

    def test_script_image_must_exist_relative_to_phase_html(self):
        session = self.session()
        (session.root / 'maps').mkdir()
        (session.root / 'maps/base.png').write_bytes(b'map')
        html = session.root / 'phase_1.html'
        page = "<head></head><script>const map=new Image();map.src='%s';window.renderAt=t=>t;</script>"
        args = dict(phase_id='a', name='Một', duration=2, html_path='phase_1.html', audio_path='voice.wav')
        html.write_text(page % 'assets/base.png', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, "Dùng 'maps/base.png'"):
            session.publish_phase(args)
        html.write_text(page % 'maps/base.png', encoding='utf-8')
        session.publish_phase(args)
        self.assertEqual((session.output_root / 'assets/agent/phase_1/maps/base.png').read_bytes(), b'map')
        # Only part of a path: resolved at runtime, so it cannot be judged here.
        html.write_text(page % "assets/'+'x/base.png", encoding='utf-8')
        session.publish_phase(args)

    def test_phase_cannot_outlast_its_narration(self):
        session = self.session()
        (session.root / 'scene.html').write_text('<script>window.renderAt=t=>t;</script>', encoding='utf-8')
        args = dict(phase_id='one', name='Một', html_path='scene.html', audio_path='voice.wav')
        with self.assertRaisesRegex(ValueError, 'thuyết minh chỉ 1.25s'):
            session.publish_phase(dict(args, duration=6))  # voice 1.25 s: 4.75 s of silence
        session.publish_phase(dict(args, duration=2.25))
        # An HTML-only edit keeps the published voice and is held to the same limit.
        session.edit_mode = 'html'
        del args['audio_path']
        with self.assertRaisesRegex(ValueError, 'Đặt duration'):
            session.publish_phase(dict(args, duration=3))
        session.publish_phase(dict(args, duration=1.5))

    def test_render_frames_validates_page_and_times(self):
        session = self.session()
        (session.root / 'phase_1.html').write_text('<script>window.renderAt=t=>t;</script>', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'html_path'):
            session.tool({'_name': 'render_frames', 'html_path': 'voice.wav', 'times': [1]})
        with self.assertRaisesRegex(ValueError, 'times'):
            session.tool({'_name': 'render_frames', 'html_path': 'phase_1.html', 'times': []})
        with self.assertRaisesRegex(ValueError, 'workspace'):
            session.tool({'_name': 'render_frames', 'html_path': '../x.html', 'times': [1]})

    def test_invalid_audio_does_not_replace_published_phase(self):
        session = self.session()
        html = session.root / 'one.html'
        html.write_text('<script>window.renderAt=t=>t;</script>')
        args = dict(phase_id='one', name='Một', duration=2, html_path=html.name, audio_path='voice.wav')
        self.wav(session.root / 'voice.wav')
        self.register_tts(session, session.root / 'voice.wav')
        session.publish_phase(args)
        saved = session.output_root / 'assets/audio/phase_1.wav'
        prior = saved.read_bytes()
        self.wav(session.root / 'voice.wav', 3)
        self.register_tts(session, session.root / 'voice.wav')
        with self.assertRaisesRegex(ValueError, 'Audio'):
            session.publish_phase(args)
        self.assertEqual(saved.read_bytes(), prior)
        script = {'phases': [{'id': 'one'}]}
        snapshot = json.loads((session.output_root / 'preview.json').read_text())
        normalize_agent_audio(script, session.output_root, snapshot)
        self.assertEqual(script['phases'][0]['audio']['duration'], 1.25)
        snapshot['phases'][0]['audio']['sha256'] = 'stale'
        with self.assertRaisesRegex(ValueError, 'Audio'):
            normalize_agent_audio(script, session.output_root, snapshot)

    def test_checkpoint_partitions_are_absolute_and_invalid_deltas_stay_unallocated(self):
        session = self.session()
        def counts(n):
            return {'input_tokens': n, 'cached_input_tokens': n // 2, 'output_tokens': 10}
        session.update_usage(counts(100))
        path = session.root / 'script.json'
        path.write_text(json.dumps({'phases': [{'id': 'one'}, {'id': 'two'}]}))
        script = {'_name': 'publish_script', 'script_path': path.name}
        session.tool(script)
        (session.root / 'one.html').write_text('<script>window.renderAt=t=>t;</script>')
        args = self.voiced(session, dict(phase_id='one', name='Một', duration=2, html_path='one.html'))
        session.update_usage(counts(160))
        session.publish_phase(args)
        session.update_usage(counts(180))
        session.tool(script)
        session.publish_phase(args)
        session.update_usage(counts(220))
        session.publish_phase(dict(args, phase_id='two'))
        session.update_usage(counts(250))
        rows = session.pipeline_usage()
        self.assertEqual(rows['script']['total_tokens'], 110)
        self.assertEqual(rows['animation']['phases']['one']['total_tokens'], 60)
        self.assertEqual(rows['animation']['phases']['two']['total_tokens'], 60)
        self.assertEqual(rows['agent_first']['total_tokens'], 30)
        self.assertEqual(sum(row['total_tokens'] for row in rows.values()), 260)
        self.assertEqual(sum(row['requests'] for row in rows.values()), 1)
        session.usage['cached_input_tokens'] = 49
        self.assertEqual(set(session.pipeline_usage()), {'agent_first'})

    def test_render_at_contract_matches_both_installed_renderer_runtimes(self):
        motion = Path('skills/render-engine/motion-canvas/runtime/adapter.js').read_text(encoding='utf-8')
        three = Path('skills/render-engine/three-js/runtime.js').read_text(encoding='utf-8')
        self.assertIn('window.renderAt =', motion)
        self.assertIn('window.renderAt =', three)
        self.assertIn('renderAt(time)', Path('render_hyperframes.py').read_text(encoding='utf-8'))

    def test_timeout_interrupts_turn_and_token_budget_stops_turn(self):
        session = self.session()
        session.thread_id = 'thread-1'
        session.call = Mock(return_value={'turn': {'id': 'turn-1'}})
        session.send = Mock()
        with patch('backend.agent.video_session.cli.timeout', return_value=.001):
            with self.assertRaisesRegex(ValueError, 'quá thời gian'):
                session.run('fixture')
        self.assertTrue(any(call.args[0].get('method') == 'turn/interrupt' for call in session.send.call_args_list))

        session = self.session()
        session.thread_id = 'thread-1'
        session.call = Mock(return_value={'turn': {'id': 'turn-1'}})
        session.budget_exceeded.set()
        with patch('backend.agent.video_session.cli.timeout', return_value=1):
            with self.assertRaisesRegex(ValueError, 'vượt ngân sách'):
                session.run('fixture')

    def test_four_styles_keep_agent_review_separate_from_original_character_artwork(self):
        from render_style import load_render_style
        from backend.models import load_style_config
        from backend.video_project import character_references
        templates = self.root / 'templates'
        library = templates / 'character_kits'
        folder = library / ('a' * 32) / 'kit'
        folder.mkdir(parents=True)
        (folder / 'source.png').write_bytes(b'original')
        (library / 'index.json').write_text(json.dumps({'characters': [{'id': 'a' * 32, 'name': 'xeko'}]}))
        styles = load_style_config()['styles']
        self.assertGreaterEqual(len(styles), 4)
        for style in styles:
            context = load_render_style(style['id'])
            workspace = self.root / style['id']
            references = character_references(templates, context, 'Bầu trời', workspace)
            if style['id'] == 'character-cartoon':
                self.assertEqual((workspace / references[0]['file']).read_bytes(), b'original')
                self.assertNotEqual(references[0]['file'], context['style_reference']['file'])
            html = self.root / 'workspace' / 'plain.html'
            session = self.session()
            session.job_config['styleId'] = style['id']
            html.write_text('<script>window.renderAt=t=>t</script>')
            session.publish_phase(self.voiced(session, dict(phase_id='one', name='Cảnh', duration=2, html_path=html.name)))
            self.assertIn('one', session.phases)

    def test_resume_keeps_agent_workspace_and_manifest(self):
        scripts = JobStore(self.root, kind='scripts')
        graphics = JobStore(self.root, kind='graphics')
        exports = JobManager(self.root / 'exports')
        manager = VideoProjectManager(self.root, scripts, graphics, exports)
        for obj in (manager, scripts, graphics, exports):
            self.addCleanup(obj.close)
        manager.directory('b' * 32).mkdir(parents=True, exist_ok=True)
        manager.write_agent_manifest('b' * 32, thread='thread-1', stage='phases', previews=['p1'])
        manifest = json.loads((manager.directory('b' * 32) / 'agent_manifest.json').read_text())
        self.assertEqual(manifest['thread'], 'thread-1')
        self.assertEqual(manifest['previews'], ['p1'])

    def test_agent_first_publishes_script_snapshot_and_playlist(self):
        scripts = JobStore(self.root, kind='scripts')
        graphics = JobStore(self.root, kind='graphics')
        exports = JobManager(self.root / 'exports')
        manager = VideoProjectManager(self.root, scripts, graphics, exports)
        for obj in (manager, scripts, graphics, exports):
            self.addCleanup(obj.close)
        manager.directory('d' * 32).mkdir(parents=True, exist_ok=True)
        manager.write('d' * 32, {'id': 'd' * 32, 'projectId': 'p', 'status': 'queued',
                                 'stage': 'queued', 'error': None})
        request = VideoRequest(projectId='p', content='Chủ đề', categoryId='all_styles', styleId='character-cartoon')
        script_path = self.root / 'agent-script.json'
        script_path.write_text(json.dumps(screenplay()), encoding='utf-8')
        snapshot = {'id': 'c' * 32, 'complete': True, 'phases': [
            {'id': phase['id'], 'duration': phase['duration'], 'url': '/phase_1.html'} for phase in screenplay()['phases']]}
        fake = Mock()
        fake.thread_id = 'thread-fixture'
        fake.return_value.thread_id = 'thread-fixture'
        fake.return_value.__enter__ = Mock(return_value=fake.return_value)
        with patch('backend.agent.session.ProjectAgentSession', return_value=fake.return_value) as session_cls, \
             patch.object(fake.return_value, 'start'), patch.object(fake.return_value, 'close'), \
             patch.object(fake.return_value, 'run', return_value=(script_path, snapshot)):
            def completed(prompt):
                output = session_cls.call_args.kwargs['output_root']
                (output / 'phase_1.html').write_text('<script>window.renderAt=t=>t</script>')
                return script_path, snapshot
            fake.return_value.run.side_effect = completed
            result = manager.run_agent_first('d' * 32, request, {'skill': 'fixture'})
            self.assertTrue((session_cls.call_args.kwargs['output_root'] / 'index.html').is_file())
        self.assertEqual(result[0]['status'], 'succeeded')
        session_cls.assert_called_once()


if __name__ == '__main__':
    unittest.main()
