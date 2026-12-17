"""The only public entry points for evidence-backed 2D style learning."""
from fastapi import HTTPException

from .phase_edits import EditConflict, checked_id
from .skill_improvements import OpenImprovement, ImprovementMessage, ImprovementRevision


def install_skill_improvement_routes(app):
    def perform(action):
        try:
            return action()
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy phiên, snapshot hoặc tài liệu phong cách.')
        except EditConflict as error:
            raise HTTPException(409, str(error))
        except ValueError as error:
            raise HTTPException(422, str(error))
        except (OSError, RuntimeError):
            raise HTTPException(503, 'Không thể đọc hoặc lưu cải tiến Skill. Hãy thử lại.')

    @app.post('/api/skill-improvements', status_code=202)
    def open_improvement(request: OpenImprovement):
        return perform(lambda: app.state.skill_improvements.open(request))

    @app.get('/api/skill-improvements/{session_id}')
    def get_improvement(session_id: str):
        return perform(lambda: app.state.skill_improvements.view(checked_id(session_id)))

    @app.post('/api/skill-improvements/{session_id}/messages', status_code=202)
    def message(session_id: str, request: ImprovementMessage):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request))

    @app.post('/api/skill-improvements/{session_id}/reanalyze', status_code=202)
    def reanalyze(session_id: str, request: ImprovementRevision):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request, reanalyze=True))
