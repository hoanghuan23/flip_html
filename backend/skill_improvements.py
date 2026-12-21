"""Evidence-backed learning for the three bundled Motion Canvas styles.

Workers only propose changes. The server owns validation, optimistic concurrency,
transactional publication and the durable receipt used after a lost response.
"""
import hashlib
import json
import re
import subprocess
import sys
import threading
import uuid

from pydantic import BaseModel, ConfigDict, Field
from render_style import LEARNABLE_2D_STYLES

from . import models
from .jobs import JobManager, ROOT, now
from .kit_media_review import decide as decide_media, pending_review, record_path, staged_kit
from .output_paths import resolve_output
from .phase_edits import ID, EditConflict, checked_id, read_json, write_json
from .scripts import ACTIVE, ScriptJobManager
from .state import job_state, preview_record, PgState
from .users import worker_env
from .style_studio import catalog_lock

SUPPORTED_STYLES = LEARNABLE_2D_STYLES
REFERENCES = {
    'character-cartoon': (),
    'art-svg': ('matching.md', 'style.md', 'figures.md', 'scenes.md', 'verify.md', 'planning.md'),
    'data-visualization': ('charts.md', 'planning.md'),
}
PRESET_FIELDS = frozenset(('visual', 'palette', 'composition', 'animation', 'background', 'prompt', 'description'))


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
    mediaReviewId: str | None = Field(default=None, pattern=ID)
    text: str = Field(min_length=1, max_length=4000)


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
    intent: str = Field(pattern=r'^(answer|reanalyze|apply|save_media|discard_media)$')
    explicitUpdate: bool = False
    explicitMediaDecision: bool = False
    message: str = Field(min_length=1, max_length=4000)
    itemIds: list[str] = Field(default_factory=list, max_length=100)
    mediaIds: list[str] = Field(default_factory=list)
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


def style_files(style_id):
    if style_id not in SUPPORTED_STYLES:
        raise ValueError('Chỉ hỗ trợ Character Cartoon, Art Line và Data Visualization.')
    return ('SKILL.md', 'style.json', *(f'references/{name}' for name in REFERENCES[style_id]))


def style_documents(style_id):
    """Return only loader-consumed documents; never accept paths from AI or clients."""
    from render_style import STYLES_ROOT
    with models.STYLE_LOCK:
        entry = next((r for r in models.load_style_config()['styles'] if r['id'] == style_id), None)
        if not entry:
            raise FileNotFoundError(style_id)
        root = STYLES_ROOT / style_id
        if root.is_symlink() or root.resolve().parent != STYLES_ROOT.resolve():
            raise ValueError('Thư mục phong cách không hợp lệ.')
        for field, name in (('skill_path', 'SKILL.md'), ('style_path', 'style.json')):
            if (ROOT / entry[field]).resolve() != (root / name).resolve():
                raise ValueError('Đường dẫn phong cách không khớp danh sách được hỗ trợ.')
        documents = {}
        for name in style_files(style_id):
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
                raise ValueError('Tài liệu phong cách không hợp lệ.')
            documents[name] = path.read_bytes().decode('utf-8')
        return {'revision': entry.get('revision', 1), 'hashes': {k: digest(v.encode()) for k, v in documents.items()},
                'documents': documents, 'name': entry['name']}


def snapshot_context(storage, project_id, snapshot_id, *, allow_busy=False):
    _, snapshot = preview_record(storage, checked_id(snapshot_id))
    if snapshot.get('projectId') != project_id:
        raise EditConflict('Preview không thuộc dự án hiện tại.')
    if (snapshot.get('styleId') not in SUPPORTED_STYLES
            or not snapshot.get('renderer', '').startswith('motion-canvas-')):
        raise ValueError('Chỉ hỗ trợ ba phong cách 2D dùng Motion Canvas.')
    if snapshot.get('complete') is False or not snapshot.get('phases'):
        raise EditConflict('Cần bản HTML animation hoàn chỉnh.')
    for kind in ('graphics', 'videos'):
        for job in job_state(storage, kind).list():
            if job.get('projectId') == project_id and job.get('status') in ACTIVE:
                raise EditConflict('Chờ quá trình tạo video hoàn tất.')
    animation_edits = [row for row in job_state(storage, 'animation_edits').list()
                       if row.get('projectId') == project_id]
    if not allow_busy and any(row['status'] in ACTIVE for row in animation_edits):
        raise EditConflict('Chờ chỉnh sửa animation hoàn tất.')
    phase_edits = [row for row in job_state(storage, 'phase_edits').list() if row.get('projectId') == project_id]
    edit = None
    visited = set()
    while snapshot['id'] not in visited:
        visited.add(snapshot['id'])
        edit = next((row for row in phase_edits if snapshot['id'] in row.get('snapshotIds', [])), None)
        if edit:
            snapshot = phase_snapshot(edit, snapshot, project_id, allow_busy)
        candidates = [row for row in animation_edits if row.get('baseSnapshotId') == snapshot['id']
                      and row['status'] == 'succeeded' and row.get('resultSnapshotId')]
        if not candidates:
            return snapshot, edit
        latest = max(candidates, key=lambda row: (row.get('updatedAt', ''), row['id']))
        _, snapshot = preview_record(storage, latest['resultSnapshotId'])
        if snapshot.get('projectId') != project_id:
            raise EditConflict('Phiên sửa không khớp preview.')
    raise EditConflict('Lịch sử preview không hợp lệ.')


def phase_snapshot(edit, snapshot, project_id, allow_busy):
    if edit['status'] in ACTIVE and not allow_busy:
        raise EditConflict('Chờ chỉnh sửa phase hoàn tất.')
    current = edit['snapshot']
    if (current.get('projectId') != project_id or current.get('styleId') != snapshot['styleId']
            or not current.get('renderer', '').startswith('motion-canvas-')
            or current.get('complete') is False or not current.get('phases')):
        raise EditConflict('Phiên sửa không khớp preview.')
    return current


def source_state(output, phase, index):
    """Append-only manifests are not evidence that an asset is still on stage."""
    source = (output / f'phase_{index}.tsx').read_text(encoding='utf-8')
    manifest = read_json(output / 'png_assets.json').get('assets', []) if (output / 'png_assets.json').exists() else []
    rows = []
    for asset in manifest:
        asset_id = asset.get('id', '')
        if asset_id and re.search(r'[\'"]' + re.escape(asset_id) + r'[\'"]', source):
            rows.append({k: asset[k] for k in ('id', 'sha256', 'file', 'role') if k in asset})
    return {'phase': phase, 'source': source, 'referencedAssets': rows}


def gather_evidence(storage, session):
    snapshot, edit = snapshot_context(storage, session['projectId'], session['snapshotId'])
    root_id = edit['rootSnapshotId'] if edit else snapshot.get('rootSnapshotId', snapshot['id'])
    evidence = {'snapshotId': snapshot['id'], 'editRevision': edit['revision'] if edit else None,
                'rootSnapshotId': root_id, 'phases': [], 'warnings': [], 'originalStyle': None}
    if not edit or not any(t.get('messages') for t in edit['threads'].values()):
        evidence['notice'] = 'Video hiện tại chưa có lịch sử chỉnh sửa HTML Animation. Chưa phát hiện thay đổi nào để cải tiến Skill.'
        return evidence
    original = resolve_output(storage / 'previews', checked_id(root_id))
    current = resolve_output(storage / 'previews', snapshot['id'])
    try:
        original_script = read_json(original / 'kich_ban.json')
        current_script = read_json(current / 'kich_ban.json')
        evidence['originalStyle'] = read_json(original / 'render_config.json')
    except (OSError, ValueError):
        evidence['notice'] = 'Không đủ dữ liệu snapshot gốc và hiện tại để xác minh thay đổi. Chưa thể cải tiến Skill.'
        return evidence
    originals = {str(p['id']): (i, p) for i, p in enumerate(original_script['phases'], 1)}
    operations = []
    for path in (storage / 'phase_edits' / edit['id'] / 'operations').glob('*'):
        row = {'id': path.name, 'status': 'unknown'}
        if (path / 'operation.json').exists():
            row.update(read_json(path / 'operation.json'))
        # A worker result is only accepted if its snapshot is in the session chain.
        if (path / 'result.json').exists():
            result = read_json(path / 'result.json')
            accepted = result.get('snapshot', {}).get('id') in edit['snapshotIds']
            row.update(message=result.get('message'), resultSnapshotId=result.get('snapshot', {}).get('id'),
                       acceptedSnapshot=accepted)
        if (path / 'plan.json').exists():
            row['plan'] = read_json(path / 'plan.json')
        if row.get('resultSnapshotId') in edit['snapshotIds']:
            row['acceptedSnapshotIndex'] = edit['snapshotIds'].index(row['resultSnapshotId'])
        operations.append(row)
    operations.sort(key=lambda row: (row.get('sequence', row.get('acceptedSnapshotIndex', 0)), row['id']))
    for i, phase in enumerate(current_script['phases'], 1):
        phase_id = str(phase['id'])
        try:
            old_i, old_phase = originals[phase_id]
            before = source_state(original, old_phase, old_i)
            after = source_state(current, phase, i)
        except (OSError, ValueError, KeyError) as error:
            evidence['warnings'].append(f'Phase {phase_id}: thiếu source để đối chiếu ({type(error).__name__}).')
            continue
        if before == after:
            continue
        evidence['phases'].append({'phaseId': phase_id, 'before': before, 'after': after,
            'conversation': edit['threads'].get(phase_id, {}).get('messages', []),
            'operations': [row for row in operations if row.get('phaseId') in (None, phase_id)]})
    if not evidence['phases']:
        evidence['notice'] = ('Không đủ source để xác minh thay đổi.' if evidence['warnings'] else
                              'Chưa phát hiện thay đổi có ý nghĩa để đồng bộ vào Skill gốc.')
    return evidence


def apply_patches(style_id, documents, reply, selected):
    reply = PatchReply.model_validate(reply)
    allowed = set(style_files(style_id))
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
    for field in ('visual', 'composition', 'animation', 'prompt'):
        if field in preset and not isinstance(preset[field], dict):
            raise ValueError(f'Preset {field} phải là object.')
    for field in ('background', 'description'):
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


class SkillImprovementManager(ScriptJobManager):
    def __init__(self, storage, phase_edits=None, *, shared=None, character_kits=None):
        self.storage = storage
        # Danh mục phong cách dùng chung, nên bản lưu để khôi phục cũng phải ở chỗ chung.
        self.versions = (shared or storage) / 'style_versions'
        self.phase_edits = phase_edits
        self.character_kits = character_kits
        with catalog_lock():
            self.recover_publication()
        super().__init__(storage, kind='skill_improvements', label='cải tiến Skill')
        self.recover_receipts()

    def phase_lock(self):
        return self.phase_edits.lock if self.phase_edits else self.lock

    def journal_path(self):
        return models.STYLE_CONFIG_PATH.with_suffix('.skill-improvement.json')

    def recover_publication(self):
        from render_style import STYLES_ROOT
        journal = self.journal_path()
        if not journal.exists():
            return
        tx = read_json(journal)
        style_id, token = tx['styleId'], checked_id(tx['token'])
        style_files(style_id)
        archive = self.versions / style_id / token
        receipt = read_json(archive / 'receipt.json')
        config = models.load_style_config()
        committed = any(r['id'] == style_id and r.get('skill_improvement_commit') == token for r in config['styles'])
        # Catalog replacement is the commit point. Restore every touched file on failure.
        for name in receipt['files']:
            if name not in style_files(style_id):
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
        with self.lock, self.phase_lock():
            session = self.read(checked_id(session_id))
            try:
                snapshot, edit = snapshot_context(self.storage, session['projectId'], session['snapshotId'], allow_busy=True)
                session['outdated'] = bool(session.get('analysis') and (
                    snapshot['id'] != session['analysis']['snapshotId'] or (edit and (
                        edit['status'] in ACTIVE or edit['revision'] != session['analysis']['editRevision']))))
                session['latestSnapshotId'] = snapshot['id']
                session['mediaReview'] = pending_review(self.storage, snapshot)
            except (OSError, ValueError):
                session['outdated'] = True
            return session

    def open(self, request):
        with self.lock, self.phase_lock():
            snapshot, edit = snapshot_context(self.storage, request.projectId, request.snapshotId)
            root_id = edit['rootSnapshotId'] if edit else snapshot.get('rootSnapshotId', snapshot['id'])
            for session in self.state.list():
                if session['projectId'] == request.projectId and session['rootSnapshotId'] == root_id:
                    if session['status'] == 'idle' and not session.get('analysis') and not session.get('operation'):
                        return self.queue(session, 'analyze', uuid.uuid4().hex)
                    return self.view(session['id'])
            style = style_documents(snapshot['styleId'])
            session_id = uuid.uuid4().hex
            session = {'id': session_id, 'projectId': request.projectId, 'rootSnapshotId': root_id,
                'snapshotId': snapshot['id'], 'editSessionId': edit['id'] if edit else None,
                'styleId': snapshot['styleId'], 'styleName': style['name'], 'styleRevision': style['revision'],
                'revision': 0, 'status': 'idle', 'stage': 'idle', 'error': None, 'messages': [],
                'analysis': None, 'requests': {}, 'receipts': [], 'tokenUsage': {}, 'createdAt': now(), 'updatedAt': now()}
            (self.root / session_id).mkdir(parents=True)
            self.write(session_id, session)
            return self.queue(session, 'analyze', uuid.uuid4().hex)

    def queue(self, session, kind, request_id, text=None, analysis_id=None, media_review=None):
        session.update(revision=session['revision'] + 1, status='queued', stage='queued', error=None,
                       operation={'id': request_id, 'kind': kind, 'text': text, 'analysisId': analysis_id,
                                  **({'mediaReview': media_review} if media_review else {})}, updatedAt=now())
        if text:
            session['messages'].append({'id': request_id, 'role': 'user', 'text': text, 'analysisId': analysis_id})
        self.write(session['id'], session)
        self.submit_job(session['id'])
        return self.view(session['id'])

    def submit(self, session_id, request, *, reanalyze=False):
        with self.lock, self.phase_lock():
            session = self.read(checked_id(session_id))
            payload = request.model_dump()
            if payload.get('mediaReviewId') is None:
                payload.pop('mediaReviewId', None)
            key = digest([reanalyze, payload])
            if request.requestId in session['requests']:
                if session['requests'][request.requestId] != key:
                    raise EditConflict('Mã yêu cầu đã được dùng với nội dung khác.')
                return self.view(session_id)
            if self.stopping or session['status'] in ACTIVE:
                raise EditConflict('Đang xử lý cải tiến Skill. Hãy chờ hoàn tất.')
            if request.revision != session['revision']:
                raise EditConflict('Phiên đã thay đổi. Hãy tải lại bản mới nhất.')
            snapshot, edit = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
            media_review, analysis_id = None, None
            if not reanalyze:
                if not request.text.strip():
                    raise ValueError('Nhập nội dung trao đổi.')
                if request.mediaReviewId:
                    media_review = pending_review(self.storage, snapshot)
                    if media_review['id'] != request.mediaReviewId or not media_review['items']:
                        raise EditConflict('Danh sách tư thế và GIF đã thay đổi. Hãy chọn lại.')
                analysis = session.get('analysis')
                if (analysis and request.analysisId == analysis['id'] and snapshot['id'] == analysis['snapshotId']
                        and (not edit or edit['revision'] == analysis['editRevision'])):
                    analysis_id = analysis['id']
                elif not media_review:
                    raise EditConflict('Danh sách phân tích không còn hợp lệ. Hãy phân tích lại.')
            session['snapshotId'] = snapshot['id']
            session['requests'][request.requestId] = key
            return self.queue(session, 'analyze' if reanalyze else 'chat', request.requestId,
                              None if reanalyze else request.text.strip(), analysis_id, media_review)

    def publish(self, session, result):
        from render_style import STYLES_ROOT
        with self.phase_lock(), catalog_lock():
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

    def apply_media_decision(self, session, operation, result):
        review = operation.get('mediaReview')
        if not review:
            raise EditConflict('Chưa có danh sách tư thế và GIF để duyệt.')
        snapshot, _ = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
        if snapshot['id'] != review['snapshotId']:
            raise EditConflict('Preview đã thay đổi. Hãy xem lại tư thế và GIF trước khi quyết định.')
        from .project_state import get_project_state
        project = get_project_state(self.storage, session['projectId'])
        if project.preview and project.preview['id'] != snapshot['id']:
            raise EditConflict('Preview đã thay đổi. Hãy mở Cải tiến Skill từ video hiện tại.')
        current = {item['id'] for item in pending_review(self.storage, snapshot)['items']}
        offered = {item['id']: item for item in review['items']}
        ids = list(dict.fromkeys(result['mediaIds']))
        decision = {'save_media': 'saved', 'discard_media': 'discarded'}[result['kind']]
        if not ids or not set(ids) <= offered.keys() or current - offered.keys():
            raise EditConflict('Danh sách tư thế và GIF đã thay đổi. Hãy chọn lại.')
        selected = [offered[item_id] for item_id in ids]
        for item in selected:
            if item['id'] not in current:
                record = read_json(record_path(staged_kit(self.storage, item['originSnapshotId'], item['kitId']), item['id']))
                if record.get('requestId') != operation['id'] or record['status'] != decision:
                    raise EditConflict('Danh sách tư thế và GIF đã thay đổi. Hãy chọn lại.')
        decide_media(self.storage, self.character_kits, selected, decision, operation['id'])
        poses = sum(item['kind'] == 'pose' for item in selected)
        motions = len(selected) - poses
        names = ([f'{poses} tư thế tĩnh'] if poses else []) + ([f'{motions} GIF'] if motions else [])
        if decision == 'saved':
            return f'Đã lưu {" và ".join(names)} vào kit nhân vật.'
        return f'Đã xóa {" và ".join(names)} khỏi danh sách chờ lưu.'

    def accept_result(self, session_id, operation, result):
        with self.lock, self.phase_lock():
            session = self.read(session_id)
            if session['operation']['id'] != operation['id']:
                raise EditConflict('Kết quả không thuộc lượt hiện tại.')
            if result['kind'] == 'apply':
                if operation['id'] not in session['receipts']:
                    receipt = self.publish(session, result)
                    self.finish_receipt(session, receipt)
            else:
                is_media_decision = result['kind'] in ('save_media', 'discard_media')
                if is_media_decision:
                    if operation['id'] in session['receipts']:
                        return self.view(session_id)
                    result = {**result, 'message': self.apply_media_decision(session, operation, result)}
                    if result['kind'] == 'save_media':
                        session['mediaPublication'] = operation['id']
                    session['receipts'].append(operation['id'])
                if result['kind'] == 'analysis':
                    session['analysis'] = result['analysis']
                    session['snapshotId'] = result['analysis']['snapshotId']
                elif result['kind'] == 'reanalyze':
                    snapshot, _ = snapshot_context(self.storage, session['projectId'], session['snapshotId'])
                    session['snapshotId'] = snapshot['id']
                    self.write(session_id, session)
                    return self.queue(session, 'analyze', uuid.uuid4().hex)
                session['messages'].append({'id': uuid.uuid4().hex, 'role': 'assistant', 'text': result['message'],
                                            'analysisId': session['analysis']['id']
                                            if session['analysis'] and not is_media_decision else None})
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
