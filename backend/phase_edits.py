"""Persistent, serialized conversations and immutable preview revisions."""
import hashlib
import io
import json
import re
import subprocess
import sys
import threading
import uuid
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .output_paths import resolve_output
from .image_store import decode_image
from .jobs import JobManager, ROOT, now
from .scripts import ACTIVE, ScriptJobManager

ID = r'^[a-f0-9]{32}$'


class EditConflict(ValueError):
    pass


class OpenEdit(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    snapshotId: str = Field(pattern=ID)


class EditImage(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    dataUrl: str = Field(max_length=5 * 1024 * 1024 * 4 // 3 + 128)
    useAs: Literal['reference', 'asset'] = 'reference'


class EditRevision(BaseModel):
    revision: int = Field(ge=0, strict=True)
    requestId: str = Field(pattern=ID)


class EditMessage(EditRevision):
    text: str = Field(default='', max_length=4000)
    images: list[EditImage] = Field(default_factory=list, max_length=5)
    time: float = Field(default=0, ge=0, allow_inf_nan=False)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def checked_id(value):
    if not re.fullmatch(ID, value):
        raise FileNotFoundError(value)
    return value


def prepare_images(uploads):
    """Validate the entire batch before persisting any conversation changes."""
    prepared = []
    for upload in uploads:
        try:
            raw, extension = decode_image(upload.dataUrl)
            with Image.open(io.BytesIO(raw)) as image:
                if image.width * image.height > 32_000_000:
                    raise ValueError('Ảnh nhận tối đa 32 triệu điểm ảnh.')
                image = ImageOps.exif_transpose(image)
                image.thumbnail((2048, 2048))
                output = io.BytesIO()
                image.convert('RGBA' if 'A' in image.getbands() else 'RGB').save(output, format='PNG')
                prepared.append((upload, raw, extension, output.getvalue()))
        except Image.DecompressionBombError as error:
            raise ValueError('Ảnh có kích thước quá lớn.') from error
    if sum(len(row[3]) for row in prepared) > 20 * 1024 * 1024:
        raise ValueError('Tổng ảnh tham khảo sau chuẩn hóa tối đa 20 MB mỗi lượt.')
    return prepared


def validate_edit_source(output, snapshot):
    """Check saved artifacts, independently of today's generation-cache identity.

    An engine update invalidates generation caches, but does not invalidate a
    self-contained, previously checked bundle. New edits are still compiled and
    checked against the current runtime before a new snapshot is published.
    """
    from render_engines import engine_for_context
    context = read_json(output / 'render_config.json')
    script = read_json(output / 'kich_ban.json')
    engine = engine_for_context(context)
    if context.get('render_engine', 'motion-canvas') != 'motion-canvas':
        engine.validate_published(output, script, snapshot['revision'], context)
        return
    if snapshot.get('renderer') != engine.VERSION or snapshot.get('complete') is False:
        raise ValueError('Preview không phải bản Motion Canvas hoàn chỉnh.')
    phases = script['phases']
    published = snapshot['phases']
    if not phases or len(phases) != len(published):
        raise ValueError('Danh sách phase không khớp snapshot.')
    from png_assets import embedded_assets
    from character_media import load_media
    assets = engine.load_assets(output)
    embedded_assets(output, assets)
    load_media(output, script, assets)
    for index, (phase, row) in enumerate(zip(phases, published), 1):
        if (row['id'] != str(phase['id']) or row['duration'] != phase['duration']
                or row['name'] != phase['name']):
            raise ValueError('Phase không khớp snapshot.')
        engine.validate_phase(output, index, phase, snapshot['revision'])
        if phase.get('audio'):
            audio = phase['audio']
            path = (output / audio['src']).resolve()
            if (not path.is_relative_to((output / 'assets/audio').resolve())
                    or hashlib.sha256(path.read_bytes()).hexdigest() != audio['sha256']):
                raise ValueError('Audio đã thay đổi sau khi dựng cảnh.')


class PhaseEditManager(ScriptJobManager):
    def __init__(self, storage):
        super().__init__(storage, kind='phase_edits', label='chỉnh sửa phase')
        self.storage = storage
        for path in self.root.glob('*/job.json'):
            session = read_json(path)
            operation = session.get('operation')
            if operation and session['status'] == 'failed':
                record = path.parent / 'operations' / operation['id'] / 'operation.json'
                if record.exists() and read_json(record).get('status') in ACTIVE:
                    self.record_operation(session, status='failed', error=session.get('error'))

    def record_operation(self, session, **changes):
        """Append operation evidence for 2D only; old conversations remain readable."""
        if not session['snapshot'].get('renderer', '').startswith('motion-canvas-'):
            return
        operation = session['operation']
        path = self.root / session['id'] / 'operations' / operation['id'] / 'operation.json'
        record = read_json(path) if path.exists() else {
            **operation, 'sequence': session['revision'], 'createdAt': now(),
            'userMessageId': None if operation['undo'] else operation['id'],
            'type': 'undo' if operation['undo'] else 'message',
            'request': next((m['text'] for m in reversed(session['threads'][operation['phaseId']]['messages'])
                             if m['id'] == operation['id']), None),
        }
        record.update(changes, updatedAt=now())
        write_json(path, record)

    def open(self, request):
        with self.lock:
            snapshot = read_json(resolve_output(self.storage / 'previews', request.snapshotId) / 'snapshot.json')
            if snapshot.get('projectId') != request.projectId:
                raise EditConflict('Preview không thuộc dự án hiện tại.')
            for path in self.root.glob('*/job.json'):
                session = read_json(path)
                if session['projectId'] == request.projectId and request.snapshotId in session['snapshotIds']:
                    return session
            succeeded = any(job.get('snapshotId') == request.snapshotId and job.get('status') == 'succeeded'
                            for job in (read_json(p) for p in (self.storage / 'exports').glob('*/job.json')))
            if not succeeded:
                raise EditConflict('Xuất video thành công trước khi sửa phase.')
            try:
                output = resolve_output(self.storage / 'previews', request.snapshotId)
                validate_edit_source(output, snapshot)
                if snapshot.get('complete') is False:
                    raise ValueError('Preview chưa hoàn tất.')
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise EditConflict('Preview này thiếu source hoặc tài nguyên hợp lệ. Bấm “Tạo” để có preview hỗ trợ chỉnh sửa.') from error
            session_id = uuid.uuid4().hex
            session = {'id': session_id, 'projectId': request.projectId, 'rootSnapshotId': request.snapshotId,
                       'snapshotIds': [request.snapshotId], 'snapshot': snapshot, 'revision': 0,
                       'status': 'idle', 'stage': 'idle', 'error': None, 'createdAt': now(), 'updatedAt': now(),
                       'threads': {p['id']: {'messages': [], 'history': []} for p in snapshot['phases']},
                       'requests': {}, 'operation': None, 'tokenUsage': {}}
            (self.root / session_id).mkdir()
            self.write(session_id, session)
            return session

    def submit(self, session_id, phase_id, request, *, undo=False):
        with self.lock:
            session = self.read(checked_id(session_id))
            if phase_id not in session['threads']:
                raise FileNotFoundError(phase_id)
            body = request.model_dump()
            key = hashlib.sha256(json.dumps([phase_id, undo, body], sort_keys=True).encode()).hexdigest()
            previous = session['requests'].get(request.requestId)
            if previous:
                if previous != key:
                    raise EditConflict('Mã yêu cầu đã được dùng với nội dung khác.')
                return session
            if self.stopping or session['status'] in ACTIVE:
                raise EditConflict('Đang sửa một phase. Hãy chờ hoàn tất.')
            if request.revision != session['revision']:
                raise EditConflict('Phiên sửa đã thay đổi. Đã tải lại bản mới nhất, hãy gửi lại yêu cầu.')
            thread = session['threads'][phase_id]
            if undo and not thread['history']:
                raise EditConflict('Phase này chưa có lần sửa để hoàn tác.')
            if not undo and not request.text.strip() and not request.images:
                raise ValueError('Nhập yêu cầu hoặc thêm ảnh.')
            phase = next(p for p in session['snapshot']['phases'] if p['id'] == phase_id)
            if not undo and request.time > phase['duration']:
                raise ValueError('Thời điểm preview nằm ngoài phase.')
            images = []
            for upload, raw, extension, thumbnail in prepare_images([] if undo else request.images):
                image_id = uuid.uuid4().hex
                directory = self.root / session_id / 'images' / image_id
                directory.mkdir(parents=True)
                (directory / f'original.{extension}').write_bytes(raw)
                (directory / 'reference.png').write_bytes(thumbnail)
                item = {'id': image_id, 'filename': upload.filename, 'useAs': upload.useAs,
                        'extension': extension, 'url': f'/api/phase-edits/{session_id}/images/{image_id}'}
                write_json(directory / 'image.json', item)
                images.append(item)
            if not undo:
                thread['messages'].append({'id': request.requestId, 'role': 'user', 'text': request.text.strip(),
                                           'images': images, 'time': request.time})
            session['requests'][request.requestId] = key
            session.update(revision=session['revision'] + 1, status='queued', stage='queued', error=None,
                           operation={'id': request.requestId, 'phaseId': phase_id, 'undo': undo,
                                      'baseSnapshotId': session['snapshot']['id']})
            self.record_operation(session, status='queued')
            self.write(session_id, session)
            self.executor.submit(self.run, session_id)
            return session

    def run(self, session_id):
        process = None
        timer = None
        try:
            with self.lock:
                if self.stopping:
                    return
                session = self.update(session_id, status='running', stage='analyzing')
                self.record_operation(session, status='running')
                operation = session['operation']
                process = subprocess.Popen([sys.executable, '-u', '-m', 'backend.phase_edit_worker',
                                            str(self.root / session_id)], cwd=ROOT, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL, text=True, encoding='utf-8', start_new_session=True)
                self.process = process
                self.process_job_id = session_id
            timer = threading.Timer(1800, lambda: JobManager.kill_process(process))
            timer.start()
            outcome = None
            for line in process.stdout:
                event = json.loads(line)
                if event.get('stage'):
                    self.update(session_id, stage=event['stage'])
                if event.get('tokenUsage') is not None:
                    self.update(session_id, tokenUsage=event['tokenUsage'])
                if event.get('status'):
                    outcome = event
            if process.wait() or not outcome or outcome['status'] != 'succeeded':
                raise ValueError((outcome or {}).get('error', 'Tiến trình sửa phase đã dừng hoặc quá thời gian. Hãy thử lại.'))
            result = read_json(self.root / session_id / 'operations' / operation['id'] / 'result.json')
            self.accept_result(session_id, operation, result)
        except Exception as error:
            with self.lock:
                failed = self.update(session_id, status='failed', stage='failed',
                            error=str(error).replace(str(self.storage), '[lưu trữ]').replace(str(ROOT), '[dự án]'))
                self.record_operation(failed, status='failed', error=failed['error'])
        finally:
            if timer:
                timer.cancel()
            if process:
                JobManager.kill_process(process)
                process.wait()
                process.stdout.close()
            with self.lock:
                if self.process is process:
                    self.process = None
                    self.process_job_id = None

    def accept_result(self, session_id, operation, result):
        with self.lock:
            session = self.read(session_id)
            if session['operation']['id'] != operation['id']:
                raise EditConflict('Kết quả không thuộc lượt sửa hiện tại.')
            thread = session['threads'][operation['phaseId']]
            if result.get('snapshot'):
                snapshot = result['snapshot']
                if snapshot['projectId'] != session['projectId'] or snapshot.get('editSessionId') != session_id:
                    raise ValueError('Snapshot không thuộc phiên sửa hiện tại.')
                if operation['undo']:
                    thread['history'].pop()
                else:
                    thread['history'].append(operation['baseSnapshotId'])
                session['snapshot'] = snapshot
                session['snapshotIds'].append(snapshot['id'])
            message_id = uuid.uuid4().hex
            thread['messages'].append({'id': message_id, 'role': 'assistant',
                                       'text': result['message'], 'images': []})
            session.update(status='succeeded', stage='completed', error=None, updatedAt=now())
            self.record_operation(session, status='succeeded', assistantMessageId=message_id,
                                  resultSnapshotId=result.get('snapshot', {}).get('id'),
                                  type='undo' if operation['undo'] else 'edit' if result.get('snapshot') else 'answer')
            self.write(session_id, session)
            return session

    def close(self):
        super().close()
        for path in self.root.glob('*/job.json'):
            session = read_json(path)
            if session.get('operation') and session['status'] == 'failed':
                record = path.parent / 'operations' / session['operation']['id'] / 'operation.json'
                if record.exists() and read_json(record).get('status') in ACTIVE:
                    self.record_operation(session, status='failed', error=session.get('error'))
