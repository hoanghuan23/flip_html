"""Persistent screenplay jobs; AI runs in a separate, stoppable process."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import threading
import traceback
import uuid

from pydantic import ValidationError

from .jobs import ROOT, JobManager, now
from .models import Scene, ScriptRequest
from .image_store import resolve_images
import shutil
from .illustrations import MENTION
from .output_paths import named_output, resolve_output
from .state import PgState, job_state
from .users import run_in_slot, worker_env
from .codex_cli import WORKSPACE_ENV

ACTIVE = ('queued', 'running')


def project_script(script):
    """Validate UI compatibility, then extract without altering the AI source."""
    title = script.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError('Tiêu đề kịch bản phải có nội dung và tối đa 160 ký tự.')
    phases = script['phases']
    if not 1 <= len(phases) <= 100:
        raise ValueError('Giao diện hỗ trợ từ 1 đến 100 cảnh.')
    scenes = []
    for phase in phases:
        scene = {'id': str(phase['id']), 'name': phase.get('name'),
                 'narration': phase.get('narration'), 'description': phase.get('description'),
                 'duration': phase['duration']}
        # Preserve upload membership even when AI descriptions omit @image_N.
        # The source is phase-local; never infer it from the whole screenplay.
        visual = (phase.get('source') or {}).get('animation', phase.get('description', ''))
        numbers = {int(match[1]) for match in MENTION.finditer(visual)}
        numbers.update(event['number'] for event in phase.get('illustration_events', [])
                       if event.get('operation') != 'hide')
        if phase.get('background_image') is not None:
            numbers.add(phase['background_image'])
        scene['illustrationNumbers'] = sorted(numbers)
        if 'voiceover' in phase:
            scene['voiceover'] = phase['voiceover']
        for field in ('annotations', 'duration_status'):
            if field in phase:
                scene[field] = phase[field]
        try:
            Scene.model_validate(scene)
        except ValidationError as error:
            details = '; '.join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
            raise ValueError(f"Phase {phase['id']} không phù hợp giao diện: {details}") from error
        scenes.append(scene)
    if sum(scene['duration'] for scene in scenes) > 1800:
        raise ValueError('Giao diện hỗ trợ tổng thời lượng tối đa 30 phút.')
    result = {'title': title, 'scenes': scenes}
    for field in ('input_type', 'research', 'warnings'):
        if field in script:
            result[field] = script[field]
    return result


def validate_for_ui(script):
    try:
        project_script(script)
        return []
    except ValueError as error:
        return [str(error)]


class ScriptJobManager:
    def __init__(self, storage: Path, *, kind='scripts', label='kịch bản', event_sink=None):
        self.root = storage / kind
        self.state = job_state(storage, kind)
        self.label = label
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=kind)
        self.process = None
        self.process_job_id = None
        self.agent_workspaces = {}
        self.stopping = False
        self.event_sink = event_sink
        for data in self.state.list():
            if data['status'] in ACTIVE:
                from token_usage import finish_interrupted_calls
                usage_root = storage / ('previews' if kind == 'graphics' else kind)
                finish_interrupted_calls(resolve_output(usage_root, data['id']))
                if isinstance(self.state, PgState):
                    self.state.replay_calls(data['id'])
                self.update(data['id'], status='failed', stage='failed', storageStatus='interrupted',
                            error=f'Máy chủ đã khởi động lại. Hãy tạo lại {self.label}.')

    def directory(self, job_id):
        return resolve_output(self.root, job_id)

    def read(self, job_id):
        with self.lock:
            return self.state.read(job_id)

    def submit_job(self, job_id):
        self.executor.submit(run_in_slot, self, self.root.name, self.run, job_id)

    def write(self, job_id, data):
        self.state.write(job_id, data)
        if self.event_sink:
            self.event_sink(data.get('projectId'))

    def update(self, job_id, **changes):
        with self.lock:
            data = self.read(job_id)
            # A late worker event must never revive a cancelled job.
            if data['status'] == 'cancelled':
                return data
            data.update(changes, updatedAt=now())
            self.write(job_id, data)
            return data

    def cancel(self, job_id):
        with self.lock:
            job = self.read(job_id)
            if job['status'] in (*ACTIVE, 'awaiting_confirmation'):
                self.agent_workspaces.pop(job_id, None)
                job = self.update(job_id, status='cancelled', stage='cancelled',
                                  error=None, completedAt=now())
                if self.process_job_id == job_id:
                    JobManager.kill_process(self.process)
            return job

    def create(self, request: ScriptRequest, *, style_context=None, agent_workspace=None):
        with self.lock:
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng. Hãy thử lại.')
            for job in self.state.list():
                if job['projectId'] == request.projectId and job['status'] in ACTIVE:
                    return job
            images = resolve_images(self.root.parent, request.projectId, request.images, request.content)
            if style_context is None and request.styleId:
                from render_style import load_render_style
                style_context = load_render_style(request.styleId)
            job_id = uuid.uuid4().hex
            directory = self.root / job_id
            directory.mkdir()
            (directory / 'input.txt').write_text(request.content, encoding='utf-8')
            if style_context is not None:
                (directory / 'render_config.json').write_text(json.dumps(style_context, ensure_ascii=False), encoding='utf-8')
            if images:
                assets = directory / 'assets' / 'illustrations'
                assets.mkdir(parents=True)
                manifest = []
                for item in images:
                    filename = f"image_{item['number']}.{item['extension']}"
                    shutil.copy2(item['path'], assets / filename)
                    manifest.append({key: item[key] for key in ('number', 'kind', 'filename', 'sha256')})
                    manifest[-1]['name'] = f"image_{item['number']}"
                    manifest[-1]['src'] = f'assets/illustrations/{filename}'
                (directory / 'references.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
            job = {'id': job_id, 'projectId': request.projectId, 'sourceContent': request.content,
                   'imageBindings': [item.model_dump() for item in request.images], 'status': 'queued',
                   'stage': 'queued', 'createdAt': now(), 'updatedAt': now(),
                   'error': None, 'result': None}
            if request.styleId:
                job['styleId'] = request.styleId
            self.write(job_id, job)
            if agent_workspace is not None:
                self.agent_workspaces[job_id] = agent_workspace
            self.submit_job(job_id)
            return job

    def worker_environment(self, job_id):
        env = worker_env(self.state, job_id)
        workspace = self.agent_workspaces.pop(job_id, None)
        if workspace is not None and workspace.is_dir():
            env[WORKSPACE_ENV] = str(workspace)
        return env

    def run(self, job_id):
        process = None
        try:
            with self.lock:
                if self.stopping or self.read(job_id)['status'] == 'cancelled':
                    return
                job = self.update(job_id, status='running', stage='validating')
                env = self.worker_environment(job_id)
                self.state.hand_off(job_id, self.directory(job_id))
                (self.directory(job_id) / 'saved_steps.json').write_text(
                    json.dumps(self.state.saved_steps(job.get('projectId')), ensure_ascii=False), encoding='utf-8')
                worker = 'backend.script_revision_worker' if self.read(job_id).get('baseScriptId') else 'backend.script_worker'
                process = subprocess.Popen(
                    [sys.executable, '-u', '-m', worker, str(self.directory(job_id))],
                    cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding='utf-8', start_new_session=True, env=env,
                )
                self.process = process
                self.process_job_id = job_id
            outcome = None
            for line in process.stdout:
                event = json.loads(line)
                if event.get('usageCall'):
                    self.state.save_call(job_id, event['usageCall'])
                if isinstance(event.get('tokenUsage'), dict):
                    self.update(job_id, tokenUsage=event['tokenUsage'])
                if event.get('savedStep'):
                    step = event['savedStep']
                    self.state.save_step(job_id, step['name'], step['hash'], step['data'])
                if event.get('stage') in ('validating', 'classifying', 'researching', 'generating', 'normalizing', 'saving'):
                    self.update(job_id, stage=event['stage'])
                if event.get('status') in ('succeeded', 'rejected', 'failed'):
                    outcome = event
            code = process.wait()
            if outcome is None or (code != 0 and outcome['status'] == 'succeeded'):
                raise RuntimeError('Tiến trình AI đã dừng. Hãy tạo lại kịch bản.')
            if outcome['status'] == 'succeeded':
                # Success is published only after the canonical JSON exists and passes checks.
                from plant_kurzge import validate_generated
                script = json.loads((self.directory(job_id) / 'kich_ban.json').read_text(encoding='utf-8'))
                errors = validate_generated(script)
                if errors:
                    raise ValueError('\n'.join(errors))
                result = project_script(script)
                # The worker has exited, so no open output files move beneath it.
                # Publish success only once the readable directory is in place.
                with self.lock:
                    job = self.read(job_id)
                    if job.get('baseScriptId'):
                        from .script_revisions import latest_script
                        latest = latest_script(self, job['projectId'])
                        if not latest or latest['id'] != job['baseScriptId']:
                            raise ValueError('Kịch bản đã thay đổi trong lúc sửa. Bản sửa này chưa được áp dụng.')
                        result['sourceContent'] = (self.directory(job_id) / 'input.txt').read_text(encoding='utf-8')
                    directory = self.directory(job_id)
                    directory.rename(named_output(self.root, job_id, result['title']))
                    self.update(job_id, status='succeeded', stage='completed',
                                result=result, error=None)
            else:
                self.update(job_id, status=outcome['status'], stage=outcome['status'],
                            error=outcome['error'], result=None)
        except Exception as error:
            with (self.directory(job_id) / 'worker.log').open('a', encoding='utf-8') as log:
                log.write(traceback.format_exc())
            self.update(job_id, status='failed', stage='failed', result=None,
                        error=str(error) if isinstance(error, ValueError) else
                        'Không thể hoàn tất hoặc lưu kịch bản. Hãy kiểm tra máy chủ và thử lại.')
        finally:
            if process is not None:
                JobManager.kill_process(process)
                process.wait()
                if process.stdout:
                    process.stdout.close()
                from token_usage import finish_interrupted_calls
                output = self.directory(job_id)
                finish_interrupted_calls(output, cancelled=self.read(job_id)['status'] == 'cancelled')
                if isinstance(self.state, PgState):
                    self.state.replay_calls(job_id, output)
            with self.lock:
                if self.process is process:
                    self.process = None
                    self.process_job_id = None

    def close(self):
        with self.lock:
            self.stopping = True
            JobManager.kill_process(self.process)
        self.executor.shutdown(wait=True, cancel_futures=True)
        for job in self.state.list():
            if job['status'] in ACTIVE:
                self.update(job['id'], status='failed', stage='failed',
                            error=f'Máy chủ đã dừng. Hãy tạo lại {self.label}.')
