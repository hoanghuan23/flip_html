"""The only public entry points for evidence-backed 2D style learning."""
from fastapi import HTTPException

from .api_docs import SKILL_IMPROVEMENTS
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

    @app.post('/api/skill-improvements', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Mở phiên phân tích để cải tiến Skill phong cách',
              description='Gửi `projectId` và `snapshotId` của bản animation Motion Canvas 2D hoàn chỉnh '
                          'thuộc phong cách được hỗ trợ. Dùng `id` trả về để đọc phiên.')
    def open_improvement(request: OpenImprovement):
        return perform(lambda: app.state.skill_improvements.open(request))

    @app.get('/api/skill-improvements/{session_id}', tags=[SKILL_IMPROVEMENTS],
             summary='Đọc tiến độ, phân tích phong cách và tư thế, GIF chờ duyệt',
             description='Lấy `revision` và `analysis.id` mới nhất trước khi gửi yêu cầu. '
                         'Dùng `mediaReview.id` khi trả lời về tư thế và GIF đang chờ. '
                         'Nếu `outdated` là `true`, hãy phân tích lại.')
    def get_improvement(session_id: str):
        return perform(lambda: app.state.skill_improvements.view(checked_id(session_id)))

    @app.post('/api/skill-improvements/{session_id}/messages', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Trao đổi với AI về phong cách hoặc quyết định lưu tư thế và GIF',
              description='Gửi `text`, `revision` và `requestId` cùng `analysisId` hoặc `mediaReviewId` hiện tại. '
                          'Đọc lại phiên để theo dõi kết quả.')
    def message(session_id: str, request: ImprovementMessage):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request))

    @app.post('/api/skill-improvements/{session_id}/reanalyze', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Phân tích lại bản xem trước mới nhất',
              description='Gửi `revision` hiện tại và `requestId` mới khi bản phân tích đã cũ hoặc cần tạo lại.')
    def reanalyze(session_id: str, request: ImprovementRevision):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request, reanalyze=True))
