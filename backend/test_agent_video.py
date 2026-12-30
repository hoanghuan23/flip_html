"""Unit fixtures for the Agent-first video contract.

These tests deliberately stop at files and state transitions.  They never start
Codex, VieNeu, Chrome, HyperFrames, or an HTTP AI provider.
"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave
import os

from backend.agent_video_session import AgentVideoSession
from backend.models import VideoRequest
from backend.scripts import ScriptJobManager, project_script
from backend.graphics import GraphicsJobManager
from backend.jobs import JobManager
from backend.videos import VideoJobManager
from backend.test_scripts import screenplay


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
        with patch('backend.agent_video_session.cli.effort', return_value='medium'):
            session.start_turn({'model': 'fixture-model'})
        self.assertEqual(session.thread_id, 'thread-1')
        params = session.call.call_args.args[1]
        self.assertEqual(params['dynamicTools'], session.__class__.__module__ and __import__(
            'backend.agent_video_session', fromlist=['TOOLS']).TOOLS)
        self.assertIn('one coherent context', params['developerInstructions'])
        self.assertIn('Do not return phase code as JSON', params['developerInstructions'])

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
        first = session.tool({'_name': 'publish_phase', 'phase_id': 'one', 'name': 'Một',
                              'html_path': 'scene.html', 'duration': 2})
        second = session.tool({'_name': 'publish_phase', 'phase_id': 'two', 'name': 'Hai',
                               'html_path': 'scene.html', 'duration': 3})
        snapshot = json.loads((session.output_root / 'preview.json').read_text())
        self.assertEqual([p['id'] for p in snapshot['phases']], ['one', 'two'])
        self.assertEqual(snapshot['duration'], 5)
        self.assertEqual(first['preview_url'], '/api/previews/' + 'a' * 32 + '/phase_1.html')
        self.assertEqual(second['preview_url'], '/api/previews/' + 'a' * 32 + '/phase_2.html')
        self.assertEqual([event[0] for event in events], ['phases', 'phases'])

    def test_agent_artifact_is_accepted_by_preview_edit_and_export_file_contracts(self):
        session = self.session()
        html = session.root / 'scene.html'
        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text('<html><script>var D=2;window.renderAt=function(time){};</script></html>', encoding='utf-8')
        session.tool({'_name': 'publish_phase', 'phase_id': 'one', 'name': 'Một',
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
            session.tool({'_name': 'publish_phase', 'phase_id': 'one', 'name': 'Một',
                          'html_path': 'invalid.html', 'duration': 2})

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
        with patch('backend.agent_video_session.cli.timeout', return_value=.001):
            with self.assertRaisesRegex(ValueError, 'quá thời gian'):
                session.run('fixture')
        self.assertTrue(any(call.args[0].get('method') == 'turn/interrupt' for call in session.send.call_args_list))

        session = self.session()
        session.thread_id = 'thread-1'
        session.call = Mock(return_value={'turn': {'id': 'turn-1'}})
        session.budget_exceeded.set()
        with patch('backend.agent_video_session.cli.timeout', return_value=1):
            with self.assertRaisesRegex(ValueError, 'vượt ngân sách'):
                session.run('fixture')

    def test_resume_keeps_agent_workspace_and_manifest(self):
        scripts = ScriptJobManager(self.root / 'scripts')
        graphics = GraphicsJobManager(self.root / 'graphics')
        exports = JobManager(self.root / 'exports')
        manager = VideoJobManager(self.root / 'videos', scripts, graphics, exports)
        for obj in (manager, scripts, graphics, exports):
            self.addCleanup(obj.close)
        manager.directory('b' * 32).mkdir(parents=True, exist_ok=True)
        manager.write_agent_manifest('b' * 32, thread='thread-1', stage='phases', previews=['p1'])
        manifest = json.loads((manager.directory('b' * 32) / 'agent_manifest.json').read_text())
        self.assertEqual(manifest['thread'], 'thread-1')
        self.assertEqual(manifest['previews'], ['p1'])

    def test_agent_first_does_not_call_legacy_script_or_graphics_creators(self):
        scripts = ScriptJobManager(self.root / 'scripts')
        graphics = GraphicsJobManager(self.root / 'graphics')
        exports = JobManager(self.root / 'exports')
        manager = VideoJobManager(self.root / 'videos', scripts, graphics, exports)
        for obj in (manager, scripts, graphics, exports):
            self.addCleanup(obj.close)
        manager.directory('d' * 32).mkdir(parents=True, exist_ok=True)
        manager.write('d' * 32, {'id': 'd' * 32, 'projectId': 'p', 'status': 'queued',
                                 'stage': 'queued', 'error': None})
        request = VideoRequest(projectId='p', content='Chủ đề', categoryId='all_styles', styleId='character-cartoon')
        script_path = self.root / 'agent-script.json'
        script_path.write_text(json.dumps(screenplay()), encoding='utf-8')
        snapshot = {'id': 'c' * 32, 'complete': True, 'phases': [], 'totalPhases': 0}
        fake = Mock()
        fake.thread_id = 'thread-fixture'
        fake.return_value.thread_id = 'thread-fixture'
        fake.return_value.__enter__ = Mock(return_value=fake.return_value)
        with patch('backend.agent_video_session.AgentVideoSession', return_value=fake.return_value) as session_cls, \
             patch.object(fake.return_value, 'start'), patch.object(fake.return_value, 'close'), \
             patch.object(fake.return_value, 'run', return_value=(script_path, snapshot)), \
             patch.object(scripts, 'create', side_effect=AssertionError('legacy script pipeline called')), \
             patch.object(graphics, 'create', side_effect=AssertionError('legacy graphics pipeline called')):
            result = manager.run_agent_first('d' * 32, request, {'skill': 'fixture'})
        self.assertEqual(result[0]['status'], 'succeeded')
        session_cls.assert_called_once()


if __name__ == '__main__':
    unittest.main()
