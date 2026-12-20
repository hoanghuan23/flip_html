"""Mỗi user lưu provider, model và key của mình. API không bao giờ trả lại key."""
from typing import Annotated
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from . import database
from .api_docs import PROVIDERS
from .state import default_user
from .users import PROVIDER, current_user, endpoints, seal

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ProviderConfigRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Text = 'Agent video'
    model: Text
    apiKey: SecretStr = Field(min_length=8, max_length=500)
    endpointId: Text = 'default'
    isDefault: bool = True
    agentId: Text | None = None  # None: dùng cho mọi agent của user


def show(row):
    return {'id': str(row['id']), 'provider': row['provider'], 'name': row['name'], 'model': row['model'],
            'agentId': row['agent_id'], 'endpointId': row['endpoint_id'], 'keyLast4': row['key_last4'], 'isDefault': row['is_default'],
            'createdAt': row['created_at'].isoformat()}


def install_provider_routes(app):
    def user():
        if not database.enabled():
            raise HTTPException(409, 'Cần đặt AGENT_DATABASE_URL để lưu cấu hình provider theo user.')
        return current_user.get() or default_user()

    @app.get('/api/provider-configs', tags=[PROVIDERS], summary='Xem cấu hình AI và danh sách máy chủ cho phép',
             description='Xem các model đã lưu, endpoint có thể chọn và bốn ký tự cuối của API key.')
    def list_configs():
        owner = user()
        with database.pool().connection() as db:
            rows = db.execute('SELECT * FROM provider_configs WHERE user_id = %s AND deleted_at IS NULL ORDER BY created_at',
                              (owner,)).fetchall()
        # Danh sách gồm cả cấu hình user lưu ở agent khác trong cùng database.
        return {'configs': [show(row) for row in rows], 'provider': PROVIDER, 'endpoints': sorted(endpoints())}

    @app.post('/api/provider-configs', status_code=201, tags=[PROVIDERS],
              summary='Lưu cấu hình model và API key',
              description='Chọn `endpointId` từ danh sách máy chủ cho phép. Đặt `agentId` là `video`, `style` '
                          'hoặc `character` để áp dụng cho một agent, hoặc để trống để dùng chung.')
    def create_config(request: ProviderConfigRequest):
        owner, key = user(), request.apiKey.get_secret_value().strip()
        if request.endpointId not in endpoints():
            raise HTTPException(422, 'endpointId không có trong danh sách máy chủ cho phép.')
        if len(key) < 8 or not key.isascii() or not key.isprintable():
            raise HTTPException(422, 'API key không hợp lệ.')
        config_id = uuid.uuid4()
        if request.agentId not in (None, 'video', 'style', 'character'):
            raise HTTPException(422, 'agentId không có trong danh sách agent.')
        try:
            sealed = seal(config_id, key)
        except RuntimeError as error:
            raise HTTPException(503, str(error))
        with database.pool().connection() as db:
            if request.isDefault:
                db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                           (f'agent-video:provider:{owner}:{request.agentId or str()}',))
                db.execute('UPDATE provider_configs SET is_default = false, updated_at = now() WHERE user_id = %s AND is_default'
                           ' AND agent_id IS NOT DISTINCT FROM %s', (owner, request.agentId))
            return show(db.execute(
                'INSERT INTO provider_configs (id, user_id, agent_id, provider, name, model, endpoint_id, key_sealed, key_last4, is_default)'
                ' VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *',
                (config_id, owner, request.agentId, PROVIDER, request.name, request.model, request.endpointId, sealed, key[-4:],
                 request.isDefault)).fetchone())

    @app.delete('/api/provider-configs/{config_id}', status_code=204, tags=[PROVIDERS],
                summary='Xóa cấu hình AI đã lưu', description='Dùng `id` lấy từ danh sách cấu hình.')
    def delete_config(config_id: uuid.UUID):
        owner = user()
        with database.pool().connection() as db:
            row = db.execute('UPDATE provider_configs SET deleted_at = now(), key_sealed = NULL, is_default = false'
                             ' WHERE id = %s AND user_id = %s AND deleted_at IS NULL RETURNING id', (config_id, owner)).fetchone()
        if row is None:
            raise HTTPException(404, 'Không tìm thấy cấu hình provider.')
