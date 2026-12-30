from typing import Annotated, Literal
import math
import json
import threading
from pathlib import Path
from pydantic import BaseModel, Field, field_validator, model_validator
from .image_store import ImageBinding

STYLE_LOCK = threading.RLock()

STYLE_CONFIG_PATH = Path(__file__).resolve().parent.parent / 'config/style_config.json'
ENGINE_NAMES = ('motion-canvas', 'three-js')
LEGACY_STYLE_CATEGORY = 'education_entertainment'


def normalize_style_category(category_id):
    return 'all_styles' if category_id == LEGACY_STYLE_CATEGORY else category_id


def load_style_config():
    with STYLE_LOCK:
        config = json.loads(STYLE_CONFIG_PATH.read_text(encoding='utf-8'))
    if (not isinstance(config, dict) or not isinstance(config.get('categories'), list)
            or not isinstance(config.get('styles'), list)):
        raise ValueError('Cấu hình cần danh sách categories và styles.')
    styles = {row['id'] for row in config['styles']}
    if len(styles) != len(config['styles']) or not styles:
        raise ValueError('Danh sách phong cách rỗng hoặc có ID trùng nhau.')
    if any(row.get('render_engine', 'motion-canvas') not in ENGINE_NAMES for row in config['styles']):
        raise ValueError('Danh mục chứa render_engine chưa được hỗ trợ.')
    config['categories'] = [row for row in config['categories'] if row['id'] != LEGACY_STYLE_CATEGORY]
    config['default_category'] = normalize_style_category(config['default_category'])
    categories = {row['id'] for row in config['categories']}
    if len(categories) != len(config['categories']) or not categories:
        raise ValueError('Danh sách nhóm chủ đề rỗng hoặc có ID trùng nhau.')
    for row in config['categories']:
        if not row.get('allowed_styles') or not set(row['allowed_styles']) <= styles:
            raise ValueError('Nhóm chủ đề chứa phong cách chưa được đăng ký.')
    return config


class GraphicsRequest(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    scriptId: str = Field(pattern=r'^[a-f0-9]{32}$')
    categoryId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    styleId: str = Field(pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
    previewOnly: bool = True

    @model_validator(mode='after')
    def valid_style(self):
        try:
            config = load_style_config()
            category_id = normalize_style_category(self.categoryId)
            category = next((row for row in config['categories'] if row['id'] == category_id), None)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ValueError('Không đọc được config/style_config.json.') from error
        if category is None or self.styleId not in category['allowed_styles']:
            raise ValueError('Phong cách không được phép trong nhóm chủ đề đã chọn.')
        return self


class ExportConfig(BaseModel):
    filename: str = Field(default='video-cua-toi', min_length=1, max_length=120, validate_default=True)
    fps: Literal[30] = 30
    quality: Literal['delivery'] = 'delivery'

    @field_validator('filename')
    @classmethod
    def safe_filename(cls, value):
        value = value.strip()
        if not value or any(c in value for c in '/\\\x00\r\n') or value in ('.', '..'):
            raise ValueError('Tên file không hợp lệ.')
        return value if value.lower().endswith('.mp4') else value + '.mp4'


class ExportRequest(BaseModel):
    snapshotId: str = Field(pattern=r'^[a-f0-9]{32}$')
    config: ExportConfig


class Annotation(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1)
    action_index: int | None = Field(default=None, ge=0, strict=True)
    cue: str | None = Field(default=None, min_length=1)


class Scene(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=160)
    narration: str = Field(max_length=2000)
    description: str = Field(max_length=3000)
    duration: float = Field(gt=0, le=120)
    voiceover: str | None = Field(default=None, max_length=10000)
    annotations: list[Annotation] | None = None
    duration_status: Literal['estimated'] | None = None
    illustrationNumbers: list[Annotated[int, Field(strict=True, gt=0, le=10000)]] = Field(
        default_factory=list, max_length=100)

    @field_validator('duration')
    @classmethod
    def finite_duration(cls, value):
        if not math.isfinite(value):
            raise ValueError('Thời lượng phải là số hữu hạn.')
        return value

    @field_validator('name')
    @classmethod
    def nonblank_name(cls, value):
        if not value.strip():
            raise ValueError('Tên cảnh không được để trống.')
        return value.strip()


class ScriptRequest(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    content: str = Field(min_length=1, max_length=5 * 1024 * 1024)
    images: list[ImageBinding] = Field(default_factory=list, max_length=100)
    styleId: str | None = Field(default=None, pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

    @field_validator('content')
    @classmethod
    def nonblank_content(cls, value):
        if not value.strip():
            raise ValueError('Nội dung đầu vào trống.')
        return value


class VideoRequest(ScriptRequest):
    categoryId: str
    styleId: str

    @model_validator(mode='after')
    def valid_style(self):
        GraphicsRequest(projectId=self.projectId, scriptId='0' * 32,
                        categoryId=self.categoryId, styleId=self.styleId)
        return self


class ProjectEditRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    currentPhaseId: str | None = Field(default=None, max_length=100)


class ScriptRevisionRequest(BaseModel):
    projectId: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    baseScriptId: str = Field(pattern=r'^[a-f0-9]{32}$')
    requestId: str = Field(pattern=r'^[a-f0-9]{32}$')
    instruction: str = Field(default='', max_length=10000)
    scope: Literal['all', 'scene'] = 'all'
    sceneId: str | None = Field(default=None, min_length=1, max_length=100)
    operation: Literal['edit'] = 'edit'

    @model_validator(mode='after')
    def valid_revision(self):
        self.instruction = self.instruction.strip()
        if not self.instruction:
            raise ValueError('Hãy mô tả nội dung cần sửa.')
        if (self.scope == 'scene') != (self.sceneId is not None):
            raise ValueError('Sửa một cảnh cần sceneId; sửa toàn bộ không nhận sceneId.')
        return self
