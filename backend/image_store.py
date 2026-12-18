"""Persist uploaded illustration images independently of browser thumbnails."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import uuid

from PIL import Image, ImageOps

from . import database
from .state import ensure_project, owner
from pydantic import BaseModel, Field, field_validator


PROJECT = r'^[a-zA-Z0-9_-]{1,100}$'
IMAGE_ID = r'^[a-f0-9]{32}$'
KINDS = {'reference', 'illustration'}
MIME = {'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 100


class ImageUpload(BaseModel):
    projectId: str = Field(pattern=PROJECT)
    number: int = Field(gt=0, le=10000)
    kind: str
    filename: str = Field(min_length=1, max_length=255)
    dataUrl: str = Field(min_length=32, max_length=MAX_IMAGE_BYTES * 4 // 3 + 128)

    @field_validator('kind')
    @classmethod
    def check_kind(cls, value):
        if value not in KINDS:
            raise ValueError('Loại ảnh không hợp lệ.')
        return value


class ImageBinding(BaseModel):
    number: int = Field(gt=0, le=10000)
    kind: str
    imageId: str = Field(pattern=IMAGE_ID)

    @field_validator('kind')
    @classmethod
    def check_kind(cls, value):
        if value not in KINDS:
            raise ValueError('Loại ảnh không hợp lệ.')
        return value


def decode_image(data_url):
    match = re.fullmatch(r'data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})', data_url)
    if not match:
        raise ValueError('Chỉ nhận ảnh JPG, PNG hoặc WEBP dạng base64.')
    try:
        raw = base64.b64decode(match[2], validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise ValueError('Dữ liệu ảnh không hợp lệ.') from error
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError('Ảnh phải có dữ liệu và không quá 5 MB.')
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            fmt = image.format.lower()
    except (OSError, ValueError) as error:
        raise ValueError('Không đọc được ảnh tải lên.') from error
    # Browsers infer MIME from the filename, which may have the wrong extension.
    # Trust the verified image content and store it with its detected extension.
    if fmt not in MIME:
        raise ValueError('Chỉ nhận ảnh JPG, PNG hoặc WEBP.')
    return raw, fmt


def save_image(storage: Path, upload: ImageUpload):
    raw, fmt = decode_image(upload.dataUrl)
    image_id = uuid.uuid4().hex
    directory = storage / 'images' / upload.projectId / image_id
    directory.mkdir(parents=True)
    extension = 'jpg' if fmt == 'jpeg' else fmt
    (directory / f'original.{extension}').write_bytes(raw)
    metadata = {'id': image_id, 'projectId': upload.projectId, 'number': upload.number,
                'kind': upload.kind, 'filename': upload.filename,
                'sha256': hashlib.sha256(raw).hexdigest(), 'extension': extension}
    if database.enabled():
        with database.pool().connection() as db:
            project = ensure_project(db, owner(storage), 'video', upload.projectId)
            db.execute('INSERT INTO project_images (id,project_id,number,kind,filename,extension,bytes,sha256)'
                       ' VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                       (uuid.UUID(image_id), project, upload.number, upload.kind, upload.filename,
                        extension, len(raw), metadata['sha256']))
    else:
        (directory / 'image.json').write_text(json.dumps(metadata, ensure_ascii=False), encoding='utf-8')
    return {key: metadata[key] for key in ('id', 'number', 'kind', 'sha256')}


def resolve_images(storage: Path, project_id: str, bindings: list[ImageBinding], content: str):
    mentions = {int(n) for n in re.findall(r'(?<!\w)@image_([1-9][0-9]*)(?!\w)', content)}
    numbers = [binding.number for binding in bindings]
    if len(bindings) > MAX_IMAGES or len(numbers) != len(set(numbers)):
        raise ValueError('Danh sách ảnh không hợp lệ hoặc trùng số thứ tự.')
    if not mentions.issubset(set(numbers)):
        missing = ', '.join(f'@image_{n}' for n in sorted(mentions - set(numbers)))
        raise ValueError(f'Chưa tải ảnh minh họa được nhắc trong nội dung: {missing}.')
    resolved = []
    postgres = database.enabled()
    stored = image_metadata(storage, project_id, [binding.imageId for binding in bindings]) if postgres and bindings else {}
    for binding in bindings:
        directory = storage / 'images' / project_id / binding.imageId
        try:
            metadata = stored[binding.imageId] if postgres else json.loads((directory / 'image.json').read_text(encoding='utf-8'))
        except (KeyError, OSError, ValueError) as error:
            if binding.number not in mentions:
                continue
            raise ValueError(f'Ảnh @image_{binding.number} không còn trên server. Hãy tải ảnh lại.') from error
        if (metadata['projectId'] != project_id or metadata['number'] != binding.number or
                metadata['kind'] != binding.kind):
            raise ValueError(f'Ảnh @image_{binding.number} không thuộc dự án hoặc đã thay đổi.')
        path = directory / f"original.{metadata['extension']}"
        try:
            raw = path.read_bytes()
        except OSError as error:
            if binding.number not in mentions:
                continue
            raise ValueError(f'Ảnh @image_{binding.number} không còn trên server. Hãy tải ảnh lại.') from error
        if hashlib.sha256(raw).hexdigest() != metadata['sha256']:
            raise ValueError(f'Ảnh @image_{binding.number} đã thay đổi trên server.')
        resolved.append({**metadata, 'path': path})
    return resolved


def image_metadata(storage, external_id, image_ids):
    with database.pool().connection() as db:
        return {row['id'].hex: {**row, 'id': row['id'].hex, 'projectId': external_id}
                for row in db.execute(
                    "SELECT i.id,i.number,i.kind,i.filename,i.extension,i.sha256 FROM project_images i"
                    " JOIN projects p ON p.id=i.project_id WHERE p.user_id=%s AND p.scope='video'"
                    " AND p.external_id=%s AND i.id=ANY(%s)",
                    (owner(storage), external_id, [uuid.UUID(key) for key in image_ids]))}


def project_image_previews(storage, project_id, bindings):
    metadata = image_metadata(storage, project_id, [binding['imageId'] for binding in bindings])
    previews = []
    for binding in bindings:
        item = metadata.get(binding['imageId'])
        if not item:
            continue
        path = storage / 'images' / project_id / item['id'] / ('original.' + item['extension'])
        try:
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original)
                image.thumbnail((384, 384))
                target = io.BytesIO()
                image.save(target, format='WEBP', quality=75)
        except (OSError, ValueError):
            continue
        previews.append({'id': item['id'], 'serverId': item['id'], 'name': f"image_{item['number']}",
                         'number': item['number'], 'kind': item['kind'],
                         'dataUrl': 'data:image/webp;base64,' + base64.b64encode(target.getvalue()).decode('ascii')})
    return previews
