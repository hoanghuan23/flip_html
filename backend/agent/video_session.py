"""One autonomous Codex thread for an entire Agent-first video job."""
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import quote, unquote, urlsplit

from background_music import choose as choose_music
from token_usage import FIELDS, measured_usage
from .. import codex_cli as cli
from .tools import TOOLS, publish_asset


AUDIO_TYPES = {'.wav', '.mp3', '.ogg'}
TTS_FAILURE_RULE = ('Chỉ request_tts (VieNeu) được tạo thuyết minh. Không dùng nguồn giọng đọc khác '
                    '(plugin Sound, SAPI, edge-tts, gTTS, file tải về). Dừng job, không gọi finish_video và báo lỗi này.')
# A phase may outlast its narration by one short breath, never by a silent stretch.
VOICE_TAIL = 1.0
ASSET_TYPES = AUDIO_TYPES | {'.js', '.mjs', '.css', '.woff', '.woff2', '.ttf', '.otf',
                             '.png', '.jpeg', '.jpg', '.webp', '.gif'}



def add_usage(left, right):
    """Sum two per-stage token rows (either may be missing)."""
    if not left:
        return dict(right)
    total = measured_usage({k: left.get(k, 0) + right.get(k, 0) for k in FIELDS}) or dict(right)
    return dict(total, requests=left.get('requests', 0) + right.get('requests', 0),
                unknown_requests=left.get('unknown_requests', 0) + right.get('unknown_requests', 0))


SOURCE_TYPES = {'.tsx', '.ts', '.js', '.jsx', '.mjs', '.html', '.css'}
SOURCE_LIMIT = 300_000  # bytes of one phase source file kept with the snapshot


# "?" between letters or U+FFFD/Latin-1 sequences mean Vietnamese text was written with the wrong code page.
MOJIBAKE = re.compile(r'[^\W\d_]\?[a-z]|\ufffd|Ã[\x80-\xbf]|á»|áº')


def mojibake_text(value):
    """Return the first corrupted string in a screenplay, or None."""
    if isinstance(value, str):
        return value[:80] if MOJIBAKE.search(value) else None
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    for item in items:
        if found := mojibake_text(item):
            return found
    return None

# Whole string literals such as 'maps/base.png'; a literal joined with "+" is only part of a path.
SCRIPT_IMAGE = re.compile(r'''(?<!\+)(?<!\+ )(["'`])([^"'`\s<>{}$\\:?#]+\.(?:png|jpe?g|webp|gif))(?:[?#][^"'`\s]*)?\1(?!\s*\+)''', re.I)


class PhaseAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []
        self.script_images = []
        self.in_style = False
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        self.in_style = tag == 'style'
        self.in_script = tag == 'script' and 'json' not in (dict(attrs).get('type') or '')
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
        elif tag == 'script':
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            self.script_images.extend(match[2] for match in SCRIPT_IMAGE.finditer(data))
        if self.in_style:
            self.references.extend(asset_references(data, '.css'))


def asset_references(source, suffix):
    if suffix == '.css':
        css = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
        return [url.strip().strip('"\'') for url in re.findall(r'url\(([^)]+)\)', css, re.I)]
    parser = PhaseAssets()
    parser.feed(source)
    return parser.references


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
        self.user_reply = None
        self.last_agent_message = None

    def _usage_counts(self):
        if self.usage is not None:
            return measured_usage(self.usage)
        return cli.video_usage(self.metrics) if self.metrics else None

    def _notify_progress(self, stage, message, phase_id=None, *, event='progress', data=None):
        if not self.progress:
            return
        payload = {'event': event, **(data or {})}
        self.progress(stage, message, phase_id, payload)

    @staticmethod
    def _subtract_usage(total, part):
        return measured_usage({field: total[field] - part[field] for field in FIELDS})

    def edit_usage(self):
        """Tokens of this resumed turn only: thread total now minus the total before the turn."""
        total = self._usage_counts()
        if not total:
            return None
        before = measured_usage(self.prior_usage) if self.prior_usage else None
        delta = self._subtract_usage(total, before) if before else total
        return dict(delta or total, requests=1, unknown_requests=0)

    def pipeline_usage(self):
        """Partition one cumulative thread at observed publication boundaries only."""
        key = getattr(self, 'edit_usage_key', None)
        if key:
            # Edits keep the creation breakdown and add their own per-operation totals.
            usage = {k: v for k, v in (getattr(self, 'base_usage', None) or {}).items()}
            delta = self.edit_usage()
            if delta:
                usage[key] = add_usage(usage.get(key), delta)
            return usage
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
        files |= self._script_images(html, source)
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

    def _script_images(self, html, source):
        """Images loaded by inline JavaScript; a missing one is a 404 in preview and fails the MP4 export."""
        parser = PhaseAssets()
        parser.feed(source)
        found = set()
        for reference in parser.script_images:
            asset = html.parent / unquote(reference)
            if (asset.is_file() and not asset.is_symlink()
                    and asset.resolve().is_relative_to(self.root)):
                found.add(asset.resolve())
            elif '/' in reference:  # A bare file name may be joined with a folder at runtime.
                same_name = [Path(os.path.relpath(p, html.parent)).as_posix()
                             for p in sorted(self.root.rglob('*')) if p.is_file() and p.name == asset.name]
                hint = f' Dùng {same_name[0]!r}.' if same_name else ''
                raise ValueError(f'JavaScript của phase tải ảnh không tồn tại: {reference[:160]!r}. Đường dẫn phải '
                                 f'tương đối từ file HTML trong workspace, không phải path của publish_asset.{hint}')
        return found

    def start_turn(self, settings):
        from .prompts import SYSTEM_INSTRUCTIONS, DEVELOPER_INSTRUCTIONS
        self.call('initialize', {'clientInfo': {'name': 'flip_html_agent_first', 'version': '1'},
                                 'capabilities': {'experimentalApi': True}})
        self.send({'method': 'initialized'})
        result = self.call('thread/start', {
            'cwd': str(self.root), 'model': settings['model'], 'sandbox': 'workspace-write',
            'approvalPolicy': 'never', 'ephemeral': False, 'dynamicTools': TOOLS,
            'config': {'memories': {'use_memories': False, 'generate_memories': False}},
            'baseInstructions': SYSTEM_INSTRUCTIONS, 'developerInstructions': DEVELOPER_INSTRUCTIONS})
        self.thread_id = (result.get('thread') or {}).get('id')
        if not self.thread_id:
            raise cli.AppServerUnavailable('Codex kh\u00f4ng tr\u1ea3 m\u00e3 thread Agent-first.')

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
            reason = (self.last_agent_message or '').strip()
            raise cli.CodexError('Agent chưa gửi artifact hoàn chỉnh bằng finish_video.'
                                 + (f' Agent báo: {reason[:600]}' if reason else ''))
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
        item = params.get('item') if method == 'item/completed' else None
        if (method in ('item/agentMessage', 'item/agent_message')
                or (isinstance(item, dict) and item.get('type') == 'agentMessage')):
            item = item or params.get('item') or params.get('message') or {}
            text = item.get('text') if isinstance(item, dict) else None
            if text:
                self.last_agent_message = str(text)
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

    def audio_cache(self):
        """VieNeu WAV cache shared by every job; outside the agent's writable workspace."""
        return self.output_root.parent.parent / 'audio_cache'

    def _require_tts_audio(self, audio, phase_id):
        """Accept only narration produced by request_tts, identified by its cached sha256."""
        digest = hashlib.sha256(audio.read_bytes()).hexdigest()
        if ((self.phases.get(phase_id) or {}).get('audio') or {}).get('sha256') == digest:
            return  # Republishing the narration that is already live for this phase.
        cache = self.audio_cache()
        for meta in [cache / f'{audio.stem}.json', *sorted(cache.glob('*.json'))]:
            try:
                if json.loads(meta.read_text(encoding='utf-8')).get('sha256') == digest:
                    return
            except (OSError, ValueError, AttributeError):
                continue
        raise ValueError(f'audio_path không phải file do request_tts (VieNeu) tạo ra. {TTS_FAILURE_RULE}')

    def safe_path(self, value):
        path = (self.root / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('Artifact phải nằm trong workspace Agent.')
        return path

    def tool(self, args):
        name = args.get('_name')
        if name == 'reply_to_user':
            text = str(args.get('text') or '').strip()
            if not text:
                raise ValueError('Nội dung phản hồi không được để trống.')
            self.user_reply = {'text': text[:2000], 'phaseIds': [str(x) for x in (args.get('phase_ids') or [])]}
            return {'accepted': True}
        if name == 'request_tts':
            if getattr(self, 'edit_mode', None) == 'html':
                raise ValueError('Chế độ sửa HTML không đổi lời thoại')
            from ..narration import synthesize
            text = str(args.get('text', '')).strip()
            if not text:
                raise ValueError('Thiếu lời thoại: text rỗng. Đây là lỗi tham số, không phải lỗi VieNeu; '
                                 'đọc lại narration của phase rồi gọi request_tts lại, không dừng job.')
            try:
                audio, metadata = synthesize(text, self.audio_cache(), voice=args.get('voice') or None)
            except ValueError as error:
                # Without this the agent substitutes another speech source and the job looks healthy.
                raise ValueError(f'{error} {TTS_FAILURE_RULE}') from error
            target = self.root / 'audio' / audio.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audio, target)
            from ..mouth import MOUTH_FPS, audio_mouth_states
            return {'audio_path': str(target.relative_to(self.root)), 'duration': metadata['duration'],
                    'sha256': metadata['sha256'], 'voice': metadata['voice'],
                    'mouth_fps': MOUTH_FPS, 'mouth_states': audio_mouth_states(target)}
        if name == 'publish_asset':
            return publish_asset(self, args)
        if name == 'render_frames':
            return self.render_frames(args)
        from .map_tools import TOOL_NAMES as MAP_TOOLS
        if name in MAP_TOOLS:
            from .map_tools import MapTools
            return MapTools(self.root, self.output_root.parent.parent / 'map_cache').call(
                name, {k: v for k, v in args.items() if k != '_name'})
        if name == 'report_progress':
            self._notify_progress(args.get('stage', 'agent'), args.get('message', ''), args.get('phase_id'))
            return {'accepted': True}
        if name == 'select_renderer':
            from ..models import ENGINE_NAMES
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
            if broken := mojibake_text(script):
                raise ValueError(f'Screenplay bị hỏng mã hóa tiếng Việt ({broken!r}). Ghi lại file bằng UTF-8 '
                                 '(apply_patch hoặc Python encoding="utf-8"), không dùng PowerShell, rồi publish_script lại.')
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

    def _publish_source(self, value, index):
        """Keep the readable phase source beside the snapshot; compiled bundles hide design edits."""
        if not value:
            return None
        source = self.safe_path(value)
        if not source.is_file() or source.suffix.lower() not in SOURCE_TYPES:
            raise ValueError('source_path phải là file mã nguồn phase (.tsx, .ts, .js, .jsx, .html, .css) trong workspace.')
        if source.stat().st_size > SOURCE_LIMIT:
            raise ValueError('File mã nguồn phase quá lớn để lưu kèm snapshot.')
        target = self.output_root / 'sources' / f'phase_{index}{source.suffix.lower()}'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return target.relative_to(self.output_root).as_posix()

    def render_frames(self, args):
        html = self.safe_path(str(args.get('html_path', '')))
        if not html.is_file() or html.suffix.lower() not in ('.html', '.htm'):
            raise ValueError('html_path phải là file HTML trong workspace.')
        times = args.get('times')
        if (not isinstance(times, list) or not 1 <= len(times) <= 8
                or not all(isinstance(t, (int, float)) and math.isfinite(t) and 0 <= t <= 120 for t in times)):
            raise ValueError('times cần 1–8 mốc giây trong khoảng 0–120.')
        from .map_tools import chrome_path
        node = shutil.which('node')
        if not node:
            raise ValueError('Thiếu Node.js để chụp khung hình.')
        script = Path(__file__).resolve().parents[2] / 'scripts' / 'render_frames.mjs'
        request = self.root / '.render_frames.json'
        request.write_text(json.dumps({'root': str(self.root), 'html': html.relative_to(self.root).as_posix(),
                                       'times': times, 'output_dir': 'review', 'chrome': chrome_path()}),
                           encoding='utf-8')
        try:
            result = subprocess.run([node, str(script), str(request)], capture_output=True, text=True,
                                    encoding='utf-8', errors='replace', timeout=180)
        except subprocess.TimeoutExpired as error:
            raise ValueError('Chụp khung hình quá 3 phút: trang có thể bị treo trong renderAt.') from error
        finally:
            request.unlink(missing_ok=True)
        lines = result.stdout.strip().splitlines()
        if result.returncode or not lines:
            raise ValueError('Không chụp được khung hình: ' + (result.stderr or result.stdout)[-800:])
        report = json.loads(lines[-1])
        report['note'] = ('Mở từng PNG để xem. Sửa mọi mục trong problems trước khi publish_phase.'
                          if report['problems'] else 'Mở từng PNG để xem trước khi publish_phase.')
        return report

    def publish_phase(self, args):
        html = self.safe_path(args['html_path'])
        if not html.is_file() or html.suffix.lower() != '.html':
            raise ValueError('Phase phải là file HTML trong workspace.')
        source_html = html.read_text(encoding='utf-8')
        if not re.search(r"window\.renderAt\s*=(?!=)", source_html):
            raise ValueError('HTML phase phải expose window.renderAt(time) để preview và export.')
        from render_hyperframes import MetadataParser, inline_fonts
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
        if not args.get('audio_path') and not (self.phases.get(phase_id) or {}).get('audio'):
            # VideoStudio shows every published phase as finished; never show a silent draft.
            raise ValueError('Chỉ publish phase đã dựng xong: cần audio_path từ request_tts, nhân vật nói '
                             'phải mấp máy miệng theo mouth_states, và đồ họa/ảnh đã hoàn chỉnh.')
        audio_row = None
        if args.get('audio_path'):
            from ..narration import probe_audio
            audio = self.safe_path(args['audio_path'])
            if not audio.is_file() or audio.suffix.lower() not in AUDIO_TYPES:
                raise ValueError('Thiếu audio phase hoặc định dạng chưa hỗ trợ.')
            self._require_tts_audio(audio, phase_id)
            actual = probe_audio(audio)
            if actual > duration + .01:
                raise ValueError(f'Audio dài {actual:.3f}s vượt thời lượng phase {duration}s.')
        else:
            actual = self.phases[phase_id]['audio']['duration']
        if duration > actual + VOICE_TAIL + .01:
            raise ValueError(f'Phase dài {duration:g}s nhưng thuyết minh chỉ {actual:.2f}s: người xem sẽ chờ '
                             f'{duration - actual:.1f}s im lặng. Đặt duration trong khoảng {actual:.2f}–'
                             f'{actual + VOICE_TAIL:.2f}s, canh lại mốc animation theo lời đọc và renderAt '
                             'theo duration mới, rồi publish lại.')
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
            if destination.suffix.lower() == '.css':
                destination.write_text(inline_fonts(destination.read_text(encoding='utf-8'), destination.parent,
                                                    bundle, html=False), encoding='utf-8')
        base = quote((bundle / html.parent.relative_to(root)).relative_to(self.output_root).as_posix()) + '/'
        if re.search(r'<base\s', source_html, flags=re.IGNORECASE):
            published_html = re.sub(r'<base\s+[^>]*>', f'<base href="{base}">', source_html,
                                    count=1, flags=re.IGNORECASE)
        elif re.search(r'<head\b[^>]*>', source_html, flags=re.IGNORECASE):
            published_html = re.sub(r'(<head\b[^>]*>)', lambda match: match[0] + f'<base href="{base}">', source_html,
                                    count=1, flags=re.IGNORECASE)
        else:
            published_html = f'<base href="{base}">' + source_html
        # Preview/export iframes are sandboxed: fonts loaded by URL fail CORS there.
        published_html = inline_fonts(published_html, self.output_root, self.output_root)
        target.write_text(published_html, encoding='utf-8')
        if args.get('audio_path'):
            audio_dir = self.output_root / 'assets' / 'audio'
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_target = audio_dir / f'phase_{index}{audio.suffix.lower()}'
            shutil.copy2(audio, audio_target)
            source = audio_target.relative_to(self.output_root).as_posix()
            audio_row = {'src': source, 'url': f'/api/previews/{self.snapshot_id}/{source}',
                         'duration': actual, 'sha256': hashlib.sha256(audio_target.read_bytes()).hexdigest()}
        elif self.phases.get(phase_id, {}).get('audio') and getattr(self, 'edit_mode', None) == 'html':
            # An HTML-only edit never changes narration; keep the published audio if the call omits it.
            audio_row = self.phases[phase_id]['audio']
        source_row = self._publish_source(args.get('source_path'), index)
        self.phases[phase_id] = {'id': phase_id, 'name': str(args['name']),
            'duration': duration, 'url': f'/api/previews/{self.snapshot_id}/phase_{index}.html',
            **({'audio': audio_row} if audio_row else {}), **({'source': source_row} if source_row else {})}
        if self.script_usage and phase_id not in self.phase_usage:
            self.phase_usage[phase_id] = self._usage_counts()
        self.write_snapshot(complete=False)
        self._notify_progress('phases', f"Phase {index} đã publish preview", str(args['phase_id']),
                              event='phase_published', data={'phaseId': str(args['phase_id']), 'url': self.phases[phase_id]['url']})
        return {'accepted': True, 'phase_id': args['phase_id'], 'preview_url': self.phases[phase_id]['url']}

    def write_snapshot(self, *, complete):
        usage = self.pipeline_usage()
        try:
            previous = json.loads((self.output_root / 'preview.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            previous = {}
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
                    'music': choose_music(self.job_config.get('projectId') or self.snapshot_id),
                    **({'assets': previous['assets']} if isinstance(previous.get('assets'), list) else {}),
                    **({'tokenUsage': usage} if usage else {})}
        self.output_root.mkdir(parents=True, exist_ok=True)
        cli.write_json(self.output_root / ('snapshot.json' if complete else 'preview.json'), snapshot)

    def snapshot(self):
        return json.loads((self.output_root / 'snapshot.json').read_text(encoding='utf-8'))

