"""Persistent style conversations and transactional publication of user styles."""
from contextlib import contextmanager
import copy
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import uuid

from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator

from . import models
from .image_store import decode_image
from .jobs import ROOT, JobManager, now
from .scripts import ACTIVE, ScriptJobManager
from .users import worker_env
from image_asset_generator import atomic_write
from style_capabilities import StyleCapabilities

WORKER_ROOT = Path(__file__).resolve().parents[1]

GREETING = 'Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.'


class StudioConflict(ValueError):
    pass


class DraftRequest(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    categoryId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    sourceStyleId: str | None = Field(default=None, pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
    fresh: bool = False


class ReferenceUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    dataUrl: str = Field(max_length=5 * 1024 * 1024 * 4 // 3 + 128)


class MessageRequest(BaseModel):
    revision: int = Field(ge=0, strict=True)
    text: str = Field(default='', max_length=4000)
    images: list[ReferenceUpload] = Field(default_factory=list, max_length=5)


class RevisionRequest(BaseModel):
    revision: int = Field(ge=0, strict=True)


class NameRequest(RevisionRequest):
    name: str = Field(max_length=80)


class SaveRequest(RevisionRequest):
    baseStyleRevision: int | None = Field(default=None, ge=1, strict=True)
    name: str = Field(min_length=1, max_length=80)
    capabilities: StyleCapabilities | None = Field(default=None, description='Các khả năng dựng hình của phong cách. Bỏ qua để giữ cấu hình trong bản nháp.')

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Tên phong cách không được để trống.')
        return value.strip()


class Swatch(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')


class StyleDesignSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    description: str = Field(min_length=1, max_length=300)
    asset_mode: str = Field(pattern=r'^(code|mixed)$')
    reason: str = Field(min_length=1, max_length=1000)
    background: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    palette: list[Swatch] = Field(min_length=1, max_length=8)
    traits: dict[str, str] = Field(min_length=1, max_length=8)
    visual: dict = Field(min_length=1)
    composition: dict = Field(default_factory=dict)
    animation: dict = Field(min_length=1)
    capabilities: StyleCapabilities | None = Field(default=None, description='Các khả năng dựng hình của phong cách. Bỏ qua để giữ cấu hình trong bản nháp.')
    input_rules: str = Field(default='', max_length=4000)
    planning_rules: str = Field(default='', max_length=4000)
    assets_rules: str = Field(default='', max_length=4000)
    review_rules: str = Field(default='', max_length=4000)
    references: dict[str, str] = Field(default_factory=dict, max_length=8)
    examples: dict[str, str] = Field(default_factory=dict, max_length=5)
    phase_topics: dict[str, list[str]] = Field(default_factory=dict, max_length=13)
    positive: list[str] = Field(default_factory=list, max_length=30)
    negative: list[str] = Field(default_factory=list, max_length=30)
    sample_scene: str = Field(min_length=1, max_length=4000)
    assistant_message: str = Field(min_length=1, max_length=2000)

    @field_validator('references', 'examples')
    @classmethod
    def valid_documents(cls, documents, info):
        suffix = 'md' if info.field_name == 'references' else 'tsx'
        for name, content in documents.items():
            if (not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.' + suffix, name)
                    or name == 'contract.md' or not content.strip() or len(content) > 12000):
                raise ValueError(f'Tài liệu phong cách không hợp lệ: {name!r}.')
        return documents

    @model_validator(mode='after')
    def valid_topics(self):
        reserved = {'input.md', 'planning.md', 'assets.md', 'review.md'}
        documents = (self.references.keys() - reserved) | self.examples.keys()
        if any(name not in documents or not words or len(words) > 12
               or any(not word.strip() or len(word) > 60 for word in words)
               for name, words in self.phase_topics.items()):
            raise ValueError('Chủ đề tài liệu phải trỏ tới tài liệu dựng cảnh hoặc ví dụ, với từ khóa ngắn.')
        return self


class StyleDesign(StyleDesignSpec):
    name: str = Field(min_length=1, max_length=80)


def write_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8'))


@contextmanager
def catalog_lock():
    """One application process; flock also serializes concurrent server processes."""
    with models.STYLE_LOCK:
        lock_path = models.STYLE_CONFIG_PATH.with_suffix('.lock')
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a') as stream:
            try:
                import fcntl
            except ImportError:
                fcntl = None
            if fcntl:
                fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl:
                    fcntl.flock(stream, fcntl.LOCK_UN)


def style_directory(entry):
    from render_style import STYLES_ROOT
    root = STYLES_ROOT.resolve()
    path = (ROOT / entry['style_path']).resolve().parent
    if not path.is_relative_to(root) or path == root:
        raise ValueError('Đường dẫn phong cách không hợp lệ.')
    return path


class StyleStudioManager(ScriptJobManager):
    def __init__(self, storage):
        super().__init__(storage, kind='style_drafts', label='phong cách')
        self.storage = storage
        with catalog_lock():
            self.recover_publication()

    def recover_publication(self):
        """The config replacement is the commit point. Roll back incomplete installs."""
        journal = models.STYLE_CONFIG_PATH.with_suffix('.transaction.json')
        if not journal.exists():
            return
        transaction = json.loads(journal.read_text(encoding='utf-8'))
        # Derive paths from a validated ID instead of trusting journal paths.
        from render_style import STYLES_ROOT
        style_id, token = transaction['id'], transaction['token']
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', style_id) or not re.fullmatch(r'[a-f0-9]{32}', token):
            raise ValueError('Không thể khôi phục giao dịch phong cách không hợp lệ.')
        target = STYLES_ROOT / style_id
        backup, staged = STYLES_ROOT / ('.backup-' + token), STYLES_ROOT / ('.stage-' + token)
        config = models.load_style_config()
        committed = any(row.get('publication') == token for row in config['styles'])
        if not committed:
            if backup.exists():
                if target.exists():
                    shutil.rmtree(target)
                backup.replace(target)
            elif not transaction['existed'] and target.exists():
                shutil.rmtree(target)
        for path in (backup, staged):
            if path.exists():
                shutil.rmtree(path)
        journal.unlink()

    def create(self, request: DraftRequest):
        with self.lock, models.STYLE_LOCK:
            config = models.load_style_config()
            category_id = models.normalize_style_category(request.categoryId)
            if not any(row['id'] == category_id for row in config['categories']):
                raise ValueError('Nhóm chủ đề không tồn tại.')
            drafts = self.state.list()
            matching = [d for d in drafts if d['projectId'] == request.projectId
                        and d.get('sourceStyleId') == request.sourceStyleId and not d.get('archived')]
            if matching and not request.fresh:
                draft = max(matching, key=lambda d: d['updatedAt'])
                current = next((r for r in config['styles'] if r['id'] == request.sourceStyleId), None)
                if not request.sourceStyleId or (current and current.get('revision', 1) == draft['baseStyleRevision']):
                    return self.update(draft['id'], categoryId=category_id)
                if draft['status'] in ACTIVE:
                    raise StudioConflict('Bản nháp đang xử lý. Hãy chờ trước khi mở phiên bản mới.')

            if request.fresh and any(d['status'] in ACTIVE for d in matching):
                raise StudioConflict('Hãy chờ lượt tạo hiện tại hoàn tất trước khi bắt đầu phong cách khác.')
            draft = {'id': uuid.uuid4().hex, 'projectId': request.projectId, 'categoryId': category_id,
                     'sourceStyleId': request.sourceStyleId, 'baseStyleRevision': None,
                     'revision': 0, 'status': 'idle', 'stage': 'idle', 'error': None,
                     'messages': [{'role': 'assistant', 'text': GREETING, 'images': []}],
                     'design': None, 'preview': None, 'displayName': '', 'createdAt': now(), 'updatedAt': now()}
            directory = self.root / draft['id']
            directory.mkdir()
            if request.sourceStyleId:
                entry = next((r for r in config['styles'] if r['id'] == request.sourceStyleId), None)
                if not entry or not entry.get('user_created'):
                    raise ValueError('Chỉ chỉnh sửa phong cách do người dùng tạo.')
                source = style_directory(entry)
                saved = json.loads((source / 'studio.json').read_text(encoding='utf-8'))
                draft.update(design=saved['design'], messages=saved['messages'],
                             revision=saved['revision'], baseStyleRevision=entry.get('revision', 1),
                             displayName=entry['name'])
                shutil.copytree(source / 'preview', directory / 'versions' / str(draft['revision']))
                if (source / 'references').is_dir():
                    shutil.copytree(source / 'references', directory / 'references')
                draft['preview'] = self.preview_info(draft['id'], draft['revision'])
                draft['status'] = 'succeeded'
            for previous in matching:
                self.update(previous['id'], archived=True)
            self.write(draft['id'], draft)
            return draft

    @staticmethod
    def preview_info(draft_id, revision):
        base = f'/api/style-drafts/{draft_id}/versions/{revision}'
        return {'revision': revision, 'imageUrl': base + '/preview_style.png'}

    def turn(self, draft_id, request: MessageRequest, *, regenerate=False):
        with self.lock:
            draft = self.read(draft_id)
            if self.stopping or draft['status'] in ACTIVE:
                raise StudioConflict('Phong cách đang được xử lý. Hãy chờ hoàn tất.')
            if request.revision != draft['revision']:
                raise StudioConflict('Bản nháp đã thay đổi. Hãy tải lại bản mới nhất.')
            if regenerate and not draft['design']:
                raise ValueError('Hãy mô tả phong cách trước khi tạo lại.')
            if not regenerate and not request.text.strip() and not request.images:
                raise ValueError('Nhập mô tả hoặc thêm ảnh tham khảo.')
            # Validate every image before changing the conversation or writing files.
            prepared = []
            for upload in request.images:
                try:
                    raw, _ = decode_image(upload.dataUrl)
                except Image.DecompressionBombError as error:
                    raise ValueError('Ảnh tham khảo có kích thước quá lớn.') from error
                with Image.open(io.BytesIO(raw)) as image:
                    if image.width * image.height > 32_000_000:
                        raise ValueError('Ảnh tham khảo nhận tối đa 32 triệu điểm ảnh.')
                    image = ImageOps.exif_transpose(image)
                    image.thumbnail((2048, 2048))
                    output = io.BytesIO()
                    image.convert('RGBA' if 'A' in image.getbands() else 'RGB').save(output, format='PNG')
                prepared.append((upload.filename, output.getvalue()))
            existing = list((self.root / draft_id / 'references').glob('*.png'))
            if len(existing) + len(prepared) > 5:
                raise ValueError('Mỗi phong cách nhận tối đa 5 ảnh tham khảo.')
            if sum(p.stat().st_size for p in existing) + sum(len(data) for _, data in prepared) > 20 * 1024 * 1024:
                raise ValueError('Tổng ảnh tham khảo sau chuẩn hóa không được quá 20 MB.')
            images = []
            for filename, data in prepared:
                image_id = uuid.uuid4().hex
                atomic_write(self.root / draft_id / 'references' / (image_id + '.png'), data)
                images.append({'id': image_id, 'filename': filename})
            text = 'Tạo một ảnh mẫu mới, giữ nguyên phong cách và nội dung cảnh mẫu.' if regenerate else request.text.strip()
            draft['messages'].append({'role': 'user', 'text': text, 'images': images})
            draft.update(revision=draft['revision'] + 1, status='queued', stage='queued', error=None,
                         updatedAt=now(), saved=None)
            self.write(draft_id, draft)
            self.submit_job(draft_id)
            return draft

    def run(self, draft_id):
        process = None
        revision = self.read(draft_id)['revision']
        try:
            with self.lock:
                if self.stopping:
                    return
                self.update(draft_id, status='running', stage='analyzing')
                env = worker_env(self.state, draft_id)
                self.state.hand_off(draft_id, self.root / draft_id)
                process = subprocess.Popen([sys.executable, '-u', '-m', 'backend.style_worker',
                                            str(self.root / draft_id)], cwd=WORKER_ROOT,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           text=True, encoding='utf-8', start_new_session=True, env=env)
                self.process = process
            # Worker diagnostics use a file; only the small JSON protocol goes to stdout.
            outcome = None
            for line in process.stdout:
                event = json.loads(line)
                if event.get('usageCall'):
                    self.state.save_call(draft_id, event['usageCall'])
                if event.get('stage'):
                    self.update(draft_id, stage=event['stage'])
                if event.get('tokenUsage'):
                    self.update(draft_id, tokenUsage=event['tokenUsage'])
                if event.get('status'):
                    outcome = event
            code = process.wait()
            if code or not outcome or outcome['status'] != 'succeeded':
                raise ValueError((outcome or {}).get('error', 'Tiến trình tạo phong cách đã dừng. Hãy thử lại.'))
            result = json.loads((self.root / draft_id / 'versions' / str(revision) / 'design.json').read_text(encoding='utf-8'))
            design = StyleDesign.model_validate(result).model_dump()
            with self.lock:
                draft = self.read(draft_id)
                if draft['revision'] != revision:
                    return
                draft['messages'].append({'role': 'assistant', 'text': design['assistant_message'], 'images': []})
                self.update(draft_id, status='succeeded', stage='completed', error=None,
                            design=design, preview=self.preview_info(draft_id, revision), messages=draft['messages'])
        except Exception as error:
            with self.lock:
                if self.read(draft_id)['revision'] == revision:
                    self.update(draft_id, status='failed', stage='failed', error=str(error))
        finally:
            if process:
                JobManager.kill_process(process)
                process.wait()
                process.stdout.close()
            with self.lock:
                if self.process is process:
                    self.process = None

    def save(self, draft_id, request: SaveRequest):
        from render_style import STYLES_ROOT
        with self.lock, catalog_lock():
            self.recover_publication()
            draft = self.read(draft_id)
            if (draft['status'] != 'succeeded' or request.revision != draft['revision']
                    or not draft['preview'] or draft['preview']['revision'] != draft['revision']):
                raise StudioConflict('Chỉ lưu được phiên bản hiện tại đã dựng preview thành công.')
            config = models.load_style_config()
            category_id = models.normalize_style_category(draft['categoryId'])
            category = next((r for r in config['categories'] if r['id'] == category_id), None)
            if category is None:
                raise StudioConflict('Nhóm chủ đề không còn tồn tại.')
            source_id = draft.get('sourceStyleId')
            entry = next((r for r in config['styles'] if r['id'] == source_id), None)
            already = next((r for r in config['styles'] if r.get('saved_draft_id') == draft_id
                            and r.get('saved_draft_revision') == draft['revision'] and r['name'] == request.name), None)
            if already and (request.capabilities is None or request.capabilities.model_dump() == json.loads(
                    (style_directory(already) / 'style.json').read_text(encoding='utf-8')).get('capabilities')):
                self.update(draft_id, sourceStyleId=already['id'], baseStyleRevision=already['revision'],
                            saved={'styleId': already['id'], 'revision': already['revision']})
                return {'style': already, 'config': config}
            if request.baseStyleRevision != draft.get('baseStyleRevision'):
                raise StudioConflict('Phong cách đã được lưu ở phiên khác. Hãy mở lại phiên bản mới nhất.')
            if source_id and (not entry or not entry.get('user_created')
                              or entry.get('revision', 1) != draft['baseStyleRevision']):
                raise StudioConflict('Phong cách đã được chỉnh sửa ở phiên khác. Hãy mở lại phiên bản mới nhất.')
            if not source_id:
                slug = unicodedata.normalize('NFKD', request.name.replace('đ', 'd').replace('Đ', 'D')).encode('ascii', 'ignore').decode().lower()
                slug = re.sub('[^a-z0-9]+', '-', slug).strip('-')[:52].strip('-') or 'phong-cach'
                source_id = slug
                while (STYLES_ROOT / source_id).exists() or any(r['id'] == source_id for r in config['styles']):
                    source_id = slug + '-' + uuid.uuid4().hex[:8]
            target = STYLES_ROOT / source_id
            if target.is_symlink() or target.resolve().parent != STYLES_ROOT.resolve():
                raise ValueError('Đường dẫn phong cách không hợp lệ.')
            revision = entry.get('revision', 1) + 1 if entry else 1
            token = uuid.uuid4().hex
            staged, backup = STYLES_ROOT / ('.stage-' + token), STYLES_ROOT / ('.backup-' + token)
            design = copy.deepcopy(draft['design'])
            design['name'] = request.name
            output = self.root / draft_id / 'versions' / str(draft['revision'])
            # Save only artifacts verified together, not arbitrary browser-supplied content.
            from .style_worker import make_context
            if request.capabilities is not None:
                design['capabilities'] = request.capabilities.model_dump()
            context = make_context(design, source_id, revision)
            if entry:
                previous = json.loads((style_directory(entry) / 'style.json').read_text(encoding='utf-8'))
                for field in ('default_character_kits', 'character_voices'):
                    if field in previous:
                        context['preset'][field] = previous[field]
            from style_capabilities import capabilities
            capabilities({**context, 'render_engine': (entry or {}).get('render_engine', 'motion-canvas')})
            if (output / 'preview.check.json').is_file():
                from .style_preview import validate_preview
                validate_preview(output, draft['design'])
            else:
                # Keep previously completed animation drafts saveable.
                from motion_canvas_motion import validate_published
                original_context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
                script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
                fingerprint = json.loads((output / 'assets.meta.json').read_text())['fingerprint']
                validate_published(output, script, fingerprint, original_context)
                if not (output / 'preview_style.png').is_file():
                    raise ValueError('Thiếu ảnh mẫu phong cách.')
            staged.mkdir(parents=True)
            try:
                (staged / 'SKILL.md').write_text(context['skill'], encoding='utf-8')
                write_json(staged / 'style.json', context['preset'])
                shutil.copy2(output / 'preview_style.png', staged / 'preview_style.png')
                shutil.copytree(output, staged / 'preview')
                references = self.root / draft_id / 'references'
                if references.exists():
                    shutil.copytree(references, staged / 'references')
                for directory_name, documents in (('references', design.get('references', {})),
                                                  ('examples', design.get('examples', {}))):
                    for filename, value in documents.items():
                        destination = staged / directory_name / filename
                        destination.parent.mkdir(exist_ok=True)
                        destination.write_text(value, encoding='utf-8')
                write_json(staged / 'studio.json', {'design': design, 'messages': draft['messages'], 'revision': draft['revision']})
                base = target.relative_to(ROOT).as_posix()
                published = {'id': source_id, 'name': request.name, 'description': design['description'],
                             'asset_mode': 'mixed', 'render_engine': (entry or {}).get('render_engine', 'motion-canvas'),
                             'skill_path': base + '/SKILL.md', 'style_path': base + '/style.json',
                             'preview_path': base + '/preview_style.png', 'user_created': True,
                             'revision': revision, 'publication': token,
                             'saved_draft_id': draft_id, 'saved_draft_revision': draft['revision']}
                config['styles'] = [published if r['id'] == source_id else r for r in config['styles']]
                if entry is None:
                    config['styles'].append(published)
                if not any(r['id'] == 'all_styles' for r in config['categories']):
                    config['categories'].append({'id': 'all_styles', 'label': 'Tất cả', 'allowed_styles': [r['id'] for r in config['styles']]})
                for row in config['categories']:
                    if row['id'] in ('all_styles', category_id) and source_id not in row['allowed_styles']:
                        row['allowed_styles'].append(source_id)
                journal = models.STYLE_CONFIG_PATH.with_suffix('.transaction.json')
                write_json(journal, {'id': source_id, 'token': token, 'existed': target.exists()})
                if target.exists():
                    target.replace(backup)
                staged.replace(target)
                write_json(models.STYLE_CONFIG_PATH, config)
                self.recover_publication()
            except Exception:
                self.recover_publication()
                if staged.exists():
                    shutil.rmtree(staged)
                raise
            self.update(draft_id, sourceStyleId=source_id, baseStyleRevision=revision,
                        design=design, displayName=request.name, saved={'styleId': source_id, 'revision': revision})
            return {'style': published, 'config': config}
