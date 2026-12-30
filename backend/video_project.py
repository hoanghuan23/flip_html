"""Project-oriented video manager backed by one persistent Codex thread."""
import hashlib
import json
import re
import shutil
import threading
import uuid
from pathlib import Path

from .codex_cli import enabled as codex_enabled
from .job_store import ACTIVE, JobStore
from .jobs import now
from .models import ExportConfig, ExportRequest, VideoRequest


def character_references(templates, context, content, workspace):
    """Expose only applicable original kit images, separately from the style preview."""
    from style_capabilities import capabilities
    rules = capabilities(context)
    if rules and rules.character_kit == 'none':
        return []
    from character_library import character_catalog, default_character_kits, kit_path, library_root, plain
    library = library_root(templates)
    defaults = set(default_character_kits(context).values())
    skill = plain(context.get('skill') or '')
    mentioned = {plain(key) for key in re.findall(r'@([\w-]+)', content)}
    assets = []
    for row in character_catalog(library):
        name = plain(row['name'])
        in_skill = name and re.search(rf'\b{re.escape(name)}\b', skill)
        if row['id'] not in defaults and name not in mentioned and not in_skill:
            continue
        source = kit_path(library, row['id']) / 'kit' / 'source.png'
        if source.is_file() and not source.is_symlink():
            relative = Path('character_assets') / row['id'] / 'source.png'
            (workspace / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, workspace / relative)
            assets.append({'name': row['name'], 'id': row['id'], 'file': relative.as_posix()})
    return assets


def normalize_agent_script(script):
    """Fill only the display fields required by the existing Studio schema."""
    for index, phase in enumerate(script.get('phases', []), 1):
        if not isinstance(phase.get('name'), str) or not phase['name'].strip():
            phase['name'] = f'Phase {phase.get("id", index)}'
        if not isinstance(phase.get('description'), str) or not phase['description'].strip():
            phase['description'] = phase.get('narration') or phase.get('voiceover') or phase['name']
    return script


def normalize_agent_audio(script, output, snapshot=None):
    """Point Agent screenplay audio at the published, measured phase assets."""
    from .narration import probe_audio
    audio_root = output / 'assets' / 'audio'
    published = {str(row['id']): row for row in snapshot['phases']} if snapshot else {}
    for index, phase in enumerate(script.get('phases', []), 1):
        if snapshot:
            row = published.get(str(phase['id']))
            if not row:
                raise ValueError(f"Thiếu phase đã publish: {phase['id']}")
            phase['duration'] = row['duration']
            audio = row.get('audio')
            if not audio:
                if phase.get('audio'):
                    raise ValueError(f"Phase {phase['id']} khai báo audio nhưng chưa publish tệp.")
                continue
            target = (output / audio['src']).resolve()
            if (not target.is_relative_to(audio_root.resolve()) or not target.is_file()
                    or hashlib.sha256(target.read_bytes()).hexdigest() != audio['sha256']
                    or abs(probe_audio(target) - audio['duration']) > .01
                    or audio['duration'] > row['duration'] + .01):
                raise ValueError(f"Audio không khớp phase {phase['id']}.")
            phase['audio'] = {key: audio[key] for key in ('src', 'duration', 'sha256')}
            continue
        target = next((path for path in (
            audio_root / f'phase_{index}.wav',
            audio_root / f'phase_{index}.mp3',
            audio_root / f'phase_{index}.ogg',
        ) if path.is_file()), None)
        if target is None:
            continue
        duration = probe_audio(target)
        phase['audio'] = {
            'src': target.relative_to(output).as_posix(),
            'duration': duration,
            'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        }
    return script


def retry_after_runtime_fix(directory, job, payload, context):
    """Match the saved request and style while allowing updated renderer code."""
    try:
        previous = json.loads((directory / 'render_config.json').read_text(encoding='utf-8'))
        request = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
        if request != payload or previous.get('runtime_revision') == context.get('runtime_revision'):
            return False
        if ({k: v for k, v in previous.items() if k != 'runtime_revision'} !=
                {k: v for k, v in context.items() if k != 'runtime_revision'}):
            return False
        identity = {'request': payload, 'style': previous}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return job.get('key') == key
    except (OSError, ValueError, TypeError, AttributeError):
        return False


class ProjectBusy(RuntimeError):
    """Raised by stage-2 operations when a project already has an active op."""

class VideoProjectManager(JobStore):
    """One video project: Codex creates it once, then edit ops resume the same thread.

    ``scripts`` and ``graphics`` are plain job stores: the agent publishes the
    screenplay and the preview snapshot into them so project state and the UI
    keep reading the same records.
    """

    def __init__(self, storage, scripts, graphics, exports, *, event_sink=None, templates=None):
        super().__init__(storage, kind='videos', label='video', event_sink=event_sink)
        self.scripts = scripts
        self.graphics = graphics
        self.exports = exports
        self.templates = templates or Path(__file__).resolve().parents[1] / 'skills' / 'templates'
        self.stop_event = threading.Event()
        self.agent_sessions = {}
        self.agent_sessions_lock = threading.Lock()
        from .state import job_state
        self.op_state = job_state(self.root.parent, 'project_ops')

    def agent_workspace(self, job_id):
        return self.directory(job_id) / 'agent_workspace'

    def write_agent_manifest(self, job_id, **changes):
        """Keep a small resume record beside the job without defining an AI output schema."""
        path = self.directory(job_id) / 'agent_manifest.json'
        try:
            current = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        except (OSError, ValueError):
            current = {}
        current.update(changes)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)

    def submit_job(self, job_id):
        self.executor.submit(self.run, job_id)

    def view(self, job_id):
        job = self.read(job_id)
        for field, manager, key in (
                ('scriptJobId', self.scripts, 'script'),
                ('graphicsJobId', self.graphics, 'graphics'),
                ('exportJobId', self.exports, 'export')):
            if job.get(field):
                try:
                    job[key] = manager.read(job[field])
                except FileNotFoundError:
                    pass
        return job

    def create(self, request: VideoRequest):
        payload = request.model_dump(exclude_none=True)
        from render_style import load_render_context
        context = load_render_context(request.styleId, request.categoryId)
        identity = {'request': payload, 'style': context}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng. Hãy thử lại.')
            if any(op.get('projectId') == request.projectId and op.get('status') in ACTIVE
                   for op in self.op_state.list()):
                raise ProjectBusy('Dự án đang có một thao tác khác chạy. Hãy chờ thao tác đó hoàn tất.')
            previous = []
            for job in self.state.list():
                if job['projectId'] == request.projectId and job['status'] in ACTIVE:
                    return job
                if job['status'] == 'failed' and (job.get('key') == key or
                        retry_after_runtime_fix(self.directory(job['id']), job, payload, context)):
                    previous.append(job)
            retry = max(previous, key=lambda row: row['updatedAt']) if previous else None
            job_id = retry['id'] if retry else uuid.uuid4().hex
            directory = self.root / job_id
            directory.mkdir(parents=True, exist_ok=True)
            (directory / 'render_config.json').write_text(json.dumps(context, ensure_ascii=False), encoding='utf-8')
            (directory / 'request.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            job = {**(retry or {}), 'id': job_id, 'projectId': request.projectId, 'key': key, 'request': payload,
                   'categoryId': request.categoryId, 'styleId': request.styleId,
                   'status': 'queued', 'stage': 'script', 'error': None,
                   'createdAt': retry['createdAt'] if retry else now(), 'updatedAt': now()}
            self.write(job_id, job)
            self.write_agent_manifest(job_id, version=1, projectId=request.projectId,
                                      styleId=request.styleId, categoryId=request.categoryId,
                                      status='queued', artifacts={}, previews=[])
            self.submit_job(job_id)
            return job

    def existing(self, job_id, field, manager):
        child_id = self.read(job_id).get(field)
        if child_id:
            try:
                return manager.read(child_id)
            except FileNotFoundError:
                pass
        return None

    def ensure_active(self, job_id):
        if self.stopping or self.read(job_id)['status'] == 'cancelled':
            raise RuntimeError('Đã dừng tạo video.')

    def wait_for(self, job_id, manager, child_id):
        while not self.stop_event.is_set():
            self.ensure_active(job_id)
            job = manager.read(child_id)
            if job['status'] not in ACTIVE:
                return job
            self.stop_event.wait(.25)
        raise RuntimeError('Máy chủ đã dừng. Bấm Tạo lại để tiếp tục video.')

    def close(self):
        self.stop_event.set()
        super().close()

    def require_project_available(self, project_id):
        """Guard used by stage-2 operations that must reject concurrent work."""
        with self.lock:
            if any(job.get('projectId') == project_id and job.get('status') in ('queued', 'running', 'awaiting_confirmation')
                   for job in self.state.list()) or any(job.get('projectId') == project_id and
                   job.get('status') in ('queued', 'running') for job in (self.op_state.list() if hasattr(self, 'op_state') else ())):
                raise ProjectBusy('Dự án đang có một thao tác khác chạy. Hãy chờ thao tác đó hoàn tất.')

    def cancel(self, job_id):
        with self.agent_sessions_lock:
            session = self.agent_sessions.get(job_id)
        if session is not None:
            session.close()
        with self.lock:
            job = self.read(job_id)
            if job['status'] in ACTIVE:
                super().cancel(job_id)
                for field, manager in (('graphicsJobId', self.graphics), ('exportJobId', self.exports)):
                    if job.get(field):
                        try:
                            manager.cancel(job[field])
                        except FileNotFoundError:
                            pass
            return self.view(job_id)

    def _latest_completed_video(self, project_id):
        rows = [j for j in self.state.list() if j.get('projectId') == project_id and j.get('status') == 'succeeded'
                and j.get('agentThreadId') and j.get('agentWorkspace') and j.get('graphicsJobId')]
        if not rows:
            raise ValueError('Dự án chưa có video Agent hoàn tất để sửa.')
        return max(rows, key=lambda j: (j.get('updatedAt', ''), j['id']))

    def run_edit_op(self, project_id, kind, message, context=None):
        with self.lock:
            self.require_project_available(project_id)
            if kind not in ('script', 'html'):
                raise ValueError('Loại thao tác sửa không hợp lệ.')
            base = self._latest_completed_video(project_id)
            base_snapshot_id = ((self.graphics.read(base['graphicsJobId']).get('result') or {}).get('id'))
            op_id = uuid.uuid4().hex
            record = {'id': op_id, 'projectId': project_id, 'kind': 'project_ops', 'operationKind': kind,
                      'message': message, 'context': context or {}, 'status': 'queued', 'stage': 'queued',
                      'baseSnapshotId': base_snapshot_id,
                      'createdAt': now(), 'updatedAt': now(), 'error': None, 'reply': None,
                      'threads': {}}
            self.op_state.write(op_id, record)
            self.executor.submit(self._run_edit_op, op_id, base)
        return record

    def _run_edit_op(self, op_id, base):
        from .state import preview_record
        from .agent.session import ProjectAgentSession
        from .agent.prompts import revise_script_prompt, edit_phase_prompt
        try:
            op = self.op_state.read(op_id)
            thread_key = 'script' if op['operationKind'] == 'script' else 'html'
            threads = op.get('threads') or {}
            messages = threads.get(thread_key, {}).get('messages', [])
            messages.append({'id': uuid.uuid4().hex, 'role': 'user', 'text': op['message'], 'createdAt': now()})
            threads[thread_key] = {'messages': messages}
            op['threads'] = threads
            self.op_state.write(op_id, {**op, 'status': 'running', 'stage': 'agent', 'updatedAt': now()})
            old = self.graphics.read(base['graphicsJobId'])
            old_snapshot = old.get('result') or {}
            old_id = old_snapshot.get('id')
            op['baseSnapshotId'] = old_id
            old_dir = self.graphics.storage / 'previews' / old_id
            if not old_id or not old_dir.is_dir():
                raise ValueError('Không tìm thấy snapshot hiện tại của dự án.')
            new_id = uuid.uuid4().hex
            output = self.graphics.storage / 'previews' / new_id
            shutil.copytree(old_dir, output)
            def rewrite_ids(value):
                if isinstance(value, dict): return {k: rewrite_ids(v) for k, v in value.items()}
                if isinstance(value, list): return [rewrite_ids(v) for v in value]
                return value.replace(old_id, new_id) if isinstance(value, str) else value
            for name in ('preview.json', 'snapshot.json'):
                path = output / name
                if path.is_file():
                    data = json.loads(path.read_text(encoding='utf-8'))
                    data = rewrite_ids(data); data['id'] = new_id
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            for path in output.rglob('*'):
                if path.is_file() and path.suffix.lower() in ('.html', '.json', '.js', '.css'):
                    path.write_text(path.read_text(encoding='utf-8').replace(old_id, new_id), encoding='utf-8')
            snapshot_path = output / ('snapshot.json' if (output / 'snapshot.json').is_file() else 'preview.json')
            old_data = json.loads(snapshot_path.read_text(encoding='utf-8'))
            workspace = Path(base['agentWorkspace'])
            prompt = (revise_script_prompt(op['message']) if op['operationKind'] == 'script' else
                      edit_phase_prompt(op['message'], current_phase_id=(op.get('context') or {}).get('currentPhaseId')))
            if op['operationKind'] == 'html':
                phase_lines = '; '.join(f"{p.get('id')} | {p.get('name','')} | {Path(p.get('url','')).name} | {p.get('duration')}s" for p in old_data.get('phases', []))
                prompt += f'\nCác phase hiện có trong snapshot mới {new_id}: {phase_lines}'
            reply_holder = {'phaseIds': []}
            script_new_id = {'id': None}
            def progress(stage, text, phase_id=None, event_data=None):
                if event_data and event_data.get('event') == 'phase_published':
                    reply_holder['phaseIds'].append(str(event_data.get('phaseId') or phase_id))
                self._emit_event(op['projectId'], event_data or {'event': 'progress', 'message': text})
            def publish_script(script, path):
                from .scripts import project_script
                script_id = uuid.uuid4().hex
                script_new_id['id'] = script_id
                # The new snapshot belongs to the revised screenplay, so the UI keeps it current.
                session.job_config['scriptId'] = script_id
                directory = self.scripts.root / script_id; directory.mkdir(parents=True, exist_ok=True)
                payload = json.dumps(normalize_agent_script(script), ensure_ascii=False, indent=2)
                (directory / 'kich_ban.json').write_text(payload, encoding='utf-8')
                (output / 'kich_ban.json').write_text(payload, encoding='utf-8')
                result = project_script(script)
                job = {'id': script_id, 'projectId': op['projectId'], 'status': 'succeeded', 'stage': 'completed',
                       'styleId': old_data.get('styleId'), 'sourceContent': op['message'],
                       'createdAt': now(), 'updatedAt': now(), 'error': None, 'result': result}
                self.scripts.state.write(script_id, job)
                self._emit_event(op['projectId'], {'event': 'script_published', 'scriptId': script_id})
                return {'title': script.get('title', ''), 'phases': len(script.get('phases', []))}
            session = ProjectAgentSession({}, metrics=self.directory(base['id']) / 'codex_usage.json',
                workspace_root=workspace, output_root=output, snapshot_id=new_id,
                job_config={k: old_data.get(k) for k in ('projectId','categoryId','styleId','scriptId','styleRevision','assetMode')},
                progress=progress, script_publish=publish_script, thread_id=base['agentThreadId'])
            # Preserve all phases so an edit publishes replacements without dropping untouched phases.
            session.phases = {str(p['id']): dict(p) for p in old_data.get('phases', [])}
            session.phase_order = [str(p['id']) for p in old_data.get('phases', [])]
            session.file_numbers = {str(p['id']): i for i, p in enumerate(old_data.get('phases', []), 1)}
            session.script_phase_ids = session.phase_order[:]
            session.edit_mode = op['operationKind']
            session.edit_usage_key = 'script_edits' if op['operationKind'] == 'script' else 'phase_edits'
            session.base_usage = old_data.get('tokenUsage') or {}
            initial_phases = json.dumps(session.phases, sort_keys=True, ensure_ascii=False)
            self.agent_sessions[op_id] = session
            try:
                session.start(thread_id=base['agentThreadId'])
                session.run_turn(prompt)
            finally:
                session.close(); self.agent_sessions.pop(op_id, None)
            # Republishing a phase keeps its URL/duration/audio, so metadata alone cannot reveal an HTML edit.
            changed = (bool(reply_holder['phaseIds']) or bool(script_new_id['id']) or
                       json.dumps(session.phases, sort_keys=True, ensure_ascii=False) != initial_phases)
            reply = session.user_reply or {'text': session.last_agent_message or 'Đã hoàn tất chỉnh sửa.',
                                           'phaseIds': reply_holder['phaseIds']}
            turn_usage = session.edit_usage()
            op_usage = {session.edit_usage_key: turn_usage} if turn_usage else None
            if not changed:
                shutil.rmtree(output, ignore_errors=True)
                op = self.op_state.read(op_id)
                op['tokenUsage'] = op_usage
                op.update(status='succeeded', stage='completed', snapshotId=None, reply=reply, phaseIds=[], updatedAt=now())
                op['threads'][thread_key]['messages'].append({'id': uuid.uuid4().hex, 'role': 'assistant', 'text': reply.get('text',''), 'createdAt': now()})
                self.op_state.write(op_id, op)
                return
            session.write_snapshot(complete=True)
            final = session.snapshot()
            from .agent.preview_index import write_index
            script_path = output / 'kich_ban.json'
            if script_path.is_file():
                write_index(json.loads(script_path.read_text(encoding='utf-8')), output,
                            phase_files={str(p['id']): Path(p['url']).name for p in final.get('phases', [])})
            graphics_id = new_id
            graphics_job = {'id': graphics_id, 'projectId': op['projectId'], 'status': 'succeeded', 'stage': 'completed',
                            'createdAt': now(), 'updatedAt': now(), 'error': None, 'result': final}
            self.graphics.state.write(graphics_id, graphics_job)
            video = self.state.read(base['id'])
            changes = {'graphicsJobId': graphics_id, 'agentThreadId': base['agentThreadId'], 'agentWorkspace': base['agentWorkspace']}
            if op['operationKind'] == 'script' and script_path.is_file():
                changes['scriptJobId'] = script_new_id['id'] or video.get('scriptJobId')
            self.update(base['id'], **changes)
            op = self.op_state.read(op_id)
            op['tokenUsage'] = op_usage
            op.update(status='succeeded', stage='completed', snapshotId=new_id, reply=reply,
                      phaseIds=reply.get('phaseIds', reply_holder['phaseIds']), updatedAt=now())
            op['threads'][thread_key]['messages'].append({'id': uuid.uuid4().hex, 'role': 'assistant',
                'text': reply.get('text', ''), 'createdAt': now(), 'phaseIds': op['phaseIds'], 'snapshotId': new_id})
            self.op_state.write(op_id, op)
            self._emit_event(op['projectId'], {'event': 'edit_completed', 'opId': op_id, 'snapshotId': new_id,
                                               'phaseIds': op['phaseIds']})
        except Exception as error:
            try:
                op = self.op_state.read(op_id); op.update(status='failed', stage='failed', error=str(error), updatedAt=now()); self.op_state.write(op_id, op)
            except Exception:
                pass

    def get_op(self, op_id):
        return self.op_state.read(op_id)

    def cancel_op(self, op_id):
        op = self.op_state.read(op_id)
        if op.get('status') in ('queued', 'running'):
            with self.agent_sessions_lock:
                session = self.agent_sessions.get(op_id)
            if session: session.close()
            op.update(status='cancelled', stage='cancelled', updatedAt=now())
            self.op_state.write(op_id, op)
        return op

    def _emit_event(self, project_id, event):
        if not self.event_sink:
            return
        self.event_sink(project_id, event)
    def run(self, job_id):
        try:
            with self.lock:
                self.ensure_active(job_id)
                self.update(job_id, status='running', stage='script', error=None)
            request = VideoRequest.model_validate_json((self.root / job_id / 'request.json').read_text(encoding='utf-8'))
            context_path = self.root / job_id / 'render_config.json'
            context = json.loads(context_path.read_text(encoding='utf-8')) if context_path.exists() else None
            prior = self.existing(job_id, 'graphicsJobId', self.graphics)
            script = self.existing(job_id, 'scriptJobId', self.scripts)
            if prior and prior['status'] == 'succeeded' and prior.get('result') and script \
                    and script['status'] == 'succeeded':
                graphics = prior  # Only the MP4 export failed last time.
            else:
                if not codex_enabled():
                    raise RuntimeError('Cần VIDEO_AI_BACKEND=codex-cli và đăng nhập Codex CLI để dựng video.')
                script, graphics = self.run_agent_first(job_id, request, context)
            self.write_agent_manifest(job_id, status='running', stage='export',
                                      artifacts={'script': script.get('id'), 'preview': graphics.get('id')},
                                      previews=[phase.get('id') for phase in (graphics.get('result') or {}).get('phases', [])])

            with self.lock:
                self.ensure_active(job_id)
                self.update(job_id, stage='export')
                export = self.existing(job_id, 'exportJobId', self.exports)
                if not export or export['snapshotId'] != graphics['id'] or export['status'] not in (*ACTIVE, 'succeeded'):
                    filename = re.sub(r'[/\\\x00\r\n]', '-', script['result']['title']).strip()[:116] or 'video-cua-toi'
                    export = self.exports.create(ExportRequest(
                        snapshotId=graphics['id'], config=ExportConfig(filename=filename)))
                self.update(job_id, exportJobId=export['id'])
            export = self.wait_for(job_id, self.exports, export['id'])
            if export['status'] != 'succeeded' or not export.get('result'):
                raise RuntimeError(export.get('error') or 'Không thể xuất video MP4.')
            self.update(job_id, status='succeeded', stage='completed', error=None)
            self.write_agent_manifest(job_id, status='succeeded', stage='completed')
        except Exception as error:
            self.update(job_id, status='failed', error=str(error) or 'Không thể hoàn tất video. Bấm Tạo lại để tiếp tục.')
            try:
                self.write_agent_manifest(job_id, status='failed', error=str(error))
            except OSError:
                pass


    def run_agent_first(self, job_id, request, context):
        from .agent.session import ProjectAgentSession as AgentVideoSession
        from .scripts import project_script
        script_id, graphics_id = uuid.uuid4().hex, uuid.uuid4().hex
        script_dir = self.scripts.root / script_id
        graphics_dir = self.graphics.root / graphics_id
        script_dir.mkdir(parents=True, exist_ok=True)
        graphics_dir.mkdir(parents=True, exist_ok=True)
        output = self.graphics.storage / 'previews' / graphics_id
        output.mkdir(parents=True, exist_ok=True)
        workspace = self.agent_workspace(job_id)
        repo_root = Path(__file__).resolve().parent.parent
        reference_root = workspace / 'style_reference'
        reference_root.mkdir(parents=True, exist_ok=True)
        if not context:
            from render_style import load_render_style
            context = load_render_style(request.styleId)
        styles_root = (repo_root / 'skills' / 'styles').resolve()
        style_folder = (styles_root / request.styleId).resolve()
        if style_folder.parent != styles_root:
            raise ValueError('Đường dẫn phong cách không hợp lệ.')
        if style_folder.is_dir():
            for source in style_folder.rglob('*'):
                if source.is_file() and not source.is_symlink():
                    destination = reference_root / source.relative_to(style_folder)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
        golden = context.get('style_reference') or {}
        if golden.get('file'):
            source = (repo_root / golden['file']).resolve()
            if source.is_file() and source.is_relative_to(style_folder):
                golden = {**golden, 'file': (reference_root / source.relative_to(style_folder)).relative_to(workspace).as_posix()}
        brief = {'operation': 'Agent-first video production', 'content': request.content,
                 'style': request.styleId, 'category': request.categoryId,
                 'skill': context.get('skill'), 'preset': context.get('preset'),
                 'style_reference': 'style_reference',
                 'character_assets': character_references(self.templates, context, request.content, workspace),
                 'quality_requirements': {
                     'mandatory': True,
                     'golden_reference': golden,
                     'reviewer': 'same-thread-agent',
                     'inspect_rendered_screenshots': True,
                 },
                 'delivery': {'width': 1920, 'height': 1080, 'fps': 30,
                              'duration_min': 45, 'duration_default_max': 60, 'duration_max': 90},
                 'output_root': str(output), 'workspace': str(workspace)}
        self.write_agent_manifest(job_id, status='running', stage='agent', thread='single',
                                  qualityGate={'mandatory': True, 'styleReference': 'style_reference',
                                               'reviewer': 'same-thread-agent',
                                               'screenshotReviewRequired': True})
        workspace.mkdir(parents=True, exist_ok=True)
        config = {**context, 'style_reference': golden}
        (workspace / 'render_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
        (workspace / 'input.txt').write_text(request.content, encoding='utf-8')

        provisional_graphics = {'id': graphics_id, 'projectId': request.projectId,
                               'config': {'projectId': request.projectId, 'scriptId': script_id,
                                          'categoryId': request.categoryId, 'styleId': request.styleId},
                               'status': 'running', 'stage': 'agent', 'createdAt': now(), 'updatedAt': now(),
                               'error': None, 'result': None, 'completed': 0, 'total': 0}
        self.graphics.state.write(graphics_id, provisional_graphics)
        self.update(job_id, graphicsJobId=graphics_id, stage='script')

        def progress(stage, message, phase_id=None, event_data=None):
            preview_path = output / 'preview.json'
            if preview_path.is_file():
                snapshot = json.loads(preview_path.read_text(encoding='utf-8'))
                current = {**provisional_graphics, 'status': 'running', 'stage': stage,
                           'updatedAt': now(), 'result': snapshot,
                           'tokenUsage': snapshot.get('tokenUsage', {}),
                           'completed': len(snapshot.get('phases', [])),
                           'total': snapshot.get('totalPhases', len(snapshot.get('phases', [])))}
                self.graphics.state.write(graphics_id, current)
            self.update(job_id, stage='graphics' if session.script_phase_ids else 'script',
                        agentProgress={'stage': stage, 'message': message, 'phaseId': phase_id})
            if event_data:
                self._emit_event(request.projectId, event_data)

        def publish_script(script, path):
            script = normalize_agent_script(script)
            result = project_script(script)
            script_dir.joinpath('input.txt').write_text(request.content, encoding='utf-8')
            script_dir.joinpath('kich_ban.json').write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding='utf-8')
            output.joinpath('kich_ban.json').write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding='utf-8')
            script_job = {'id': script_id, 'projectId': request.projectId, 'styleId': request.styleId,
                          'sourceContent': request.content, 'status': 'succeeded', 'stage': 'completed',
                          'createdAt': now(), 'updatedAt': now(), 'error': None, 'result': result}
            if session.script_usage:
                script_job['tokenUsage'] = {'script': dict(session.script_usage, requests=1, unknown_requests=0, checkpoint=True)}
            self.scripts.state.write(script_id, script_job)
            self.update(job_id, scriptJobId=script_id, stage='graphics')
            self._emit_event(request.projectId, {'event': 'script_published', 'scriptId': script_id})
            return {'title': result['title'], 'phases': len(result['scenes'])}

        session = AgentVideoSession(
            brief, metrics=self.directory(job_id) / 'codex_usage.json', workspace_root=workspace,
            output_root=output, snapshot_id=graphics_id,
            job_config={'projectId': request.projectId, 'categoryId': request.categoryId,
                        'styleId': request.styleId, 'scriptId': script_id,
                        'styleRevision': context.get('style_revision', 1),
                        'assetMode': context.get('asset_mode', 'mixed')}, progress=progress,
            script_publish=publish_script)
        self.agent_sessions[job_id] = session
        try:
            session.start()
            self.write_agent_manifest(job_id, thread=session.thread_id)
            self.update(job_id, agentThreadId=session.thread_id, agentWorkspace=str(workspace))
            script_path, snapshot = session.run(
                'Start the complete video now. Read brief.json and all supplied skill/reference files. '
                'Research when needed, write the screenplay to kich_ban.json and immediately publish_script. '
                'Choose an installed renderer, '
                'create assets and source files in the workspace, call request_tts for every narration, '
                'review rendered frames against the Skill and Golden Reference before publish_phase, repair failures '
                'in the same workspace, then call finish_video with the screenplay path.')
        finally:
            session.close()
            self.agent_sessions.pop(job_id, None)
        script = json.loads(script_path.read_text(encoding='utf-8'))
        from .agent.preview_index import write_index
        script = normalize_agent_script(script)
        script = normalize_agent_audio(script, output, snapshot)
        phase_files = {str(row['id']): Path(row['url']).name for row in snapshot['phases']}
        if not write_index(script, output, phase_files=phase_files):
            raise ValueError('Thiếu HTML phase để xuất video.')
        result = project_script(script)
        script_dir.joinpath('input.txt').write_text(request.content, encoding='utf-8')
        script_dir.joinpath('kich_ban.json').write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding='utf-8')
        output.joinpath('kich_ban.json').write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding='utf-8')
        script_job = {'id': script_id, 'projectId': request.projectId, 'styleId': request.styleId,
                      'sourceContent': request.content, 'status': 'succeeded', 'stage': 'completed',
                      'createdAt': now(), 'updatedAt': now(), 'error': None, 'result': result}
        if 'script' in snapshot.get('tokenUsage', {}):
            script_job['tokenUsage'] = {'script': snapshot['tokenUsage']['script']}
        self.scripts.state.write(script_id, script_job)
        graphics_job = {'id': graphics_id, 'projectId': request.projectId,
                        'config': {'projectId': request.projectId, 'scriptId': script_id,
                                   'categoryId': request.categoryId, 'styleId': request.styleId},
                        'status': 'succeeded', 'stage': 'completed', 'createdAt': now(), 'updatedAt': now(),
                        'error': None, 'result': snapshot, 'completed': len(snapshot.get('phases', [])),
                        'total': len(snapshot.get('phases', [])), 'renderer': snapshot.get('renderer'),
                        **({'tokenUsage': snapshot['tokenUsage']} if snapshot.get('tokenUsage') else {})}
        self.graphics.state.write(graphics_id, graphics_job)
        self.update(job_id, scriptJobId=script_id, graphicsJobId=graphics_id,
                    status='running', stage='graphics')
        return script_job, graphics_job



