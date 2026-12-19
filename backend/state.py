"""Persistent job state, version publication, and disk artifact lookup."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

from . import database
from .output_paths import output_id, resolve_output

KINDS = {kind: 'video' for kind in ('scripts', 'graphics', 'videos', 'exports', 'phase_edits', 'skill_improvements')}
KINDS.update(style_drafts='style', character_kits='character')
STATUS = {'queued': 'queued', 'running': 'running', 'awaiting_confirmation': 'waiting_for_user',
          'idle': 'idle', 'uploaded': 'idle', 'succeeded': 'completed', 'rejected': 'rejected',
          'failed': 'failed', 'cancelled': 'cancelled', 'interrupted': 'interrupted', 'timed_out': 'timed_out',
          'master_ready': 'completed', 'review_passed': 'completed', 'needs_revision': 'completed',
          'unsupported': 'completed'}
ACTIVE_STATUSES = {'queued', 'running', 'waiting_for_user'}
VIDEO_JOB_LINKS = {'scriptJobId': 'script_job_id', 'graphicsJobId': 'graphics_job_id', 'exportJobId': 'export_job_id'}
JOB_STATE_COLUMNS = ', '.join(('state', *VIDEO_JOB_LINKS.values()))
_owners = {}


def default_user():
    return os.environ.get('VIDEO_USER_ID', '').strip() or 'local'


def bind_user(storage, user_id):
    """Mỗi thư mục lưu trữ thuộc đúng một user."""
    _owners[Path(storage).resolve()] = user_id


def job_state(storage, kind):
    if database.enabled():
        return PgState(storage, kind, owner(storage))
    return FileState(storage, kind)


def read_worker_input(directory):
    """Trạng thái lúc giao việc. Tiến trình con không cần quyền vào database."""
    path = Path(directory) / 'worker_input.json'
    if not path.is_file() and not os.environ.get('VIDEO_DB_JOB_INPUT'):
        path = Path(directory) / 'job.json'
    if path.is_file() or os.environ.get('VIDEO_DB_JOB_INPUT'):
        return json.loads(path.read_text(encoding='utf-8'))
    return {}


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
        temporary.write_text(json.dumps({key: value for key, value in data.items() if key != 'storageStatus'},
                                        ensure_ascii=False, indent=2), encoding='utf-8')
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

    def save_call(self, job_id, call):
        """File mode keeps the existing usage summaries."""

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


def job_state_from_row(row):
    data = row['state']
    for field, column in VIDEO_JOB_LINKS.items():
        if row[column] is not None:
            data[field] = row[column].hex
    return data


class PgState:
    def __init__(self, storage, kind, user_id):
        self.storage = Path(storage).resolve()
        self.kind, self.user = kind, user_id
        self.agent = KINDS[kind]
        self.used = {}

    def read(self, job_id):
        if not output_id(str(job_id)):
            raise FileNotFoundError(job_id)
        with database.pool().connection() as db:
            row = db.execute(f'SELECT {JOB_STATE_COLUMNS} FROM jobs WHERE id = %s AND user_id = %s AND kind = %s',
                             (uuid.UUID(job_id), self.user, self.kind)).fetchone()
        if row is None:
            raise FileNotFoundError(job_id)
        data = job_state_from_row(row)
        if self.kind == 'character_kits':
            with database.pool().connection() as db:
                data['messages'] = [dict(row['data'], id=row['message_key'], role=row['role'], text=row['content'])
                                    for row in db.execute(
                                        'SELECT message_key, role, content, data FROM messages WHERE job_id = %s ORDER BY position',
                                        (uuid.UUID(job_id),))]
        return data

    def exists(self, job_id):
        try:
            self.read(job_id)
        except FileNotFoundError:
            return False
        return True

    def list(self, project_id=None):
        with database.pool().connection() as db:
            return self.read_jobs(db, project_id)

    def read_jobs(self, db, project_id=None):
        return [job_state_from_row(row) for row in db.execute(
            f'SELECT {JOB_STATE_COLUMNS} FROM jobs j JOIN projects p ON p.id = j.project_id'
            ' WHERE j.user_id = %s AND j.kind = %s AND (%s::text IS NULL OR p.external_id = %s)'
            ' ORDER BY j.created_at, j.id', (self.user, self.kind, project_id, project_id))]

    records = list

    def write(self, job_id, data):
        from psycopg.types.json import Json, Jsonb
        key = uuid.UUID(job_id)
        status = data.get('storageStatus') or STATUS[data.get('status', 'idle')]
        stage = data.get('stage')
        progress = data.get('progress')
        progress = progress if type(progress) in (int, float) and 0 <= progress <= 100 else None
        updated = moment(data.get('updatedAt'))
        with database.pool().connection() as db:
            current = db.execute('SELECT project_id, user_id, kind FROM jobs WHERE id = %s', (key,)).fetchone()
            if current and (current['user_id'], current['kind']) != (self.user, self.kind):
                raise FileNotFoundError(job_id)
            project = self.project(db, job_id, data, current and current['project_id'])
            before = db.execute('SELECT status, stage, progress, attempt, error FROM jobs WHERE id = %s FOR UPDATE',
                                (key,)).fetchone()
            attempt = before['attempt'] if before else 0
            if status == 'queued' and (not before or before['status'] not in ACTIVE_STATUSES):
                attempt += 1
            elif not before and status != 'idle' and self.kind not in ('character_kits', 'style_drafts'):
                attempt = 1
            payload = {k: v for k, v in data.items()
                       if k != 'storageStatus' and (self.kind != 'character_kits' or k != 'messages')}
            child_ids = (None, None, None)
            if self.kind == 'videos':
                links = [payload.pop(field, None) for field in VIDEO_JOB_LINKS]
                child_ids = tuple(uuid.UUID(value) if value else None for value in links)
            request = data.get('request') or data.get('config') or {}
            db.execute(
                'INSERT INTO jobs (id, project_id, user_id, kind, request_id, request, state, status, stage, progress,'
                ' error, attempt, created_at, updated_at, script_job_id, graphics_job_id, export_job_id)'
                ' VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)'
                ' ON CONFLICT (id) DO UPDATE SET state=excluded.state, status=excluded.status, stage=excluded.stage,'
                ' progress=excluded.progress, error=excluded.error, attempt=excluded.attempt, updated_at=excluded.updated_at,'
                ' script_job_id=excluded.script_job_id, graphics_job_id=excluded.graphics_job_id, export_job_id=excluded.export_job_id',
                (key, project, self.user, self.kind, data.get('requestId'), Jsonb(clean(request)), Json(payload),
                 status, stage, progress, clean(data.get('error')), attempt, moment(data.get('createdAt')), updated, *child_ids))
            if attempt and status != 'idle':
                operation = data.get('operation')
                operation_id = data.get('activeTurnId') or data.get('requestId')
                if isinstance(operation, dict):
                    operation_id = operation.get('id')
                db.execute(
                    'INSERT INTO job_attempts (job_id, number, user_id, operation_id, status, queued_at, started_at,'
                    ' finished_at, error) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)'
                    ' ON CONFLICT (job_id, number) DO UPDATE SET status=excluded.status,'
                    ' started_at=coalesce(job_attempts.started_at, excluded.started_at),'
                    ' finished_at=coalesce(job_attempts.finished_at, excluded.finished_at), error=excluded.error',
                    (key, attempt, self.user, operation_id, status, updated, updated if status == 'running' else None,
                     None if status in ACTIVE_STATUSES else updated, clean(data.get('error'))))
            event_type = None
            if before is None or (before['status'], before['stage'], before['error']) != (status, stage, data.get('error')):
                event_type = 'status'
            elif before['progress'] != progress:
                event_type = 'progress'
            if event_type:
                seq = db.execute('UPDATE jobs SET event_seq = event_seq + 1 WHERE id = %s RETURNING event_seq',
                                 (key,)).fetchone()
                event = {k: data[k] for k in ('status', 'stage', 'progress', 'error', 'completed', 'total', 'confirmed') if k in data}
                db.execute('INSERT INTO job_events (job_id, seq, attempt, type, data) VALUES (%s,%s,%s,%s,%s)',
                           (key, seq['event_seq'], attempt or None, event_type, Jsonb(clean(event))))
            self.save_messages(db, key, data, new=before is None)
            publish = getattr(self, 'publish_' + self.kind, None)
            if publish:
                publish(db, project, key, job_id, data)
        if self.kind == 'scripts' and status not in ACTIVE_STATUSES:
            self.used.pop(job_id, None)

    def project(self, db, job_id, data, current=None):
        scope = 'character' if self.kind == 'character_kits' else 'video'
        external = data.get('kitId') if scope == 'character' else data.get('projectId')
        external = external or (f"recovered-{data['snapshotId']}" if data.get('snapshotId') else job_id)
        title = (data.get('result') or {}).get('title', '') if self.kind == 'scripts' else ''
        if current:
            db.execute("UPDATE projects SET updated_at = now(), title = coalesce(nullif(%s, ''), title) WHERE id = %s",
                       (clean(title), current))
            return current
        return ensure_project(db, self.user, scope, external, clean(title))

    def save_messages(self, db, key, data, *, new):
        from psycopg.types.json import Jsonb
        if self.kind == 'phase_edits':
            threads = {part: thread['messages'] for part, thread in data.get('threads', {}).items()}
        elif self.kind in ('style_drafts', 'skill_improvements', 'character_kits'):
            if 'messages' not in data:
                return
            threads = {'': data['messages']}
        elif self.kind == 'scripts' and new:
            text = data.get('instruction') or data.get('sourceContent') or ''
            if not text:
                try:
                    text = (resolve_output(self.storage / 'scripts', key.hex) / 'input.txt').read_text(encoding='utf-8')
                except OSError:
                    pass
            threads = {'': [{'role': 'user', 'text': text}]} if text else {}
        else:
            return
        for part, messages in threads.items():
            for index, message in enumerate(messages, 1):
                extra = {name: value for name, value in message.items() if name not in ('role', 'text')}
                db.execute('INSERT INTO messages (job_id, part_key, message_key, position, role, content, data, created_at)'
                           ' VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (job_id, part_key, message_key) DO UPDATE SET'
                           ' content=excluded.content, data=excluded.data'
                           ' WHERE (messages.content,messages.data) IS DISTINCT FROM (excluded.content,excluded.data)',
                           (key, part, str(message.get('id') or index), index, message['role'], clean(message.get('text') or ''),
                            Jsonb(clean(extra)), moment(message.get('createdAt') or data.get('createdAt'))))

    def selection(self, db, project, step, part=''):
        return db.execute('SELECT v.id, v.job_id FROM selections s JOIN versions v ON v.id=s.version_id'
                          ' WHERE s.project_id=%s AND s.step_key=%s AND s.part_key=%s',
                          (project, step, part)).fetchone()

    def may_select(self, db, project, step, job, *, expected=None):
        current = self.selection(db, project, step)
        if expected:
            return bool(current and current['id'] == uuid.UUID(expected))
        if not current:
            return True
        return db.execute('SELECT (incoming.created_at, incoming.id) >= (current.created_at, current.id) AS newer'
                          ' FROM jobs incoming, jobs current WHERE incoming.id=%s AND current.id=%s',
                          (job, current['job_id'])).fetchone()['newer']

    def version(self, db, project, step, data, *, job, key=None, part='', parent=None, inputs=(), note='',
                input_hash=None, files=(), select=True, approve=False):
        from psycopg.types.json import Json
        found = db.execute('SELECT id FROM versions WHERE project_id=%s AND step_key=%s AND part_key=%s'
                           ' AND (id=%s OR input_hash=%s)', (project, step, part, key, input_hash)).fetchone()
        if found:
            version_id = found['id']
        else:
            version_id = key or uuid.uuid4()
            db.execute(
                'INSERT INTO versions (id,project_id,step_key,part_key,number,parent_id,job_id,attempt,note,data,input_hash)'
                ' VALUES (%s,%s,%s,%s,(SELECT coalesce(max(number),0)+1 FROM versions WHERE project_id=%s AND step_key=%s'
                ' AND part_key=%s),%s,%s,(SELECT nullif(attempt,0) FROM jobs WHERE id=%s),%s,%s,%s)',
                (version_id, project, step, part, project, step, part, uuid.UUID(parent) if isinstance(parent, str) else parent,
                 job, job, clean(note), Json(data), input_hash))
            for source in set(filter(None, inputs)) - {version_id, version_id.hex}:
                db.execute('INSERT INTO version_inputs (project_id,version_id,input_version_id) VALUES (%s,%s,%s)',
                           (project, version_id, uuid.UUID(source) if isinstance(source, str) else source))
            for role, path in files:
                self.artifact(db, version_id, role, path)
        if select:
            self.select_version(db, project, step, part, version_id, approve=approve)
        return version_id

    @staticmethod
    def select_version(db, project, step, part, version_id, *, approve=False):
        db.execute(
            'INSERT INTO selections (project_id,step_key,part_key,version_id,approved_at)'
            ' VALUES (%s,%s,%s,%s,CASE WHEN %s THEN now() END)'
            ' ON CONFLICT (project_id,step_key,part_key) DO UPDATE SET version_id=excluded.version_id,'
            ' approved_at=coalesce(excluded.approved_at, CASE WHEN selections.version_id=excluded.version_id'
            ' THEN selections.approved_at END), updated_at=now()'
            ' WHERE selections.version_id<>excluded.version_id OR'
            ' (selections.approved_at IS NULL AND excluded.approved_at IS NOT NULL)',
            (project, step, part, version_id, approve))

    def artifact(self, db, version_id, role, path):
        storage_key = path.resolve().relative_to(shared_root(self.storage)).as_posix()
        if role == 'preview_bundle':
            if not (path / 'index.html').is_file() or not (path / 'snapshot.json').is_file():
                raise FileNotFoundError(path)
            mime, size, digest = 'text/html', None, None
        else:
            mime = {'mp4': 'video/mp4', 'style_preview': 'image/png'}[role]
            with path.open('rb') as stream:
                size = path.stat().st_size
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        db.execute('INSERT INTO artifacts (version_id,role,storage_key,mime,bytes,sha256) VALUES (%s,%s,%s,%s,%s,%s)',
                   (version_id, role, storage_key, mime, size, digest))

    def publish_scripts(self, db, project, key, job_id, data):
        if data.get('status') != 'succeeded':
            return
        directory = resolve_output(self.storage / 'scripts', job_id)
        script = json.loads((directory / 'kich_ban.json').read_text(encoding='utf-8'))
        parent = data.get('baseScriptId')
        inputs = list(self.used.get(job_id, ()))
        if data.get('operation') == 'undo' and parent:
            source = db.execute('SELECT parent_id FROM versions WHERE id=%s', (uuid.UUID(parent),)).fetchone()
            if source and source['parent_id']:
                inputs.append(source['parent_id'])
        self.version(db, project, 'script', script, key=key, parent=parent, job=key, inputs=inputs,
                     select=self.may_select(db, project, 'script', key, expected=parent),
                     note='Hoàn tác lần sửa gần nhất' if data.get('operation') == 'undo' else data.get('instruction') or '')

    def script_is_selected(self, db, project, script_id):
        current = self.selection(db, project, 'script')
        return bool(current and script_id and current['id'] == uuid.UUID(script_id))

    def publish_assets(self, db, project, key, script_id, manifest, *, select, approve=False):
        identity = [script_id, manifest]
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        return self.version(db, project, 'assets', manifest, job=key, inputs=[script_id],
                            input_hash=digest, select=select, approve=approve)

    def publish_snapshot(self, db, project, job, snapshot, *, parent=None, changed=None, note='', source=None):
        key = uuid.UUID(snapshot['id'])
        if db.execute('SELECT 1 FROM versions WHERE id=%s AND project_id=%s', (key, project)).fetchone():
            return
        output = resolve_output(self.storage / 'previews', snapshot['id'])
        script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
        script_id = snapshot.get('scriptId')
        select = self.script_is_selected(db, project, script_id) and self.may_select(
            db, project, 'preview', job, expected=parent)
        inputs = [script_id, source]
        manifest = load(output / 'png_assets.json')
        assets = None
        if manifest and manifest.get('assets'):
            assets = self.publish_assets(db, project, job, script_id, manifest, select=select)
            inputs.append(assets)
        if select:
            current_parts = [str(phase['id']) for phase in script['phases']]
            db.execute("DELETE FROM selections WHERE project_id=%s AND step_key='scene' AND NOT (part_key=ANY(%s))",
                       (project, current_parts))
            if assets is None:
                db.execute("DELETE FROM selections WHERE project_id=%s AND step_key='assets'", (project,))
        for index, phase in enumerate(script['phases'], 1):
            part = str(phase['id'])
            scene = load(output / f'phase_{index}.scene.json') or {}
            content = {'phase': phase, 'scene': {name: scene[name] for name in ('code', 'bundle') if name in scene}}
            previous = None
            if parent:
                previous = db.execute(
                    "SELECT v.id,v.data FROM version_inputs i JOIN versions v ON v.id=i.input_version_id"
                    " WHERE i.version_id=%s AND v.step_key='scene' AND v.part_key=%s",
                    (uuid.UUID(parent), part)).fetchone()
            if previous and part != changed and previous['data'] == content:
                scene_id = previous['id']
                if select:
                    self.select_version(db, project, 'scene', part, scene_id)
            else:
                identity = [script_id, str(assets), content, parent if part == changed else None]
                digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                scene_id = self.version(db, project, 'scene', content, part=part, job=job, inputs=[script_id, assets],
                                        select=select, input_hash=digest, parent=previous['id'] if previous else None,
                                        note=note if part == changed else '')
            inputs.append(scene_id)
        self.version(db, project, 'preview', snapshot, key=key, parent=parent, job=job, inputs=inputs,
                     select=select, note=note, files=[('preview_bundle', output)])

    def publish_graphics(self, db, project, key, job_id, data):
        result = data.get('result')
        if data.get('status') == 'succeeded' and result and result.get('complete') is not False:
            self.publish_snapshot(db, project, key, result)
        if data.get('workflow') == 'assets-v1' and (data['status'] == 'awaiting_confirmation' or
                                                    (data['status'] == 'queued' and data.get('confirmed'))):
            path = resolve_output(self.storage / 'previews', job_id)
            from asset_review import MANIFEST
            manifest = load(path / MANIFEST)
            if manifest and manifest.get('assets'):
                script_id = data.get('config', {}).get('scriptId')
                current = self.script_is_selected(db, project, script_id)
                self.publish_assets(db, project, key, script_id, manifest, select=current, approve=bool(data.get('confirmed')))

    def publish_phase_edits(self, db, project, key, job_id, data):
        ids = data.get('snapshotIds') or []
        if data.get('status') != 'succeeded' or len(ids) < 2:
            return
        operation = data.get('operation') or {}
        part = operation.get('phaseId')
        request = next((message['text'] for message in (data.get('threads') or {}).get(part, {}).get('messages', [])
                        if message.get('id') == operation.get('id')), '')
        source = operation.get('restoreSnapshotId')
        self.publish_snapshot(db, project, key, data['snapshot'], parent=ids[-2], changed=part, source=source,
                              note='Hoàn tác lần sửa gần nhất' if operation.get('undo') else request)

    def publish_exports(self, db, project, key, job_id, data):
        if data.get('status') == 'succeeded':
            self.version(db, project, 'export', {name: data.get(name) for name in ('config', 'duration', 'width', 'height')},
                         key=key, job=key, inputs=[data.get('snapshotId')],
                         select=self.may_select(db, project, 'export', key),
                         files=[('mp4', self.storage / 'exports' / job_id / 'video.mp4')])

    def publish_style_drafts(self, db, project, key, job_id, data):
        if data.get('status') != 'succeeded' or not data.get('design') or not data.get('preview'):
            return
        revision = str(data['preview']['revision'])
        current = self.selection(db, project, 'style', job_id)
        self.version(db, project, 'style', data['design'], job=key, part=job_id,
                     parent=current['id'] if current else None, input_hash='revision-' + revision,
                     files=[('style_preview', self.storage / 'style_drafts' / job_id / 'versions' / revision / 'preview_style.png')])

    def hand_off(self, job_id, directory):
        path = Path(directory) / 'worker_input.json'
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.read(job_id), ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)

    def used_provider(self, job_id, config_id, model):
        with database.pool().connection() as db:
            db.execute('UPDATE job_attempts a SET provider_config_id=%s FROM jobs j'
                       ' WHERE a.job_id=j.id AND a.number=j.attempt AND j.id=%s AND j.user_id=%s',
                       (config_id, uuid.UUID(job_id), self.user))

    def current_attempt(self, job_id):
        with database.pool().connection() as db:
            row = db.execute('SELECT attempt FROM jobs WHERE id=%s AND kind=%s AND user_id=%s',
                             (uuid.UUID(job_id), self.kind, self.user)).fetchone()
            return row['attempt'] if row else None

    def replay_calls(self, job_id, directory=None):
        if directory is None:
            root = 'previews' if self.kind == 'graphics' else self.kind
            directory = resolve_output(self.storage / root, job_id)
        path = Path(directory) / 'usage_calls.jsonl'
        if not path.is_file():
            return
        with path.open(encoding='utf-8') as stream:
            for line in stream:
                try:
                    call = json.loads(line)
                except ValueError:
                    continue  # The process may have stopped while writing the final line.
                if call.get('job_id') == job_id and call.get('attempt'):
                    self.save_call(job_id, call)

    def save_call(self, job_id, call):
        with database.pool().connection() as db:
            db.execute(
                'INSERT INTO usage_calls (id,job_id,attempt,stage,operation,part_key,operation_id,endpoint_id,provider,'
                ' requested_model,model,outcome,input_tokens,output_tokens,cached_tokens,cost,currency,created_at)'
                ' SELECT %s,j.id,a.number,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s FROM jobs j'
                ' JOIN job_attempts a ON a.job_id=j.id AND a.number=coalesce(%s,j.attempt)'
                ' WHERE j.id=%s AND j.user_id=%s AND j.kind=%s ON CONFLICT (id) DO NOTHING',
                (uuid.UUID(call['id']), call['stage'], call['operation'], call.get('phase') or '', call.get('operation_id'),
                 call.get('endpoint_id'), call.get('provider'), call.get('requested_model'), call.get('model'), call['outcome'],
                 call.get('input_tokens'), call.get('output_tokens'), call.get('cached_input_tokens'), call.get('cost'),
                 call.get('currency'), moment(call.get('created_at')), call.get('attempt'), uuid.UUID(job_id), self.user, self.kind))

    def saved_steps(self, project_id):
        with database.pool().connection() as db:
            return {row['input_hash']: row['data'] for row in db.execute(
                "SELECT v.input_hash,v.data FROM versions v JOIN projects p ON p.id=v.project_id WHERE p.user_id=%s"
                " AND p.scope='video' AND p.external_id=%s AND v.step_key='analysis'", (self.user, project_id))}

    def save_step(self, job_id, name, input_hash, data):
        key = uuid.UUID(job_id)
        with database.pool().connection() as db:
            current = db.execute('SELECT project_id FROM jobs WHERE id=%s AND user_id=%s AND kind=%s',
                                 (key, self.user, self.kind)).fetchone()
            if not current:
                raise FileNotFoundError(job_id)
            project = self.project(db, job_id, {}, current['project_id'])
            version_id = self.version(db, project, 'analysis', data, part=name, job=key, input_hash=input_hash, select=False)
        self.used.setdefault(job_id, set()).add(version_id)


def owner(storage):
    return _owners.get(Path(storage).resolve()) or default_user()


def ensure_project(db, user, scope, external, title=''):
    return db.execute(
        'INSERT INTO projects (user_id, scope, external_id, title) VALUES (%s,%s,%s,%s)'
        ' ON CONFLICT (user_id, scope, external_id) DO UPDATE SET updated_at=now(),'
        " title=coalesce(nullif(excluded.title,''),projects.title) RETURNING id",
        (user, scope, external, title)).fetchone()['id']


def shared_root(storage):
    root = Path(storage).resolve()
    return root.parent.parent if root.parent.name == 'users' and owner(root) != default_user() else root


def artifact_path(storage, key):
    path = (shared_root(storage) / key).resolve()
    if not path.is_relative_to(Path(storage).resolve()):
        raise FileNotFoundError(key)
    return path


def selected_version(storage, project_id, step):
    with database.pool().connection() as db:
        return db.execute(
            "SELECT v.id, v.data, v.job_id FROM projects p JOIN selections s ON s.project_id=p.id"
            " JOIN versions v ON v.id=s.version_id WHERE p.user_id=%s AND p.scope='video' AND p.external_id=%s"
            " AND s.step_key=%s AND s.part_key=''", (owner(storage), project_id, step)).fetchone()


def postgres_preview(storage, snapshot_id, *, partial=False):
    if not output_id(snapshot_id):
        raise FileNotFoundError(snapshot_id)
    key = uuid.UUID(snapshot_id)
    with database.pool().connection() as db:
        row = db.execute(
            "SELECT v.data, a.storage_key FROM versions v JOIN projects p ON p.id=v.project_id"
            " JOIN artifacts a ON a.version_id=v.id AND a.role='preview_bundle'"
            " WHERE v.id=%s AND v.step_key='preview' AND p.user_id=%s", (key, owner(storage))).fetchone()
    if row:
        directory = artifact_path(storage, row['storage_key'])
        if (directory / 'snapshot.json').is_file():
            return directory, row['data']
        raise FileNotFoundError(snapshot_id)
    if partial:
        job = job_state(storage, 'graphics').read(snapshot_id)
        snapshot = job.get('result')
        if snapshot and snapshot.get('id') == snapshot_id and snapshot.get('complete') is False:
            directory = resolve_output(Path(storage) / 'previews', snapshot_id)
            if (directory / 'preview.json').is_file():
                return directory, snapshot
    raise FileNotFoundError(snapshot_id)


def preview_record(storage, snapshot_id, *, partial=False):
    if database.enabled():
        return postgres_preview(storage, snapshot_id, partial=partial)
    root = resolve_output(Path(storage) / 'previews', snapshot_id)
    manifest = root / 'snapshot.json'
    if partial and not manifest.is_file():
        manifest = root / 'preview.json'
    return root, json.loads(manifest.read_text(encoding='utf-8'))


def published_artifact(storage, version_id, role):
    if not database.enabled():
        if role == 'mp4':
            return Path(storage) / 'exports' / version_id / 'video.mp4'
        raise ValueError(role)
    if not output_id(version_id):
        return None
    with database.pool().connection() as db:
        row = db.execute(
            'SELECT a.storage_key FROM artifacts a JOIN versions v ON v.id=a.version_id'
            ' JOIN projects p ON p.id=v.project_id WHERE a.version_id=%s AND a.role=%s AND p.user_id=%s',
            (uuid.UUID(version_id), role, owner(storage))).fetchone()
    return artifact_path(storage, row['storage_key']) if row else None


def screenplay_bytes(storage, script_id):
    if not database.enabled():
        return (resolve_output(Path(storage) / 'scripts', script_id) / 'kich_ban.json').read_bytes()
    if not output_id(script_id):
        raise FileNotFoundError(script_id)
    with database.pool().connection() as db:
        row = db.execute(
            "SELECT v.data FROM versions v JOIN projects p ON p.id=v.project_id"
            " WHERE v.id=%s AND v.step_key='script' AND p.user_id=%s",
            (uuid.UUID(script_id), owner(storage))).fetchone()
    if not row:
        raise FileNotFoundError(script_id)
    return (json.dumps(row['data'], ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
