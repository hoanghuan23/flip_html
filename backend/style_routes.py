"""Style catalog, conversations and verified preview resources."""
import re
from fastapi import HTTPException
from fastapi.responses import FileResponse

from . import models
from .style_studio import DraftRequest, MessageRequest, RevisionRequest, SaveRequest, NameRequest, StudioConflict
from .jobs import ROOT


def install_style_routes(app):
    def checked_id(value):
        if not re.fullmatch(r'[a-f0-9]{32}', value):
            raise HTTPException(404, 'Không tìm thấy bản nháp phong cách.')
        return value

    def perform(action):
        try:
            return action()
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy bản nháp hoặc tài nguyên phong cách.')
        except StudioConflict as error:
            raise HTTPException(409, str(error))
        except ValueError as error:
            raise HTTPException(422, str(error))
        except OSError:
            raise HTTPException(503, 'Không thể đọc hoặc lưu phong cách. Hãy kiểm tra máy chủ.')

    @app.get('/api/style-config')
    def catalog():
        return perform(models.load_style_config)

    @app.get('/api/styles/{style_id}/preview')
    def style_preview(style_id: str):
        from render_style import STYLES_ROOT
        with models.STYLE_LOCK:
            entry = next((r for r in models.load_style_config()['styles'] if r['id'] == style_id), None)
            if entry is None:
                raise HTTPException(404, 'Không tìm thấy phong cách.')
            path = (ROOT / entry['preview_path']).resolve()
            if not path.is_relative_to(STYLES_ROOT.resolve()) or not path.is_file() or path.suffix != '.png':
                raise HTTPException(404, 'Không tìm thấy ảnh phong cách.')
            return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})

    @app.post('/api/style-drafts', status_code=201)
    def create_draft(request: DraftRequest):
        return perform(lambda: app.state.styles.create(request))

    @app.get('/api/style-drafts/{draft_id}')
    def read_draft(draft_id: str):
        return perform(lambda: app.state.styles.read(checked_id(draft_id)))

    @app.post('/api/style-drafts/{draft_id}/messages', status_code=202)
    def message(draft_id: str, request: MessageRequest):
        return perform(lambda: app.state.styles.turn(checked_id(draft_id), request))

    @app.post('/api/style-drafts/{draft_id}/regenerate', status_code=202)
    def regenerate(draft_id: str, request: RevisionRequest):
        return perform(lambda: app.state.styles.turn(checked_id(draft_id), MessageRequest(revision=request.revision), regenerate=True))

    @app.post('/api/style-drafts/{draft_id}/name')
    def rename(draft_id: str, request: NameRequest):
        def update():
            manager = app.state.styles
            with manager.lock:
                draft = manager.read(checked_id(draft_id))
                if draft['revision'] != request.revision or draft['status'] in ('queued', 'running'):
                    raise StudioConflict('Bản nháp đang thay đổi. Hãy thử lại sau.')
                return manager.update(draft_id, displayName=request.name)
        return perform(update)

    @app.post('/api/style-drafts/{draft_id}/save')
    def save(draft_id: str, request: SaveRequest):
        return perform(lambda: app.state.styles.save(checked_id(draft_id), request))

    @app.get('/api/style-drafts/{draft_id}/references/{image_id}.png')
    def reference(draft_id: str, image_id: str):
        checked_id(draft_id)
        checked_id(image_id)
        path = app.state.styles.root / draft_id / 'references' / (image_id + '.png')
        if not path.is_file():
            raise HTTPException(404, 'Không tìm thấy ảnh tham khảo.')
        return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})

    @app.get('/api/style-drafts/{draft_id}/versions/{revision}/{filename:path}')
    def preview(draft_id: str, revision: int, filename: str):
        checked_id(draft_id)
        root = app.state.styles.root / draft_id / 'versions' / str(revision)
        path = (root / filename).resolve()
        # Only complete, checked revisions are visible. Never expose prompts or source files.
        allowed = (filename in ('phase_1.html', 'preview_style.png') or
                   re.fullmatch(r'assets/motion-canvas-[a-f0-9]{24}\.js', filename))
        if (revision < 1 or not allowed or not path.is_relative_to(root.resolve())
                or not (root / 'design.json').is_file() or not path.is_file()):
            raise HTTPException(404, 'Preview phong cách chưa sẵn sàng.')
        return FileResponse(path, headers={'Cache-Control': 'no-store'})
