"""Uploaded assets and AI character kits, shared across all graphics styles."""
import base64
from contextlib import nullcontext
import io
import json
from pathlib import Path
from typing import Literal
import re
import shutil
import uuid
import xml.etree.ElementTree as ET

from fastapi import HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field, field_validator

from . import models
from .api_docs import CHARACTER_KITS
from .image_store import MAX_IMAGE_BYTES, MIME, decode_image
from .jobs import now
from .character_kit_studio import KitChat
from image_asset_generator import atomic_write
from character_library import SHARED_LIBRARY, allocate_character_folder, character_catalog, kit_path, legacy_styles, library_root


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


def install_style_kit_routes(app, templates):
    """templates() trả về thư mục của user đang gọi."""
    def directory(style_id, kit_id=None):
        if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', style_id)
                or (style_id != SHARED_LIBRARY
                    and style_id not in legacy_styles(templates())
                    and not any(row['id'] == style_id for row in models.load_style_config()['styles']))):
            raise HTTPException(404, 'Không tìm thấy phong cách.')
        path = library_root(templates())
        if path.is_symlink() or not path.resolve().is_relative_to(templates().resolve()):
            raise HTTPException(404, 'Không tìm thấy phong cách.')
        return path

    def read_item(style_id, kit_id):
        if not re.fullmatch(r'[a-f0-9]{32}', kit_id):
            raise FileNotFoundError
        root = directory(style_id, kit_id)
        manager = getattr(app.state, 'character_kits', None)
        target = kit_path(root, kit_id, *([manager.work_root] if manager else []))
        path = target / 'image.json'
        if path.parent.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise FileNotFoundError
        if not path.is_file():
            path = path.parent / 'ai.json'
        if not path.is_file():
            manager = getattr(app.state, 'character_kits', None)
            if manager:
                path = manager.directory(style_id, kit_id) / 'image.json'
        return path, json.loads(path.read_text(encoding='utf-8'))

    def studio(style_id, kit_id):
        read_item(style_id, kit_id)
        return app.state.character_kits

    def perform(action):
        try:
            return action()
        except FileNotFoundError:
            raise HTTPException(404, 'Không tìm thấy ảnh bộ kit.')
        except ValueError as error:
            raise HTTPException(422, str(error))
        except OSError:
            raise HTTPException(503, 'Không thể đọc hoặc lưu bộ kit trên máy chủ. Hãy thử lại.')

    @app.get('/api/styles/{style_id}/kits', tags=[CHARACTER_KITS], summary='Liệt kê bộ kit trong thư viện nhân vật',
             description='Dùng `origin=upload` để xem kit tải lên hoặc `origin=ai` để xem kit do AI tạo. '
                         'Các phong cách dùng chung thư viện nhân vật.')
    def list_kits(style_id: str, origin: Literal['upload', 'ai'] = 'upload'):
        def read():
            manager = getattr(app.state, 'character_kits', None)
            directory(style_id)
            if manager:
                manager.rebuild_library()
                if origin == 'ai':
                    items = manager.generated_items(SHARED_LIBRARY)
                    return {'kits': sorted(items, key=lambda item: (item['createdAt'], item['id']))}
            root = library_root(templates())
            if origin == 'ai':
                return {'kits': [json.loads(path.read_text(encoding='utf-8'))
                                 for path in sorted(root.glob('*/ai.json'))]}
            items = [json.loads(path.read_text(encoding='utf-8'))
                     for path in sorted(root.glob('*/image.json'))]
            items.sort(key=lambda item: (item['createdAt'], item['id']))
            return {'kits': items}
        return perform(read)

    @app.get('/api/styles/{style_id}/characters', tags=[CHARACTER_KITS],
             summary='Lấy danh sách nhân vật có thể dùng trong kịch bản',
             description='Trả `id` và `name` của nhân vật có trong danh mục dùng chung.')
    def list_characters(style_id: str):
        def read():
            directory(style_id)
            manager = getattr(app.state, 'character_kits', None)
            if manager:
                manager.rebuild_library()
            rows = character_catalog(library_root(templates()))
            return {'characters': [{'id': row['id'], 'name': row['name']} for row in rows]}
        return perform(read)

    @app.post('/api/styles/{style_id}/kit-references', status_code=201, tags=[CHARACTER_KITS],
              summary='Tải ảnh tham chiếu để tạo tư thế hoặc chuyển động bằng AI',
              description='Gửi `filename` và `dataUrl` của ảnh PNG, JPG hoặc WebP tĩnh. '
                          'Dùng `id` trả về làm `kit_id` khi gửi yêu cầu qua `chat`.')
    def upload_reference(style_id: str, request: KitUpload):
        def save():
            directory(style_id)
            raw, extension = decode_kit_image(request)
            if extension == 'svg':
                raise ValueError('Ảnh tham chiếu AI nhận PNG, JPG hoặc WEBP tĩnh.')
            return app.state.character_kits.create_reference(style_id, request.filename, raw)
        return perform(save)

    @app.get('/api/styles/{style_id}/kit-sessions', tags=[CHARACTER_KITS],
             summary='Liệt kê phiên tạo bộ kit bằng AI',
             description='Mở lại các phiên trong thư viện dùng chung. Phiên mới nhất được trả về trước.')
    def list_kit_sessions(style_id: str):
        def read():
            directory(style_id)
            manager = app.state.character_kits
            items = manager.session_items(SHARED_LIBRARY)
            return {'sessions': sorted(items, key=lambda item: (item['createdAt'], item['id']), reverse=True)}
        return perform(read)

    @app.post('/api/styles/{style_id}/kits', status_code=201, tags=[CHARACTER_KITS],
              summary='Thêm ảnh bộ kit có sẵn vào thư viện',
              description='Gửi `filename` và `dataUrl` để lưu ảnh gốc vào danh sách kit tải lên.')
    def upload_kit(style_id: str, request: KitUpload):
        def save():
            directory(style_id)
            raw, extension = decode_kit_image(request)
            kit_id = uuid.uuid4().hex
            manager = getattr(app.state, 'character_kits', None)
            target = allocate_character_folder(templates(), request.filename, manager.work_root if manager else None)
            item = {'id': kit_id, 'styleId': SHARED_LIBRARY, 'folder': target.name,
                    'name': Path(request.filename).stem.strip()[:80] or 'Ảnh bộ kit',
                    'filename': request.filename, 'format': extension, 'size': len(raw),
                    'createdAt': now(),
                    'imageUrl': f'/api/styles/{SHARED_LIBRARY}/kits/{kit_id}/image'}
            try:
                atomic_write(target / ('original.' + extension), raw)
                # Metadata is the commit point: incomplete uploads are never listed.
                write_metadata(target / 'image.json', item)
            except OSError:
                shutil.rmtree(target, ignore_errors=True)
                raise
            return item
        return perform(save)

    @app.post('/api/styles/{style_id}/kits/{kit_id}/name', tags=[CHARACTER_KITS], summary='Đổi tên bộ kit',
              description='Cập nhật tên hiển thị của bộ kit trong thư viện.')
    def rename_kit(style_id: str, kit_id: str, request: KitName):
        def rename():
            manager = getattr(app.state, 'character_kits', None)
            with manager.lock if manager else nullcontext():
                path, item = read_item(style_id, kit_id)
                if manager:
                    manager.idle(manager.directory(style_id, kit_id), kit_id)
                item['name'] = request.name
                write_metadata(path, item)
                if manager:
                    ai_path = kit_path(directory(style_id, kit_id), kit_id, manager.work_root) / 'ai.json'
                    if ai_path.exists() and ai_path != path:
                        ai = json.loads(ai_path.read_text(encoding='utf-8'))
                        ai['name'] = request.name
                        write_metadata(ai_path, ai)
                    manager.sync_name(style_id, kit_id)
                return item
        return perform(rename)

    @app.post('/api/styles/{style_id}/kits/{kit_id}/delete', tags=[CHARACTER_KITS],
              summary='Xóa bộ kit khỏi thư viện',
              description='Xóa toàn bộ bộ kit cùng dữ liệu làm việc và cập nhật danh mục nhân vật.')
    def delete_kit(style_id: str, kit_id: str):
        def delete():
            manager = getattr(app.state, 'character_kits', None)
            with manager.lock if manager else nullcontext():
                metadata, _ = read_item(style_id, kit_id)
                if manager:
                    manager.idle(manager.directory(style_id, kit_id), kit_id)
                public = kit_path(directory(style_id, kit_id), kit_id, *([manager.work_root] if manager else []))
                owner = SHARED_LIBRARY
                if public != metadata.parent and public.exists():
                    if public.is_symlink() or not public.resolve().is_relative_to(public.parent.resolve()):
                        raise FileNotFoundError
                shutil.rmtree(metadata.parent)
                if public != metadata.parent and public.exists():
                    shutil.rmtree(public)
                if manager:
                    manager.remove_workspace(owner, kit_id)
                    manager.rebuild_index(owner)
                return {'id': kit_id}
        return perform(delete)

    @app.get('/api/styles/{style_id}/kits/{kit_id}', tags=[CHARACTER_KITS],
             summary='Xem chi tiết và tiến độ tạo bộ kit',
             description='Đọc ảnh tham chiếu, trạng thái, hội thoại, tư thế và chuyển động đã tạo. '
                         'Dùng `canChat` và `canResume` để biết thao tác nào khả dụng.')
    def kit_detail(style_id: str, kit_id: str):
        return perform(lambda: studio(style_id, kit_id).view(style_id, kit_id))

    @app.post('/api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/name', tags=[CHARACTER_KITS],
              summary='Đổi tên một kết quả trong bộ kit',
              description='Dùng `outputId` của tư thế hoặc chuyển động muốn đổi tên.')
    def rename_output(style_id: str, kit_id: str, output_id: str, request: KitName):
        return perform(lambda: studio(style_id, kit_id).update_output(style_id, kit_id, output_id, name=request.name))

    @app.post('/api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/delete', tags=[CHARACTER_KITS],
              summary='Ẩn một kết quả khỏi bộ kit trong thư viện',
              description='Loại tư thế hoặc chuyển động đã chọn khỏi danh sách hiển thị trong thư viện.')
    def delete_output(style_id: str, kit_id: str, output_id: str):
        def remove():
            studio(style_id, kit_id).update_output(style_id, kit_id, output_id, hidden=True)
            return {'id': kit_id, 'outputId': output_id}
        return perform(remove)

    @app.post('/api/styles/{style_id}/kits/{kit_id}/chat', status_code=202, tags=[CHARACTER_KITS],
              summary='Yêu cầu AI tạo tư thế hoặc chuyển động cho nhân vật',
              description='Mô tả kết quả cần tạo trong `text`. Có thể gửi `basePresetId` để dùng một tư thế '
                          'đã có làm tham chiếu. Đọc lại chi tiết bộ kit để xem tiến độ.')
    def chat_kit(style_id: str, kit_id: str, request: KitChat):
        return perform(lambda: studio(style_id, kit_id).chat(style_id, kit_id, request))

    @app.post('/api/styles/{style_id}/kits/{kit_id}/resume', status_code=202, tags=[CHARACTER_KITS],
              summary='Chạy lại lượt tạo bộ kit bị lỗi hoặc gián đoạn',
              description='Dùng khi chi tiết bộ kit có `canResume: true`.')
    def resume_kit(style_id: str, kit_id: str):
        return perform(lambda: studio(style_id, kit_id).resume(style_id, kit_id))

    @app.get('/api/styles/{style_id}/kits/{kit_id}/files/{relative:path}', tags=[CHARACTER_KITS],
             summary='Mở một tệp kết quả của bộ kit',
             description='Dùng URL từ chi tiết bộ kit để mở tệp được trả về, ví dụ ảnh tư thế hoặc GIF chuyển động.')
    def kit_file(style_id: str, kit_id: str, relative: str):
        def serve():
            path = studio(style_id, kit_id).file(style_id, kit_id, relative)
            return FileResponse(path, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
        return perform(serve)

    @app.get('/api/styles/{style_id}/kits/{kit_id}/image', tags=[CHARACTER_KITS],
             summary='Mở ảnh đại diện của bộ kit',
             description='Trả ảnh tải lên, ảnh tham chiếu hoặc ảnh xem trước tùy theo nguồn của bộ kit.')
    def kit_image(style_id: str, kit_id: str):
        def image():
            metadata, item = read_item(style_id, kit_id)
            extension = item['format']
            media_type = {**MIME, 'svg': 'image/svg+xml', 'gif': 'image/gif'}.get(extension)
            if media_type is None:
                raise FileNotFoundError
            if item.get('origin') == 'ai':
                path = app.state.character_kits.file(style_id, kit_id, item['preview'])
            elif item.get('origin') == 'reference':
                path = app.state.character_kits.file(style_id, kit_id, 'source.png')
            else:
                path = metadata.parent / ('original.' + extension)
            if not path.is_file():
                raise FileNotFoundError
            return FileResponse(path, media_type=media_type, headers={
                'X-Content-Type-Options': 'nosniff',
                'Content-Security-Policy': "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:",
                'Cache-Control': 'no-store',
            })
        return perform(image)
