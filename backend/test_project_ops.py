"""Small regression checks for stage-2 project operation contracts."""
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from .video_project import VideoProjectManager, ProjectBusy
from .job_store import JobStore
from .jobs import JobManager, now

from .agent.prompts import edit_phase_prompt, revise_script_prompt
from .agent.tools import TOOLS


class ProjectOperationContractTests(unittest.TestCase):
    def test_prompts_are_real_and_include_user_message(self):
        self.assertIn('rút ngắn', revise_script_prompt('rút ngắn'))
        self.assertIn('phase-3', edit_phase_prompt('chữ to hơn', current_phase_id='phase-3'))

    def test_reply_tool_is_registered(self):
        self.assertIn('reply_to_user', {tool['name'] for tool in TOOLS})


class ProjectOperationFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.scripts = JobStore(root / 'scripts', kind='scripts')
        self.graphics = JobStore(root / 'graphics', kind='graphics')
        self.exports = JobManager(root / 'exports')
        self.events = []
        self.manager = VideoProjectManager(root / 'videos', self.scripts, self.graphics, self.exports,
                                          event_sink=lambda project, event=None: self.events.append((project, event)))
        self.old_id = 'a' * 32
        output = root / 'graphics' / 'previews' / self.old_id
        output.mkdir(parents=True)
        phases = [{'id': 'one', 'name': 'Một', 'duration': 2, 'url': f'/api/previews/{self.old_id}/phase_1.html'},
                  {'id': 'two', 'name': 'Hai', 'duration': 3, 'url': f'/api/previews/{self.old_id}/phase_2.html'}]
        snapshot = {'id': self.old_id, 'projectId': 'p', 'scriptId': 'b'*32, 'styleId': 'character-cartoon',
                    'categoryId': 'all_styles', 'width': 1920, 'height': 1080, 'duration': 5, 'phases': phases}
        for name in ('preview.json', 'snapshot.json', 'kich_ban.json'):
            data = snapshot if name != 'kich_ban.json' else {'title': 'Old', 'phases': phases}
            (output / name).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        for i in (1, 2): (output / f'phase_{i}.html').write_text('<html><script>window.renderAt=t=>t</script></html>', encoding='utf-8')
        graphics = {'id': self.old_id, 'projectId': 'p', 'status': 'succeeded', 'result': snapshot}
        self.graphics.state.write(self.old_id, graphics)
        ws = root / 'workspace'; ws.mkdir()
        video_id = 'c' * 32
        self.manager.directory(video_id).mkdir(parents=True)
        self.manager.write(video_id, {'id': video_id, 'projectId': 'p', 'status': 'succeeded', 'stage': 'completed',
                                      'agentThreadId': 'thread-old', 'agentWorkspace': str(ws), 'graphicsJobId': self.old_id})
        self.base = self.manager.read(video_id)

    def tearDown(self):
        for obj in (self.manager, self.exports, self.graphics, self.scripts): obj.close()
        self.tmp.cleanup()

    def test_html_edit_reuses_thread_and_preserves_old_snapshot(self):
        class FakeSession:
            def __init__(self, brief, **kw):
                self.__dict__.update(kw); self.user_reply = None; self.last_agent_message = None; self.phases = {}; self.phase_order=[]
            def start(self, thread_id=None): self.started = thread_id; self.thread_id = thread_id
            def run_turn(self, prompt):
                self.phases['one'] = {**self.phases['one'], 'name': 'Đã sửa'}
                self.user_reply = {'text': 'Đã sửa phase 1', 'phaseIds': ['one']}
            def write_snapshot(self, complete=True):
                data = {'id': self.snapshot_id, 'projectId': 'p', 'phases': [self.phases[x] for x in self.phase_order], 'duration': 5, 'width': 1920, 'height': 1080}
                (Path(self.output_root) / 'snapshot.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            def snapshot(self): return json.loads((Path(self.output_root) / 'snapshot.json').read_text(encoding='utf-8'))
            def close(self): pass
            def edit_usage(self): return None
        with patch('backend.agent.session.ProjectAgentSession', FakeSession):
            op = self.manager.run_edit_op('p', 'html', 'chữ to hơn', {'currentPhaseId': 'one'})
            self.manager.executor.shutdown(wait=True)
            result = self.manager.get_op(op['id'])
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(result['phaseIds'], ['one'])
        self.assertEqual(self.manager.read(self.base['id'])['graphicsJobId'], result['snapshotId'])
        self.assertTrue(any(event and event.get('event') == 'edit_completed' for _, event in self.events))

    def test_republished_phase_with_same_metadata_creates_snapshot(self):
        """An HTML-only edit keeps URL, duration and audio, yet it must still publish a new version."""
        class FakeSession:
            def __init__(self, brief, **kw):
                self.__dict__.update(kw); self.user_reply = None; self.last_agent_message = None; self.phases = {}; self.phase_order=[]
            def start(self, thread_id=None): pass
            def run_turn(self, prompt):
                self.progress('phases', 'Phase 1 đã publish preview', 'one',
                              {'event': 'phase_published', 'phaseId': 'one'})
                self.user_reply = {'text': 'Đã đổi màu số liệu', 'phaseIds': ['one']}
            def write_snapshot(self, complete=True):
                data = {'id': self.snapshot_id, 'projectId': 'p', 'phases': [self.phases[x] for x in self.phase_order], 'duration': 5, 'width': 1920, 'height': 1080}
                (Path(self.output_root) / 'snapshot.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            def snapshot(self): return json.loads((Path(self.output_root) / 'snapshot.json').read_text(encoding='utf-8'))
            def close(self): pass
            def edit_usage(self): return None
        with patch('backend.agent.session.ProjectAgentSession', FakeSession):
            op = self.manager.run_edit_op('p', 'html', 'đổi màu số liệu')
            self.manager.executor.shutdown(wait=True)
            result = self.manager.get_op(op['id'])
        self.assertEqual(result['status'], 'succeeded')
        self.assertTrue(result['snapshotId'])
        self.assertEqual(self.manager.read(self.base['id'])['graphicsJobId'], result['snapshotId'])

    def test_busy_rejects_second_operation(self):
        op = self.manager.run_edit_op('p', 'html', 'đổi màu')
        with self.assertRaises(ProjectBusy): self.manager.run_edit_op('p', 'html', 'đổi cỡ')


if __name__ == '__main__':
    unittest.main()
