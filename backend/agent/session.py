"""One persistent Codex app-server thread per project."""
from pathlib import Path
import time
from .. import codex_cli as cli
from .video_session import AgentVideoSession
from .tools import TOOLS
from .prompts import SYSTEM_INSTRUCTIONS, DEVELOPER_INSTRUCTIONS

class ProjectAgentSession(AgentVideoSession):
    """AgentVideoSession with explicit thread resume and generic turns."""
    def __init__(self, brief, *, metrics=None, workspace_root=None, output_root=None,
                 snapshot_id='snapshot', job_config=None, progress=None, script_publish=None,
                 thread_id=None):
        super().__init__(brief, metrics=metrics, workspace_root=workspace_root,
                         output_root=output_root or workspace_root, snapshot_id=snapshot_id,
                         job_config=job_config or {}, progress=progress, script_publish=script_publish)
        self.resume_thread_id = thread_id
        self.research_browser = None

    def start_turn(self, settings):
        self.call('initialize', {'clientInfo': {'name': 'flip_html_project_agent', 'version': '1'},
                                 'capabilities': {'experimentalApi': True}})
        self.send({'method': 'initialized'})
        if self.resume_thread_id:
            result = self.call('thread/resume', {
                'threadId': self.resume_thread_id, 'cwd': str(self.root),
                'model': settings['model'], 'sandbox': 'workspace-write',
                'approvalPolicy': 'never', 'config': {'memories': {'use_memories': False, 'generate_memories': False}},
            })
        else:
            result = self.call('thread/start', {
                'cwd': str(self.root), 'model': settings['model'], 'sandbox': 'workspace-write',
                'approvalPolicy': 'never', 'ephemeral': False, 'dynamicTools': TOOLS,
                'config': {'memories': {'use_memories': False, 'generate_memories': False}},
                'baseInstructions': SYSTEM_INSTRUCTIONS, 'developerInstructions': DEVELOPER_INSTRUCTIONS})
        self.thread_id = ((result.get('thread') or {}).get('id') or self.resume_thread_id)
        if not self.thread_id:
            raise cli.AppServerUnavailable('Codex không trả mã thread của project.')
        if self.root is not None:
            (self.root / 'task_accounting').touch()
            self.dispatcher = __import__('threading').Thread(target=self.dispatch_tasks, name='codex-tasks', daemon=True)
            self.dispatcher.start()

    def start(self, thread_id=None):
        """Start app-server and create or resume exactly one thread."""
        if thread_id is not None:
            self.resume_thread_id = thread_id
        return super().start()

    def run_turn(self, prompt):
        """Run one turn on the persistent project thread."""
        self.turn_done.clear()
        result = self.call('turn/start', {'threadId': self.thread_id, 'effort': cli.effort(),
                                          'input': [{'type': 'text', 'text': prompt}]})
        self.turn_id = (result.get('turn') or {}).get('id')
        deadline = time.monotonic() + cli.timeout()
        while not self.turn_done.wait(.1):
            if time.monotonic() >= deadline:
                self.send({'id': 'interrupt', 'method': 'turn/interrupt',
                           'params': {'threadId': self.thread_id, 'turnId': self.turn_id}})
                raise cli.CodexError('Codex Agent quá thời gian xử lý.')
            if self.budget_exceeded.is_set():
                raise cli.CodexError('Codex Agent vượt ngân sách token.')
        if self.error:
            raise cli.CodexError(self.error)
        return result

    def tool(self, args):
        if args.get('_name') in {'research_search', 'research_read'}:
            from ..research_tools import ResearchBrowser
            if self.research_browser is None:
                self.research_browser = ResearchBrowser()
            return self.research_browser.call(args['_name'], {k: v for k, v in args.items() if k != '_name'})
        return super().tool(args)
