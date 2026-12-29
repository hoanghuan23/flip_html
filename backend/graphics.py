"""PNG/HTML generation jobs, independent of screenplay and MP4 queues."""
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import traceback
import uuid
import shutil

from .output_paths import named_output, resolve_output
from .jobs import JobManager, ROOT, now
from .models import GraphicsRequest
from .scripts import ACTIVE, ScriptJobManager, project_script
from .state import job_state, screenplay_bytes
from image_asset_generator import atomic_write
from render_style import load_render_context
from .still_previews import load_stills


class GraphicsInputError(ValueError):
    pass


def signature(config):
    return json.dumps(config, ensure_ascii=False, separators=(',', ':'))


def retry_after_runtime_fix(storage, job, identity):
    """Reuse a failed job's image cache when only renderer code has changed.

    Reconstruct the old key to verify the exact script/config/style inputs; a
    matching project or script ID alone is insufficient to reuse this job.
    """
    try:
        old=json.loads((resolve_output(storage / 'previews', job['id'])/'render_config.json').read_text(encoding='utf-8'))
        current=identity['style']
        if old.get('runtime_revision')==current.get('runtime_revision'):
            return False
        if {k:v for k,v in old.items() if k!='runtime_revision'}!={k:v for k,v in current.items() if k!='runtime_revision'}:
            return False
        old_identity={**identity,'style':old}
        key=hashlib.sha256(json.dumps(old_identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        return job.get('key')==key
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return False


def restore_scene_pages(output, script, fingerprint, context, completed=None):
    """Rebuild edited HTML wrappers only from artifacts already checked together."""
    from motion_canvas_motion import valid_bundle
    from render_engines import engine_for_context
    engine = engine_for_context(context)
    if fingerprint != engine.scene_fingerprint(script, context, engine.load_assets(output)):
        return []
    restored = []
    for index, phase in enumerate(script['phases'][:completed], 1):
        page_path = output / f'phase_{index}.html'
        try:
            saved = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
            report = json.loads((output / f'phase_{index}.check.json').read_text(encoding='utf-8'))
            source = (output / f'phase_{index}.tsx').read_text(encoding='utf-8')
            original = page_path.read_bytes()
            bundle = saved['bundle']
            if not valid_bundle(bundle, engine.VERSION):
                continue
            canonical = engine.scene_page(phase, bundle, fingerprint)
            if original == canonical.encode('utf-8'):
                continue
            if (not report.get('passed') or saved['fingerprint'] != fingerprint
                    or report.get('fingerprint') != fingerprint or saved.get('phase') != phase
                    or saved['code'] != source
                    or report.get('artifact') != engine.artifact_hash(output, canonical, source, bundle)):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # Generated wrappers are disposable; preserve editor changes before restoring.
        backup = page_path.with_name(page_path.name + '.edited-' + hashlib.sha256(original).hexdigest()[:12] + '.bak')
        if not backup.exists():
            backup.write_bytes(original)
        temporary = page_path.with_suffix('.restore.tmp')
        temporary.write_text(canonical, encoding='utf-8')
        temporary.replace(page_path)
        restored.append(index)
    return restored


restore_motion_canvas_pages = restore_scene_pages


def completed_snapshot(storage, job, fingerprint, *, completed=None):
    """Publish validated phases for viewing; reserve snapshot.json for export."""
    from plant_kurzge import validate
    output = resolve_output(storage / 'previews', job['id'])
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    # An edited phase may intentionally become still after its last subject is removed.
    errors = validate(script, allow_empty_actions=True)
    if errors:
        raise ValueError('; '.join(errors))
    project_script(script)
    context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
    from render_engines import engine_for_context
    engine = engine_for_context(context)
    VERSION, validate_published = engine.VERSION, engine.validate_published
    metadata = json.loads((output / 'assets.meta.json').read_text(encoding='utf-8'))
    if metadata.get('renderer') != VERSION:
        raise ValueError('Preview không khớp engine đã chọn. Hãy tạo lại đồ họa.')
    restore_scene_pages(output, script, fingerprint, context, completed)
    validate_published(output, script, fingerprint, context, completed)
    partial = completed is not None
    if partial and not 1 <= completed <= len(script['phases']):
        raise ValueError('Số phase hoàn tất không hợp lệ.')
    if not partial:
        expected = [(f'phase_{i}.html', p['name'], p['duration']) for i, p in enumerate(script['phases'], 1)]
        playlist_path = output / 'index.html'

        def playlist_matches():
            try:
                playlist_page = playlist_path.read_text(encoding='utf-8')
                match = re.search(r'<script type="application/json" id="data">(.*?)</script>', playlist_page, re.S)
                entries = json.loads(match[1]) if match else []
                return [(p.get('src'), p.get('title'), p.get('duration')) for p in entries] == expected
            except (OSError, ValueError, TypeError, AttributeError):
                return False

        if not playlist_matches():
            # The worker may have indexed a short prefix just before edited HTML
            # was restored. All scenes passed validation above; rebuild the index.
            from generate_kurzge import write_index
            if playlist_path.is_file():
                original = playlist_path.read_bytes()
                backup = playlist_path.with_name('index.html.before-recovery-' + hashlib.sha256(original).hexdigest()[:12] + '.bak')
                if not backup.exists():
                    backup.write_bytes(original)
            write_index(script, output, fingerprint)
        if not playlist_matches():
            raise ValueError('Playlist không khớp đầy đủ các phase của kịch bản.')
    phases = script['phases'][:completed] if partial else script['phases']
    rows = []
    for index, phase in enumerate(phases, 1):
        filename = f'phase_{index}.html'
        page = (output / filename).read_text(encoding='utf-8')
        report = json.loads((output / f'phase_{index}.check.json').read_text(encoding='utf-8'))
        fallback = report.get('renderDecisions', {}).get('fallback', {}).get('kind')
        needs_review = any(report.get(key, {}).get('status') == 'needs_review'
                           for key in ('cartoonReview', 'mapReview'))
        rows.append({'id': str(phase['id']), 'name': phase['name'], 'duration': phase['duration'],
                     'url': f"/api/previews/{job['id']}/{filename}",
                     **({'visualReview': 'needs_review'} if needs_review else {}),
                     **({'fallback': fallback} if fallback in ('limited_motion', 'storyboard') else {})})
    from .narration import probe_audio
    for phase, row in zip(phases, rows):
        if phase.get('voiceover') and not phase.get('audio'):
            raise ValueError('Thiếu audio cho cảnh có lời thuyết minh.')
        if phase.get('audio'):
            audio = phase['audio']
            path = (output / audio['src']).resolve()
            if not path.is_relative_to((output / 'assets/audio').resolve()):
                raise ValueError('Đường dẫn audio không hợp lệ.')
            actual = probe_audio(path)
            if abs(actual - audio['duration']) > .01 or hashlib.sha256(path.read_bytes()).hexdigest() != audio['sha256']:
                raise ValueError('Audio không khớp snapshot.')
            row['audio'] = {'url': f"/api/previews/{job['id']}/{audio['src']}", 'duration': actual}
    usage_path = output / 'token_usage.json'
    usage = json.loads(usage_path.read_text(encoding='utf-8')) if usage_path.is_file() else job.get('tokenUsage')
    from render_style import code_only_script
    snapshot = {'id': job['id'], 'revision': fingerprint, 'renderer': VERSION,
                **job['config'], 'sourceSignature': signature(job['config']),
                'duration': sum(p['duration'] for p in phases),
                'complete': not partial, 'totalPhases': len(script['phases']),
                'width': 1920, 'height': 1080, 'phases': rows,
                'styleRevision': context.get('style_revision', 1),
                'assetMode': 'code' if code_only_script(script) else 'mixed',
                **job.get('snapshotFields', {}),
                **({'tokenUsage': usage} if usage is not None else {})}
    target = output / ('preview.json' if partial else 'snapshot.json')
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(target)
    return snapshot


class GraphicsJobManager(ScriptJobManager):
    def __init__(self, storage: Path, *, event_sink=None):
        super().__init__(storage, kind='graphics', label='đồ họa', event_sink=event_sink)
        self.storage = storage

    def create(self, request: GraphicsRequest, *, style_context=None, agent_workspace=None):
        config = request.model_dump(exclude={'previewOnly'})
        source = resolve_output(self.storage / 'scripts', request.scriptId)
        try:
            script_job = job_state(self.storage, 'scripts').read(request.scriptId)
            if script_job['status'] != 'succeeded':
                raise GraphicsInputError('Kịch bản chưa tạo thành công. Hãy hoàn tất bước 1.')
            if script_job['projectId'] != request.projectId:
                raise GraphicsInputError('Kịch bản không thuộc dự án hiện tại.')
            raw = screenplay_bytes(self.storage, request.scriptId)
            script = json.loads(raw)
            from plant_kurzge import validate_generated
            errors = validate_generated(script)
            if errors:
                raise GraphicsInputError('JSON kịch bản không hợp lệ. Hãy tạo lại ở bước 1.')
            project_script(script)
        except (OSError, json.JSONDecodeError, KeyError) as error:
            raise GraphicsInputError('Không tìm thấy JSON đầy đủ. Hãy tạo lại kịch bản ở bước 1.') from error
        context = style_context if style_context is not None else load_render_context(request.styleId, request.categoryId)
        from style_capabilities import input_issues, rejection, require_screenplay
        references = source / 'references.json'
        manifest = json.loads(references.read_text(encoding='utf-8')) if references.is_file() else []
        issues = input_issues(context, script_job.get('sourceContent', ''), manifest)
        if issues:
            raise GraphicsInputError(str(rejection(context, issues)))
        try:
            require_screenplay(script, context)
        except ValueError as error:
            raise GraphicsInputError(str(error)) from error
        from render_engines import engine_for_context
        VERSION = engine_for_context(context).VERSION
        from png_assets import normalize_assets, image_specs
        if not image_specs(normalize_assets(script, context)):
            request = request.model_copy(update={'previewOnly': False})
        identity = {'config': config, 'script': hashlib.sha256(raw).hexdigest(),
                    'style': context, 'renderer': VERSION}
        if request.previewOnly:
            identity['workflow'] = 'assets-v1'
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        with self.lock:
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng.')
            previous = []
            for job in self.state.list():
                if job['projectId'] == request.projectId and job['status'] in ACTIVE:
                    return job
                if job.get('key') == key and job['status'] == 'awaiting_confirmation':
                    return job
                if job['status'] == 'failed' and (job.get('key') == key or
                    (job['projectId']==request.projectId and retry_after_runtime_fix(self.storage,job,identity))):
                    previous.append(job)
            retry = max(previous, key=lambda j: j['updatedAt']) if previous else None
            if retry and request.previewOnly:
                try:
                    load_stills(resolve_output(self.storage / 'previews', retry['id']), complete=bool(retry.get('confirmed')))
                except (OSError, ValueError, KeyError, TypeError):
                    retry = None
            if retry and retry.get('key') == key and (not request.previewOnly or retry.get('confirmed')):
                # A worker may finish before publication fails. Validate its saved
                # output before replacing the narrated script or calling AI again.
                output = resolve_output(self.storage / 'previews', retry['id'])
                try:
                    fingerprint = json.loads((output / 'assets.meta.json').read_text())['fingerprint']
                    if not isinstance(fingerprint, str) or not re.fullmatch(r'[a-f0-9]{64}', fingerprint):
                        raise ValueError('Thiếu fingerprint của lần dựng.')
                    snapshot = completed_snapshot(self.storage, retry, fingerprint)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                else:
                    return self.update(retry['id'], status='succeeded', stage='completed',
                                       completed=len(snapshot['phases']), total=len(snapshot['phases']),
                                       result=snapshot, error=None, key=key)
            job_id = retry['id'] if retry else uuid.uuid4().hex
            directory = self.root / job_id
            # Storage may have been cleaned up since the server started.
            directory.mkdir(parents=True, exist_ok=True)
            output = resolve_output(self.storage / 'previews', job_id)
            if not output.exists():
                output = named_output(self.storage / 'previews', job_id, script['title'])
            output.mkdir(parents=True, exist_ok=True)
            # Reuse the exact OSM ways and junction IDs checked during script planning.
            if isinstance(script.get('map'), dict) and (script['map'].get('boundaries') or script['map'].get('routes')):
                from map_scene import load_dataset
                dataset = script['map']['dataset']
                load_dataset(dataset, source / 'maps')
                name = f'{dataset}.geojson'
                atomic_write(output / 'maps' / name, (source / 'maps' / name).read_bytes())
                if script['map'].get('routes'):
                    from map_routes import route_features
                    route_features(script['map'], script.get('research'), source / 'maps')
                    for name in (f'{dataset}.routes.json', 'route-locations.json'):
                        snapshot = source / 'maps' / name
                        if snapshot.is_file():
                            atomic_write(output / 'maps' / name, snapshot.read_bytes())
            (output / 'kich_ban.json').write_bytes(raw)
            input_path = source / 'input.txt'
            original_input = (input_path.read_bytes() if input_path.is_file()
                              else script_job.get('sourceContent', '').encode('utf-8'))
            atomic_write(output / 'input.txt', original_input)
            if references.is_file():
                (output / 'references.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
                for item in manifest:
                    relative = Path(item['src'])
                    original = (source / relative).resolve()
                    target = (output / relative).resolve()
                    if (relative.is_absolute() or not original.is_relative_to((source / 'assets').resolve())
                            or not target.is_relative_to((output / 'assets').resolve())
                            or hashlib.sha256(original.read_bytes()).hexdigest() != item['sha256']):
                        raise GraphicsInputError('Ảnh đính kèm không hợp lệ hoặc đã thay đổi.')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(original, target)
            (output / 'render_config.json').write_text(
                json.dumps(context, ensure_ascii=False, indent=2), encoding='utf-8')
            # A new attempt must publish its own validated phases before serving them.
            (output / 'snapshot.json').unlink(missing_ok=True)
            (output / 'preview.json').unlink(missing_ok=True)
            job = {'id': job_id, 'projectId': request.projectId, 'config': config, 'key': key,
                   'renderer': VERSION, 'sourceSignature': signature(config),
                   'status': 'queued', 'stage': 'queued', 'completed': 0, 'total': 0,
                   'createdAt': retry['createdAt'] if retry else now(), 'updatedAt': now(),
                   'attempt': retry.get('attempt', 1) + 1 if retry else 1,
                   'result': None, 'error': None,
                   **({'tokenUsage': retry['tokenUsage']} if retry and 'tokenUsage' in retry else {})}
            if request.previewOnly:
                job.update(workflow='assets-v1', confirmed=bool(retry and retry.get('confirmed')),
                           sourceSignature=signature(config), previews=load_stills(output))
            self.write(job_id, job)
            if agent_workspace is not None:
                self.agent_workspaces[job_id] = agent_workspace
            self.submit_job(job_id)
            return job

    def confirm(self, job_id):
        with self.lock:
            job = self.read(job_id)
            if job.get('workflow') != 'assets-v1':
                raise GraphicsInputError('Hãy tạo lại đồ họa để duyệt các PNG thành phần.')
            if job.get('confirmed') and job['status'] in (*ACTIVE, 'succeeded'):
                return job
            if job['status'] != 'awaiting_confirmation' and not (
                    job['status'] == 'failed' and job.get('confirmed')):
                raise GraphicsInputError('PNG thành phần chưa sẵn sàng để xác nhận.')
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng.')
            for other in self.state.list():
                if other['id'] != job_id and other['projectId'] == job['projectId'] and other['status'] in ACTIVE:
                    raise GraphicsInputError('Dự án đang có tác vụ đồ họa khác. Hãy chờ hoàn tất.')
            output = resolve_output(self.storage / 'previews', job_id)
            try:
                previews = load_stills(output, complete=True)
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise GraphicsInputError('PNG thành phần thiếu hoặc không hợp lệ. Hãy tạo lại đồ họa.') from error
            job = self.update(job_id, confirmed=True, status='queued', stage='queued',
                              completed=0, total=0, error=None, previews=previews)
            self.submit_job(job_id)
            return job

    def run(self, job_id):
        process = None
        try:
            directory = self.root / job_id
            output = resolve_output(self.storage / 'previews', job_id)
            job = self.read(job_id)
            mode = 'stills' if job.get('workflow') == 'assets-v1' and not job.get('confirmed') else 'complete'
            with (directory / 'worker.log').open('a', encoding='utf-8') as log:
                with self.lock:
                    if self.stopping or self.read(job_id)['status'] == 'cancelled':
                        return
                    self.update(job_id, status='running', stage='preparing')
                    from .video_tools import configure_video_tools
                    env = self.worker_environment(job_id)
                    configure_video_tools(env, self.storage)
                    process = subprocess.Popen(
                        [sys.executable, '-u', '-m', 'backend.graphics_worker', str(output), mode],
                        cwd=ROOT, stdout=subprocess.PIPE, stderr=log,
                        text=True, encoding='utf-8', start_new_session=True, env=env)
                    self.process = process
                    self.process_job_id = job_id
                outcome = None
                for line in process.stdout:
                    event = json.loads(line)
                    if event.get('usageCall'):
                        self.state.save_call(job_id, event['usageCall'])
                    if isinstance(event.get('characterProgress'), dict):
                        self.update(job_id, characterProgress=event['characterProgress'])
                    if isinstance(event.get('tokenUsage'), dict):
                        self.update(job_id, tokenUsage=event['tokenUsage'])
                    if event.get('stage') in ('preparing', 'narration', 'synchronizing', 'images', 'phases',
                                              'compiling', 'checking', 'repairing', 'fallback', 'stills'):
                        result = {}
                        if event['stage'] == 'phases' and event.get('completed', 0) > 0:
                            metadata = json.loads((output / 'assets.meta.json').read_text(encoding='utf-8'))
                            result['result'] = completed_snapshot(
                                self.storage, self.read(job_id), metadata['fingerprint'],
                                completed=event['completed'])
                        current = self.read(job_id)
                        if event['stage'] == 'images':
                            result['previews'] = event['previews']
                        elif event['stage'] in ('stills', 'phases'):
                            result['previews'] = load_stills(output)
                        self.update(job_id, stage=event['stage'], completed=event.get('completed', current.get('completed', 0)),
                                    total=event.get('total', current.get('total', 0)),
                                    **result)
                    if event.get('status') in ('succeeded', 'failed'):
                        outcome = event
                code = process.wait()
            if not outcome or code != 0:
                raise RuntimeError('Tiến trình dựng đồ họa đã dừng.')
            if outcome['status'] == 'failed':
                self.update(job_id, status='failed', stage='failed', error=outcome['error'])
            elif mode == 'stills':
                previews = load_stills(output, complete=True)
                self.update(job_id, status='awaiting_confirmation', stage='awaiting_confirmation',
                            previews=previews, completed=len(previews), total=len(previews), error=None)
            else:
                job = self.read(job_id)
                snapshot = completed_snapshot(self.storage, job, outcome['fingerprint'])
                self.update(job_id, status='succeeded', stage='completed', result=snapshot, error=None,
                            completed=len(snapshot['phases']), total=snapshot['totalPhases'])
        except Exception as error:
            diagnostic = traceback.format_exc()
            try:
                with (self.root / job_id / 'worker.log').open('a', encoding='utf-8') as log:
                    log.write(diagnostic)
            except OSError:
                sys.stderr.write(diagnostic)
            self.update(job_id, status='failed', stage='failed',
                        error=str(error) if isinstance(error, ValueError) else
                        'Không thể hoàn tất hoặc lưu đồ họa. Hãy thử lại ở mục 2.')
        finally:
            if process is not None:
                JobManager.kill_process(process)
                process.wait()
                process.stdout.close()
                from token_usage import finish_interrupted_calls
                finish_interrupted_calls(output, cancelled=self.read(job_id)['status'] == 'cancelled')
                if hasattr(self.state, 'replay_calls'):
                    self.state.replay_calls(job_id, output)
            with self.lock:
                if self.process is process:
                    self.process = None
                    self.process_job_id = None
