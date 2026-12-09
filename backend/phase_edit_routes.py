"""Phase chat API; only complete preview revisions are served by preview routes."""
from fastapi import HTTPException
from fastapi.responses import FileResponse

from .phase_edits import OpenEdit, EditMessage, EditRevision, EditConflict, checked_id, read_json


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

    @app.post('/api/phase-edits')
    def open_edit(request: OpenEdit):
        return perform(lambda: app.state.phase_edits.open(request))

    @app.get('/api/phase-edits/{session_id}')
    def get_edit(session_id: str):
        return perform(lambda: app.state.phase_edits.read(checked_id(session_id)))

    @app.post('/api/phase-edits/{session_id}/phases/{phase_id}/messages', status_code=202)
    def send(session_id: str, phase_id: str, request: EditMessage):
        return perform(lambda: app.state.phase_edits.submit(session_id, phase_id, request))

    @app.post('/api/phase-edits/{session_id}/phases/{phase_id}/undo', status_code=202)
    def undo(session_id: str, phase_id: str, request: EditRevision):
        return perform(lambda: app.state.phase_edits.submit(session_id, phase_id, request, undo=True))

    @app.get('/api/phase-edits/{session_id}/images/{image_id}')
    def image(session_id: str, image_id: str):
        def response():
            directory = app.state.phase_edits.root / checked_id(session_id) / 'images' / checked_id(image_id)
            metadata = read_json(directory / 'image.json')
            return FileResponse(directory / ('original.' + metadata['extension']),
                                headers={'Cache-Control': 'private, max-age=31536000, immutable'})
        return perform(response)
