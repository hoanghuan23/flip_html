"""The only public entry points for evidence-backed 2D style learning."""
from fastapi import HTTPException
import uuid

from .api_docs import SKILL_IMPROVEMENTS
from .edit_common import EditConflict, checked_id
from .skill_improvements import ImprovementApply, ImprovementMessage, ImprovementRevision, OpenImprovement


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

    @app.post('/api/projects/{project_id}/style-improvements', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Mở phiên cải tiến phong cách từ video mới nhất của dự án',
              description='Dùng snapshot mới nhất của video Agent đã hoàn tất; đọc phiên trả về để theo dõi phân tích.')
    def open_project_improvement(project_id: str):
        def action():
            video = app.state.videos._latest_completed_video(project_id)
            graphics = app.state.graphics.read(video['graphicsJobId'])
            snapshot = (graphics.get('result') or {}).get('id')
            if not snapshot:
                raise FileNotFoundError(snapshot)
            return app.state.skill_improvements.open(OpenImprovement(projectId=project_id, snapshotId=snapshot))
        return perform(action)

    @app.get('/api/skill-improvements/{session_id}', tags=[SKILL_IMPROVEMENTS],
             summary='Đọc tiến độ, phân tích và hội thoại cải tiến Skill',
             description='Lấy `revision` và `analysis.id` mới nhất trước khi gửi yêu cầu. '
                         'Nếu `outdated` là `true`, hãy phân tích lại.')
    def get_improvement(session_id: str):
        return perform(lambda: app.state.skill_improvements.view(checked_id(session_id)))

    @app.post('/api/skill-improvements/{session_id}/messages', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Trao đổi với AI về kết quả phân tích phong cách',
              description='Gửi `text`, `revision` và `analysisId` hiện tại cùng `requestId` cho lượt trao đổi. '
                          'Đọc lại phiên để theo dõi kết quả.')
    def message(session_id: str, request: ImprovementMessage):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request))

    @app.post('/api/skill-improvements/{session_id}/reanalyze', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Phân tích lại bản xem trước mới nhất',
              description='Gửi `revision` hiện tại và `requestId` mới khi bản phân tích đã cũ hoặc cần tạo lại.')
    def reanalyze(session_id: str, request: ImprovementRevision):
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id), request, reanalyze=True))

    @app.post('/api/skill-improvements/{session_id}/apply', status_code=202, tags=[SKILL_IMPROVEMENTS],
              summary='Áp dụng các mục cải tiến đã chọn vào Skill',
              description='Gửi `itemIds` từ `analysis.items` của phiên. Đọc lại phiên để xem kết quả cập nhật.')
    def apply(session_id: str, request: ImprovementApply):
        session = app.state.skill_improvements.view(checked_id(session_id))
        analysis = session.get('analysis') or {}
        item_ids = request.itemIds
        text = 'Cập nhật các mục ' + ', '.join(str(i) for i in item_ids)
        return perform(lambda: app.state.skill_improvements.submit(checked_id(session_id),
            ImprovementMessage(revision=session['revision'], requestId=checked_id(request.requestId or uuid.uuid4().hex),
                               analysisId=analysis.get('id'), text=text)))
