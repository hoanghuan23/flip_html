"""One autonomous Codex thread for an entire Agent-first video job."""
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
from urllib.parse import quote, unquote, urlsplit

from token_usage import FIELDS, measured_usage
from . import codex_cli as cli


AUDIO_TYPES = {'.wav', '.mp3', '.ogg'}
ASSET_TYPES = AUDIO_TYPES | {'.js', '.mjs', '.css', '.woff', '.woff2', '.ttf', '.otf',
                             '.png', '.jpeg', '.jpg', '.webp', '.gif'}


class PhaseAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        self.in_style = tag == 'style'
        for name, value in attrs:
            if not value:
                continue
            if name == 'src' or (name == 'href' and tag in ('link', 'image', 'use')):
                self.references.append(value)
            elif name == 'style':
                self.references.extend(asset_references(value, '.css'))

    def handle_endtag(self, tag):
        if tag == 'style':
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.references.extend(asset_references(data, '.css'))


def asset_references(source, suffix):
    if suffix == '.css':
        css = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
        return [url.strip().strip('"\'') for url in re.findall(r'url\(([^)]+)\)', css, re.I)]
    parser = PhaseAssets()
    parser.feed(source)
    return parser.references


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
     'description': 'Publish after reviewing actual rendered frames against the selected Skill and Golden Reference and fixing visual issues in this thread.',
     'inputSchema': {'type': 'object', 'properties': {
         'phase_id': {'type': 'string'}, 'name': {'type': 'string'},
         'html_path': {'type': 'string'}, 'audio_path': {'type': 'string'},
         'duration': {'type': 'number'}},
         'required': ['phase_id', 'name', 'html_path', 'duration'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'publish_script',
     'description': 'Publish the current screenplay to VideoStudio before continuing with later phases.',
     'inputSchema': {'type': 'object', 'properties': {'script_path': {'type': 'string'}},
                     'required': ['script_path'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'finish_video',
     'description': 'Submit the final screenplay and complete Agent artifact.',
     'inputSchema': {'type': 'object', 'properties': {
         'script_path': {'type': 'string'}, 'title': {'type': 'string'}},
         'required': ['script_path'], 'additionalProperties': False}},
]


class AgentVideoSession(cli.VideoAgentSession):
    """Keep one Codex thread alive while the Agent owns the production loop."""

    def __init__(self, brief, *, metrics, workspace_root, output_root, snapshot_id,
                 job_config, progress=None, script_publish=None):
        super().__init__(brief, metrics=metrics, workspace_root=workspace_root)
        self.output_root = Path(output_root).resolve()
        self.snapshot_id = snapshot_id
        self.job_config = dict(job_config)
        self.progress = progress
        self.script_publish = script_publish
        self.renderer = None
        self.phases = {}
        self.phase_order = []
        self.file_numbers = {}
        self.script_phase_ids = []
        self.script_path = None
        self.title = 'Video của bạn'
        self.finished = threading.Event()
        self.tool_lock = threading.Lock()
        self.token_budget = cli.token_budget()
        self.budget_exceeded = threading.Event()
        self.script_usage = None
        self.phase_usage = {}

    def _usage_counts(self):
        if self.usage is not None:
            return measured_usage(self.usage)
        return cli.video_usage(self.metrics) if self.metrics else None

    @staticmethod
    def _subtract_usage(total, part):
        return measured_usage({field: total[field] - part[field] for field in FIELDS})

    def pipeline_usage(self):
        """Partition one cumulative thread at observed publication boundaries only."""
        total = self._usage_counts()
        if not total:
            return {}
        remaining = total
        stages = {}
        previous = self.script_usage
        if previous:
            remaining = self._subtract_usage(total, previous)
            if remaining is not None:
                stages['script'] = dict(previous)
                phases = {}
                for phase_id, current in self.phase_usage.items():
                    if not current or not self._subtract_usage(total, current):
                        break
                    delta = self._subtract_usage(current, previous)
                    if not delta or not delta['total_tokens']:
                        break
                    phases[phase_id] = dict(delta, requests=0, unknown_requests=0, checkpoint=True)
                    previous = current
                if phases:
                    stages['animation'] = dict(self._subtract_usage(previous, self.script_usage), phases=phases)
                    remaining = self._subtract_usage(total, previous)
        if not stages or remaining['total_tokens']:
            stages['agent_first'] = dict(remaining or total)
        for row in stages.values():
            row.update(requests=0, unknown_requests=0, checkpoint='script' in stages)
        # One thread, regardless of how many checkpoints exist.
        next(iter(stages.values()))['requests'] = 1
        return stages

    def _phase_bundle(self, html, source):
        # Keep runtime imports beside the scene and shared assets such as ../assets/.
        files = {p for p in html.parent.rglob('*') if p.is_file() and not p.is_symlink()
                 and p.suffix.lower() in ASSET_TYPES and p.resolve().is_relative_to(self.root)
                 and not p.is_relative_to(self.root / 'style_reference')}
        pending = [(html, source)]
        checked = set()
        while pending:
            document, content = pending.pop()
            if document in checked:
                continue
            checked.add(document)
            for reference in asset_references(content, document.suffix.lower()):
                url = urlsplit(reference)
                if url.scheme == 'data' or reference.startswith('#'):
                    continue
                if not url.path or url.scheme or url.netloc or url.path.startswith('/'):
                    raise ValueError(f'Asset phải dùng đường dẫn tương đối: {reference[:160]}')
                asset = document.parent / unquote(url.path)
                if (not asset.is_file() or not asset.resolve().is_relative_to(self.root)
                        or asset.suffix.lower() not in ASSET_TYPES or asset.is_symlink()):
                    raise ValueError(f'Không tìm thấy asset cục bộ hợp lệ: {reference[:160]}')
                asset = asset.resolve()
                files.add(asset)
                if asset.suffix.lower() == '.css':
                    pending.append((asset, asset.read_text(encoding='utf-8')))
        return files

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
                'compiler, browser and installed renderers. Read the selected Skill, relevant references '
                'and render_config.json. Inspect the selected Golden Reference when available. It guides '
                'style and composition independently of original character artwork. Follow the Skill for '
                'identity and asset choices. The character_assets list identifies original kit artwork. '
                'Golden Reference previews are visual guides, never required scene sprites. Decide the '
                'number and order of phases. Write and edit source files directly, compile and inspect '
                'the actual output. Use request_tts for narration and publish_phase after each valid phase.'),
            'developerInstructions': (
                'Do not create separate AI tasks or ask the backend to plan the production sequence. '
                'Keep one coherent context for research, screenplay, assets, code, render, review and fixes. '
                'Call publish_script as soon as the screenplay has valid names, descriptions, narration and '
                'durations so VideoStudio can display it while you continue. Call it again after screenplay '
                'edits. Do not return phase code as JSON. finish_video must point to a screenplay JSON file only '
                'because VideoStudio needs it for compatibility. Preserve valid artifacts and repair locally. '
                'For every selected style, before each publish_phase, render the actual 1920x1080 phase, '
                'inspect representative frames yourself in this thread, and compare them to the brief, '
                'Skill and Golden Reference. Check visual quality, style fidelity, readability, framing, '
                'identity where relevant and loaded assets. Repair discrepancies and review again before '
                'publishing. Use portable relative URLs and implement deterministic window.renderAt(seconds).')})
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
        # The last telemetry event can arrive after finish_video.
        self.write_snapshot(complete=True)
        return self.script_path, self.snapshot()

    def handle_event(self, event):
        method, params = event.get('method'), event.get('params') or {}
        if 'id' in event:
            if method is None:
                self.replies.put(event)
                return
            if method == 'item/tool/call' and params.get('threadId') == self.thread_id:
                threading.Thread(target=self._call_serialized, args=(event,), daemon=True).start()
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

    def _call_serialized(self, event):
        with self.tool_lock:
            self._tool_call(event)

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
        if name == 'publish_script':
            path = self.safe_path(args['script_path'])
            if not path.is_file():
                raise ValueError('Không tìm thấy screenplay do Agent gửi.')
            script = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(script, dict) or not isinstance(script.get('phases'), list):
                raise ValueError('Screenplay Agent phải có danh sách phases.')
            ids = [str(phase.get('id', '')).strip() for phase in script['phases']]
            if not ids or any(not value for value in ids) or len(ids) != len(set(ids)):
                raise ValueError('Screenplay phải có phase ID không rỗng và không trùng nhau.')
            if not self.script_phase_ids and not self.phases and not self.prior_usage:
                counts = self._usage_counts()
                self.script_usage = counts if counts and counts['total_tokens'] else None
            if any(key not in ids for key in self.phases):
                raise ValueError('Kịch bản thiếu phase đã publish.')
            if self.script_publish:
                try:
                    result = self.script_publish(script, path)
                except Exception:
                    if not self.script_phase_ids:
                        self.script_usage = None
                    raise
            else:
                result = {'title': script.get('title'), 'phases': len(script['phases'])}
            self.script_phase_ids = ids
            self.phase_order = ids
            self.script_path = path
            return {'accepted': True, **result}
        if name == 'finish_video':
            path = self.safe_path(args['script_path'])
            if not path.is_file():
                raise ValueError('Không tìm thấy screenplay do Agent gửi.')
            script = json.loads(path.read_text(encoding='utf-8'))
            phases = script.get('phases') if isinstance(script, dict) else None
            ids = [str(phase.get('id', '')).strip() for phase in phases] if isinstance(phases, list) else []
            if not ids or any(not value for value in ids) or len(ids) != len(set(ids)):
                raise ValueError('Screenplay phải có phase ID không rỗng và không trùng nhau.')
            if self.script_publish and not self.script_phase_ids:
                raise ValueError('Cần publish_script trước khi hoàn tất video.')
            if self.script_phase_ids:
                if ids != self.script_phase_ids:
                    raise ValueError('Hãy publish lại kịch bản sau khi thay đổi danh sách phase.')
                missing = [phase_id for phase_id in ids if phase_id not in self.phases]
                if missing:
                    raise ValueError('Chưa publish đủ phase theo screenplay: ' + ', '.join(missing))
                self.script_phase_ids = ids
                self.phase_order = ids
            if not self.phases:
                raise ValueError('Chưa publish phase nào.')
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
        source_html = html.read_text(encoding='utf-8')
        if not re.search(r"window\.renderAt\s*=(?!=)", source_html):
            raise ValueError('HTML phase phải expose window.renderAt(time) để preview và export.')
        from render_hyperframes import MetadataParser
        size = MetadataParser(source_html).size
        if size and size != (1920, 1080):
            raise ValueError(f'Canvas phase {size[0]}×{size[1]} phải là 1920×1080.')
        duration = float(args['duration'])
        if not math.isfinite(duration) or duration <= 0 or duration > 120:
            raise ValueError('Duration phase không hợp lệ.')
        phase_id = str(args['phase_id']).strip()
        if not phase_id:
            raise ValueError('Thiếu phase ID.')
        if self.script_publish and not self.script_phase_ids:
            raise ValueError('Hãy gọi publish_script ngay khi hoàn thành kịch bản trước khi publish phase.')
        if self.script_phase_ids and phase_id not in self.script_phase_ids:
            raise ValueError(f'Phase ID {phase_id!r} không có trong screenplay đã publish.')
        files = self._phase_bundle(html, source_html)
        audio_row = None
        if args.get('audio_path'):
            from .narration import probe_audio
            audio = self.safe_path(args['audio_path'])
            if not audio.is_file() or audio.suffix.lower() not in AUDIO_TYPES:
                raise ValueError('Thiếu audio phase hoặc định dạng chưa hỗ trợ.')
            actual = probe_audio(audio)
            if actual > duration + .01:
                raise ValueError(f'Audio dài {actual:.3f}s vượt thời lượng phase {duration}s.')
        # File numbers stay stable even when the screenplay is reordered.
        index = self.file_numbers.setdefault(phase_id, len(self.file_numbers) + 1)
        if phase_id not in self.phase_order:
            self.phase_order.append(phase_id)
        self.output_root.mkdir(parents=True, exist_ok=True)
        target = self.output_root / f'phase_{index}.html'
        # Agent HTML commonly keeps CSS, JS and local assets beside index.html.
        # The preview API serves phase HTML at the snapshot root and serves
        # dependencies below /assets, so preserve the bundle and give the page
        # a relative base URL that also works for filesystem export.
        bundle = self.output_root / 'assets' / 'agent' / f'phase_{index}'
        bundle.mkdir(parents=True, exist_ok=True)
        root = Path(os.path.commonpath([html.parent, *files]))
        for source in files:
            destination = bundle / source.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        base = quote((bundle / html.parent.relative_to(root)).relative_to(self.output_root).as_posix()) + '/'
        if re.search(r'<base\s', source_html, flags=re.IGNORECASE):
            published_html = re.sub(r'<base\s+[^>]*>', f'<base href="{base}">', source_html,
                                    count=1, flags=re.IGNORECASE)
        elif re.search(r'<head\b[^>]*>', source_html, flags=re.IGNORECASE):
            published_html = re.sub(r'(<head\b[^>]*>)', lambda match: match[0] + f'<base href="{base}">', source_html,
                                    count=1, flags=re.IGNORECASE)
        else:
            published_html = f'<base href="{base}">' + source_html
        target.write_text(published_html, encoding='utf-8')
        if args.get('audio_path'):
            audio_dir = self.output_root / 'assets' / 'audio'
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_target = audio_dir / f'phase_{index}{audio.suffix.lower()}'
            shutil.copy2(audio, audio_target)
            source = audio_target.relative_to(self.output_root).as_posix()
            audio_row = {'src': source, 'url': f'/api/previews/{self.snapshot_id}/{source}',
                         'duration': actual, 'sha256': hashlib.sha256(audio_target.read_bytes()).hexdigest()}
        self.phases[phase_id] = {'id': phase_id, 'name': str(args['name']),
            'duration': duration, 'url': f'/api/previews/{self.snapshot_id}/phase_{index}.html',
            **({'audio': audio_row} if audio_row else {})}
        if self.script_usage and phase_id not in self.phase_usage:
            self.phase_usage[phase_id] = self._usage_counts()
        self.write_snapshot(complete=False)
        if self.progress:
            self.progress('phases', f"Phase {index} đã publish preview", str(args['phase_id']))
        return {'accepted': True, 'phase_id': args['phase_id'], 'preview_url': self.phases[phase_id]['url']}

    def write_snapshot(self, *, complete):
        usage = self.pipeline_usage()
        snapshot = {'id': self.snapshot_id, 'agentFirst': True, 'revision': str(time.time_ns()), **self.job_config,
                    'renderer': self.renderer or self.job_config.get('renderer', 'motion-canvas'),
                    'sourceSignature': json.dumps({key: self.job_config.get(key) for key in
                                                   ('projectId', 'scriptId', 'categoryId', 'styleId')},
                                                  ensure_ascii=False, separators=(',', ':')),
                    'duration': sum(self.phases[key]['duration'] for key in self.phase_order if key in self.phases),
                    'width': 1920, 'height': 1080, 'complete': complete,
                    'totalPhases': len(self.phase_order),
                    'phases': [self.phases[key] for key in self.phase_order if key in self.phases],
                    'styleRevision': self.job_config.get('styleRevision', 1),
                    'assetMode': self.job_config.get('assetMode', 'mixed'),
                    **({'tokenUsage': usage} if usage else {})}
        self.output_root.mkdir(parents=True, exist_ok=True)
        cli.write_json(self.output_root / ('snapshot.json' if complete else 'preview.json'), snapshot)

    def snapshot(self):
        return json.loads((self.output_root / 'snapshot.json').read_text(encoding='utf-8'))

