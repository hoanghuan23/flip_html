"""Style catalog, conversations and verified preview resources."""
import re
from fastapi import HTTPException
from fastapi.responses import FileResponse

from . import models
from .api_docs import STYLE_CATALOG, STYLE_DRAFTS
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

    @app.get('/api/style-config', tags=[STYLE_CATALOG], summary='Lấy danh sách nhóm chủ đề và phong cách',
             description='Lấy `categoryId` từ `categories[].id` và chọn `styleId` trong `allowed_styles` của nhóm đó.')
    def catalog():
        return perform(models.load_style_config)

    @app.get('/api/styles/{style_id}/preview', tags=[STYLE_CATALOG], summary='Xem ảnh mẫu của phong cách',
             description='Trả ảnh PNG của phong cách đã có trong danh mục. Dùng `style_id` lấy từ `styles[].id`.')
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

    @app.post('/api/style-drafts', status_code=201, tags=[STYLE_DRAFTS],
              summary='Tạo hoặc mở lại bản nháp phong cách',
              description='Gửi `projectId` và `categoryId`. Dùng `sourceStyleId` để sửa phong cách do bạn tạo, '
                          'hoặc `fresh: true` để bắt đầu bản nháp mới. Giữ `id` trả về để gọi các bước sau.')
    def create_draft(request: DraftRequest):
        return perform(lambda: app.state.styles.create(request))

    @app.get('/api/style-drafts/{draft_id}', tags=[STYLE_DRAFTS], summary='Đọc trạng thái và nội dung bản nháp',
             description='Đọc hội thoại, tiến độ và `revision` hiện tại. '
                         'Khi có ảnh mẫu, mở `preview.imageUrl` trong phản hồi.')
    def read_draft(draft_id: str):
        return perform(lambda: app.state.styles.read(checked_id(draft_id)))

    @app.post('/api/style-drafts/{draft_id}/messages', status_code=202, tags=[STYLE_DRAFTS],
              summary='Gửi mô tả hoặc ảnh tham khảo cho AI',
              description='Gửi văn bản hoặc ảnh kèm `revision` hiện tại. '
                          'Đọc lại bản nháp để theo dõi lượt tạo ảnh mẫu.')
    def message(draft_id: str, request: MessageRequest):
        return perform(lambda: app.state.styles.turn(checked_id(draft_id), request))

    @app.post('/api/style-drafts/{draft_id}/regenerate', status_code=202, tags=[STYLE_DRAFTS],
              summary='Tạo lại ảnh mẫu từ thiết kế hiện tại',
              description='Dùng khi bản nháp đã có thiết kế và bạn muốn tạo ảnh mẫu khác. Gửi `revision` hiện tại.')
    def regenerate(draft_id: str, request: RevisionRequest):
        return perform(lambda: app.state.styles.turn(checked_id(draft_id), MessageRequest(revision=request.revision), regenerate=True))

    @app.post('/api/style-drafts/{draft_id}/name', tags=[STYLE_DRAFTS], summary='Đổi tên bản nháp phong cách',
              description='Cập nhật tên hiển thị với `revision` hiện tại khi bản nháp đã xử lý xong lượt đang chạy.')
    def rename(draft_id: str, request: NameRequest):
        def update():
            manager = app.state.styles
            with manager.lock:
                draft = manager.read(checked_id(draft_id))
                if draft['revision'] != request.revision or draft['status'] in ('queued', 'running'):
                    raise StudioConflict('Bản nháp đang thay đổi. Hãy thử lại sau.')
                return manager.update(draft_id, displayName=request.name)
        return perform(update)

    @app.post('/api/style-drafts/{draft_id}/save', tags=[STYLE_DRAFTS], summary='Lưu phong cách vào danh mục',
              description='Lưu bản nháp có `status: succeeded`. Gửi `name`, `revision` hiện tại và '
                          '`baseStyleRevision` lấy từ bản nháp khi cập nhật phong cách đã có. '
                          'Dùng `null` cho phong cách mới.')
    def save(draft_id: str, request: SaveRequest):
        return perform(lambda: app.state.styles.save(checked_id(draft_id), request))

    @app.get('/api/style-drafts/{draft_id}/references/{image_id}.png', tags=[STYLE_DRAFTS],
             summary='Mở ảnh tham khảo đã gửi trong hội thoại',
             description='Lấy `image_id` từ ảnh đính kèm trong `messages` của bản nháp. Phản hồi là ảnh PNG.')
    def reference(draft_id: str, image_id: str):
        checked_id(draft_id)
        checked_id(image_id)
        path = app.state.styles.root / draft_id / 'references' / (image_id + '.png')
        if not path.is_file():
            raise HTTPException(404, 'Không tìm thấy ảnh tham khảo.')
        return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'no-store'})

    @app.get('/api/style-drafts/{draft_id}/versions/{revision}/{filename:path}', tags=[STYLE_DRAFTS],
             summary='Mở ảnh mẫu của một phiên bản bản nháp',
             description='Mở URL từ `preview.imageUrl`. Tên tệp ảnh mẫu là `preview_style.png`.')
    def preview(draft_id: str, revision: int, filename: str):
        checked_id(draft_id)
        root = app.state.styles.root / draft_id / 'versions' / str(revision)
        path = (root / filename).resolve()
        # Only complete, checked revisions are visible. Never expose prompts or source files.
        allowed = filename == 'preview_style.png'
        if (revision < 1 or not allowed or not path.is_relative_to(root.resolve())
                or not (root / 'design.json').is_file() or not path.is_file()):
            raise HTTPException(404, 'Preview phong cách chưa sẵn sàng.')
        return FileResponse(path, headers={'Cache-Control': 'no-store'})
