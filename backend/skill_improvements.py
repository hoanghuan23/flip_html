"""Evidence-backed learning for registered styles.

Workers only propose changes. The server owns validation, optimistic concurrency,
transactional publication and the durable receipt used after a lost response.
"""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import uuid

from pydantic import BaseModel, ConfigDict, Field

from . import models
from .jobs import JobManager, ROOT, now
from .output_paths import resolve_output
from .edit_common import ID, EditConflict, checked_id, read_json, write_json
from .job_store import ACTIVE, JobStore
from .state import job_state, preview_record, PgState
from .users import worker_env
from .style_studio import catalog_lock

EVIDENCE_HTML_LIMIT = 6000  # characters of each phase HTML sent to the AI
PRESET_FIELDS = frozenset(('visual', 'palette', 'composition', 'animation', 'background', 'prompt', 'description',
                           'input_rules', 'planning_rules', 'assets_rules', 'review_rules', 'data_rules'))


class StyleChanged(EditConflict):
    """The worker may prepare the same selection again against fresh documents."""


class OpenImprovement(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    snapshotId: str = Field(pattern=ID)


class ImprovementRevision(BaseModel):
    revision: int = Field(ge=0, strict=True)
    requestId: str = Field(pattern=ID)


class ImprovementMessage(ImprovementRevision):
    analysisId: str | None = Field(default=None, pattern=ID)
    text: str = Field(min_length=1, max_length=4000)


class ImprovementApply(BaseModel):
    itemIds: list[str] = Field(default_factory=list, max_length=100)
    requestId: str | None = Field(default=None, pattern=ID)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ChangeItem(StrictModel):
    title: str = Field(min_length=1, max_length=180)
    before: str = Field(min_length=1, max_length=2000)
    after: str = Field(min_length=1, max_length=2000)
    phaseIds: list[str] = Field(min_length=1, max_length=100)
    evidence: list[str] = Field(min_length=1, max_length=20)
    rule: str = Field(min_length=1, max_length=3000)
    verification: str = Field(default='source', pattern=r'^(source|limited)$')


class AnalysisReply(StrictModel):
    message: str = Field(min_length=1, max_length=4000)
    items: list[ChangeItem] = Field(default_factory=list, max_length=100)


class ChatReply(StrictModel):
    intent: str = Field(pattern=r'^(answer|reanalyze|apply)$')
    explicitUpdate: bool = False
    message: str = Field(min_length=1, max_length=4000)
    itemIds: list[str] = Field(default_factory=list, max_length=100)
    # Only rule wording changes, keyed by stable item ID; never new findings.
    rules: dict[str, str] = Field(default_factory=dict)


class TextPatch(StrictModel):
    file: str
    before: str = Field(min_length=1, max_length=16000)
    after: str = Field(max_length=20000)
    itemIds: list[str] = Field(min_length=1)


class PresetPatch(StrictModel):
    path: list[str | int] = Field(min_length=1, max_length=12)
    exists: bool = True
    before: object = None
    after: object = None
    itemIds: list[str] = Field(min_length=1)


class PatchReply(StrictModel):
    text: list[TextPatch] = Field(default_factory=list, max_length=100)
    preset: list[PresetPatch] = Field(default_factory=list, max_length=100)
    alreadySatisfied: list[str] = Field(default_factory=list, max_length=100)


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(value).hexdigest()


def style_files(preset, engine):
    names = ['SKILL.md', 'style.json']
    for folder, suffix in (('references', 'md'), ('examples', 'tsx' if engine == 'motion-canvas' else 'js')):
        for name in preset.get(folder, ()):
            if not isinstance(name, str) or not re.fullmatch(r'[\w-]+\.' + suffix, name) or name == 'contract.md':
                raise ValueError('Tên tài liệu phong cách không hợp lệ.')
            names.append(f'{folder}/{name}')
    return names


def style_documents(style_id):
    """Return only loader-consumed documents; never accept paths from AI or clients."""
    from render_style import STYLES_ROOT
    with models.STYLE_LOCK:
        entry = next((r for r in models.load_style_config()['styles'] if r['id'] == style_id), None)
        if not entry:
            raise FileNotFoundError(style_id)
        root = STYLES_ROOT / style_id
        if (not re.fullmatch(r'[a-z0-9-]+', style_id) or root.is_symlink()
                or root.resolve().parent != STYLES_ROOT.resolve()):
            raise ValueError('Thư mục phong cách không hợp lệ.')
        for field, name in (('skill_path', 'SKILL.md'), ('style_path', 'style.json')):
            if (ROOT / entry[field]).resolve() != (root / name).resolve():
                raise ValueError('Đường dẫn phong cách không khớp danh sách được hỗ trợ.')
        documents = {}
        preset = read_json(root / 'style.json')
        if not isinstance(preset, dict) or preset.get('id') != style_id:
            raise ValueError('Preset phong cách không hợp lệ.')
        for name in style_files(preset, entry.get('render_engine', 'motion-canvas')):
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
                raise ValueError('Tài liệu phong cách không hợp lệ.')
            documents[name] = path.read_bytes().decode('utf-8')
        return {'revision': entry.get('revision', 1), 'hashes': {k: digest(v.encode()) for k, v in documents.items()},
                'documents': documents, 'name': entry['name']}


def edit_chain(storage, project_id, snapshot_id):
    """Resolve the chat-edit chain that contains ``snapshot_id``.

    Each succeeded project op links ``baseSnapshotId`` to the ``snapshotId`` it produced, so
    following those links backwards gives the original video and forwards gives the latest one.
    """
    ops = [row for row in job_state(storage, 'project_ops').list() if row.get('projectId') == project_id]
    done = sorted((row for row in ops if row.get('status') == 'succeeded'
                   and row.get('snapshotId') and row.get('baseSnapshotId')),
                  key=lambda row: (row.get('updatedAt', ''), row.get('createdAt', ''), row['id']))
    parent = {row['snapshotId']: row['baseSnapshotId'] for row in done}

    def root_of(value):
        seen = set()
        while value in parent and value not in seen:
            seen.add(value)
            value = parent[value]
        return value

    root = root_of(snapshot_id)
    chain = [row for row in done if root_of(row['snapshotId']) == root]
    latest = chain[-1]['snapshotId'] if chain else snapshot_id
    active = any(row.get('status') in ACTIVE for row in ops)
    return {'id': root, 'rootSnapshotId': root, 'revision': len(chain),
            'status': 'running' if active else 'succeeded', 'operations': chain}, latest


def snapshot_context(storage, project_id, snapshot_id, *, allow_busy=False):
    """Return the latest snapshot of the edit chain and the chain summary."""
    edit, latest = edit_chain(storage, project_id, checked_id(snapshot_id))
    _, snapshot = preview_record(storage, checked_id(latest))
    if snapshot.get('projectId') != project_id:
        raise EditConflict('Preview không thuộc dự án hiện tại.')
    if snapshot.get('complete') is False or not snapshot.get('phases'):
        raise EditConflict('Cần bản HTML animation hoàn chỉnh.')
    if not allow_busy:
        for kind in ('graphics', 'videos', 'project_ops'):
            for job in job_state(storage, kind).list():
                if job.get('projectId') == project_id and job.get('status') in ACTIVE:
                    raise EditConflict('Chờ quá trình tạo hoặc sửa video hoàn tất.')
    return snapshot, edit


def _snapshot_data(storage, snapshot_id):
    root = resolve_output(storage / 'previews', checked_id(snapshot_id))
    path = root / 'snapshot.json'
    if not path.exists():
        path = root / 'preview.json'
    return root, read_json(path)


def _phase_html(root, phase):
    """Readable evidence for a phase: its saved source, else the published HTML."""
    source = str(phase.get('source') or '')
    if source and not source.startswith(('/', '\\')) and '..' not in Path(source).parts:
        candidate = root / source
        if candidate.is_file():
            return candidate.read_text(encoding='utf-8', errors='replace')[:EVIDENCE_HTML_LIMIT]
    url = str(phase.get('url') or '')
    name = url.rsplit('/', 1)[-1] or f"phase_{phase.get('id')}.html"
    candidate = root / name
    if not candidate.is_file():
        candidate = root / f"phase_{phase.get('id')}.html"
    return candidate.read_text(encoding='utf-8')[:EVIDENCE_HTML_LIMIT] if candidate.is_file() else ''



def gather_evidence(storage, session):
    """Compare each edited phase as first seen against its latest state in the edit chain.

    Comparing against the final state means an edit that was later undone yields no finding.
    """
    snapshot, edit = snapshot_context(storage, session['projectId'], session['snapshotId'], allow_busy=True)
    evidence = {'snapshotId': snapshot['id'], 'editRevision': edit['revision'],
                'rootSnapshotId': edit['rootSnapshotId'], 'phases': [], 'warnings': [],
                'originalStyle': None}
    if not edit['operations']:
        evidence['notice'] = 'Video hiện tại chưa có lịch sử chỉnh sửa. Chưa phát hiện thay đổi nào để cải tiến phong cách.'
        return evidence
    try:
        root_dir, _ = _snapshot_data(storage, edit['rootSnapshotId'])
        evidence['originalStyle'] = read_json(root_dir / 'render_config.json')
    except (OSError, ValueError):
        evidence['originalStyle'] = {}
    touched = {}
    for row in edit['operations']:
        for phase_id in (str(x) for x in row.get('phaseIds') or ()):
            entry = touched.setdefault(phase_id, {'base': row['baseSnapshotId'], 'operations': []})
            entry['operations'].append(row)
    after_root, after = _snapshot_data(storage, snapshot['id'])
    after_by_id = {str(p.get('id')): p for p in after.get('phases', [])}
    for phase_id, entry in touched.items():
        if phase_id not in after_by_id:
            continue
        before_root, before = _snapshot_data(storage, entry['base'])
        before_phase = next((p for p in before.get('phases', []) if str(p.get('id')) == phase_id), None)
        old_html = _phase_html(before_root, before_phase) if before_phase else ''
        new_html = _phase_html(after_root, after_by_id[phase_id])
        if not old_html or not new_html:
            evidence['warnings'].append(f'Không đủ dữ liệu HTML để so sánh phase {phase_id}.')
            continue
        if old_html == new_html:
            continue
        conversation = [message for row in entry['operations']
                        for thread in (row.get('threads') or {}).values()
                        for message in thread.get('messages') or ()]
        evidence['phases'].append({'phaseId': phase_id,
            'before': {'phase': before_phase, 'html': old_html},
            'after': {'phase': after_by_id[phase_id], 'html': new_html},
            'conversation': conversation[-40:],
            'operations': [{'id': row['id'], 'kind': row.get('operationKind'), 'message': row.get('message'),
                            'baseSnapshotId': row['baseSnapshotId'], 'resultSnapshotId': row['snapshotId']}
                           for row in entry['operations']]})
    if not evidence['phases'] and not evidence['warnings']:
        evidence['notice'] = 'Chưa phát hiện thay đổi có ý nghĩa để đồng bộ vào Skill gốc.'
    return evidence


def apply_patches(style_id, documents, reply, selected):
    reply = PatchReply.model_validate(reply)
    allowed = set(documents)
    result = dict(documents)
    selected = set(selected)
    covered = set(reply.alreadySatisfied)
    if not covered <= selected:
        raise ValueError('Patch chứa mục chưa được lựa chọn.')
    for patch in reply.text:
        if patch.file not in allowed or patch.file == 'style.json':
            raise ValueError('Patch nằm ngoài tài liệu được phép.')
        if not set(patch.itemIds) <= selected:
            raise ValueError('Patch chứa mục chưa được lựa chọn.')
        text = result[patch.file]
        body = re.sub(r'\A---\r?\n.*?\r?\n---\r?\n', '', text, count=1, flags=re.S)
        if patch.before.strip() in (text.strip(), body.strip()) or text.count(patch.before) != 1:
            raise ValueError('Cần patch một phần với đoạn gốc duy nhất, không viết lại toàn bộ tài liệu.')
        result[patch.file] = text.replace(patch.before, patch.after, 1)
        covered.update(patch.itemIds)
    preset = json.loads(documents['style.json'])
    for patch in reply.preset:
        if patch.path[0] not in PRESET_FIELDS or not set(patch.itemIds) <= selected:
            raise ValueError('Patch preset không được phép.')
        parent = preset
        try:
            for key in patch.path[:-1]:
                if isinstance(key, int) and (isinstance(key, bool) or key < 0):
                    raise ValueError('Chỉ số preset không hợp lệ.')
                parent = parent[key]
            key = patch.path[-1]
            if isinstance(parent, list):
                exists = isinstance(key, int) and not isinstance(key, bool) and 0 <= key < len(parent)
            else:
                exists = isinstance(parent, dict) and key in parent
            if exists != patch.exists or (exists and digest(parent[key]) != digest(patch.before)):
                raise ValueError('Giá trị preset trước cập nhật không khớp.')
            if not exists and (not isinstance(parent, dict) or not isinstance(key, str)):
                raise ValueError('Chỉ thêm trường mới vào object preset.')
            parent[key] = patch.after
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError('Đường dẫn preset không hợp lệ.') from error
        covered.update(patch.itemIds)
    if covered != selected:
        raise ValueError('Patch chưa xử lý đủ các mục đã chọn.')
    result['style.json'] = (json.dumps(preset, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
                            if reply.preset else documents['style.json'])
    if preset.get('id') != style_id or not isinstance(preset.get('visual'), dict):
        raise ValueError('Preset sau cập nhật không hợp lệ.')
    for field in PRESET_FIELDS:
        if field in json.loads(documents['style.json']) and type(preset.get(field)) is not type(json.loads(documents['style.json'])[field]):
            raise ValueError(f'Không đổi kiểu dữ liệu preset: {field}.')
    for field in ('visual', 'composition', 'animation', 'prompt', 'data_rules'):
        if field in preset and not isinstance(preset[field], dict):
            raise ValueError(f'Preset {field} phải là object.')
    for field in ('background', 'description', 'input_rules', 'planning_rules', 'assets_rules', 'review_rules'):
        if field in preset and not isinstance(preset[field], str):
            raise ValueError(f'Preset {field} phải là chuỗi.')
    if 'palette' in preset and not isinstance(preset['palette'], (list, dict)):
        raise ValueError('Palette phải là danh sách hoặc object.')
    for name, value in result.items():
        if not value.strip():
            raise ValueError('Không được xóa toàn bộ tài liệu phong cách.')
    headers = [re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)', value, re.S)
               for value in (documents['SKILL.md'], result['SKILL.md'])]
    # Description is visual prose and may mention the old palette. Identity and
    # all other frontmatter stay unchanged; don't freeze a conflicting description.
    if not all(headers) or re.sub(r'(?m)^description:.*$', 'description:', headers[0][1]) != re.sub(
            r'(?m)^description:.*$', 'description:', headers[1][1]):
        raise ValueError('Không được thay đổi metadata Skill.')
    description = re.search(r'(?m)^description:[ \t]*(\S[^\r\n]*)$', headers[1][1])
    if not description:
        raise ValueError('Skill cần mô tả hợp lệ trên một dòng.')
    if description[1].startswith('"'):
        try:
            if not isinstance(json.loads(description[1]), str):
                raise ValueError('Mô tả Skill phải là chuỗi.')
        except json.JSONDecodeError as error:
            raise ValueError('Chuỗi mô tả Skill không hợp lệ.') from error
    return result


class SkillImprovementManager(JobStore):
    def __init__(self, storage, *, videos=None, shared=None):
        self.storage = storage
        # Danh mục phong cách dùng chung, nên bản lưu để khôi phục cũng phải ở chỗ chung.
        self.versions = (shared or storage) / 'style_versions'
        self.videos = videos
        with catalog_lock():
            self.recover_publication()
        super().__init__(storage, kind='skill_improvements', label='cải tiến Skill')
        self.recover_receipts()

    def edit_lock(self):
        return self.videos.lock if self.videos else nullcontext()

    def journal_path(self):
        return models.STYLE_CONFIG_PATH.with_suffix('.skill-improvement.json')

    def recover_publication(self):
        from render_style import STYLES_ROOT
        journal = self.journal_path()
        if not journal.exists():
            return
        tx = read_json(journal)
        style_id, token = tx['styleId'], checked_id(tx['token'])
        allowed = style_documents(style_id)['documents']
        archive = self.versions / style_id / token
        receipt = read_json(archive / 'receipt.json')
        config = models.load_style_config()
        committed = any(r['id'] == style_id and r.get('skill_improvement_commit') == token for r in config['styles'])
        # Catalog replacement is the commit point. Restore every touched file on failure.
        for name in receipt['files']:
            if name not in allowed:
                raise ValueError('Tệp khôi phục không hợp lệ.')
            source = archive / ('after' if committed else 'before') / name
            destination = STYLES_ROOT / style_id / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + '.skill-tmp')
            temporary.write_bytes(source.read_bytes())
            temporary.replace(destination)
        if committed:
            write_json(archive / 'committed.json', {'committedAt': now()})
        journal.unlink()

    def recover_receipts(self):
        for marker in (self.versions).glob('*/*/committed.json'):
            receipt = read_json(marker.parent / 'receipt.json')
            if not self.state.exists(checked_id(receipt['sessionId'])):
                continue
            session = self.read(receipt['sessionId'])
            if receipt['requestId'] not in session.get('receipts', []):
                self.finish_receipt(session, receipt)
                self.write(session['id'], session)

    @staticmethod
    def finish_receipt(session, receipt):
        if receipt['requestId'] in session.get('receipts', []):
            return
        session.setdefault('receipts', []).append(receipt['requestId'])
        if (session.get('analysis') or {}).get('id') == receipt['analysisId']:
            for item in session['analysis']['items']:
                if item['id'] in receipt['itemIds']:
                    item.update(applied=True, appliedRevision=receipt['styleRevision'],
                                rule=receipt['rules'].get(item['id'], item['rule']))
        session['styleRevision'] = receipt['styleRevision']
        session['messages'].append({'id': uuid.uuid4().hex, 'role': 'assistant', 'text': receipt['message'],
                                    'analysisId': receipt['analysisId']})
        session.update(status='succeeded', stage='completed', error=None, updatedAt=now(),
                       publication=receipt['token'])

    def view(self, session_id):
        with self.lock, self.edit_lock():
            session = self.read(checked_id(session_id))
            try:
                snapshot, edit = snapshot_context(self.storage, session['projectId'], session['snapshotId'], allow_busy=True)
                session['outdated'] = bool(session.get('analysis') and (
                    snapshot['id'] != session['analysis']['snapshotId'] or (edit and (
                        edit['status'] in ACTIVE or edit['revision'] != session['analysis']['editRevision']))))
                session['latestSnapshotId'] = snapshot['id']
            except (OSError, ValueError):
                session['outdated'] = True
            return session

    def open(self, request):
        with self.lock, self.edit_lock():
            snapshot, edit = snapshot_context(self.storage, request.projectId, request.snapshotId)
            root_id = edit['rootSnapshotId'] if edit else snapshot.get('rootSnapshotId', snapshot['id'])
            for session in self.state.list():
                if session['projectId'] == request.projectId and session['rootSnapshotId'] == root_id:
                    if session['status'] == 'idle' and not session.get('analysis') and not session.get('operation'):
                        return self.queue(session, 'analyze', uuid.uuid4().hex)
                    return self.view(session['id'])
            try:
                style = style_documents(snapshot['styleId'])
            except FileNotFoundError as error:
                raise ValueError('Phong cách của video không còn trong danh mục.') from error
            session_id = uuid.uuid4().hex
            session = {'id': session_id, 'projectId': request.projectId, 'rootSnapshotId': root_id,
                'snapshotId': snapshot['id'], 'editSessionId': edit['id'] if edit else None,
                'styleId': snapshot['styleId'], 'styleName': style['name'], 'styleRevision': style['revision'],
                'revision': 0, 'status': 'idle', 'stage': 'idle', 'error': None, 'messages': [],
                'analysis': None, 'requests': {}, 'receipts': [], 'tokenUsage': {}, 'createdAt': now(), 'updatedAt': now()}
            (self.root / session_id).mkdir(parents=True)
            self.write(session_id, session)
            return self.queue(session, 'analyze', uuid.uuid4().hex)

    def queue(self, session, kind, request_id, text=None, analysis_id=None):
        session.update(revision=session['revision'] + 1, status='queued', stage='queued', error=None,
                       operation={'id': request_id, 'kind': kind, 'text': text, 'analysisId': analysis_id}, updatedAt=now())
        if text:
            session['messages'].append({'id': request_id, 'role': 'user', 'text': text, 'analysisId': analysis_id})
        self.write(session['id'], session)
        self.submit_job(session['id'])
        return self.view(session['id'])

    def submit(self, session_id, request, *, reanalyze=False):
        with self.lock, self.edit_lock():
            session = self.read(checked_id(session_id))
            key = digest([reanalyze, request.model_dump()])
            if request.requestId in session['requests']:
                if session['requests'][request.requestId] != key:
                    raise EditConflict('Mã yêu cầu đã được dùng với nội dung khác.')
                return self.view(session_id)
            if self.stopping or session['status'] in ACTIVE:
                raise EditConflict('Đang xử lý cải tiến Skill. Hãy chờ hoàn tất.')
            if request.revision != session['revision']:
                raise EditConflict('Phiên đã thay đổi. Hãy tải lại bản mới nhất.')
            snapshot, _ = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
            if not reanalyze:
                if not request.text.strip():
                    raise ValueError('Nhập nội dung trao đổi.')
                if not session['analysis'] or request.analysisId != session['analysis']['id']:
                    raise EditConflict('Danh sách phân tích không còn hợp lệ. Hãy phân tích lại.')
                if snapshot['id'] != session['analysis']['snapshotId']:
                    raise EditConflict('Video đã chỉnh sửa thêm. Hãy phân tích lại trước khi tiếp tục.')
                if self.view(session_id)['outdated']:
                    raise EditConflict('Lịch sử chỉnh sửa đã thay đổi. Hãy phân tích lại trước khi tiếp tục.')
            session['snapshotId'] = snapshot['id']
            session['requests'][request.requestId] = key
            return self.queue(session, 'analyze' if reanalyze else 'chat', request.requestId,
                              None if reanalyze else request.text.strip(), None if reanalyze else request.analysisId)

    def publish(self, session, result):
        from render_style import STYLES_ROOT
        with self.edit_lock(), catalog_lock():
            self.recover_publication()
            self.check_current(session)
            style = style_documents(session['styleId'])
            if style['revision'] != result['base']['revision'] or style['hashes'] != result['base']['hashes']:
                raise StyleChanged('Phong cách đã thay đổi. Đang đọc lại bản mới nhất.')
            selected = result['itemIds']
            valid = {i['id'] for i in session['analysis']['items'] if not i.get('applied')}
            if not set(selected) <= valid or not selected:
                raise ValueError('Mục được chọn không hợp lệ hoặc đã đồng bộ.')
            documents = apply_patches(session['styleId'], style['documents'], result['patch'], selected)
            changed = [name for name in documents if documents[name] != style['documents'][name]]
            token = session['operation']['id']
            archive = self.versions / session['styleId'] / token
            archive.mkdir(parents=True, exist_ok=True)
            config = models.load_style_config()
            entry = next(r for r in config['styles'] if r['id'] == session['styleId'])
            revision = style['revision'] + 1 if changed else style['revision']
            message = ('Đã cập nhật Skill thành công.' if changed else 'Các quy tắc đã có trong Skill; không cần bổ sung trùng lặp.')
            message += '\nSkill: ' + session['styleName'] + '\n' + '\n'.join(
                f"{i['number']}. {i['title']}: {result['rules'].get(i['id'], i['rule'])}"
                for i in session['analysis']['items'] if i['id'] in selected)
            message += '\nNhững lần tạo video mới sử dụng nội dung Skill mới nhất.'
            receipt = {'token': token, 'sessionId': session['id'], 'requestId': token,
                'analysisId': session['analysis']['id'], 'itemIds': selected, 'styleId': session['styleId'],
                'styleRevision': revision, 'message': message, 'files': changed, 'createdAt': now(),
                'rules': result['rules'], 'baseHashes': style['hashes'], 'patch': result['patch']}
            for name in changed:
                for folder, content in (('before', style['documents'][name]), ('after', documents[name])):
                    target = archive / folder / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content.encode('utf-8'))
            write_json(archive / 'receipt.json', receipt)
            # Keep the catalog before-image for manual restoration, not just crash recovery.
            write_json(archive / 'catalog.before.json', config)
            write_json(self.journal_path(), {'styleId': session['styleId'], 'token': token})
            try:
                for name in changed:
                    destination = STYLES_ROOT / session['styleId'] / name
                    temporary = destination.with_name(destination.name + '.skill-tmp')
                    temporary.write_bytes(documents[name].encode('utf-8'))
                    temporary.replace(destination)
                entry.update(revision=revision, skill_improvement_commit=token)
                write_json(models.STYLE_CONFIG_PATH, config)
            except BaseException:
                self.recover_publication()
                raise
            self.recover_publication()
            return receipt

    def check_current(self, session):
        snapshot, edit = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
        if snapshot['id'] != session['analysis']['snapshotId'] or (edit and edit['revision'] != session['analysis']['editRevision']):
            raise EditConflict('Video đã chỉnh sửa thêm. Hãy phân tích lại trước khi cập nhật Skill.')

    def accept_result(self, session_id, operation, result):
        with self.lock, self.edit_lock():
            session = self.read(session_id)
            if session['operation']['id'] != operation['id']:
                raise EditConflict('Kết quả không thuộc lượt hiện tại.')
            if result['kind'] == 'apply':
                if operation['id'] not in session['receipts']:
                    receipt = self.publish(session, result)
                    self.finish_receipt(session, receipt)
            else:
                if result['kind'] == 'analysis':
                    session['analysis'] = result['analysis']
                    session['snapshotId'] = result['analysis']['snapshotId']
                elif result['kind'] == 'reanalyze':
                    snapshot, _ = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
                    session['snapshotId'] = snapshot['id']
                    self.write(session_id, session)
                    return self.queue(session, 'analyze', uuid.uuid4().hex)
                session['messages'].append({'id': uuid.uuid4().hex, 'role': 'assistant', 'text': result['message'],
                                            'analysisId': session['analysis']['id'] if session['analysis'] else None})
                session.update(status='succeeded', stage='completed', error=None, updatedAt=now())
            self.write(session_id, session)
            return self.view(session_id)

    def run(self, session_id):
        process = None
        timer = None
        try:
            for attempt in range(3):
                with self.lock:
                    if self.stopping:
                        return
                    session = self.update(session_id, status='running', stage='analyzing')
                    operation = session['operation']
                    if isinstance(self.state, PgState) and operation['kind'] == 'analyze':
                        work = self.root / session_id / 'operations' / operation['id']
                        write_json(work / 'worker_evidence.json', gather_evidence(self.storage, session))
                    env = worker_env(self.state, session_id)
                    self.state.hand_off(session_id, self.root / session_id)
                    process = subprocess.Popen([sys.executable, '-u', '-m', 'backend.skill_improvement_worker',
                        str(self.root / session_id)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding='utf-8', start_new_session=True, env=env)
                    self.process, self.process_job_id = process, session_id
                timer = threading.Timer(1800, lambda p=process: JobManager.kill_process(p))
                timer.start()
                outcome = None
                for line in process.stdout:
                    event = json.loads(line)
                    if event.get('usageCall'):
                        self.state.save_call(session_id, event['usageCall'])
                    if event.get('stage'):
                        self.update(session_id, stage=event['stage'])
                    if event.get('tokenUsage') is not None:
                        self.update(session_id, tokenUsage=event['tokenUsage'])
                    if event.get('status'):
                        outcome = event
                exit_code = process.wait()
                timer.cancel()
                process.stdout.close()
                if exit_code or not outcome or outcome.get('status') != 'succeeded':
                    raise ValueError((outcome or {}).get('error', 'Tiến trình cải tiến Skill đã dừng. Hãy thử lại.'))
                result = read_json(self.root / session_id / 'operations' / operation['id'] / 'result.json')
                try:
                    self.accept_result(session_id, operation, result)
                    break
                except StyleChanged:
                    if attempt == 2:
                        raise EditConflict('Phong cách liên tục thay đổi. Hãy thử lại sau.')
        except Exception as error:
            # A successful catalog commit must never be reported as a failed save.
            with self.lock, catalog_lock():
                self.recover_publication()
                self.recover_receipts()
                if self.read(session_id).get('operation', {}).get('id') not in self.read(session_id).get('receipts', []):
                    self.update(session_id, status='failed', stage='failed', error=str(error).replace(str(ROOT), '[dự án]'))
        finally:
            if timer:
                timer.cancel()
            if process:
                JobManager.kill_process(process)
                process.wait()
                if not process.stdout.closed:
                    process.stdout.close()
            with self.lock:
                if self.process is process:
                    self.process = None
                    self.process_job_id = None
