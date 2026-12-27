"""Read saved phase edits and reconcile interrupted operations at startup."""
from pydantic import BaseModel, ConfigDict, Field

from .edit_common import ID, EditConflict, checked_id, read_json, validate_edit_source, write_json
from .jobs import now
from .scripts import ACTIVE
from .state import PgState, job_state


class OpenEdit(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    snapshotId: str = Field(pattern=ID)


class EditMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0, strict=True)
    requestId: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=4000)
    time: float = Field(default=0, ge=0, allow_inf_nan=False)


class PhaseEditHistory:
    def __init__(self, storage, *, event_sink=None):
        self.state = job_state(storage, 'phase_edits')
        for session in self.state.records():
            if session.get('status') in ACTIVE:
                if isinstance(self.state, PgState):
                    self.state.replay_calls(session['id'])
                session.update(status='failed', stage='failed', storageStatus='interrupted', updatedAt=now(),
                               error='Máy chủ đã khởi động lại. Hãy dùng Sửa đổi kịch bản để tiếp tục.')
                self.state.write(session['id'], session)
                if event_sink:
                    event_sink(session.get('projectId'))

            # A restart may have occurred between writing the session and its operation.
            operation = session.get('operation')
            if not operation or session.get('status') != 'failed':
                continue
            path = storage / 'phase_edits' / session['id'] / 'operations' / operation['id'] / 'operation.json'
            if path.is_file():
                record = read_json(path)
                if record.get('status') in ACTIVE:
                    record.update(status='failed', error=session.get('error'), updatedAt=now())
                    write_json(path, record)

    def read(self, session_id):
        return self.state.read(session_id)
