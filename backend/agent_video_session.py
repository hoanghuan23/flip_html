"""One autonomous Codex thread for an entire Agent-first video job."""
import hashlib
import json
from pathlib import Path
import shutil
import threading
import time

from . import codex_cli as cli


TOOLS = [
    {'type': 'function', 'name': 'request_tts',
     'description': 'Generate or reuse Vietnamese VieNeu narration and return its measured duration.',
     'inputSchema': {'type': 'object', 'properties': {
         'text': {'type': 'string'}, 'voice': {'type': 'string'}, 'phase_id': {'type': 'string'}},
         'required': ['text'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'report_progress',
     'description': 'Report autonomous Agent progress to VideoStudio.',
     'inputSchema': {'type': 'object', 'properties': {
         'stage': {'type': 'string'}, 'message': {'type': 'string'}, 'phase_id': {'type': 'string'}},
         'required': ['stage', 'message'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'select_renderer',
     'description': 'Select one renderer already installed by VideoStudio.',
     'inputSchema': {'type': 'object', 'properties': {'renderer': {'type': 'string'}},
                     'required': ['renderer'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'publish_phase',
     'description': 'Publish one validated HTML phase and optional narration audio for preview.',
     'inputSchema': {'type': 'object', 'properties': {
         'phase_id': {'type': 'string'}, 'name': {'type': 'string'},
         'html_path': {'type': 'string'}, 'audio_path': {'type': 'string'},
         'duration': {'type': 'number'}},
         'required': ['phase_id', 'name', 'html_path', 'duration'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'finish_video',
     'description': 'Submit the final screenplay and complete Agent artifact.',
     'inputSchema': {'type': 'object', 'properties': {
         'script_path': {'type': 'string'}, 'title': {'type': 'string'}},
         'required': ['script_path'], 'additionalProperties': False}},
]


class AgentVideoSession(cli.VideoAgentSession):
    """Keep one Codex thread alive while the Agent owns the production loop."""

    def __init__(self, brief, *, metrics, workspace_root, output_root, snapshot_id,
                 job_config, progress=None):
        super().__init__(brief, metrics=metrics, workspace_root=workspace_root)
        self.output_root = Path(output_root).resolve()
        self.snapshot_id = snapshot_id
        self.job_config = dict(job_config)
        self.progress = progress
        self.renderer = None
        self.phases = {}
        self.script_path = None
        self.title = 'Video của bạn'
        self.finished = threading.Event()
        self.tool_lock = threading.Lock()
        self.token_budget = cli.token_budget()
        self.budget_exceeded = threading.Event()

    def start_turn(self, settings):
        self.call('initialize', {'clientInfo': {'name': 'flip_html_agent_first', 'version': '1'},
                                 'capabilities': {'experimentalApi': True}})
        self.send({'method': 'initialized'})
        result = self.call('thread/start', {
            'cwd': str(self.root), 'model': settings['model'], 'sandbox': 'workspace-write',
            'approvalPolicy': 'never', 'ephemeral': True, 'dynamicTools': TOOLS,
            'config': {'memories': {'use_memories': False, 'generate_memories': False}},
            'baseInstructions': (
                'You are the sole autonomous Agent for this VideoStudio job. Use the workspace, shell, '
                'compiler, browser and installed renderers. Skills and golden references guide style, '
                'character identity and quality, but do not prescribe a production pipeline. Decide the '
                'number and order of phases. Write and edit source files directly, compile and inspect '
                'the actual output. Use request_tts for narration and publish_phase after each valid phase.'),
            'developerInstructions': (
                'Do not create separate AI tasks or ask the backend to plan the production sequence. '
                'Keep one coherent context for research, screenplay, assets, code, render, review and fixes. '
                'Do not return phase code as JSON. finish_video must point to a screenplay JSON file only '
                'because VideoStudio needs it for compatibility. Preserve valid artifacts and repair locally.')})
        self.thread_id = (result.get('thread') or {}).get('id')
        if not self.thread_id:
            raise cli.AppServerUnavailable('Codex không trả mã thread Agent-first.')

    def run(self, prompt):
        self.turn_done.clear()
        result = self.call('turn/start', {'threadId': self.thread_id, 'effort': cli.effort(),
                                          'input': [{'type': 'text', 'text': prompt}]})
        self.turn_id = (result.get('turn') or {}).get('id')
        deadline = time.monotonic() + cli.timeout()
        while not self.turn_done.wait(.1):
            if time.monotonic() >= deadline:
                self.send({'id': 'interrupt', 'method': 'turn/interrupt',
                           'params': {'threadId': self.thread_id, 'turnId': self.turn_id}})
                raise cli.CodexError('Codex Agent-first quá thời gian xử lý video.')
            if self.budget_exceeded.is_set():
                raise cli.CodexError('Codex Agent-first vượt ngân sách token.')
        if self.error:
            raise cli.CodexError(self.error)
        if not self.finished.is_set() or not self.script_path:
            raise cli.CodexError('Agent chưa gửi artifact hoàn chỉnh bằng finish_video.')
        return self.script_path, self.snapshot()

    def handle_event(self, event):
        method, params = event.get('method'), event.get('params') or {}
        if 'id' in event:
            if method is None:
                self.replies.put(event)
                return
            if method == 'item/tool/call' and params.get('threadId') == self.thread_id:
                threading.Thread(target=self._tool_call, args=(event,), daemon=True).start()
                return
            try:
                self.send({'id': event['id'], 'error': {'code': -32601, 'message': 'Unsupported Agent request'}})
            except (OSError, ValueError):
                pass
            return
        if not isinstance(params, dict) or params.get('threadId') != self.thread_id:
            return
        if method == 'thread/tokenUsage/updated':
            total = (params.get('tokenUsage') or {}).get('total')
            if isinstance(total, dict):
                self.update_usage({'inputTokens': total.get('inputTokens'),
                                   'cachedInputTokens': total.get('cachedInputTokens'),
                                   'outputTokens': total.get('outputTokens')})
                budget = cli.token_budget()
                if budget and self.usage and self.usage['input_tokens'] + self.usage['output_tokens'] > budget:
                    self.budget_exceeded.set()
                self.save_usage()
        elif method == 'turn/completed':
            turn = params.get('turn') or {}
            if turn.get('status') != 'completed':
                self.error = 'Codex Agent turn ' + str(turn.get('status', 'failed'))
            self.turn_done.set()

    def _tool_call(self, event):
        try:
            args = event['params'].get('arguments') or {}
            if isinstance(args, str):
                args = json.loads(args)
            args['_name'] = event['params'].get('tool')
            result = self.tool(args)
            response = {'success': True, 'contentItems': [{'type': 'inputText',
                       'text': json.dumps(result, ensure_ascii=False)}]}
        except Exception as error:
            response = {'success': False, 'errorMessage': str(error)[:2000]}
        try:
            self.send({'id': event['id'], 'result': response})
        except (OSError, ValueError):
            pass

    def safe_path(self, value):
        path = (self.root / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('Artifact phải nằm trong workspace Agent.')
        return path

    def tool(self, args):
        name = args.get('_name')
        if name == 'request_tts':
            from .narration import synthesize
            text = str(args.get('text', '')).strip()
            if not text:
                raise ValueError('Thiếu lời thoại.')
            audio, metadata = synthesize(text, self.output_root.parent.parent / 'audio_cache',
                                         voice=args.get('voice') or None)
            target = self.root / 'audio' / audio.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audio, target)
            return {'audio_path': str(target.relative_to(self.root)), 'duration': metadata['duration'],
                    'sha256': metadata['sha256'], 'voice': metadata['voice']}
        if name == 'report_progress':
            if self.progress:
                self.progress(args.get('stage', 'agent'), args.get('message', ''), args.get('phase_id'))
            return {'accepted': True}
        if name == 'select_renderer':
            from render_engines import ENGINE_NAMES
            renderer = args.get('renderer')
            if renderer not in ENGINE_NAMES:
                raise ValueError('Renderer không được hỗ trợ: ' + str(renderer))
            self.renderer = renderer
            return {'renderer': renderer}
        if name == 'publish_phase':
            return self.publish_phase(args)
        if name == 'finish_video':
            path = self.safe_path(args['script_path'])
            if not path.is_file():
                raise ValueError('Không tìm thấy screenplay do Agent gửi.')
            json.loads(path.read_text(encoding='utf-8'))
            self.script_path = path
            self.title = str(args.get('title') or self.title)[:160]
            self.finished.set()
            self.write_snapshot(complete=True)
            return {'accepted': True, 'snapshot_id': self.snapshot_id}
        raise ValueError('Tool Agent không hợp lệ.')

    def publish_phase(self, args):
        html = self.safe_path(args['html_path'])
        if not html.is_file() or html.suffix.lower() != '.html':
            raise ValueError('Phase phải là file HTML trong workspace.')
        if 'window.renderAt' not in html.read_text(encoding='utf-8'):
            raise ValueError('HTML phase phải expose window.renderAt(time) để preview và export.')
        duration = float(args['duration'])
        if duration <= 0 or duration > 120:
            raise ValueError('Duration phase không hợp lệ.')
        index = len(self.phases) + 1
        self.output_root.mkdir(parents=True, exist_ok=True)
        target = self.output_root / f'phase_{index}.html'
        shutil.copy2(html, target)
        audio_row = None
        if args.get('audio_path'):
            audio = self.safe_path(args['audio_path'])
            if not audio.is_file():
                raise ValueError('Không tìm thấy audio phase.')
            audio_dir = self.output_root / 'assets' / 'audio'
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_target = audio_dir / f'phase_{index}{audio.suffix.lower()}'
            shutil.copy2(audio, audio_target)
            from .narration import probe_audio
            actual = probe_audio(audio_target)
            source = audio_target.relative_to(self.output_root).as_posix()
            audio_row = {'src': source, 'url': f'/api/previews/{self.snapshot_id}/{source}',
                         'duration': actual, 'sha256': hashlib.sha256(audio_target.read_bytes()).hexdigest()}
        self.phases[str(args['phase_id'])] = {'id': str(args['phase_id']), 'name': str(args['name']),
            'duration': duration, 'url': f'/api/previews/{self.snapshot_id}/phase_{index}.html',
            **({'audio': audio_row} if audio_row else {})}
        self.write_snapshot(complete=False)
        if self.progress:
            self.progress('phases', f"Phase {index} đã publish preview", str(args['phase_id']))
        return {'accepted': True, 'phase_id': args['phase_id'], 'preview_url': self.phases[str(args['phase_id'])]['url']}

    def write_snapshot(self, *, complete):
        snapshot = {'id': self.snapshot_id, 'revision': str(time.time_ns()), **self.job_config,
                    'renderer': self.renderer or self.job_config.get('renderer', 'motion-canvas'),
                    'duration': sum(row['duration'] for row in self.phases.values()),
                    'width': 1920, 'height': 1080, 'complete': complete,
                    'totalPhases': len(self.phases), 'phases': list(self.phases.values())}
        self.output_root.mkdir(parents=True, exist_ok=True)
        (self.output_root / ('snapshot.json' if complete else 'preview.json')).write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')

    def snapshot(self):
        return json.loads((self.output_root / 'snapshot.json').read_text(encoding='utf-8'))

