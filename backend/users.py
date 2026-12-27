"""user_id do hệ thống lớn gửi sang, và provider cùng key của từng user.

Không đặt AGENT_SERVICE_TOKEN: chạy một mình trên máy, mọi yêu cầu thuộc user mặc định, key lấy từ .env.
Có AGENT_SERVICE_TOKEN: mỗi yêu cầu phải kèm X-Service-Token và X-User-Id, key lấy từ provider_configs.
"""
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import uuid

from . import database
from .state import bind_user, default_user

PROVIDER = 'codex'  # Giao thức /generate mà project đang gọi.
SECRETS = ('AGENT_DATABASE_URL', 'AGENT_SERVICE_TOKEN', 'AGENT_KEY_SECRET')
AI_KEYS = ('CODEX_API_TOKEN', 'IMAGE_API_KEY', 'CODEX_MODEL')
USER_ID = re.compile(r'[A-Za-z0-9._:@-]{1,128}')
current_user = ContextVar('video_user', default=None)
_slots = {}
_slots_lock = threading.Lock()


class ProviderError(ValueError):
    pass


def service_token():
    database.database_url()  # nạp .env
    return os.environ.get('AGENT_SERVICE_TOKEN', '').strip()


def check_settings():
    from .codex_cli import enabled
    token = service_token()
    local = enabled()
    if not token:
        return
    if local:
        raise RuntimeError('Chế độ Codex CLI dùng tài khoản local. Hãy bỏ AGENT_SERVICE_TOKEN hoặc dùng chế độ HTTP.')
    if not database.enabled():
        raise RuntimeError('AGENT_SERVICE_TOKEN cần đi cùng AGENT_DATABASE_URL.')
    if len(token) < 32:
        raise RuntimeError('AGENT_SERVICE_TOKEN cần ít nhất 32 ký tự.')
    private_key()


class UserMiddleware:
    """Xác định user trước mọi API. Trang tĩnh và /api/health không cần user."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        expected = service_token()
        if scope['type'] != 'http' or not scope['path'].startswith('/api/') or scope['path'] == '/api/health' or not expected:
            return await self.app(scope, receive, send)
        headers = {name.decode('latin-1').lower(): value.decode('latin-1') for name, value in scope['headers']}
        if not secrets.compare_digest(headers.get('x-service-token', '').encode(), expected.encode()):
            return await self.refuse(send, 401, 'Thiếu hoặc sai X-Service-Token.')
        user = headers.get('x-user-id', '')
        if not USER_ID.fullmatch(user):
            return await self.refuse(send, 400, 'Thiếu X-User-Id hoặc X-User-Id không hợp lệ.')
        token = current_user.set(user)
        try:
            await self.app(scope, receive, send)
        finally:
            current_user.reset(token)

    @staticmethod
    async def refuse(send, status, detail):
        body = json.dumps({'detail': detail}, ensure_ascii=False).encode()
        await send({'type': 'http.response.start', 'status': status,
                    'headers': [(b'content-type', b'application/json'), (b'content-length', str(len(body)).encode())]})
        await send({'type': 'http.response.body', 'body': body})


class Workspaces:
    """Mỗi user một thư mục lưu trữ, thư viện nhân vật và bộ quản lý tác vụ riêng.

    User mặc định dùng ngay thư mục gốc, nên dữ liệu có trước khi có user vẫn ở nguyên chỗ cũ.
    """

    def __init__(self, storage, templates, start):
        self.storage, self.templates, self.start = storage, templates, start
        self.lock = threading.Lock()
        self.opened = {}
        self.running = False

    def paths(self, user=None):
        user = user or current_user.get() or default_user()
        if user == default_user():
            storage, templates = self.storage, self.templates
        else:
            storage = self.storage / 'users' / hashlib.sha256(user.encode()).hexdigest()[:32]
            templates = storage / 'templates'
        bind_user(storage, user)
        return user, storage, templates

    def current(self, user=None):
        """Bộ quản lý của user hiện tại, hoặc None khi máy chủ chưa khởi động."""
        user, storage, templates = self.paths(user)
        with self.lock:
            if user not in self.opened and self.running:
                storage.mkdir(parents=True, exist_ok=True)
                self.opened[user] = self.start(storage, templates)
            return self.opened.get(user)

    def open(self):
        self.running = True
        self.current(default_user())
        if database.enabled():
            # Tác vụ đang chạy lúc máy chủ dừng phải được báo lỗi ngay, không chờ user quay lại.
            with database.pool().connection() as db:
                users = [row['user_id'] for row in db.execute(
                    "SELECT DISTINCT user_id FROM jobs WHERE status IN ('queued', 'running')")]
            for user in users:
                self.current(user)

    def close(self):
        with self.lock:
            self.running = False
            opened, self.opened = list(self.opened.values()), {}
        for managers in opened:
            managers.close()


def run_in_slot(manager, kind, function, *args):
    """Giới hạn số tác vụ cùng loại của mọi user cộng lại, như một hàng đợi chung."""
    with _slots_lock:
        if kind not in _slots:
            _slots[kind] = threading.BoundedSemaphore(max(1, int(os.environ.get('VIDEO_MAX_WORKERS') or 1)))
        slot = _slots[kind]
    while not slot.acquire(timeout=.5):
        if manager.stopping:
            return
    try:
        function(*args)
    finally:
        slot.release()


# ---------- provider và key ----------
def private_key():
    from nacl.public import PrivateKey
    value = os.environ.get('AGENT_KEY_SECRET', '').strip()
    if not re.fullmatch(r'[0-9a-fA-F]{64}', value):
        raise RuntimeError('AGENT_KEY_SECRET phải là 64 ký tự hex. Tạo bằng: python -c "import secrets; print(secrets.token_hex(32))"')
    return PrivateKey(bytes.fromhex(value))


def seal(config_id, key):
    """Cùng định dạng với Map Agent, để hai agent dùng chung một cấu hình."""
    from nacl.public import SealedBox
    return SealedBox(private_key().public_key).encrypt(json.dumps({'config_id': str(config_id), 'key': key}).encode())


def unseal(row):
    from nacl.exceptions import CryptoError
    from nacl.public import SealedBox
    try:
        saved = json.loads(SealedBox(private_key()).decrypt(bytes(row['key_sealed'])))
    except CryptoError as error:
        raise ProviderError('Không mở được key đã lưu. Hãy nhập lại key.') from error
    if saved['config_id'] != str(row['id']):
        raise ProviderError('Key đã lưu không khớp cấu hình. Hãy nhập lại key.')
    return saved['key']


def endpoints():
    """Các địa chỉ AI được phép dùng. User chỉ chọn tên, không tự nhập URL."""
    database.database_url()
    result = {'default': os.environ.get('CODEX_API_URL', '').strip()}
    for item in os.environ.get('VIDEO_AI_ENDPOINTS', '').split(','):
        name, separator, url = item.strip().partition('=')
        if separator:
            result[name.strip()] = url.strip()
    return {name: url for name, url in result.items() if url}


def find_config(db, user, agent):
    return db.execute(
        'SELECT c.* FROM provider_configs c WHERE c.user_id=%s AND c.deleted_at IS NULL AND c.key_sealed IS NOT NULL'
        ' AND c.provider=%s AND c.endpoint_id=ANY(%s) AND (c.agent_id=%s OR c.agent_id IS NULL)'
        ' AND c.is_default ORDER BY c.agent_id IS NULL LIMIT 1',
        (user, PROVIDER, list(endpoints()), agent)).fetchone()


def worker_env(state=None, job_id=None, *, user=None, agent=None):
    """Môi trường cho tiến trình con. Có job_id hoặc user thì kèm key AI của đúng user đó."""
    from . import database as db_module
    from .codex_cli import WORKSPACE_ENV
    env = os.environ.copy()
    env.pop(WORKSPACE_ENV, None)
    env['VIDEO_DB_JOB_INPUT'] = '1' if db_module.enabled() else ''
    if db_module.enabled() and job_id:
        env.update(VIDEO_USAGE_EVENTS='1', VIDEO_USAGE_JOB=job_id, VIDEO_USAGE_ATTEMPT=str(state.current_attempt(job_id)))
    else:
        env['VIDEO_USAGE_EVENTS'] = ''
    # Empty values prevent a child from reloading server credentials from .env.
    env.update(dict.fromkeys(SECRETS, ''))
    if not service_token():
        return env
    env.update(dict.fromkeys(AI_KEYS, ''))
    owner = user or state.user
    if state is not None:
        storage = Path(state.storage)
        if storage.parent.name == 'users':
            root = storage.parent.parent
            env['VIDEO_TEMPLATES_DIR'] = str(storage / 'templates')
            env.setdefault('VIDEO_TOOLS_DIR', str(root / 'tools'))
            env.setdefault('HF_HOME', str(root / 'tools/hf-cache'))
    if job_id is None and user is None:
        return env
    with db_module.pool().connection() as db:
        row = find_config(db, owner, agent or state.agent)
    if row is None:
        raise ProviderError(f'Bạn chưa cấu hình provider và API key cho agent {agent or state.agent}.')
    env.update(CODEX_API_URL=endpoints()[row['endpoint_id']], CODEX_API_TOKEN=unseal(row),
               CODEX_MODEL=row['model'], VIDEO_AI_ENDPOINT_ID=row['endpoint_id'])
    if row['endpoint_id'] != 'default':
        # Địa chỉ ảnh trong .env thuộc máy chủ mặc định; không gửi key của nơi khác tới đó.
        env.update(dict.fromkeys(('IMAGE_API_BASE_URL', 'CODEX_IMAGE_API_URL', 'IMAGE_MODEL'), ''))
    if job_id:
        state.used_provider(job_id, row['id'], row['model'])
    return env
