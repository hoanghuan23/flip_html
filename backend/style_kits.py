"""User supplied kit images, shared across projects and isolated by style.

This library deliberately has no connection to script analysis or generation yet.
"""
import base64
import io
import json
from pathlib import Path
import re
import shutil
import uuid
import xml.etree.ElementTree as ET

from fastapi import HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field, field_validator

from . import models
from .image_store import MAX_IMAGE_BYTES, MIME, decode_image
from .jobs import now
from image_asset_generator import atomic_write


class KitUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    dataUrl: str = Field(max_length=MAX_IMAGE_BYTES * 4 // 3 + 128)


class KitName(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Tên kit không được để trống.')
        return value.strip()


def decode_kit_image(upload):
    if upload.dataUrl.startswith('data:image/svg+xml;') or upload.filename.lower().endswith('.svg'):
        match = re.fullmatch(r'data:image/svg\+xml;base64,([A-Za-z0-9+/]+={0,2})', upload.dataUrl)
        if not match:
            raise ValueError('Dữ liệu SVG không hợp lệ.')
        try:
            raw = base64.b64decode(match[1], validate=True)
            if not raw or len(raw) > MAX_IMAGE_BYTES:
                raise ValueError('Ảnh phải có dữ liệu và không quá 5 MB.')
            source = raw.decode('utf-8-sig')
            if re.search(r'<!\s*(?:DOCTYPE|ENTITY)', source, re.I):
                raise ValueError('SVG không được chứa DTD hoặc entity.')
            root = ET.fromstring(source)
        except (UnicodeError, ET.ParseError, base64.binascii.Error) as error:
            raise ValueError('Không đọc được ảnh SVG tải lên.') from error
        namespace = '{http://www.w3.org/2000/svg}'
        if root.tag not in ('svg', namespace + 'svg'):
            raise ValueError('Tệp tải lên phải là ảnh SVG.')
        # Keep vector artwork, but reject executable content and linked resources.
        for node in root.iter():
            tag = node.tag.rsplit('}', 1)[-1].lower()
            if tag in {'script', 'foreignobject', 'iframe', 'object', 'embed', 'a',
                       'animate', 'animatetransform', 'animatemotion', 'set'}:
                raise ValueError('SVG chỉ được chứa đồ họa tĩnh, không chứa mã thực thi.')
            for key, value in node.attrib.items():
                attribute = key.rsplit('}', 1)[-1].lower()
                if (attribute.startswith('on') or attribute == 'base'
                        or (attribute in {'href', 'src'} and not value.strip().startswith('#'))):
                    raise ValueError('SVG không được chứa mã thực thi hoặc liên kết bên ngoài.')
        # Re-serialize to omit processing instructions such as xml-stylesheet.
        return ET.tostring(root, encoding='utf-8', xml_declaration=True), 'svg'
    try:
        raw, extension = decode_image(upload.dataUrl)
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 32_000_000:
                raise ValueError('Ảnh nhận tối đa 32 triệu điểm ảnh.')
            image.load()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Ảnh không hợp lệ hoặc có kích thước quá lớn.') from error
    return raw, extension


def write_metadata(path, item):
    atomic_write(path, json.dumps(item, ensure_ascii=False).encode('utf-8'))


def install_style_kit_routes(app, templates: Path):
    def directory(style_id):
        if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', style_id)
                or not any(row['id'] == style_id for row in models.load_style_config()['styles'])):
            raise HTTPException(404, 'Không tìm thấy phong cách.')
        return templates / 'style_kits' / style_id

    def read_item(style_id, kit_id):
        if not re.fullmatch(r'[a-f0-9]{32}', kit_id):
            raise FileNotFoundError
        path = directory(style_id) / kit_id / 'image.json'
        return path, json.loads(path.read_text(encoding='utf-8'))

    def perform(action):
        try:
            return action()
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy ảnh bộ kit.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except OSError:
            raise HTTPException(503, 'Không thể đọc hoặc lưu bộ kit trên máy chủ. Hãy thử lại.')

    @app.get('/api/styles/{style_id}/kits')
    def list_kits(style_id: str):
        def read():
            items = [json.loads(path.read_text(encoding='utf-8'))
                     for path in sorted(directory(style_id).glob('*/image.json'))]
            items.sort(key=lambda item: (item['createdAt'], item['id']))
            return {'kits': items}
        return perform(read)

    @app.post('/api/styles/{style_id}/kits', status_code=201)
    def upload_kit(style_id: str, request: KitUpload):
        def save():
            root = directory(style_id)
            raw, extension = decode_kit_image(request)
            kit_id = uuid.uuid4().hex
            target = root / kit_id
            target.mkdir(parents=True)
            item = {'id': kit_id, 'styleId': style_id,
                    'name': Path(request.filename).stem.strip()[:80] or 'Ảnh bộ kit',
                    'filename': request.filename, 'format': extension, 'size': len(raw),
                    'createdAt': now(),
                    'imageUrl': f'/api/styles/{style_id}/kits/{kit_id}/image'}
            try:
                atomic_write(target / ('original.' + extension), raw)
                # Metadata is the commit point: incomplete uploads are never listed.
                write_metadata(target / 'image.json', item)
            except OSError:
                shutil.rmtree(target, ignore_errors=True)
                raise
            return item
        return perform(save)

    @app.post('/api/styles/{style_id}/kits/{kit_id}/name')
    def rename_kit(style_id: str, kit_id: str, request: KitName):
        def rename():
            path, item = read_item(style_id, kit_id)
            item['name'] = request.name
            write_metadata(path, item)
            return item
        return perform(rename)

    @app.post('/api/styles/{style_id}/kits/{kit_id}/delete')
    def delete_kit(style_id: str, kit_id: str):
        def delete():
            metadata, _ = read_item(style_id, kit_id)
            shutil.rmtree(metadata.parent)
            return {'id': kit_id}
        return perform(delete)

    @app.get('/api/styles/{style_id}/kits/{kit_id}/image')
    def kit_image(style_id: str, kit_id: str):
        def image():
            metadata, item = read_item(style_id, kit_id)
            extension = item['format']
            media_type = {**MIME, 'svg': 'image/svg+xml'}.get(extension)
            if media_type is None:
                raise FileNotFoundError
            path = metadata.parent / ('original.' + extension)
            if not path.is_file():
                raise FileNotFoundError
            return FileResponse(path, media_type=media_type, headers={
                'X-Content-Type-Options': 'nosniff',
                'Content-Security-Policy': "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:",
                'Cache-Control': 'no-store',
            })
        return perform(image)
