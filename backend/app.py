from contextlib import asynccontextmanager, nullcontext
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import shutil

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import State

from . import database
from .output_paths import resolve_output
from .jobs import JobManager, PreviewNotFoundError, ROOT
from .models import ExportRequest, ScriptRequest, GraphicsRequest, VideoRequest, ScriptRevisionRequest
from .script_revisions import RevisionConflict, create_revision
from .scripts import ScriptJobManager
from .image_store import ImageUpload, save_image
from .graphics import GraphicsInputError, GraphicsJobManager
from .videos import VideoJobManager
from .projects import list_projects
from .project_state import ProjectState, get_project_state
from .project_events import ProjectEventBroker, stream_project_states
from .state import import_files, job_state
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
        from .character_kit_studio import CharacterKitStudio
        from .phase_edits import PhaseEditManager
        from .skill_improvements import SkillImprovementManager
        from .style_studio import StyleStudioManager
        if database.enabled():
            import_files(storage)
        self.events = events
        self.styles = StyleStudioManager(storage)
        runner = {'chat_runner': run_for(self.styles.state.user)} if service_token() else {}
        self.character_kits = CharacterKitStudio(templates, storage=storage, **runner)
        self.phase_edits = PhaseEditManager(storage, event_sink=events.publish)
        self.skill_improvements = SkillImprovementManager(storage, self.phase_edits, shared=shared)
        self.jobs = JobManager(storage, event_sink=events.publish)
        self.scripts = ScriptJobManager(storage, event_sink=events.publish)
        self.graphics = GraphicsJobManager(storage, event_sink=events.publish)
        self.videos = VideoJobManager(storage, self.scripts, self.graphics, self.jobs, event_sink=events.publish)

    def close(self):
        for manager in (self.character_kits, self.videos, self.skill_improvements, self.phase_edits,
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
            if database.enabled():
                database.migrate()
            try:
                workspaces.open()
                yield
            finally:
                workspaces.close()
                database.close()

    app = FastAPI(title='AI Video Studio', lifespan=lifespan)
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

    def snapshot_path(snapshot_id):
        path = resolve_output(user_storage() / 'previews', checked_id(snapshot_id))
        if not any((path / name).is_file() for name in ('snapshot.json', 'preview.json')):
            raise HTTPException(404, 'Preview không còn trên máy chủ. Hãy tạo lại animation.')
        return path

    def preview_data(path):
        manifest = path / 'snapshot.json'
        if not manifest.is_file():
            manifest = path / 'preview.json'
        return json.loads(manifest.read_text(encoding='utf-8'))

    def read_job(job_id):
        checked_id(job_id)
        try:
            return app.state.jobs.read(job_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ xuất video.')

    @app.get('/api/health')
    def health():
        dependencies = {name: bool(shutil.which(name)) for name in ('node', 'npx', 'ffmpeg', 'ffprobe')}
        dependencies['chrome'] = chrome_available()
        return {'ready': all(dependencies.values()), 'dependencies': dependencies,
                'storage': 'postgres' if database.enabled() else 'file'}

    @app.get('/api/projects')
    def projects():
        return {'projects': list_projects(user_storage())}

    @app.get('/api/projects/{project_id}/state', response_model=ProjectState)
    def project_state(project_id: str):
        try:
            return get_project_state(user_storage(), project_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy dự án trên máy chủ.')
        except OSError:
            raise HTTPException(503, 'Không thể đọc trạng thái dự án. Hãy thử lại.')

    @app.get('/api/projects/{project_id}/events', response_class=StreamingResponse,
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

    @app.post('/api/previews', status_code=202, deprecated=True)
    @app.post('/api/graphics', status_code=202)
    def graphics(request: GraphicsRequest):
        try:
            return app.state.graphics.create(request)
        except GraphicsInputError as error:
            raise HTTPException(409, str(error))
        except (OSError, ValueError, RuntimeError) as error:
            message = str(error) if isinstance(error, ValueError) else 'Không thể tạo tác vụ đồ họa trên máy chủ.'
            raise HTTPException(503, message)

    @app.get('/api/graphics/{graphics_id}')
    def get_graphics(graphics_id: str):
        checked_id(graphics_id)
        try:
            return app.state.graphics.read(graphics_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ đồ họa. Hãy tạo lại ở bước 2.')

    @app.post('/api/graphics/{graphics_id}/confirm', status_code=202)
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

    @app.get('/api/graphics/{graphics_id}/previews/{filename}')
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

    @app.post('/api/scripts', status_code=202)
    def script(request: ScriptRequest):
        try:
            return app.state.scripts.create(request)
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể tạo tác vụ kịch bản. Hãy kiểm tra máy chủ và thử lại.')

    @app.post('/api/videos', status_code=202)
    def video(request: VideoRequest):
        try:
            return app.state.videos.view(app.state.videos.create(request)['id'])
        except RevisionConflict as error:
            raise HTTPException(409, str(error))
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy kịch bản đã lưu.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể bắt đầu tạo video. Hãy thử lại.')

    @app.post('/api/script-revisions', status_code=202)
    def revise_script(request: ScriptRevisionRequest):
        # Same lock order as video creation/child submission; no new pipeline can
        # start between checking activity and reserving the script revision job.
        with app.state.videos.lock, app.state.scripts.lock:
            try:
                active = ('queued', 'running')
                for job in job_state(user_storage(), 'videos').list():
                    if job.get('projectId') == request.projectId and job['status'] in active:
                        raise RevisionConflict('Chờ tạo video hoàn tất hoặc dừng tác vụ trước khi sửa kịch bản.')
                for session in job_state(user_storage(), 'phase_edits').list():
                    if session.get('projectId') == request.projectId and session.get('status') in active:
                        raise RevisionConflict('Chờ sửa phase hoàn tất trước khi sửa kịch bản.')
                return create_revision(app.state.scripts, request)
            except RevisionConflict as error:
                raise HTTPException(409, str(error))
            except FileNotFoundError:
                raise HTTPException(404, 'Không tìm thấy kịch bản gốc để sửa.')
            except ValueError as error:
                raise HTTPException(422, str(error))
            except (OSError, RuntimeError):
                raise HTTPException(503, 'Không thể bắt đầu sửa kịch bản. Hãy thử lại.')

    @app.get('/api/videos/{video_id}')
    def get_video(video_id: str):
        checked_id(video_id)
        try:
            return app.state.videos.view(video_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ video. Bấm Tạo để thử lại.')

    @app.get('/api/scripts/{script_id}')
    def get_script(script_id: str):
        checked_id(script_id)
        try:
            return app.state.scripts.read(script_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ kịch bản trên máy chủ. Hãy tạo lại.')

    @app.post('/api/videos/{video_id}/cancel')
    def cancel_video(video_id: str):
        checked_id(video_id)
        try:
            return app.state.videos.cancel(video_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy tác vụ video. Bấm Tạo để thử lại.')

    @app.post('/api/images', status_code=201)
    def upload_image(request: ImageUpload):
        try:
            return save_image(user_storage(), request)
        except ValueError as error:
            raise HTTPException(422, str(error))
        except OSError:
            raise HTTPException(503, 'Không thể lưu ảnh trên máy chủ.')

    @app.get('/api/previews/{snapshot_id}')
    def get_preview(snapshot_id: str):
        return preview_data(snapshot_path(snapshot_id))

    @app.get('/api/previews/{snapshot_id}/index.html')
    def preview_playlist(snapshot_id: str):
        directory = snapshot_path(snapshot_id)
        path = directory / 'index.html'
        if not (directory / 'snapshot.json').is_file() or not path.is_file():
            raise HTTPException(404, 'Không tìm thấy trình phát preview.')
        return FileResponse(path, media_type='text/html', headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/{filename}')
    def phase(snapshot_id: str, filename: str):
        path = snapshot_path(snapshot_id)
        published = {phase['url'] for phase in preview_data(path)['phases']}
        if (not re.fullmatch(r'phase_[1-9][0-9]*\.html', filename) or not (path / filename).is_file()
                or f'/api/previews/{snapshot_id}/{filename}' not in published):
            raise HTTPException(404, 'Không tìm thấy phase.')
        return FileResponse(path / filename, media_type='text/html', headers={'Cache-Control': 'no-store'})

    @app.get('/api/previews/{snapshot_id}/assets/{asset_path:path}')
    def preview_asset(snapshot_id: str, asset_path: str):
        root = snapshot_path(snapshot_id) / 'assets'
        path = (root / asset_path).resolve()
        if (not path.is_relative_to(root.resolve()) or not path.is_file()
                or path.suffix.lower() not in {'.js', '.css', '.woff', '.woff2', '.ttf', '.otf', '.mp3', '.wav', '.png', '.gif', '.jpeg', '.jpg', '.webp'}):
            raise HTTPException(404, 'Không tìm thấy tài nguyên preview.')
        return FileResponse(path, headers={'Cache-Control': 'public, max-age=31536000, immutable'})

    @app.post('/api/exports', status_code=202)
    def export(request: ExportRequest):
        try:
            return app.state.jobs.create(request)
        except PreviewNotFoundError:
            raise HTTPException(404, 'Preview không còn trên máy chủ. Hãy tạo lại animation.')
        except (ValueError, KeyError) as error:
            raise HTTPException(409, 'Snapshot không hợp lệ. Hãy tạo lại preview trước khi xuất video.') from error
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể tạo hoặc lưu tác vụ xuất video. Hãy kiểm tra thư mục lưu trữ trên máy chủ và thử lại.')

    @app.get('/api/exports/{job_id}')
    def job(job_id: str):
        return read_job(job_id)

    def video_response(job_id, download):
        job = read_job(job_id)
        if job['status'] != 'succeeded':
            raise HTTPException(409, 'Video chưa xuất xong.')
        path = user_storage() / 'exports' / job_id / 'video.mp4'
        if not path.is_file():
            raise HTTPException(404, 'File video không còn trên máy chủ. Hãy xuất lại.')
        return FileResponse(path, media_type='video/mp4', filename=job['config']['filename'],
                            content_disposition_type='attachment' if download else 'inline')

    @app.get('/api/exports/{job_id}/file', response_class=FileResponse,
             responses={200: {'content': {'video/mp4': {'schema': {'type': 'string', 'format': 'binary'}}}},
                        206: {'description': 'Partial MP4 content for HTTP Range requests.'},
                        404: {'description': 'Export or MP4 file not found.'},
                        409: {'description': 'Export has not succeeded yet.'}})
    def export_file(job_id: str, download: bool = False):
        return video_response(job_id, download)

    @app.get('/api/exports/{job_id}/video', deprecated=True)
    def video(job_id: str):
        return video_response(job_id, False)

    @app.get('/api/exports/{job_id}/download', deprecated=True)
    def download(job_id: str):
        return video_response(job_id, True)

    # API routes precede static files, so missing API paths never return index.html.
    @app.api_route('/api/{path:path}', methods=['GET', 'POST', 'PUT', 'DELETE'])
    def missing_api(path: str):
        raise HTTPException(404, 'API không tồn tại.')

    dist = ROOT / 'frontend' / 'dist'
    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
    else:
        @app.get('/')
        def setup():
            return {'message': 'Chạy npm install && npm run build trong frontend/, hoặc dùng Vite ở cổng 5173.'}
    return app


app = create_app()
