from contextlib import asynccontextmanager, nullcontext
import asyncio
from html import escape
import json
import logging
import os
from pathlib import Path
import re
import shutil

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import State

from . import database
from .api_docs import (
    API_DESCRIPTION, EXPORTS, GRAPHICS, LEGACY, OPENAPI_TAGS, PREVIEWS, PROJECTS, SCRIPTS, SYSTEM, VIDEOS,
    install_request_docs,
)
from .output_paths import resolve_output
from .jobs import JobManager, PreviewNotFoundError, ROOT
from .models import ExportRequest, ScriptRequest, GraphicsRequest, VideoRequest, ScriptRevisionRequest
from .script_revisions import RevisionConflict, create_revision
from .scripts import ScriptJobManager
from .image_store import ImageUpload, save_image
from .animation_edits import AnimationEditManager, AnimationEditRequest
from .edit_common import EditConflict
from .graphics import GraphicsInputError, GraphicsJobManager
from .videos import VideoJobManager
from .projects import list_projects
from .project_state import ProjectState, get_project_state
from .project_events import ProjectEventBroker, stream_project_states
from .state import job_state, preview_record, published_artifact
from .users import UserMiddleware, Workspaces, check_settings, service_token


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
        from .phase_edits import PhaseEditHistory
        from .skill_improvements import SkillImprovementManager
        from .style_studio import StyleStudioManager
        self.events = events
        self.styles = StyleStudioManager(storage)
        runner = {'chat_runner': run_for(getattr(self.styles.state, 'user', None))} if service_token() or codex_enabled() else {}
        self.character_kits = CharacterKitStudio(templates, storage=storage, **runner)
        self.phase_edits = PhaseEditHistory(storage, event_sink=events.publish)
        self.jobs = JobManager(storage, event_sink=events.publish)
        self.scripts = ScriptJobManager(storage, event_sink=events.publish)
        self.animation_edits = AnimationEditManager(storage, self.scripts, event_sink=events.publish)
        self.skill_improvements = SkillImprovementManager(
            storage, animation_edits=self.animation_edits, shared=shared)
        self.graphics = GraphicsJobManager(storage, event_sink=events.publish)
        self.videos = VideoJobManager(storage, self.scripts, self.graphics, self.jobs,
                                      event_sink=events.publish, templates=templates)

    def close(self):
        for manager in (self.character_kits, self.videos, self.animation_edits, self.skill_improvements,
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
    from .phase_edit_routes import install_phase_edit_routes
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
    install_phase_edit_routes(app)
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

    @app.post('/api/previews', status_code=202, deprecated=True, tags=[LEGACY],
              summary='Tạo đồ họa qua đường dẫn cũ', description='Dùng `POST /api/graphics` cho luồng hiện tại.')
    @app.post('/api/graphics', status_code=202, tags=[GRAPHICS], summary='Tạo đồ họa từ kịch bản đã hoàn tất',
              description='Gửi `scriptId` của tác vụ kịch bản thành công. `previewOnly: true` tạo PNG để duyệt '
                          'trước khi dựng animation. Dùng `previewOnly: false` để dựng luôn.')
    def graphics(request: GraphicsRequest):
        try:
            with app.state.animation_edits.lock:
                app.state.animation_edits.block_conflict(request.projectId)
                return app.state.graphics.create(request)
        except EditConflict as error:
            raise HTTPException(409, str(error))
        except GraphicsInputError as error:
            raise HTTPException(409, str(error))
        except (OSError, ValueError, RuntimeError) as error:
            message = str(error) if isinstance(error, ValueError) else 'Không thể tạo tác vụ đồ họa trên máy chủ.'
            raise HTTPException(503, message)

    @app.get('/api/graphics/{graphics_id}', tags=[GRAPHICS], summary='Theo dõi đồ họa và lấy kết quả animation',
             description='Dùng `id` trả về khi tạo đồ họa. Xem ảnh thành phần trong `previews`. '
                         'Khi animation hoàn tất, lấy `snapshotId` dùng để xuất MP4 từ `result.id`.')
    def get_graphics(graphics_id: str):
        checked_id(graphics_id)
        try:
            return app.state.graphics.read(graphics_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ đồ họa. Hãy tạo lại ở bước 2.')

    @app.post('/api/graphics/{graphics_id}/confirm', status_code=202, tags=[GRAPHICS],
              summary='Xác nhận ảnh thành phần và bắt đầu dựng animation',
              description='Gọi sau khi đã duyệt ảnh và tác vụ ở trạng thái `awaiting_confirmation`. '
                          'Tiếp tục theo dõi bằng `GET /api/graphics/{graphics_id}`.')
    def confirm_graphics(graphics_id: str):
        checked_id(graphics_id)
        try:
            return app.state.graphics.confirm(graphics_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ đồ họa.')
        except GraphicsInputError as error:
            raise HTTPException(409, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể bắt đầu dựng animation. Hãy thử lại.')

    @app.get('/api/graphics/{graphics_id}/previews/{filename}', tags=[GRAPHICS],
             summary='Mở ảnh PNG thành phần để duyệt',
             description='Dùng URL ảnh từ `previews[].assets[].url` của tác vụ đồ họa.')
    def graphics_still(graphics_id: str, filename: str):
        checked_id(graphics_id)
        match = re.fullmatch(r'([a-f0-9]{64})\.png', filename)
        if not match:
            raise HTTPException(404, 'Không tìm thấy PNG thành phần.')
        try:
            app.state.graphics.read(graphics_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ đồ họa.')
        from asset_review import load_review_images
        output = resolve_output(user_storage() / 'previews', graphics_id)
        try:
            script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
            images = load_review_images(output, script, digest=match[1])
            path = next(path for path, info in images.values() if info['sha256'] == match[1])
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            raise HTTPException(404, 'PNG thành phần chưa sẵn sàng hoặc đã thay đổi.')
        return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})

    @app.post('/api/scripts', status_code=202, tags=[SCRIPTS], summary='Tạo kịch bản từ nội dung đầu vào',
              description='Gửi `projectId`, `content` và ảnh đầu vào nếu có. '
                          'Dùng `id` trả về để đọc tiến độ và kết quả kịch bản.')
    def script(request: ScriptRequest):
        try:
            with app.state.animation_edits.lock:
                app.state.animation_edits.block_conflict(request.projectId)
                return app.state.scripts.create(request)
        except EditConflict as error:
            raise HTTPException(409, str(error))
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể tạo tác vụ kịch bản. Hãy kiểm tra máy chủ và thử lại.')

    @app.post('/api/videos', status_code=202, tags=[VIDEOS], summary='Tạo video tự động từ nội dung',
              description='Studio tự chạy các bước từ kịch bản đến MP4. Có thể gửi `scriptId` '
                          'để dùng kịch bản đã hoàn tất của cùng dự án. Dùng `id` trả về để theo dõi hoặc dừng.')
    def video(request: VideoRequest):
        try:
            with app.state.animation_edits.lock:
                app.state.animation_edits.block_conflict(request.projectId)
                return app.state.videos.view(app.state.videos.create(request)['id'])
        except (RevisionConflict, EditConflict) as error:
            raise HTTPException(409, str(error))
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy kịch bản đã lưu.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể bắt đầu tạo video. Hãy thử lại.')

    @app.post('/api/script-revisions', status_code=202, tags=[SCRIPTS], summary='Tạo bản sửa của kịch bản đã lưu',
              description='Gửi `baseScriptId` của bản hoàn tất mới nhất và nội dung cần sửa trong `instruction`. '
                          'AI đọc toàn bộ kịch bản và tự xác định các cảnh bị ảnh hưởng theo mô tả. '
                          'Theo dõi bản sửa qua `GET /api/scripts/{script_id}` bằng `id` trả về.')
    def revise_script(request: ScriptRevisionRequest):
        # Same lock order as video creation/child submission; no new pipeline can
        # start between checking activity and reserving the script revision job.
        with app.state.animation_edits.lock, app.state.videos.lock, app.state.scripts.lock:
            try:
                app.state.animation_edits.block_conflict(request.projectId)
                active = ('queued', 'running')
                for job in job_state(user_storage(), 'videos').list():
                    if job.get('projectId') == request.projectId and job['status'] in active:
                        raise RevisionConflict('Chờ tạo video hoàn tất hoặc dừng tác vụ trước khi sửa kịch bản.')
                for session in job_state(user_storage(), 'phase_edits').list():
                    if session.get('projectId') == request.projectId and session.get('status') in active:
                        raise RevisionConflict('Chờ sửa phase hoàn tất trước khi sửa kịch bản.')
                return create_revision(app.state.scripts, request)
            except (RevisionConflict, EditConflict) as error:
                raise HTTPException(409, str(error))
            except FileNotFoundError:
                raise HTTPException(404, 'Không tìm thấy kịch bản gốc để sửa.')
            except ValueError as error:
                raise HTTPException(422, str(error))
            except (OSError, RuntimeError):
                raise HTTPException(503, 'Không thể bắt đầu sửa kịch bản. Hãy thử lại.')

    @app.post('/api/animation-edits', status_code=202, tags=[GRAPHICS], summary='Chỉnh sửa HTML animation của video',
              description='Gửi yêu cầu sửa cho cả video, ID preview hiện tại và các ID ảnh tham chiếu tùy chọn. '
                          'Theo dõi kết quả qua `animationEdit` trong trạng thái dự án.')
    def edit_animation(request: AnimationEditRequest):
        try:
            return app.state.animation_edits.create(request)
        except EditConflict as error:
            raise HTTPException(409, str(error))
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy preview hoặc ảnh tham chiếu của dự án.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể bắt đầu chỉnh sửa animation. Hãy thử lại.')

    @app.get('/api/videos/{video_id}', tags=[VIDEOS], summary='Theo dõi tiến độ tạo video và lấy link MP4',
             description='Đọc `status`, `stage` và các tác vụ con đã được tạo. Khi `status` là `succeeded`, '
                         'dùng `export.result.videoUrl` để phát hoặc `export.result.downloadUrl` để tải MP4.')
    def get_video(video_id: str):
        checked_id(video_id)
        try:
            return app.state.videos.view(video_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ video. Bấm Tạo để thử lại.')

    @app.get('/api/scripts/{script_id}', tags=[SCRIPTS], summary='Đọc tiến độ và kết quả kịch bản',
             description='Dùng `id` trả về khi tạo hoặc sửa kịch bản. '
                         'Khi `status` là `succeeded`, dùng ID này để tiếp tục tạo đồ họa hoặc video.')
    def get_script(script_id: str):
        checked_id(script_id)
        try:
            return app.state.scripts.read(script_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ kịch bản trên máy chủ. Hãy tạo lại.')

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
        return snapshot_record(snapshot_id)[1]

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
        return FileResponse(path / filename, media_type='text/html', headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/assets/{asset_path:path}', tags=[PREVIEWS],
             summary='Lấy tệp tài nguyên của bản xem trước',
             description='Trình phát HTML dùng endpoint này để tải các tệp như ảnh, âm thanh, CSS hoặc JavaScript.')
    def preview_asset(snapshot_id: str, asset_path: str):
        from .agent_video_session import ASSET_TYPES
        directory, _ = snapshot_record(snapshot_id)
        root = directory / 'assets'
        path = (root / asset_path).resolve()
        if (not path.is_relative_to(root.resolve()) or not path.is_file()
                or path.suffix.lower() not in ASSET_TYPES):
            raise HTTPException(404, 'Không tìm thấy tài nguyên preview.')
        cache = 'no-store' if asset_path.startswith(('agent/', 'audio/phase_')) else 'public, max-age=31536000, immutable'
        return FileResponse(path, headers={'Cache-Control': cache})

    @app.post('/api/exports', status_code=202, tags=[EXPORTS], summary='Bắt đầu xuất MP4 từ bản xem trước',
              description='Gửi `snapshotId` của bản xem trước hoàn chỉnh và `config`. '
                          'Giữ `id` trả về để theo dõi và tải tệp khi xuất xong.')
    def export(request: ExportRequest):
        try:
            with app.state.animation_edits.lock:
                try:
                    _, snapshot = preview_record(user_storage(), request.snapshotId)
                except FileNotFoundError as error:
                    raise PreviewNotFoundError(request.snapshotId) from error
                if snapshot.get('projectId'):
                    app.state.animation_edits.block_conflict(snapshot['projectId'])
                return app.state.jobs.create(request)
        except EditConflict as error:
            raise HTTPException(409, str(error))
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

    @app.get('/api/exports/{job_id}/video', name='video', deprecated=True, tags=[LEGACY],
             summary='Phát MP4 qua đường dẫn cũ', description='Dùng `GET /api/exports/{job_id}/file`.')
    def export_video(job_id: str):
        return video_response(job_id, False)

    @app.get('/api/exports/{job_id}/download', deprecated=True, tags=[LEGACY],
             summary='Tải MP4 qua đường dẫn cũ', description='Dùng `GET /api/exports/{job_id}/file?download=true`.')
    def download(job_id: str):
        return video_response(job_id, True)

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
