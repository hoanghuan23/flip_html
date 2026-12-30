"""Persistent, one-click orchestration of screenplay, artwork and MP4 jobs."""
import hashlib
import json
import re
import shutil
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from .jobs import now
from .models import ExportConfig, ExportRequest, GraphicsRequest, ScriptRequest, VideoRequest
from .scripts import ACTIVE, ScriptJobManager
from .codex_cli import enabled as codex_enabled, video_session


def character_references(templates, context, content, workspace):
    """Expose only applicable original kit images, separately from the style preview."""
    from style_capabilities import capabilities
    rules = capabilities(context)
    if rules and rules.character_kit == 'none':
        return []
    from character_library import character_catalog, kit_path, library_root
    from character_media import default_character_kits, plain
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


class VideoJobManager(ScriptJobManager):
    def __init__(self, storage, scripts, graphics, exports, *, event_sink=None, templates=None):
        super().__init__(storage, kind='videos', label='video', event_sink=event_sink)
        self.scripts = scripts
        self.graphics = graphics
        self.exports = exports
        self.templates = templates or Path(__file__).resolve().parents[1] / 'skills' / 'templates'
        self.stop_event = threading.Event()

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

    @staticmethod
    @contextmanager
    def open_agent_session(brief, metrics, workspace):
        """Keep compatibility with integrations that provide the older session factory."""
        try:
            with video_session(brief, metrics=metrics, workspace_root=workspace) as root:
                yield root
        except TypeError as error:
            if 'workspace_root' not in str(error):
                raise
            with video_session(brief, metrics=metrics) as root:
                yield root

    def submit_job(self, job_id):
        # Chỉ điều phối các tác vụ con; mỗi loại tác vụ con đã có giới hạn chạy riêng.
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
        # Preserve identities saved before the optional scriptId field existed.
        payload = request.model_dump(exclude_none=True)
        from render_style import load_render_context
        context = load_render_context(request.styleId, request.categoryId)
        identity = {'request': payload, 'style': context}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock, self.scripts.lock:
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng. Hãy thử lại.')
            from .script_revisions import RevisionConflict
            for pending in self.scripts.state.list():
                if (pending.get('projectId') == request.projectId and pending.get('baseScriptId')
                        and pending['status'] in ACTIVE):
                    raise RevisionConflict('Chờ sửa kịch bản hoàn tất trước khi dựng video.')
            if request.scriptId:
                script = self.scripts.read(request.scriptId)
                if script['projectId'] != request.projectId or script['status'] != 'succeeded':
                    raise RevisionConflict('Kịch bản không thuộc dự án hoặc chưa hoàn tất.')
                from .state import screenplay_bytes
                try:
                    screenplay_bytes(self.root.parent, request.scriptId)
                except FileNotFoundError as error:
                    raise ValueError('Không tìm thấy JSON kịch bản đã lưu.') from error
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
            if request.scriptId:
                job['scriptJobId'] = request.scriptId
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

    def cancel(self, job_id):
        # Child creation and cancellation share this lock so no worker can be
        # launched between collecting the child IDs and stopping the pipeline.
        with self.lock:
            job = self.read(job_id)
            if job['status'] in ACTIVE:
                super().cancel(job_id)
                for field, manager in (('scriptJobId', self.scripts),
                                       ('graphicsJobId', self.graphics),
                                       ('exportJobId', self.exports)):
                    if job.get(field):
                        try:
                            manager.cancel(job[field])
                        except FileNotFoundError:
                            pass
            return self.view(job_id)

    def ensure_active(self, job_id):
        if self.stopping or self.read(job_id)['status'] == 'cancelled':
            raise RuntimeError('Đã dừng tạo video.')

    def wait_for(self, job_id, manager, child_id):
        while not self.stop_event.is_set():
            self.ensure_active(job_id)
            job = manager.read(child_id)
            if manager is self.graphics and job.get('result'):
                snapshot = job['result']
                self.write_agent_manifest(
                    job_id,
                    stage=job.get('stage'),
                    artifacts={'preview': snapshot.get('id')},
                    previews=[phase.get('id') for phase in snapshot.get('phases', [])],
                )
            if job['status'] not in ACTIVE:
                return job
            self.stop_event.wait(.25)
        raise RuntimeError('Máy chủ đã dừng. Bấm Tạo lại để tiếp tục video.')

    def run(self, job_id):
        try:
            with self.lock:
                self.ensure_active(job_id)
                self.update(job_id, status='running', stage='script', error=None)
            request = VideoRequest.model_validate_json((self.root / job_id / 'request.json').read_text(encoding='utf-8'))
            context_path = self.root / job_id / 'render_config.json'
            context = json.loads(context_path.read_text(encoding='utf-8')) if context_path.exists() else None
            prior = self.existing(job_id, 'graphicsJobId', self.graphics)
            if codex_enabled() and not (prior and prior['status'] == 'succeeded' and prior.get('result')):
                script, graphics = self.run_agent_first(job_id, request, context)
                self.write_agent_manifest(job_id, status='running', stage='export',
                                          artifacts={'script': script.get('id'), 'preview': graphics.get('id')},
                                          previews=[phase.get('id') for phase in (graphics.get('result') or {}).get('phases', [])])
            else:
                script, graphics = self.build_video(job_id, request, context)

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
        from .agent_video_session import AgentVideoSession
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

        def progress(stage, message, phase_id=None):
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
            return {'title': result['title'], 'phases': len(result['scenes'])}

        session = AgentVideoSession(
            brief, metrics=self.directory(job_id) / 'codex_usage.json', workspace_root=workspace,
            output_root=output, snapshot_id=graphics_id,
            job_config={'projectId': request.projectId, 'categoryId': request.categoryId,
                        'styleId': request.styleId, 'scriptId': script_id,
                        'styleRevision': context.get('style_revision', 1),
                        'assetMode': context.get('asset_mode', 'mixed')}, progress=progress,
            script_publish=publish_script)
        try:
            session.start()
            self.write_agent_manifest(job_id, thread=session.thread_id)
            script_path, snapshot = session.run(
                'Start the complete video now. Read brief.json and all supplied skill/reference files. '
                'Research when needed, write the screenplay to kich_ban.json and immediately publish_script. '
                'Choose an installed renderer, '
                'create assets and source files in the workspace, call request_tts for every narration, '
                'review rendered frames against the Skill and Golden Reference before publish_phase, repair failures '
                'in the same workspace, then call finish_video with the screenplay path.')
        finally:
            session.close()
        script = json.loads(script_path.read_text(encoding='utf-8'))
        from generate_kurzge import write_index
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

    def build_video(self, job_id, request, context, workspace=None):
        options = {'style_context': context} if context else {}
        if workspace is not None:
            options['agent_workspace'] = workspace
        with self.lock:
            self.ensure_active(job_id)
            script = self.existing(job_id, 'scriptJobId', self.scripts)
            if request.scriptId and (not script or script['status'] != 'succeeded'):
                raise ValueError('Kịch bản đã chọn không còn khả dụng. Hãy chọn lại kịch bản.')
            if not script or script['status'] not in (*ACTIVE, 'succeeded'):
                script = self.scripts.create(ScriptRequest(**request.model_dump()), **options)
            self.update(job_id, scriptJobId=script['id'])
        script = self.wait_for(job_id, self.scripts, script['id'])
        if script['status'] != 'succeeded':
            raise RuntimeError(script.get('error') or 'Không thể tạo kịch bản.')

        with self.lock:
            self.ensure_active(job_id)
            self.update(job_id, stage='graphics')
            graphics = self.existing(job_id, 'graphicsJobId', self.graphics)
            if not graphics or graphics['status'] not in (*ACTIVE, 'awaiting_confirmation', 'succeeded'):
                graphics = self.graphics.create(GraphicsRequest(projectId=request.projectId, scriptId=script['id'],
                    categoryId=request.categoryId, styleId=request.styleId, previewOnly=False), **options)
            self.update(job_id, graphicsJobId=graphics['id'])
        graphics = self.wait_for(job_id, self.graphics, graphics['id'])
        if graphics['status'] == 'awaiting_confirmation':
            with self.lock:
                self.ensure_active(job_id)
                if workspace is not None:
                    with self.graphics.lock:
                        self.graphics.agent_workspaces[graphics['id']] = workspace
                        self.graphics.confirm(graphics['id'])
                else:
                    self.graphics.confirm(graphics['id'])
            graphics = self.wait_for(job_id, self.graphics, graphics['id'])
        if (graphics['status'] != 'succeeded' or not graphics.get('result')
                or graphics['result'].get('complete') is False):
            raise RuntimeError(graphics.get('error') or 'Chưa hoàn tất HTML animation.')
        return script, graphics

    def close(self):
        self.stop_event.set()
        super().close()
