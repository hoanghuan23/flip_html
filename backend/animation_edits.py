"""Queue and publish edits to a complete video preview."""
import json
import shutil
import subprocess
import sys
import threading
import uuid

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from .image_store import IMAGE_ID, PROJECT, ImageBinding, image_metadata, resolve_images
from .jobs import ROOT, JobManager, now
from .output_paths import resolve_output
from .phase_edits import EditConflict, read_json
from .project_state import get_project_state
from .script_revisions import copy_references, latest_script
from .scripts import ACTIVE, ScriptJobManager, project_script
from .state import PgState, preview_record
from .users import worker_env
from render_engines import COMPILED_RENDERERS


class AnimationEditRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    projectId: str = Field(pattern=PROJECT)
    baseSnapshotId: str = Field(pattern=IMAGE_ID)
    requestId: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    instruction: str = Field(min_length=1, max_length=6000)
    referenceImageIds: list[Annotated[str, StringConstraints(pattern=IMAGE_ID)]] = Field(default_factory=list, max_length=4)


def animation_edit_summary(job):
    return {key: job.get(key) for key in ('id', 'baseSnapshotId', 'status', 'stage', 'error',
                                          'resultSnapshotId', 'message')}


class AnimationEditManager(ScriptJobManager):
    def __init__(self, storage, scripts, *, event_sink=None):
        super().__init__(storage, kind='animation_edits', label='chỉnh sửa animation', event_sink=event_sink)
        self.storage = storage
        self.scripts = scripts

    def block_conflict(self, project_id):
        if any(job['projectId'] == project_id and job['status'] in ACTIVE for job in self.state.list()):
            raise EditConflict('Chờ chỉnh sửa animation hoàn tất.')

    def check_source(self, project_id, snapshot_id, *, own_job=None):
        _, snapshot = preview_record(self.storage, snapshot_id)
        if snapshot.get('projectId') != project_id:
            raise FileNotFoundError(snapshot_id)
        state = get_project_state(self.storage, project_id)
        script = latest_script(self.scripts, project_id)
        if (not state.preview or state.preview['id'] != snapshot_id or not script
                or script['id'] != snapshot.get('scriptId') or snapshot.get('complete') is False
                or snapshot.get('renderer') not in COMPILED_RENDERERS):
            raise EditConflict('Cần bản HTML animation hoàn chỉnh và khớp kịch bản hiện hành.')
        if any(task.id != own_job for task in state.activeTasks):
            raise EditConflict('Chờ tác vụ hiện tại của dự án hoàn tất trước khi sửa animation.')
        return snapshot, script

    def references(self, request):
        ids = request.referenceImageIds
        if len(ids) != len(set(ids)):
            raise ValueError('Ảnh tham chiếu bị trùng.')
        indexed = image_metadata(self.storage, request.projectId, ids) if ids and isinstance(self.state, PgState) else {}
        bindings = []
        for image_id in ids:
            try:
                row = (indexed[image_id] if isinstance(self.state, PgState) else
                       read_json(self.storage / 'images' / request.projectId / image_id / 'image.json'))
            except (OSError, KeyError, ValueError) as error:
                raise FileNotFoundError(image_id) from error
            if row.get('kind') != 'reference':
                raise ValueError('Chỉ nhận ảnh đã tải lên dưới dạng tham chiếu.')
            bindings.append(ImageBinding(imageId=image_id, kind='reference', number=row['number']))
        # Upload numbers belong to their original batch. This endpoint selects
        # each attachment by its stable project-owned image ID.
        rows = [row for binding in bindings
                for row in resolve_images(self.storage, request.projectId, [binding], '')]
        if len(rows) != len(ids):
            raise FileNotFoundError('Ảnh tham chiếu không còn trên máy chủ.')
        return rows

    def create(self, request):
        with self.lock:
            payload = request.model_dump()
            if self.stopping:
                raise RuntimeError('Máy chủ đang dừng.')
            for job in self.state.list():
                if (job['projectId'], job.get('requestId')) == (request.projectId, request.requestId):
                    if job['request'] != payload:
                        raise EditConflict('Mã yêu cầu đã được dùng với nội dung khác.')
                    return animation_edit_summary(job)
            snapshot, _ = self.check_source(request.projectId, request.baseSnapshotId)
            references = self.references(request)
            from style_capabilities import input_issues, rejection
            output = resolve_output(self.storage / 'previews', request.baseSnapshotId)
            config_path = output / 'render_config.json'
            if config_path.is_file():
                context = read_json(config_path)
                if issues := input_issues(context, request.instruction, references):
                    raise rejection(context, issues)
            job_id = uuid.uuid4().hex
            directory = self.root / job_id
            directory.mkdir()
            attachments = []
            for row in references:
                filename = f"{row['id']}.{row['extension']}"
                shutil.copy2(row['path'], directory / filename)
                attachments.append({'id': row['id'], 'filename': filename})
            job = {'id': job_id, **payload, 'request': payload, 'baseScriptId': snapshot['scriptId'],
                   'editedScriptId': uuid.uuid4().hex, 'attachments': attachments, 'createdAt': now(),
                   'updatedAt': now(), 'status': 'queued', 'stage': 'queued', 'error': None}
            self.write(job_id, job)
            self.submit_job(job_id)
            return animation_edit_summary(job)

    def run(self, job_id):
        process = timer = None
        directory = self.root / job_id
        try:
            with self.lock:
                if self.stopping:
                    return
                self.update(job_id, status='running', stage='analyzing')
                self.state.hand_off(job_id, directory)
                with (directory / 'worker.log').open('a', encoding='utf-8') as log:
                    process = subprocess.Popen([sys.executable, '-u', '-m', 'backend.animation_edit_worker', str(directory)],
                        cwd=ROOT, stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf-8',
                        start_new_session=True, env=worker_env(self.state, job_id))
                self.process, self.process_job_id = process, job_id
            timer = threading.Timer(1800, JobManager.kill_process, (process,))
            timer.start()
            outcome = {}
            for line in process.stdout:
                event = json.loads(line)
                if event.get('usageCall'):
                    self.state.save_call(job_id, event['usageCall'])
                if event.get('stage'):
                    self.update(job_id, stage=event['stage'])
                if event.get('status'):
                    outcome = event
            if process.wait() or outcome.get('status') != 'succeeded':
                raise ValueError(outcome.get('error', 'Tác vụ chỉnh sửa đã dừng hoặc quá thời gian.'))
            result = read_json(directory / 'result.json')
            with self.lock:
                job = self.read(job_id)
                self.check_source(job['projectId'], job['baseSnapshotId'], own_job=job_id)
                if result.get('snapshot'):
                    self.publish(job, result)
                else:
                    self.update(job_id, status='succeeded', stage='completed', message=result['message'])
        except Exception as error:
            message = str(error) if isinstance(error, ValueError) else 'Không thể hoàn tất chỉnh sửa animation.'
            self.update(job_id, status='failed', stage='failed', error=message)
        finally:
            if timer:
                timer.cancel()
            if process is not None:
                JobManager.kill_process(process)
                process.wait()
                process.stdout.close()
            with self.lock:
                self.process = self.process_job_id = None

    def publish(self, job, result):
        snapshot = result['snapshot']
        job_id, script_id = job['id'], job['editedScriptId']
        if (snapshot['id'], snapshot['scriptId'], snapshot['projectId']) != (job_id, script_id, job['projectId']):
            raise ValueError('Kết quả chỉnh sửa không khớp dự án.')
        output = resolve_output(self.storage / 'previews', job_id)
        base_script = self.scripts.read(job['baseScriptId'])
        source = self.scripts.directory(base_script['id'])
        target = self.scripts.directory(script_id)
        target.mkdir()
        for filename in ('kich_ban.json', 'render_config.json'):
            shutil.copy2(output / filename, target / filename)
        copy_references(source, target)
        content = (source / 'input.txt').read_text(encoding='utf-8') if (source / 'input.txt').is_file() else base_script.get('sourceContent', '')
        (target / 'input.txt').write_text(content, encoding='utf-8')
        script = {'id': script_id, 'projectId': job['projectId'], 'baseScriptId': base_script['id'],
                  'animationEditId': job_id, 'sourceContent': content, 'styleId': snapshot['styleId'],
                  'imageBindings': base_script.get('imageBindings', []), 'result': project_script(read_json(target / 'kich_ban.json')),
                  'status': 'succeeded', 'stage': 'completed', 'createdAt': now(), 'updatedAt': now(), 'error': None}
        if not isinstance(self.state, PgState):
            self.scripts.write(script_id, script)
        self.update(job_id, status='succeeded', stage='completed', resultSnapshotId=job_id,
                    snapshot=snapshot, scriptJob=script, message=result['message'])
