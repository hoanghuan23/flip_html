"""Read saved phase-edit sessions and retire phase-local mutations."""
from fastapi import HTTPException
from .api_docs import LEGACY
from .edit_common import EditConflict, checked_id
from .phase_edits import OpenEdit, EditMessage


def install_phase_edit_routes(app):
    def perform(action):
        try:
            return action()
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy phiên sửa hoặc tài nguyên.')
        except EditConflict as error:
            raise HTTPException(409, str(error))
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể đọc hoặc lưu chỉnh sửa. Hãy thử lại.')

    @app.post('/api/phase-edits', status_code=410, deprecated=True, tags=[LEGACY],
              summary='Mở phiên sửa từng đoạn qua API cũ',
              description='Endpoint này trả HTTP `410`. Dùng `POST /api/script-revisions` để bắt đầu chỉnh sửa.')
    def open_edit(request: OpenEdit):
        raise HTTPException(410, 'Hãy dùng Sửa đổi kịch bản để AI xác định các phase cần sửa.')

    @app.get('/api/phase-edits/{session_id}', tags=[LEGACY], summary='Đọc phiên sửa từng đoạn đã lưu',
             description='Dùng ID của phiên chỉnh sửa cũ để xem lại trạng thái và lịch sử.')
    def get_edit(session_id: str):
        return perform(lambda: app.state.phase_edits.read(checked_id(session_id)))

    @app.post('/api/phase-edits/{session_id}/phases/{phase_id}/messages', status_code=410, deprecated=True,
              tags=[LEGACY], summary='Gửi yêu cầu sửa từng đoạn qua API cũ',
              description='Endpoint này trả HTTP `410`. Gửi yêu cầu sửa qua `POST /api/script-revisions`.')
    def send(session_id: str, phase_id: str, request: EditMessage):
        raise HTTPException(410, 'Hãy dùng Sửa đổi kịch bản để AI xác định các phase cần sửa.')
