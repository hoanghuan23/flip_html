"""Create immutable screenplay revisions in the existing persistent script queue."""
import hashlib
import json
from pathlib import Path
import shutil
import uuid

from .jobs import now
from .state import PgState, screenplay_bytes, selected_version


class RevisionConflict(ValueError):
    pass


def latest_script(manager, project_id):
    if isinstance(manager.state, PgState):
        selected = selected_version(manager.state.storage, project_id, 'script')
        return manager.read(selected['id'].hex) if selected else None
    return max((job for job in manager.state.list() if job.get('projectId') == project_id
                and job.get('status') == 'succeeded'),
               key=lambda job: job.get('createdAt', job.get('updatedAt', '')), default=None)


def copy_references(source, target):
    path = source / 'references.json'
    if not path.is_file():
        return
    references = json.loads(path.read_text(encoding='utf-8'))
    for item in references:
        relative = Path(item['src'])
        original, destination = (source / relative).resolve(), (target / relative).resolve()
        if (relative.is_absolute() or not original.is_relative_to((source / 'assets').resolve())
                or not destination.is_relative_to((target / 'assets').resolve())
                or hashlib.sha256(original.read_bytes()).hexdigest() != item['sha256']):
            raise ValueError('Ảnh đính kèm không hợp lệ hoặc đã thay đổi.')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, destination)
    shutil.copy2(path, target / 'references.json')


def create_revision(manager, request):
    from .scripts import ACTIVE
    payload = request.model_dump()
    with manager.lock:
        if manager.stopping:
            raise RuntimeError('Máy chủ đang dừng. Hãy thử lại.')
        jobs = manager.state.list()
        for job in jobs:
            if job.get('projectId') == request.projectId and job.get('requestId') == request.requestId:
                saved = job.get('request') or json.loads((manager.directory(job['id']) / 'revision.json').read_text(encoding='utf-8'))
                if saved != payload:
                    raise RevisionConflict('Mã yêu cầu đã được dùng cho nội dung khác.')
                return job
        base = manager.read(request.baseScriptId)
        if base['projectId'] != request.projectId:
            raise RevisionConflict('Kịch bản không thuộc dự án hiện tại.')
        latest = latest_script(manager, request.projectId)
        if base['status'] != 'succeeded' or not latest or latest['id'] != base['id']:
            raise RevisionConflict('Kịch bản đã thay đổi. Hãy tải lại phiên bản mới nhất trước khi sửa.')
        if any(job.get('projectId') == request.projectId and job['status'] in ACTIVE for job in jobs):
            raise RevisionConflict('Chờ tác vụ kịch bản hiện tại hoàn tất trước khi sửa.')
        source_id = base['id']
        if request.operation == 'undo':
            source_id = base.get('baseScriptId')
            if not source_id:
                raise RevisionConflict('Không có lần sửa kịch bản để hoàn tác.')
            parent = manager.read(source_id)
            if parent['projectId'] != request.projectId or parent['status'] != 'succeeded':
                raise RevisionConflict('Không tìm thấy phiên bản kịch bản để hoàn tác.')
        source = manager.directory(source_id)
        raw = screenplay_bytes(manager.root.parent, source_id)
        script = json.loads(raw)
        from plant_kurzge import validate_generated
        from .scripts import project_script
        errors = validate_generated(script)
        if errors:
            raise ValueError('Kịch bản gốc không hợp lệ: ' + '; '.join(errors))
        project_script(script)
        if request.scope == 'scene' and request.sceneId not in {str(p['id']) for p in script['phases']}:
            raise ValueError('Không tìm thấy cảnh cần sửa.')
        job_id = uuid.uuid4().hex
        directory = manager.root / job_id
        directory.mkdir()
        try:
            copy_references(source, directory)
            shutil.copy2(source / 'input.txt', directory / 'input.txt')
            (directory / 'base_script.json').write_bytes(raw)
            if (source / 'render_config.json').is_file():
                shutil.copy2(source / 'render_config.json', directory / 'render_config.json')
            (directory / 'revision.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            job = {'id': job_id, 'projectId': request.projectId, 'baseScriptId': base['id'],
                   'requestId': request.requestId, 'instruction': request.instruction,
                   'scope': request.scope, 'sceneId': request.sceneId, 'operation': request.operation,
                   'status': 'queued', 'stage': 'queued', 'createdAt': now(), 'updatedAt': now(),
                   'styleId': base.get('styleId'), 'sourceContent': base.get('sourceContent'),
                   'imageBindings': base.get('imageBindings', []), 'request': payload, 'error': None, 'result': None}
            manager.write(job_id, job)
        except Exception:
            shutil.rmtree(directory)
            raise
        manager.submit_job(job_id)
        return job
