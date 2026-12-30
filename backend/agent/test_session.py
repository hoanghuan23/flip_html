import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from .session import ProjectAgentSession

class ProjectAgentSessionTests(unittest.TestCase):
    def test_resume_uses_thread_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ProjectAgentSession({}, workspace_root=Path(directory), output_root=Path(directory) / 'out', thread_id='thread-1')
            session.process = Mock()
            session.call = Mock(side_effect=lambda method, params: {'thread': {'id': 'thread-1'}} if method == 'thread/resume' else {})
            session.send = Mock()
            session.start_turn({'model': None})
            self.assertEqual(session.thread_id, 'thread-1')
            self.assertEqual([call.args[0] for call in session.call.call_args_list], ['initialize', 'thread/resume'])

    def test_new_thread_is_persistent_and_registers_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            session = ProjectAgentSession({}, workspace_root=Path(directory), output_root=Path(directory) / 'out')
            session.process = Mock()
            session.call = Mock(side_effect=lambda method, params: {'thread': {'id': 'thread-2'}} if method == 'thread/start' else {})
            session.send = Mock()
            session.start_turn({'model': None})
            params = session.call.call_args_list[1].args[1]
            self.assertFalse(params['ephemeral'])
            self.assertIn('publish_asset', [tool['name'] for tool in params['dynamicTools']])

if __name__ == '__main__':
    unittest.main()


class MojibakeGuardTests(unittest.TestCase):
    def test_detects_code_page_corruption_but_keeps_valid_vietnamese(self):
        from backend.agent.video_session import mojibake_text
        self.assertTrue(mojibake_text({'phases': [{'narration': 'Trong 5 n?m, Vi?t Nam t?ng th?m'}]}))
        self.assertTrue(mojibake_text(['Viá»‡t Nam']))
        self.assertIsNone(mojibake_text({'phases': [{'narration': 'Năm 2025, Việt Nam? Thật ấn tượng! Tăng 10%?'}]}))


class ResumedUsageTests(unittest.TestCase):
    def test_resumed_thread_total_is_not_added_twice(self):
        import tempfile, json
        from pathlib import Path
        from backend.codex_cli import AgentSession
        with tempfile.TemporaryDirectory() as folder:
            metrics = Path(folder) / 'codex_usage.json'
            first = AgentSession(metrics=metrics); first.thread_id = 't1'
            first.update_usage({'inputTokens': 100, 'cachedInputTokens': 0, 'outputTokens': 10}); first.save_usage()
            # Codex reports the thread's lifetime total again after thread/resume.
            second = AgentSession(metrics=metrics); second.thread_id = 't1'
            second.update_usage({'inputTokens': 160, 'cachedInputTokens': 0, 'outputTokens': 15}); second.save_usage()
            saved = json.loads(metrics.read_text(encoding='utf-8'))
            self.assertEqual(saved['usage']['input_tokens'], 160)
            # A different thread (for example a retry) still adds to the project total.
            third = AgentSession(metrics=metrics); third.thread_id = 't2'
            third.update_usage({'inputTokens': 40, 'cachedInputTokens': 0, 'outputTokens': 5}); third.save_usage()
            self.assertEqual(json.loads(metrics.read_text(encoding='utf-8'))['usage']['input_tokens'], 200)
