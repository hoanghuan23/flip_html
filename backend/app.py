from contextlib import asynccontextmanager, nullcontext
import asyncio
from html import escape
import logging
import os
from pathlib import Path
import re
import shutil

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import State

from background_music import track_path, with_music
from . import database
from .api_docs import API_DESCRIPTION, EXPORTS, OPENAPI_TAGS, PREVIEWS, PROJECTS, SYSTEM, VIDEOS, install_request_docs
from .jobs import JobManager, PreviewNotFoundError, ROOT
from .models import ExportRequest, ProjectEditRequest, VideoRequest
from .job_store import JobStore
from .image_store import ImageUpload, save_image
from .video_project import VideoProjectManager, ProjectBusy
from .projects import list_projects
from .project_state import ProjectState, get_project_state
from .project_events import ProjectEventBroker, stream_project_states
from .state import preview_record, published_artifact
from .users import UserMiddleware, Workspaces, check_settings, service_token


PHASE_LISTENS = re.compile(r'''addEventListener\(\s*['"]message['"]|onmessage\s*=''')
PHASE_BRIDGE = ('<script>addEventListener("message",function(e){var t=e.data&&e.data.t;'
                'if(typeof t==="number"&&typeof window.renderAt==="function")window.renderAt(t)});</script>')


def warn_missing_tts():
    """Report a server started by the wrong Python now, not when narration silently fails mid-job."""
    import importlib.util
    import sys
    if importlib.util.find_spec('vieneu') is None:
        logging.getLogger('uvicorn.error').warning(
            'Python đang chạy server (%s) chưa cài VieNeu: video sẽ không có thuyết minh. '
            'Hãy chạy server bằng Python của venv dự án (trên Windows: python, không phải python3).',
            sys.executable)


def chrome_available():
    configured = os.environ.get('CHROME_PATH') or os.environ.get('PUPPETEER_EXECUTABLE_PATH')
    if configured:
        return Path(configured).is_file()
    if any(shutil.which(name) for name in ('google-chrome', 'google-chrome-stable',
                                            'chromium', 'chromium-browser', 'chrome', 'msedge')):
        return True
    if os.name == 'nt':
        for variable in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            directory = os.environ.get(variable)
            if directory and any((Path(directory) / vendor / product / 'Application' / executable).is_file()
                                 for vendor, product, executable in (
                                     ('Google', 'Chrome', 'chrome.exe'),
                                     ('Microsoft', 'Edge', 'msedge.exe'))):
                return True
    return any(Path(candidate).is_file() for candidate in (
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'))


class Managers:
    """Các bộ quản lý tác vụ của một user."""

    def __init__(self, storage, templates, *, shared, events):
        from .character_chat_worker import run_for
        from .codex_cli import enabled as codex_enabled
        from .character_kit_studio import CharacterKitStudio
        from .skill_improvements import SkillImprovementManager
        from .style_studio import StyleStudioManager
        self.events = events
        self.styles = StyleStudioManager(storage)
        runner = {'chat_runner': run_for(getattr(self.styles.state, 'user', None))} if service_token() or codex_enabled() else {}
        self.character_kits = CharacterKitStudio(templates, storage=storage, **runner)
        self.jobs = JobManager(storage, event_sink=events.publish)
        # Stores for what the agent publishes; no worker runs from them.
        self.scripts = JobStore(storage, kind='scripts', label='kịch bản', event_sink=events.publish)
        self.graphics = JobStore(storage, kind='graphics', label='đồ họa', event_sink=events.publish)
        self.videos = VideoProjectManager(storage, self.scripts, self.graphics, self.jobs,
                                      event_sink=events.publish, templates=templates)
        self.skill_improvements = SkillImprovementManager(storage, videos=self.videos, shared=shared)

    def close(self):
        for manager in (self.character_kits, self.videos, self.skill_improvements,
                        self.graphics, self.scripts, self.jobs, self.styles):
            manager.close()


class UserState(State):
    """app.state.scripts và các bộ quản lý khác luôn là của user đang gọi."""

    def __getattr__(self, name):
        try:
            return super().__getattr__(name)
        except AttributeError:
            workspaces = self._state.get('workspaces')
            managers = workspaces.current() if workspaces else None
            if managers is None:
                raise
            return getattr(managers, name)


def create_app(storage_root: Path | None = None, *, templates_root: Path | None = None):
    storage = (storage_root or Path(os.environ.get('VIDEO_STORAGE_DIR', ROOT / 'storage'))).resolve()
    templates = (templates_root or ROOT / 'skills' / 'templates').resolve()
    brokers = {}

    from .style_routes import install_style_routes
    from .style_kits import install_style_kit_routes
    from .skill_improvement_routes import install_skill_improvement_routes
    from .provider_routes import install_provider_routes

    def event_broker():
        return brokers.setdefault(user_storage(), ProjectEventBroker())

    def start(user_dir, user_templates):
        return Managers(user_dir, user_templates, shared=storage,
                        events=brokers.setdefault(user_dir, ProjectEventBroker()))

    workspaces = Workspaces(storage, templates, start)

    def user_storage():
        return workspaces.paths()[1]

    @asynccontextmanager
    async def lifespan(app):
        check_settings()
        warn_missing_tts()
        with database.SingleServer() if database.enabled() else nullcontext():
            try:
                if database.enabled():
                    database.migrate()
                from .bundled_styles import seed_bundled_styles
                seed_bundled_styles()
                workspaces.open()
                yield
            finally:
                workspaces.close()
                database.close()

    app = FastAPI(
        title='AI Video Studio',
        description=API_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        swagger_ui_parameters={'docExpansion': 'none', 'filter': True},
        lifespan=lifespan,
    )
    app.state = UserState({'workspaces': workspaces})
    app.add_middleware(UserMiddleware)
    install_style_routes(app)
    install_style_kit_routes(app, lambda: workspaces.paths()[2])
    install_provider_routes(app)
    install_skill_improvement_routes(app)

    if database.enabled():
        import psycopg

        @app.exception_handler(psycopg.Error)
        def database_error(request, error):
            logging.getLogger(__name__).error('Lỗi database: %s', error)
            return JSONResponse({'detail': 'Không đọc hoặc ghi được database. Hãy thử lại.'}, 503)

    def checked_id(value):
        if not re.fullmatch(r'[a-f0-9]{32}', value):
            raise HTTPException(404, 'Không tìm thấy dữ liệu.')
        return value

    def snapshot_record(snapshot_id, *, partial=True):
        try:
            return preview_record(user_storage(), checked_id(snapshot_id), partial=partial)
        except (FileNotFoundError, ValueError) as error:
            raise HTTPException(404, 'Preview không còn trên máy chủ. Hãy tạo lại animation.') from error

    def read_job(job_id):
        checked_id(job_id)
        try:
            return app.state.jobs.read(job_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ xuất video.')

    @app.get('/api/health', tags=[SYSTEM], summary='Kiểm tra điều kiện dựng video trên máy chủ',
             description='Xem công cụ nào đã có trên máy chủ và chế độ lưu trữ đang dùng.')
    def health():
        dependencies = {name: bool(shutil.which(name)) for name in ('node', 'npx', 'ffmpeg', 'ffprobe')}
        dependencies['chrome'] = chrome_available()
        return {'ready': all(dependencies.values()), 'dependencies': dependencies,
                'storage': 'postgres' if database.enabled() else 'file'}

    @app.get('/api/projects', tags=[PROJECTS], summary='Lấy danh sách dự án đã lưu',
             description='Dùng ID dự án từ danh sách để đọc trạng thái hoặc mở lại công việc đang làm.')
    def projects():
        return {'projects': list_projects(user_storage())}

    @app.get('/api/projects/{project_id}/state', response_model=ProjectState, tags=[PROJECTS],
             summary='Xem tiến độ và kết quả hiện tại của dự án',
             description='Dùng cùng ID đã gửi trong `projectId` khi tạo kịch bản hoặc video. '
                         'Phản hồi tổng hợp các tác vụ và kết quả hiện có của dự án.')
    def project_state(project_id: str):
        try:
            return get_project_state(user_storage(), project_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy dự án trên máy chủ.')
        except OSError:
            raise HTTPException(503, 'Không thể đọc trạng thái dự án. Hãy thử lại.')

    @app.post('/api/projects/{project_id}/script-edits', status_code=202, tags=[PROJECTS],
              summary='Chat sửa kịch bản của video đã tạo',
              description='Gửi yêu cầu bằng lời trong `message`. Codex tiếp tục cùng thread của video, '
                          'tạo snapshot mới và không tự xuất MP4. Theo dõi bằng `ops/{op_id}`.')
    def project_script_edit(project_id: str, body: ProjectEditRequest):
        try:
            message = body.message.strip()
            if not message: raise ValueError('Hãy nhập nội dung cần sửa.')
            return app.state.videos.run_edit_op(project_id, 'script', message)
        except ProjectBusy as error: raise HTTPException(409, str(error))
        except ValueError as error: raise HTTPException(422, str(error))
        except FileNotFoundError: raise HTTPException(404, 'Không tìm thấy dự án.')

    @app.post('/api/projects/{project_id}/phase-edits', status_code=202, tags=[PROJECTS],
              summary='Chat sửa HTML các phase của video đã tạo',
              description='Gửi yêu cầu bằng lời trong `message`; `currentPhaseId` là phase đang xem (gợi ý, '
                          'không bắt buộc). AI tự chọn phase cần sửa. Theo dõi bằng `ops/{op_id}`.')
    def project_phase_edit(project_id: str, body: ProjectEditRequest):
        try:
            message = body.message.strip()
            if not message: raise ValueError('Hãy nhập nội dung cần sửa.')
            return app.state.videos.run_edit_op(project_id, 'html', message, {'currentPhaseId': body.currentPhaseId})
        except ProjectBusy as error: raise HTTPException(409, str(error))
        except ValueError as error: raise HTTPException(422, str(error))
        except FileNotFoundError: raise HTTPException(404, 'Không tìm thấy dự án.')

    @app.get('/api/projects/{project_id}/ops/{op_id}', tags=[PROJECTS], summary='Theo dõi một thao tác sửa',
             description='Dùng `id` trả về từ `script-edits` hoặc `phase-edits`; khi xong có `reply` và `snapshotId`.')
    def project_op(project_id: str, op_id: str):
        try: op = app.state.videos.get_op(op_id)
        except FileNotFoundError: raise HTTPException(404, 'Không tìm thấy thao tác.')
        if op.get('projectId') != project_id: raise HTTPException(404, 'Không tìm thấy thao tác.')
        return op

    @app.post('/api/projects/{project_id}/ops/{op_id}/cancel', tags=[PROJECTS], summary='Dừng thao tác sửa đang chạy',
              description='Đóng phiên Codex của thao tác và đánh dấu đã hủy.')
    def cancel_project_op(project_id: str, op_id: str):
        try:
            op = app.state.videos.get_op(op_id)
            if op.get('projectId') != project_id: raise FileNotFoundError(op_id)
            return app.state.videos.cancel_op(op_id)
        except FileNotFoundError: raise HTTPException(404, 'Không tìm thấy thao tác.')

    @app.get('/api/projects/{project_id}/conversation', tags=[PROJECTS], summary='Đọc lịch sử chat sửa video',
             description='Trả tin nhắn người dùng và AI của hai chế độ `script` và `html`.')
    def project_conversation(project_id: str):
        result = {'script': {'messages': []}, 'html': {'messages': []}}
        for row in app.state.videos.op_state.list():
            if row.get('projectId') == project_id:
                for key, thread in (row.get('threads') or {}).items():
                    if key in result: result[key]['messages'].extend(thread.get('messages', []))
        return result

    @app.post('/api/projects/{project_id}/exports', status_code=202, tags=[EXPORTS],
              summary='Xuất MP4 mới từ snapshot mới nhất của dự án',
              description='Trả lại tác vụ xuất cũ nếu snapshot mới nhất đã có MP4 thành công.')
    def project_export(project_id: str):
        try:
            state = get_project_state(user_storage(), project_id).model_dump()
            snapshot = state.get('latestSnapshot') or state.get('preview')
            if not snapshot: raise FileNotFoundError(project_id)
            existing = state.get('latestExport') or state.get('export')
            if existing and existing.get('status') == 'succeeded' and existing.get('snapshotId') == snapshot.get('id'):
                return existing
            title = ((state.get('script') or {}).get('result') or {}).get('title', 'video-cua-toi')
            return app.state.jobs.create(ExportRequest(snapshotId=snapshot['id'], config={'filename': title or 'video-cua-toi'}))
        except FileNotFoundError: raise HTTPException(404, 'Không tìm thấy snapshot của dự án.')
        except ValueError as error: raise HTTPException(422, str(error))

    @app.get('/api/projects/{project_id}/events', response_class=StreamingResponse,
             tags=[PROJECTS], summary='Theo dõi thay đổi của dự án qua sự kiện SSE',
             description='Luồng `text/event-stream` gửi trạng thái hiện tại rồi cập nhật khi có thay đổi. '
                         'Dùng API `/state` nếu chỉ cần đọc một lần.',
             responses={200: {'content': {'text/event-stream': {'schema': {'type': 'string'}}}}})
    async def project_events(project_id: str):
        try:
            await asyncio.to_thread(get_project_state, user_storage(), project_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy dự án trên máy chủ.')
        except OSError:
            raise HTTPException(503, 'Không thể đọc trạng thái dự án. Hãy thử lại.')
        return StreamingResponse(stream_project_states(user_storage(), event_broker(), project_id),
                                 media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.post('/api/videos', status_code=202, tags=[VIDEOS], summary='Tạo video tự động từ nội dung',
              description='Studio tự chạy các bước từ kịch bản đến MP4. Có thể gửi `scriptId` '
                          'để dùng kịch bản đã hoàn tất của cùng dự án. Dùng `id` trả về để theo dõi hoặc dừng.')
    def video(request: VideoRequest):
        try:
            return app.state.videos.view(app.state.videos.create(request)['id'])
        except ProjectBusy as error:
            raise HTTPException(409, str(error))
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy kịch bản đã lưu.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể bắt đầu tạo video. Hãy thử lại.')

    @app.get('/api/videos/{video_id}', tags=[VIDEOS], summary='Theo dõi tiến độ tạo video và lấy link MP4',
             description='Đọc `status`, `stage` và các tác vụ con đã được tạo. Khi `status` là `succeeded`, '
                         'dùng `export.result.videoUrl` để phát hoặc `export.result.downloadUrl` để tải MP4.')
    def get_video(video_id: str):
        checked_id(video_id)
        try:
            return app.state.videos.view(video_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ video. Bấm Tạo để thử lại.')

    @app.post('/api/videos/{video_id}/cancel', tags=[VIDEOS], summary='Dừng tác vụ tạo video',
              description='Gửi yêu cầu dừng bằng ID tác vụ trả về khi gọi `POST /api/videos`.')
    def cancel_video(video_id: str):
        checked_id(video_id)
        try:
            return app.state.videos.cancel(video_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ video. Bấm Tạo để thử lại.')

    @app.post('/api/images', status_code=201, tags=[PROJECTS], summary='Tải ảnh minh họa hoặc ảnh tham chiếu',
              description='Lưu ảnh đầu vào của dự án. Dùng `kind: illustration` cho ảnh minh họa hoặc '
                          '`kind: reference` cho ảnh tham chiếu. Điền `id` trả về vào `images[].imageId` '
                          'khi tạo kịch bản hoặc video.')
    def upload_image(request: ImageUpload):
        try:
            return save_image(user_storage(), request)
        except ValueError as error:
            raise HTTPException(422, str(error))
        except OSError:
            raise HTTPException(503, 'Không thể lưu ảnh trên máy chủ.')

    @app.get('/api/previews/{snapshot_id}', tags=[PREVIEWS], summary='Đọc thông tin bản xem trước animation',
             description='Xem thời lượng, kích thước và danh sách đoạn đã sẵn sàng trong `phases`.')
    def get_preview(snapshot_id: str):
        return with_music(snapshot_record(snapshot_id)[1])

    @app.get('/api/music/{filename}', tags=[PREVIEWS], summary='Lấy bản nhạc nền',
             description='Trình phát preview dùng endpoint này để phát nhạc nền dưới giọng thuyết minh.')
    def music_file(filename: str):
        path = track_path(filename)
        if not path:
            raise HTTPException(404, 'Không tìm thấy bản nhạc nền.')
        return FileResponse(path, media_type='audio/ogg', headers={'Cache-Control': 'public, max-age=86400'})

    @app.get('/api/previews/{snapshot_id}/index.html', tags=[PREVIEWS],
             summary='Mở trình phát HTML của bản xem trước hoàn chỉnh',
             description='Mở URL trong trình duyệt để phát các đoạn animation theo thứ tự.')
    def preview_playlist(snapshot_id: str):
        directory, _ = snapshot_record(snapshot_id, partial=False)
        path = directory / 'index.html'
        if not path.is_file():
            raise HTTPException(404, 'Không tìm thấy trình phát preview.')
        return FileResponse(path, media_type='text/html', headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/preview_phase_{phase_number}.html', tags=[PREVIEWS],
             summary='Mở phase đã scale cho preview trên giao diện',
             description='Hiển thị trọn khung 1920 × 1080 trong trình phát theo kích thước cửa sổ.')
    def preview_phase(snapshot_id: str, phase_number: str):
        directory, snapshot = snapshot_record(snapshot_id)
        if not re.fullmatch(r'[1-9][0-9]*', phase_number):
            raise HTTPException(404, 'Không tìm thấy phase.')
        filename = f'phase_{phase_number}.html'
        published = {phase['url'] for phase in snapshot['phases']}
        phase_url = f'/api/previews/{snapshot_id}/{filename}'
        if (not (directory / filename).is_file() or phase_url not in published):
            raise HTTPException(404, 'Không tìm thấy phase.')
        child = escape(phase_url, quote=True)
        wrapper = f'''<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:100%;height:100%;overflow:hidden;background:#eeeaf5}}
#viewport{{position:relative;width:100%;height:100%;overflow:hidden}}
#canvas{{position:absolute;left:50%;top:50%;width:1920px;height:1080px;border:0;transform-origin:50% 50%}}
</style></head><body><div id="viewport"><iframe id="canvas" src="{child}" sandbox="allow-scripts"></iframe></div>
<script>(()=>{{
const viewport=document.getElementById('viewport'), frame=document.getElementById('canvas');
function resize(){{const scale=Math.min(viewport.clientWidth/1920,viewport.clientHeight/1080);
frame.style.transform=`translate(-50%,-50%) scale(${{scale}})`;}}
window.addEventListener('resize',resize); resize();
window.addEventListener('message',event=>{{
  if(event.source===frame.contentWindow){{window.parent.postMessage(event.data,'*');return;}}
  if(event.source!==window.parent) return;
  frame.contentWindow?.postMessage(event.data,'*');
}});
}})();</script></body></html>'''
        return HTMLResponse(wrapper, headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/{filename}', tags=[PREVIEWS],
             summary='Mở bản HTML của một đoạn animation',
             description='Dùng URL từ `phases[].url` trong thông tin bản xem trước.')
    def phase(snapshot_id: str, filename: str):
        path, snapshot = snapshot_record(snapshot_id)
        published = {phase['url'] for phase in snapshot['phases']}
        if (not re.fullmatch(r'phase_[1-9][0-9]*\.html', filename) or not (path / filename).is_file()
                or f'/api/previews/{snapshot_id}/{filename}' not in published):
            raise HTTPException(404, 'Không tìm thấy phase.')
        page = (path / filename).read_text(encoding='utf-8')
        if not PHASE_LISTENS.search(page):
            # Agent phases only expose renderAt; the players drive time with postMessage({t}).
            # Injected at serve time so the stored file (and MP4 export) stays untouched.
            page = (page.replace('</body>', PHASE_BRIDGE + '</body>', 1) if '</body>' in page
                    else page + PHASE_BRIDGE)
        return HTMLResponse(page, headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/assets/{asset_path:path}', tags=[PREVIEWS],
             summary='Lấy tệp tài nguyên của bản xem trước',
             description='Trình phát HTML dùng endpoint này để tải các tệp như ảnh, âm thanh, CSS hoặc JavaScript.')
    def preview_asset(snapshot_id: str, asset_path: str):
        from .agent.video_session import ASSET_TYPES
        directory, _ = snapshot_record(snapshot_id)
        root = directory / 'assets'
        path = (root / asset_path).resolve()
        if (not path.is_relative_to(root.resolve()) or not path.is_file()
                or path.suffix.lower() not in ASSET_TYPES):
            raise HTTPException(404, 'Không tìm thấy tài nguyên preview.')
        cache = 'no-store' if asset_path.startswith(('agent/', 'audio/phase_')) else 'public, max-age=31536000, immutable'
        headers = {'Cache-Control': cache}
        if path.suffix.lower() in ('.woff', '.woff2', '.ttf', '.otf'):
            # Phase iframes are sandboxed (origin "null"); @font-face requests are CORS requests.
            headers['Access-Control-Allow-Origin'] = '*'
        return FileResponse(path, headers=headers)

    @app.post('/api/exports', status_code=202, tags=[EXPORTS], summary='Bắt đầu xuất MP4 từ bản xem trước',
              description='Gửi `snapshotId` của bản xem trước hoàn chỉnh và `config`. '
                          'Giữ `id` trả về để theo dõi và tải tệp khi xuất xong.')
    def export(request: ExportRequest):
        try:
            try:
                preview_record(user_storage(), request.snapshotId)
            except FileNotFoundError as error:
                raise PreviewNotFoundError(request.snapshotId) from error
            return app.state.jobs.create(request)
        except PreviewNotFoundError:
            raise HTTPException(404, 'Preview không còn trên máy chủ. Hãy tạo lại animation.')
        except (ValueError, KeyError) as error:
            raise HTTPException(409, 'Snapshot không hợp lệ. Hãy tạo lại preview trước khi xuất video.') from error
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể tạo hoặc lưu tác vụ xuất video. Hãy kiểm tra thư mục lưu trữ trên máy chủ và thử lại.')

    @app.get('/api/exports/{job_id}', tags=[EXPORTS], summary='Theo dõi tiến độ xuất MP4',
             description='Khi trạng thái là `succeeded`, phản hồi có `result.videoUrl` và `result.downloadUrl`.')
    def job(job_id: str):
        return read_job(job_id)

    def video_response(job_id, download):
        job = read_job(job_id)
        if job['status'] != 'succeeded':
            raise HTTPException(409, 'Video chưa xuất xong.')
        path = published_artifact(user_storage(), job_id, 'mp4')
        if path is None or not path.is_file() or not path.stat().st_size:
            raise HTTPException(404, 'File video không còn trên máy chủ. Hãy xuất lại.')
        return FileResponse(path, media_type='video/mp4', filename=job['config']['filename'],
                            content_disposition_type='attachment' if download else 'inline')

    @app.get('/api/exports/{job_id}/file', response_class=FileResponse,
             tags=[EXPORTS], summary='Phát hoặc tải tệp MP4 đã xuất',
             description='Mở URL để phát MP4 hoặc thêm `?download=true` để tải xuống. '
                         'Hỗ trợ HTTP Range để tua video.',
             responses={200: {'content': {'video/mp4': {'schema': {'type': 'string', 'format': 'binary'}}}},
                        206: {'description': 'Partial MP4 content for HTTP Range requests.'},
                        404: {'description': 'Export or MP4 file not found.'},
                        409: {'description': 'Export has not succeeded yet.'}})
    def export_file(job_id: str, download: bool = False):
        return video_response(job_id, download)

    # API routes precede static files, so missing API paths never return index.html.
    @app.api_route('/api/{path:path}', methods=['GET', 'POST', 'PUT', 'DELETE'], include_in_schema=False)
    def missing_api(path: str):
        raise HTTPException(404, 'API không tồn tại.')

    dist = ROOT / 'frontend' / 'dist'
    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
    else:
        @app.get('/', include_in_schema=False)
        def setup():
            return {'message': 'Chạy npm install && npm run build trong frontend/, hoặc dùng Vite ở cổng 5173.'}
    install_request_docs(app)
    return app


app = create_app()
