"""Nơi lưu trạng thái tác vụ: Postgres khi có AGENT_DATABASE_URL, ngược lại là job.json.

Bản Postgres còn ghi phiên bản, hội thoại, token và file vào các bảng chung trong cùng
transaction, để agent khác và hệ thống lớn đọc được mà không cần biết cấu trúc riêng của video.
"""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import uuid

from . import database
from .output_paths import output_id, resolve_output

# kind: (agent, bước, mỗi dự án chỉ chạy một tác vụ, giây tối đa)
KINDS = {
    'scripts': ('video', 'script', True, 1800),
    'graphics': ('video', None, True, 7200),
    'videos': ('video', None, True, 14400),
    'exports': ('video', 'export', False, 3600),
    'phase_edits': ('video', 'scene', False, 1800),
    'skill_improvements': ('video', None, False, 1800),
    'style_drafts': ('style', 'style', False, 1800),
}
STATUS = {'queued': 'queued', 'running': 'running', 'awaiting_confirmation': 'waiting_for_user',
          'idle': 'completed', 'succeeded': 'completed', 'rejected': 'failed', 'failed': 'failed', 'cancelled': 'cancelled'}
TOKENS = ('input_tokens', 'output_tokens', 'cached_input_tokens')
_owners = {}


def default_user():
    return os.environ.get('VIDEO_USER_ID', '').strip() or 'local'


def bind_user(storage, user_id):
    """Mỗi thư mục lưu trữ thuộc đúng một user."""
    _owners[Path(storage).resolve()] = user_id


def job_state(storage, kind):
    if database.enabled():
        return PgState(storage, kind, _owners.get(Path(storage).resolve()) or default_user())
    return FileState(storage, kind)


def read_worker_input(directory):
    """Trạng thái lúc giao việc. Tiến trình con không cần quyền vào database."""
    path = Path(directory) / 'worker_input.json'
    if not path.is_file():
        path = Path(directory) / 'job.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


class FileState:
    def __init__(self, storage, kind):
        self.root = Path(storage) / kind

    def path(self, job_id):
        return resolve_output(self.root, job_id) / 'job.json'

    def read(self, job_id):
        return json.loads(self.path(job_id).read_text(encoding='utf-8'))

    def write(self, job_id, data):
        path = self.path(job_id)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(path)

    def exists(self, job_id):
        return self.path(job_id).is_file()

    def list(self):
        return [json.loads(path.read_text(encoding='utf-8')) for path in self.root.glob('*/job.json')]

    def records(self):
        """Như list, nhưng bỏ qua thư mục hỏng hoặc sai tên."""
        for path in self.root.glob('*/job.json'):
            data = load(path) if output_id(path.parent) else None
            if isinstance(data, dict) and data.get('id') == output_id(path.parent):
                yield data

    def hand_off(self, job_id, directory):
        """Tiến trình con đọc thẳng job.json."""

    def saved_steps(self, project_id):
        return {}

    def save_step(self, job_id, name, input_hash, data):
        """Chỉ bản Postgres lưu kết quả phân tích để dùng lại."""

    def used_provider(self, job_id, config_id, model):
        """Chỉ bản Postgres có cấu hình provider theo user."""


def moment(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def clean(value):
    """Postgres không nhận ký tự NUL trong text và jsonb."""
    if isinstance(value, str):
        return value.replace('\0', '')
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {clean(key): clean(item) for key, item in value.items()}
    return value


def usage_rows(usage):
    """(việc, cảnh, số liệu) từ các dạng thống kê token đang dùng."""
    for stage, row in usage.items():
        if not isinstance(row, dict):
            continue
        if 'phases' in row or 'shared' in row:
            yield from ((stage, str(part), value) for part, value in row.get('phases', {}).items())
            yield stage, '', row.get('shared', {})
        elif 'input_tokens' in row:
            yield stage, '', row
        else:
            yield from ((stage, str(part), value) for part, value in row.items() if isinstance(value, dict))


class PgState:
    def __init__(self, storage, kind, user_id):
        self.storage, self.kind, self.user = Path(storage), kind, user_id
        self.agent, self.step, self.single, self.timeout = KINDS[kind]
        self.used = {}

    # ---------- trạng thái ----------
    def read(self, job_id):
        if not output_id(str(job_id)):
            raise FileNotFoundError(job_id)
        with database.pool().connection() as db:
            row = db.execute('SELECT state FROM jobs WHERE id = %s AND user_id = %s AND kind = %s',
                             (uuid.UUID(job_id), self.user, self.kind)).fetchone()
        if row is None:
            raise FileNotFoundError(job_id)
        return row['state']

    def exists(self, job_id):
        try:
            self.read(job_id)
            return True
        except FileNotFoundError:
            return False

    def list(self):
        with database.pool().connection() as db:
            return [row['state'] for row in db.execute(
                'SELECT state FROM jobs WHERE user_id = %s AND kind = %s ORDER BY created_at, id', (self.user, self.kind))]

    records = list

    def write(self, job_id, data):
        from psycopg.types.json import Json, Jsonb
        key = uuid.UUID(job_id)
        with database.pool().connection() as db:
            # Khóa dự án trước rồi mới khóa tác vụ, để các lần ghi đồng thời không chờ vòng nhau.
            before = db.execute('SELECT project_id, user_id, kind FROM jobs WHERE id = %s', (key,)).fetchone()
            if before and (before['user_id'], before['kind']) != (self.user, self.kind):
                raise FileNotFoundError(job_id)
            project = self.project(db, job_id, data, before and before['project_id'])
            before = db.execute('SELECT status, stage FROM jobs WHERE id = %s FOR UPDATE', (key,)).fetchone()
            status = STATUS[data.get('status', 'idle')]
            progress = data.get('progress')
            db.execute(
                'INSERT INTO jobs (id, project_id, user_id, agent_id, step_key, kind, slot, request_id, request, state, status,'
                ' stage, progress, error, attempt, timeout_seconds, created_at, finished_at) VALUES (%(id)s, %(project)s, %(user)s,'
                ' %(agent)s, %(step)s, %(kind)s, %(slot)s, %(request_id)s, %(request)s, %(state)s, %(status)s, %(stage)s,'
                ' %(progress)s, %(error)s, %(attempt)s, %(timeout)s, %(created)s, %(finished)s) ON CONFLICT (id) DO UPDATE SET'
                ' state = excluded.state, request = excluded.request, status = excluded.status, stage = excluded.stage,'
                ' progress = excluded.progress, error = excluded.error, attempt = excluded.attempt,'
                " started_at = CASE WHEN excluded.status = 'running' THEN coalesce(jobs.started_at, now()) ELSE jobs.started_at END,"
                ' finished_at = excluded.finished_at',
                {'id': key, 'project': project, 'user': self.user, 'agent': self.agent, 'step': self.step, 'kind': self.kind,
                 'slot': self.kind if self.single else f'{self.kind}:{job_id}', 'request_id': data.get('requestId'),
                 'request': Jsonb(clean(data.get('config') or {})), 'state': Json(data), 'status': status,
                 'stage': data.get('stage'),
                 'progress': min(100, max(0, progress)) if isinstance(progress, (int, float)) else None,
                 'error': clean(data.get('error')), 'attempt': data.get('attempt') or 1, 'timeout': self.timeout,
                 'created': moment(data.get('createdAt')),
                 'finished': None if status in ('queued', 'running') else moment(data.get('completedAt') or data.get('updatedAt'))})
            if before is None or (before['status'], before['stage']) != (status, data.get('stage')):
                seq = db.execute('UPDATE jobs SET event_seq = event_seq + 1 WHERE id = %s RETURNING event_seq', (key,)).fetchone()
                event = {'status': status, 'stage': data.get('stage'), 'error': clean(data.get('error'))}
                db.execute("INSERT INTO job_events (job_id, seq, type, data) VALUES (%s, %s, 'status', %s)",
                           (key, seq['event_seq'], Jsonb(event)))
            self.save_usage(db, key, data.get('tokenUsage') or {})
            self.save_messages(db, project, key, data, new=before is None)
            publish = getattr(self, 'publish_' + self.kind, None)
            if publish:
                publish(db, project, key, job_id, data)

    def project(self, db, job_id, data, current=None):
        if self.agent == 'style':
            external, title = job_id, data.get('displayName') or ''
        else:
            external = data.get('projectId') or f"recovered-{data.get('snapshotId')}"
            title = (data.get('result') or {}).get('title', '') if self.kind == 'scripts' else ''
        if current:  # Tác vụ luôn ở nguyên dự án ban đầu.
            db.execute("UPDATE projects SET last_active_at = now(), title = coalesce(nullif(%s, ''), title) WHERE id = %s",
                       (clean(title), current))
            return current
        # Khóa dòng dự án: việc đánh số phiên bản trong cùng dự án chạy lần lượt.
        return db.execute(
            'INSERT INTO projects (user_id, agent_id, external_id, title) VALUES (%s, %s, %s, %s)'
            ' ON CONFLICT (user_id, agent_id, external_id) DO UPDATE SET last_active_at = now(),'
            " title = coalesce(nullif(excluded.title, ''), projects.title) RETURNING id",
            (self.user, self.agent, external, clean(title))).fetchone()['id']

    def save_usage(self, db, key, usage):
        for operation, part, row in usage_rows(usage):
            known = not row.get('unknown_requests')
            tokens = [row.get(name) if known else None for name in TOKENS]
            requests = row.get('requests', row.get('generation_attempts')) or 0
            if not requests and not any(tokens):
                continue
            db.execute('INSERT INTO usage (job_id, operation, part_key, requests, failures, input_tokens, output_tokens, cached_tokens)'
                       ' VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (job_id, operation, part_key, model) DO UPDATE SET'
                       ' requests = excluded.requests, failures = excluded.failures, input_tokens = excluded.input_tokens,'
                       ' output_tokens = excluded.output_tokens, cached_tokens = excluded.cached_tokens',
                       (key, operation, part, requests, row.get('generation_failures') or 0, *tokens))

    def save_messages(self, db, project, key, data, *, new):
        """Các hội thoại chỉ được nối thêm, nên chỉ cần ghi phần chưa có."""
        from psycopg.types.json import Jsonb
        if self.kind == 'phase_edits':
            threads = {part: thread['messages'] for part, thread in data.get('threads', {}).items()}
        elif self.kind in ('style_drafts', 'skill_improvements'):
            threads = {'': data.get('messages') or []}
        elif self.kind == 'scripts' and new:
            text = data.get('instruction')
            if text is None:
                try:
                    text = (resolve_output(self.storage / 'scripts', key.hex) / 'input.txt').read_text(encoding='utf-8')
                except OSError:
                    text = ''
            threads = {'': [{'role': 'user', 'text': text}]} if text else {}
        else:
            return
        saved = {row['part_key']: row['count'] for row in db.execute(
            'SELECT part_key, count(*) FROM messages WHERE job_id = %s GROUP BY part_key', (key,))}
        for part, messages in threads.items():
            for message in messages[saved.get(part, 0):]:
                extra = {name: value for name, value in message.items() if name not in ('role', 'text')}
                db.execute('INSERT INTO messages (project_id, job_id, step_key, part_key, role, content, data)'
                           ' VALUES (%s, %s, %s, %s, %s, %s, %s)',
                           (project, key, self.step, part, message['role'], clean(message.get('text') or ''), Jsonb(clean(extra))))

    # ---------- phiên bản ----------
    def version(self, db, project, step, data, *, key=None, part='', parent=None, job=None, inputs=(), note='',
                input_hash=None, files=()):
        """Thêm một phiên bản rồi chọn nó. Phiên bản đã có thì giữ nguyên và chỉ chọn lại."""
        from psycopg.types.json import Jsonb
        if key is not None:
            found = db.execute('SELECT id FROM versions WHERE id = %s', (key,)).fetchone()
        else:
            found = db.execute('SELECT id FROM versions WHERE project_id = %s AND step_key = %s AND part_key = %s AND input_hash = %s'
                               ' ORDER BY number DESC LIMIT 1', (project, step, part, input_hash)).fetchone()
        if found:
            version_id = found['id']
        else:
            parents = self.existing(db, [parent], project, step, part)
            version_id = db.execute(
                'INSERT INTO versions (id, project_id, agent_id, step_key, part_key, number, parent_id, job_id, note, data, input_hash)'
                ' VALUES (%s, %s, %s, %s, %s, (SELECT coalesce(max(number), 0) + 1 FROM versions WHERE project_id = %s AND step_key = %s'
                ' AND part_key = %s), %s, %s, %s, %s, %s) RETURNING id',
                (key or uuid.uuid4(), project, self.agent, step, part, project, step, part, parents[0] if parents else None, job,
                 clean(note), Jsonb(clean(data)) if data is not None else None, input_hash)).fetchone()['id']
            for source in self.existing(db, inputs):
                db.execute('INSERT INTO version_inputs VALUES (%s, %s) ON CONFLICT DO NOTHING', (version_id, source))
            for path, options in files:
                self.file(db, project, job, version_id, path, **options)
        db.execute('INSERT INTO selections (project_id, step_key, part_key, version_id, approved_at) VALUES (%s, %s, %s, %s, now())'
                   ' ON CONFLICT (project_id, step_key, part_key) DO UPDATE SET version_id = excluded.version_id,'
                   ' approved_at = excluded.approved_at, updated_at = now()', (project, step, part, version_id))
        return version_id

    def existing(self, db, ids, project=None, step=None, part=None):
        ids = [value if isinstance(value, uuid.UUID) else uuid.UUID(value) for value in ids if value]
        rows = db.execute('SELECT v.id FROM versions v JOIN projects p ON p.id = v.project_id WHERE v.id = ANY(%s) AND p.user_id = %s'
                          ' AND (%s::uuid IS NULL OR (v.project_id = %s AND v.step_key = %s AND v.part_key = %s))',
                          (ids, self.user, project, project, step, part)).fetchall()
        return [row['id'] for row in rows]

    def file(self, db, project, job, version_id, path, *, entry=None, mime=None, sha256=''):
        path = Path(path)
        if not path.exists():
            return
        if path.is_dir():
            size, digest = sum(item.stat().st_size for item in path.rglob('*') if item.is_file()), sha256
        else:
            size = path.stat().st_size
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        # Một file kết quả thuộc đúng một phiên bản; ghi lại cùng đường dẫn thì file thuộc bản mới nhất.
        db.execute('INSERT INTO files (project_id, job_id, version_id, origin, name, storage_key, is_folder, entry, mime, bytes, sha256)'
                   " VALUES (%s, %s, %s, 'output', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (storage, storage_key) DO UPDATE SET"
                   ' version_id = excluded.version_id, job_id = excluded.job_id, bytes = excluded.bytes, sha256 = excluded.sha256',
                   (project, job, version_id, path.name, str(path.resolve()), path.is_dir(), entry, mime, size, digest))

    def publish_scripts(self, db, project, key, job_id, data):
        if data.get('status') != 'succeeded':
            return
        script = load(resolve_output(self.storage / 'scripts', job_id) / 'kich_ban.json') or data.get('result')
        self.version(db, project, 'script', script, key=key, parent=data.get('baseScriptId'), job=key,
                     inputs=self.used.pop(job_id, ()),
                     note='Hoàn tác lần sửa gần nhất' if data.get('operation') == 'undo' else data.get('instruction') or '')

    def publish_snapshot(self, db, project, job, snapshot, *, parent=None, changed=None, note=''):
        """Một bản xem trước hoàn chỉnh cùng các cảnh tạo nên nó."""
        output = resolve_output(self.storage / 'previews', snapshot['id'])
        script = load(output / 'kich_ban.json') or {'phases': []}
        script_id = snapshot.get('scriptId')
        inputs = [script_id]
        manifest = load(output / 'png_assets.json')
        if manifest and manifest.get('assets'):
            digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
            inputs.append(self.version(db, project, 'assets', manifest, job=job, inputs=[script_id], input_hash=digest))
        for index, phase in enumerate(script['phases'], 1):
            part = str(phase['id'])
            content = {'phase': phase, 'scene': load(output / f'phase_{index}.scene.json')}
            digest = hashlib.sha256(json.dumps([script_id, content], sort_keys=True).encode()).hexdigest()
            current = db.execute("SELECT version_id FROM selections WHERE project_id = %s AND step_key = 'scene' AND part_key = %s",
                                 (project, part)).fetchone()
            inputs.append(self.version(db, project, 'scene', content, part=part, job=job, inputs=[script_id], input_hash=digest,
                                       parent=current['version_id'] if current and part == changed else None,
                                       note=note if part == changed else ''))
        self.version(db, project, 'preview', snapshot, key=uuid.UUID(snapshot['id']), parent=parent, job=job, inputs=inputs, note=note,
                     files=[(output, {'entry': 'index.html', 'mime': 'text/html', 'sha256': snapshot.get('revision') or ''})])

    def publish_graphics(self, db, project, key, job_id, data):
        result = data.get('result')
        if data.get('status') == 'succeeded' and result and result.get('complete') is not False:
            self.publish_snapshot(db, project, key, result)

    def publish_phase_edits(self, db, project, key, job_id, data):
        ids = data.get('snapshotIds') or []
        known = set(self.existing(db, ids))
        operation = data.get('operation') or {}
        for parent, snapshot_id in zip(ids, ids[1:]):
            if uuid.UUID(snapshot_id) in known:
                continue
            last = snapshot_id == ids[-1]
            snapshot = data['snapshot'] if last else load(resolve_output(self.storage / 'previews', snapshot_id) / 'snapshot.json')
            if not snapshot:
                continue
            part = operation.get('phaseId') if last else None
            request = next((message['text'] for message in (data.get('threads') or {}).get(part, {}).get('messages', [])
                            if message.get('id') == operation.get('id')), '')
            self.publish_snapshot(db, project, key, snapshot, parent=parent, changed=part,
                                  note='Hoàn tác lần sửa gần nhất' if last and operation.get('undo') else request)

    def publish_exports(self, db, project, key, job_id, data):
        if data.get('status') == 'succeeded':
            self.version(db, project, 'export', {name: data.get(name) for name in ('config', 'duration', 'width', 'height')},
                         key=key, job=key, inputs=[data.get('snapshotId')],
                         files=[(self.storage / 'exports' / job_id / 'video.mp4', {'mime': 'video/mp4'})])

    def publish_style_drafts(self, db, project, key, job_id, data):
        if data.get('status') != 'succeeded' or not data.get('design') or not data.get('preview'):
            return
        revision = str(data['preview']['revision'])
        self.version(db, project, 'style', data['design'], job=key, input_hash='revision-' + revision,
                     files=[(self.storage / 'style_drafts' / job_id / 'versions' / revision / 'preview_style.png',
                             {'mime': 'image/png'})])

    def publish_videos(self, db, project, key, job_id, data):
        children = [uuid.UUID(data[field]) for field in ('scriptJobId', 'graphicsJobId', 'exportJobId') if data.get(field)]
        # Kịch bản có sẵn từ trước không phải là tác vụ con của lần tạo video này.
        db.execute('UPDATE jobs SET parent_id = %s WHERE id = ANY(%s) AND project_id = %s AND parent_id IS NULL AND created_at >= %s',
                   (key, children, project, moment(data.get('createdAt'))))

    # ---------- giao việc cho tiến trình con ----------
    def hand_off(self, job_id, directory):
        path = Path(directory) / 'worker_input.json'
        path.write_text(json.dumps(self.read(job_id), ensure_ascii=False), encoding='utf-8')

    def used_provider(self, job_id, config_id, model):
        with database.pool().connection() as db:
            db.execute('UPDATE jobs SET provider_config_id = %s, model = %s WHERE id = %s AND user_id = %s',
                       (config_id, model, uuid.UUID(job_id), self.user))

    def saved_steps(self, project_id):
        """JSON của các bước phân tích đã chạy, theo dấu vân tay đầu vào."""
        with database.pool().connection() as db:
            return {row['input_hash']: row['data'] for row in db.execute(
                'SELECT v.input_hash, v.data FROM versions v JOIN projects p ON p.id = v.project_id WHERE p.user_id = %s'
                " AND p.agent_id = %s AND p.external_id = %s AND v.step_key = 'analysis' ORDER BY v.number",
                (self.user, self.agent, project_id))}

    def save_step(self, job_id, name, input_hash, data):
        with database.pool().connection() as db:
            current = db.execute('SELECT project_id FROM jobs WHERE id = %s AND user_id = %s', (uuid.UUID(job_id), self.user)).fetchone()
            project = self.project(db, job_id, {}, current['project_id'])
            version_id = self.version(db, project, 'analysis', data, part=name, job=uuid.UUID(job_id), input_hash=input_hash)
        self.used.setdefault(job_id, []).append(version_id)


def import_files(storage):
    """Đưa các job.json có từ trước vào database, bỏ qua tác vụ đã nhập. File gốc được giữ nguyên."""
    count = 0
    for kind in ('scripts', 'graphics', 'exports', 'videos', 'phase_edits', 'skill_improvements', 'style_drafts'):
        state = job_state(storage, kind)
        known = {row.get('id') for row in state.list()}
        rows = [row for row in FileState(storage, kind).records() if row['id'] not in known]
        for row in sorted(rows, key=lambda row: row.get('createdAt') or row.get('updatedAt') or ''):
            try:
                state.write(row['id'], row)
                count += 1
            except (KeyError, TypeError, ValueError, AttributeError, OSError) as error:
                # Một bản ghi hỏng không được chặn máy chủ; file còn nguyên nên lần sau thử lại.
                logging.getLogger(__name__).warning('Không nhập được %s/%s: %r', kind, row['id'], error)
    return count
