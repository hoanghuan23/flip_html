"""Local upload UI and a serial, persistent queue for the isolated kit experiment."""
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import tempfile
import threading
from typing import Literal
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .pipeline import load_source, run, write_bytes, write_json
from .chat import run_chat
from .catalog import custom_results, safe_file
from .part_storage import canonical_path, layer_path, migrate_kit
from .prompts import PARTS

HERE = Path(__file__).resolve().parent
MAX_BYTES = 5 * 1024 * 1024
MAX_BODY = 4 * (MAX_BYTES * 4 // 3 + 128) + 8192
VIEWS = ('front', 'back', 'left', 'right')
BUSY = {'queued', 'running'}


def now():
    return datetime.now(timezone.utc).isoformat()


class UploadImage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    view: Literal['front', 'back', 'left', 'right']
    filename: str = Field(min_length=1, max_length=255)
    dataUrl: str = Field(min_length=1, max_length=MAX_BYTES * 4 // 3 + 128)


class Upload(BaseModel):
    model_config = ConfigDict(extra='forbid')
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    dataUrl: str | None = Field(default=None, min_length=1, max_length=MAX_BYTES * 4 // 3 + 128)
    images: list[UploadImage] | None = Field(default=None, min_length=1, max_length=4)
    name: str = Field(min_length=1, max_length=80)
    pack: Literal['smoke', 'basic'] = 'smoke'
    stage: Literal['master', 'all'] = 'master'
    skipReview: bool = False

    @model_validator(mode='after')
    def validate_images(self):
        if self.images is None:
            if self.filename is None or self.dataUrl is None:
                raise ValueError('Hãy chọn ảnh trước của nhân vật.')
        else:
            if self.filename is not None or self.dataUrl is not None:
                raise ValueError('Chỉ dùng một định dạng tải ảnh.')
            views = [image.view for image in self.images]
            if 'front' not in views or len(set(views)) != len(views):
                raise ValueError('Cần ảnh trước và tối đa một ảnh cho mỗi góc nhìn.')
        return self


class Continue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stage: Literal['master', 'all'] = 'all'
    regenerate: list[str] = Field(default_factory=list, max_length=20)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=4000)
    basePresetId: str | None = Field(default=None, max_length=100)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def public_file(relative):
    if any(part in ('.', '..') or part.startswith('.') for part in relative.split('/')):
        return False
    relative = canonical_path(relative)
    if relative in {'source.png', 'master.png', 'previews/contact_sheet.png',
                    'index.html', 'character_presets.json', 'layout.json', 'report.json'}:
        return True
    return bool(re.fullmatch(
        r'(?:parts|_internal/layers)/(?:HEAD|HAND|LEG|SUIT)/[^/]+\.png'
        r'|previews/[^/]+\.png'
        r'|previews/animations/[a-f0-9]{32}/(?:sprites\.png|contact_sheet\.png|animation\.json)', relative))


class JobManager:
    def __init__(self, root, runner=run, chat_runner=run_chat):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.runner = runner
        self.chat_runner = chat_runner
        self.lock = threading.RLock()
        self.queue = Queue()
        self.closed = False
        for path in self.root.glob('*/job.json'):
            item = read_json(path)
            if item['status'] in BUSY:
                item.update(status='interrupted', updatedAt=now(),
                            error='Server đã dừng khi đang xử lý. Bấm Chạy tiếp để dùng lại kết quả đã lưu.')
                write_json(path, item)
                if item.get('workKind') == 'chat':
                    self.update_assistant(item['id'], item['activeTurnId'], status='interrupted',
                                          text='Lượt tạo này đã gián đoạn. Bấm Chạy tiếp để hoàn thành.')
            migrate_kit(path.parent / 'kit')
        self.worker = threading.Thread(target=self.work, name='character-kit-lab', daemon=True)
        self.worker.start()

    def directory(self, job_id):
        if not re.fullmatch(r'[a-f0-9]{32}', job_id):
            raise HTTPException(404, 'Không tìm thấy lượt thử nghiệm.')
        path = self.root / job_id
        if not (path / 'job.json').is_file():
            raise HTTPException(404, 'Không tìm thấy lượt thử nghiệm.')
        return path

    def read(self, job_id):
        return read_json(self.directory(job_id) / 'job.json')

    def save(self, item):
        write_json(self.root / item['id'] / 'job.json', item)

    def read_chat(self, job_id):
        path = self.directory(job_id) / 'chat.json'
        return read_json(path) if path.exists() else {'messages': []}

    def update_assistant(self, job_id, turn_id, **values):
        conversation = self.read_chat(job_id)
        for message in conversation['messages']:
            if message['id'] == 'assistant-' + turn_id:
                message.update(values)
        write_json(self.directory(job_id) / 'chat.json', conversation)

    def view(self, job_id):
        with self.lock:
            item = self.read(job_id)
            directory = self.directory(job_id)
            kit = directory / 'kit'
            item['sourceUrl'] = f'/api/jobs/{job_id}/source'
            item['sourceImages'] = [
                {**image, 'url': f'/api/jobs/{job_id}/source/{image["view"]}'}
                for image in item.get('sources', [])]
            item['files'] = []
            layout_path = kit / 'layout.json'
            layout = read_json(layout_path) if layout_path.exists() else {'parts': {}}
            config_path = kit / 'character_presets.json'
            config = read_json(config_path) if config_path.exists() else None
            active_layers = None if config is None else {
                layout['parts'][relative].get('source_layer')
                for preset in config['presets'].values() for relative in preset['parts'].values()
                if relative in layout['parts']}
            by_layer = {part['source_layer']: part for part in layout['parts'].values() if part.get('source_layer')}
            part_keys = {layer_path(part[1]): key for key, part in PARTS.items()}
            seen_layers = set()
            for path in sorted(kit.rglob('*')) if kit.exists() else []:
                relative = path.relative_to(kit).as_posix()
                if path.is_file() and public_file(relative) and path.resolve().is_relative_to(kit.resolve()):
                    if active_layers is not None and relative.startswith('_internal/layers/') and relative not in active_layers:
                        continue
                    is_preview = path.parent == kit / 'previews' and path.name != 'contact_sheet.png'
                    if config is not None and is_preview and path.stem not in config['presets']:
                        continue
                    row = {'file': relative, 'url': f'/api/jobs/{job_id}/files/{relative}'}
                    if is_preview:
                        row['kind'] = 'preview'
                    if relative in by_layer:
                        meta = by_layer[relative]
                        # Also collapse legacy saved copies in the gallery.
                        fingerprint = (meta.get('role'), meta.get('full_sha256'))
                        if fingerprint[1]:
                            if fingerprint in seen_layers:
                                continue
                            seen_layers.add(fingerprint)
                        row.update(kind='part', slot=meta.get('role'), partKey=meta.get('part_key') or part_keys.get(relative), turnId=meta.get('turn_id'))
                    item['files'].append(row)
            report = kit / 'report.json'
            item['report'] = read_json(report) if report.exists() else None
            item['chat'] = self.read_chat(job_id)['messages'][-100:]
            item['canChat'] = (kit / 'master.png').is_file() and (kit / '_internal/identity.json').is_file()
            names = {result['presetId']: result['name'] for result in custom_results(kit)}
            item['presets'] = [{'id': key, 'name': names.get(key, key), 'description': value['description']}
                               for key, value in config['presets'].items()] if config is not None else []
            return item

    def list(self):
        with self.lock:
            items = [read_json(path) for path in self.root.glob('*/job.json')]
            return sorted(items, key=lambda row: row['createdAt'], reverse=True)[:40]

    def delete(self, job_id):
        with self.lock:
            directory = self.directory(job_id)
            if directory.is_symlink() or directory.resolve().parent != self.root:
                raise HTTPException(404, 'Không tìm thấy lượt thử nghiệm.')
            if self.read(job_id)['status'] in BUSY:
                raise HTTPException(409, 'Hãy chờ lượt thử nghiệm xử lý xong rồi xóa.')
            shutil.rmtree(directory)
        return {'deleted': job_id}

    def normalize_upload(self, image):
        match = re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})', image.dataUrl)
        if not match:
            raise ValueError('Chỉ nhận PNG, JPG hoặc WEBP dạng ảnh.')
        try:
            raw = base64.b64decode(match[1], validate=True)
        except ValueError as error:
            raise ValueError('Không đọc được dữ liệu ảnh.') from error
        if not raw or len(raw) > MAX_BYTES:
            raise ValueError('Ảnh phải có dữ liệu và không quá 5 MB.')
        with tempfile.TemporaryDirectory(prefix='kit-upload-') as temporary:
            source = Path(temporary) / 'upload'
            source.write_bytes(raw)
            return load_source(source)

    def create(self, request):
        if not request.name.strip():
            raise ValueError('Hãy nhập tên nhân vật.')
        images = request.images or [UploadImage(view='front', filename=request.filename, dataUrl=request.dataUrl)]
        by_view = {image.view: image for image in images}
        images = [by_view[view] for view in VIEWS if view in by_view]
        normalized = {image.view: self.normalize_upload(image) for image in images}
        job_id = uuid.uuid4().hex
        item = {'id': job_id, 'name': request.name.strip(), 'filename': by_view['front'].filename,
                'sources': [{'view': image.view, 'filename': image.filename} for image in images] if request.images else [],
                'characterId': 'kit-' + job_id[:12], 'pack': request.pack, 'stage': request.stage,
                'skipReview': request.skipReview, 'status': 'queued', 'createdAt': now(),
                'updatedAt': now(), 'events': [], 'error': None, 'regenerate': []}
        with self.lock:
            if self.closed:
                raise HTTPException(503, 'Server đang dừng. Hãy thử lại.')
            target = self.root / job_id
            target.mkdir()
            write_bytes(target / 'input.png', normalized['front'])
            for view, data in normalized.items():
                if view != 'front':
                    write_bytes(target / 'inputs' / (view + '.png'), data)
            self.save(item)
            self.queue.put((job_id, False))
        return self.view(job_id)

    def resume(self, job_id, request):
        with self.lock:
            item = self.read(job_id)
            if self.closed:
                raise HTTPException(503, 'Server đang dừng. Hãy thử lại.')
            if item['status'] in BUSY:
                raise HTTPException(409, 'Lượt thử nghiệm này đang được xử lý.')
            valid = {'master', 'identity'}
            if set(request.regenerate) - valid:
                raise ValueError('Luồng mới chỉ tạo lại dáng chuẩn, không tách bộ phận.')
            retry_chat = item.get('workKind') == 'chat' and item['status'] in ('failed', 'interrupted') and not request.regenerate
            if retry_chat:
                self.update_assistant(job_id, item['activeTurnId'], status='queued', text='Đang chờ tạo tiếp yêu cầu của bạn…')
            item.update(stage=item['stage'] if retry_chat else request.stage,
                        workKind='chat' if retry_chat else 'base',
                        regenerate=request.regenerate, status='queued',
                        updatedAt=now(), events=[], error=None)
            self.save(item)
            self.queue.put((job_id, True))
        return self.view(job_id)

    def chat(self, job_id, request):
        with self.lock:
            item = self.read(job_id)
            kit = self.directory(job_id) / 'kit'
            if self.closed:
                raise HTTPException(503, 'Server đang dừng. Hãy thử lại.')
            if item['status'] in BUSY:
                raise HTTPException(409, 'Nhân vật đang được xử lý. Hãy chờ hoàn tất rồi gửi mô tả.')
            if not (kit / 'master.png').is_file() or not (kit / '_internal/identity.json').is_file():
                raise HTTPException(409, 'Hãy tạo dáng chuẩn của nhân vật trước khi chat.')
            text = request.text.strip()
            if not text:
                raise ValueError('Hãy mô tả biểu cảm, tư thế, đạo cụ hoặc trang phục bạn muốn tạo.')
            config = kit / 'character_presets.json'
            presets = read_json(config)['presets'] if config.exists() else {}
            if request.basePresetId and request.basePresetId not in presets:
                raise ValueError('Preset tham chiếu không tồn tại.')
            turn_id = uuid.uuid4().hex
            created = now()
            conversation = self.read_chat(job_id)
            history = [{key: row[key] for key in ('role', 'text', 'presetId') if key in row}
                       for row in conversation['messages'] if row.get('status') not in ('failed', 'interrupted')][-16:]
            turn_request = {'id': turn_id, 'text': text, 'basePresetId': request.basePresetId,
                            'history': history, 'createdAt': created}
            write_json(self.directory(job_id) / 'chat_requests' / (turn_id + '.json'), turn_request)
            conversation['messages'].extend([
                {'id': 'user-' + turn_id, 'role': 'user', 'text': text, 'createdAt': created},
                {'id': 'assistant-' + turn_id, 'role': 'assistant', 'text': 'Đang chờ xử lý mô tả của bạn…',
                 'status': 'queued', 'turnId': turn_id, 'createdAt': created}])
            write_json(self.directory(job_id) / 'chat.json', conversation)
            previous_status = item['status']
            if previous_status in ('failed', 'interrupted'):
                saved = custom_results(kit)
                previous_status = saved[-1]['status'] if saved else 'master_ready'
            item.update(previousStatus=previous_status, activeTurnId=turn_id, workKind='chat',
                        status='queued', events=[], updatedAt=created, error=None)
            self.save(item)
            self.queue.put((job_id, True))
        return self.view(job_id)

    def work(self):
        while True:
            task = self.queue.get()
            try:
                if task is None:
                    return
                job_id, resume = task
                with self.lock:
                    if self.closed:
                        continue
                    item = self.read(job_id)
                    item.update(status='running', updatedAt=now())
                    self.save(item)
                def emit(message):
                    if message.startswith('Kết quả:'):
                        message = 'Đã xuất trang kết quả.'
                    with self.lock:
                        current = self.read(job_id)
                        current['events'] = (current['events'] + [{'at': now(), 'message': message}])[-100:]
                        current['updatedAt'] = now()
                        self.save(current)
                try:
                    if item.get('workKind') == 'chat':
                        turn_id = item['activeTurnId']
                        request = read_json(self.directory(job_id) / 'chat_requests' / (turn_id + '.json'))
                        with self.lock:
                            self.update_assistant(job_id, turn_id, status='running', text='AI đang tạo theo mô tả của bạn…')
                        result = self.chat_runner(self.root / job_id / 'kit', request, emit=emit)
                        with self.lock:
                            item = self.read(job_id)
                            if result['operation'] == 'reply':
                                self.update_assistant(job_id, turn_id, status='succeeded', text=result['message'])
                                item.update(status=item.get('previousStatus', 'master_ready'), updatedAt=now())
                            else:
                                animation = result.get('animation')
                                if animation:
                                    prefix = f'/api/jobs/{job_id}/files/'
                                    animation = {**animation,
                                                 'sprite': prefix + animation['sprite'],
                                                 'manifest': prefix + animation['manifest'],
                                                 'frames': [{**frame, 'image': prefix + frame['image']}
                                                            for frame in animation['frames']]}
                                self.update_assistant(job_id, turn_id, status=result['status'], text=result['message'],
                                                      presetId=result['presetId'], name=result['name'],
                                                      image=f'/api/jobs/{job_id}/files/' + result['image'],
                                                      review=result['report']['visual_review'], animation=animation,
                                                      cycleChecks=result['report'].get('cycle_checks', []))
                                item.update(status=result['status'], updatedAt=now())
                            self.save(item)
                        continue
                    references = {image['view']: self.root / job_id / 'inputs' / (image['view'] + '.png')
                                  for image in item.get('sources', []) if image['view'] != 'front'}
                    report = self.runner(self.root / job_id / 'input.png', self.root / job_id / 'kit',
                                         character_id=item['characterId'], name=item['name'], pack=item['pack'],
                                         stage=item['stage'], skip_review=item['skipReview'], resume=resume,
                                         regenerate=item['regenerate'], emit=emit,
                                         **({'reference_views': references} if references else {}))
                    with self.lock:
                        item = self.read(job_id)
                        item.update(status=report['status'], updatedAt=now(),
                                    error=report.get('identity', {}).get('reason') if report['status'] == 'unsupported' else None)
                        self.save(item)
                except Exception as error:
                    with self.lock:
                        item = self.read(job_id)
                        if item.get('workKind') == 'chat':
                            self.update_assistant(job_id, item['activeTurnId'], status='failed',
                                                  text='Chưa tạo xong yêu cầu này. Bấm Chạy tiếp để thử lại từ kết quả đã lưu.')
                        item.update(status='failed', updatedAt=now(), error=str(error))
                        self.save(item)
            finally:
                self.queue.task_done()

    def close(self):
        with self.lock:
            self.closed = True
            while True:
                try:
                    self.queue.get_nowait()
                    self.queue.task_done()
                except Empty:
                    break
            self.queue.put(None)


def create_app(root=None, *, runner=run, chat_runner=run_chat):
    @asynccontextmanager
    async def lifespan(app):
        app.state.jobs = JobManager(root or HERE / 'runs/web', runner=runner, chat_runner=chat_runner)
        try:
            yield
        finally:
            app.state.jobs.close()

    app = FastAPI(title='Character Kit Lab', lifespan=lifespan)

    @app.middleware('http')
    async def local_requests(request: Request, call_next):
        origin = request.headers.get('origin')
        if request.method not in ('GET', 'HEAD') and origin and origin != str(request.base_url).rstrip('/'):
            return JSONResponse({'detail': 'Hãy mở trang upload từ địa chỉ của server này.'}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    async def body(request, schema):
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > MAX_BODY:
                raise HTTPException(413, 'Tối đa 4 ảnh, mỗi ảnh không quá 5 MB.')
        try:
            return schema.model_validate_json(data)
        except ValidationError:
            raise HTTPException(422, 'Thông tin tải lên không hợp lệ. Kiểm tra ảnh, tên và lựa chọn bộ preset.')

    @app.get('/')
    def index():
        return FileResponse(HERE / 'ui/index.html')

    @app.get('/ui/{filename}')
    def static(filename: str):
        if filename not in ('app.js', 'style.css'):
            raise HTTPException(404)
        return FileResponse(HERE / 'ui' / filename)

    @app.get('/api/jobs')
    def jobs():
        return {'jobs': app.state.jobs.list()}

    @app.post('/api/jobs', status_code=202)
    async def upload(request: Request):
        parsed = await body(request, Upload)
        # Image decoding and disk writes should not block polling requests.
        from starlette.concurrency import run_in_threadpool
        try:
            return await run_in_threadpool(app.state.jobs.create, parsed)
        except ValueError as error:
            raise HTTPException(422, str(error))

    @app.get('/api/jobs/{job_id}')
    def job(job_id: str):
        return app.state.jobs.view(job_id)

    @app.delete('/api/jobs/{job_id}')
    def delete_job(job_id: str):
        return app.state.jobs.delete(job_id)

    @app.post('/api/jobs/{job_id}/resume', status_code=202)
    async def resume(job_id: str, request: Request):
        parsed = await body(request, Continue)
        try:
            return app.state.jobs.resume(job_id, parsed)
        except ValueError as error:
            raise HTTPException(422, str(error))

    @app.post('/api/jobs/{job_id}/chat', status_code=202)
    async def chat(job_id: str, request: Request):
        parsed = await body(request, ChatMessage)
        try:
            return app.state.jobs.chat(job_id, parsed)
        except ValueError as error:
            raise HTTPException(422, str(error))

    @app.get('/api/jobs/{job_id}/source')
    def source(job_id: str):
        return FileResponse(app.state.jobs.directory(job_id) / 'input.png', media_type='image/png')

    @app.get('/api/jobs/{job_id}/source/{view}')
    def source_view(job_id: str, view: str):
        directory = app.state.jobs.directory(job_id)
        if view not in VIEWS:
            raise HTTPException(404, 'Góc nhìn không hợp lệ.')
        path = directory / ('input.png' if view == 'front' else f'inputs/{view}.png')
        if not path.is_file():
            raise HTTPException(404, 'Chưa tải ảnh cho góc nhìn này.')
        return FileResponse(path, media_type='image/png')

    @app.get('/api/jobs/{job_id}/files/{filename:path}')
    def artifact(job_id: str, filename: str):
        kit = app.state.jobs.directory(job_id) / 'kit'
        try:
            path = safe_file(kit, filename)
        except ValueError:
            raise HTTPException(404, 'Đường dẫn kết quả không hợp lệ.')
        if (not public_file(filename) or not path.is_relative_to(kit.resolve()) or not path.is_file()
                or not public_file(path.relative_to(kit.resolve()).as_posix())):
            raise HTTPException(404, 'Kết quả chưa có hoặc không được công khai.')
        return FileResponse(path)

    return app
