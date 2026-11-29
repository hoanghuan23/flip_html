"""Codex /generate-image client. Preserve PNG bytes and never remove backgrounds."""

import base64
import binascii
import hashlib
import io
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from token_usage import track_request

from PIL import Image

import plant_kurzge as config  # Loads the existing .env without modifying it.

MAX_BYTES = 20 * 1024 * 1024


def image_config():
    base = (os.getenv("IMAGE_API_BASE_URL") or os.getenv('CODEX_IMAGE_API_URL', '')).strip()
    if not base:
        parts = urlsplit(config.API_URL or "")
        base = urlunsplit(parts._replace(path="/generate-image", query="", fragment=""))
    parts = urlsplit(base)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.path.rstrip("/") != "/generate-image":
        raise ValueError("IMAGE_API_BASE_URL phải là URL đầy đủ của /generate-image.")
    model = os.getenv("IMAGE_MODEL") or config.MODEL
    if not model:
        raise ValueError("Thiếu IMAGE_MODEL hoặc CODEX_MODEL.")
    return {"url": base, "model": model,
            "key": os.getenv("IMAGE_API_KEY") or config.API_KEY,
            "quality": os.getenv("IMAGE_QUALITY", "medium")}


def validate_png(data, *, transparent=False, expected_size=None):
    """Check real PNG decoding, dimensions, alpha channel and visible content."""
    if len(data) > MAX_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Ảnh phải là PNG hợp lệ, tối đa 20 MiB.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.is_animated:
                raise ValueError("Asset phải là một PNG tĩnh.")
            if not all(1 <= n <= 8192 for n in image.size):
                raise ValueError(f"Kích thước PNG không hợp lệ: {image.size}.")
            if expected_size and tuple(expected_size) != image.size:
                raise ValueError(f"Kích thước PNG {image.size}, cần {tuple(expected_size)}.")
            image.load()
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            alpha = image.convert("RGBA").getchannel("A")
            lo, hi = alpha.getextrema()
            if hi == 0:
                raise ValueError("PNG hoàn toàn trong suốt, không có nội dung.")
            if transparent and (not has_alpha or lo != 0):
                raise ValueError("Asset cần nền trong suốt nhưng PNG không có vùng alpha=0. "
                                 "Yêu cầu sinh lại PNG có alpha thật; không tự xóa nền.")
            return {"size": list(image.size), "mode": image.mode, "has_alpha": has_alpha,
                    "alpha_range": [lo, hi], "content_bbox": list(alpha.getbbox()),
                    "visible_bbox": list(alpha.point(lambda a: 255 if a >= 8 else 0).getbbox() or alpha.getbbox())}
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f"PNG không giải mã được: {error}") from error


class ImageAssetGenerator:
    def __init__(self, output_dir, configuration=None, *, resume=False):
        self.output_dir = Path(output_dir)
        self.config = configuration if configuration is not None else image_config()
        self.resume = resume

    def generate(self, prompt, *, transparent, requested_size, reference_images=None):
        references = []
        for source in reference_images or []:
            data = Path(source).read_bytes()
            validate_png(data)
            references.append(data)
        if len(references) > 5 or sum(map(len, references)) > MAX_BYTES:
            raise ValueError('Tối đa 5 ảnh tham chiếu, tổng dung lượng 20 MiB.')
        full_prompt = (prompt + f"\nRequested PNG canvas: {requested_size[0]}x{requested_size[1]} pixels."
                       + f"\nDetail preference: {self.config['quality']}. "
                       + ("Real transparent alpha background, including empty margins. No checkerboard."
                          if transparent else "Opaque background. No transparent margins."))
        if references:
            full_prompt += ('\nATTACHED REFERENCES: Follow the reference roles described in the prompt. '
                            'References may be character parts, completed characters or approved storyboard artwork. '
                            'Use these actual images in the image generation tool; preserve the original '
                            'face, hair silhouette, proportions and default outfit. Do not copy their backgrounds.')
        recipe = {"version": 2 if references else 1, "endpoint": self.config["url"], "model": self.config["model"],
                  "prompt": full_prompt, "transparent": transparent, "requested_size": list(requested_size)}
        if references:
            recipe['reference_sha256'] = [hashlib.sha256(data).hexdigest() for data in references]
        key = hashlib.sha256(json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        path = self.output_dir / f"{key}.png"
        meta_path = path.with_suffix(".json")
        if self.resume and path.is_file() and meta_path.is_file():
            try:
                metadata = json.loads(meta_path.read_text(encoding='utf-8'))
                data = path.read_bytes()
                if (isinstance(metadata, dict) and metadata.get('recipe') == recipe
                        and metadata.get('sha256') == hashlib.sha256(data).hexdigest()):
                    info = validate_png(data, transparent=transparent)
                    extra = ({'character_metadata': metadata['character_metadata']}
                             if isinstance(metadata.get('character_metadata'), dict) else {})
                    return path, {**info, 'request_key': key, 'resumed': True, **extra}
            except (OSError, ValueError):
                pass
        if not self.config.get("key"):
            raise ValueError("Thiếu IMAGE_API_KEY hoặc CODEX_API_TOKEN.")
        body = {"prompt": full_prompt, "model": self.config["model"]}
        if references:
            body['reference_images'] = ['data:image/png;base64,' + base64.b64encode(data).decode('ascii')
                                        for data in references]
        request = Request(self.config["url"], method="POST",
                          data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json", "x-api-key": self.config["key"]})
        try:
            with track_request() as observe:
                with urlopen(request, timeout=None) as response:
                    # Base64 adds ~1/3 overhead. Bound the JSON response too.
                    raw = response.read(MAX_BYTES * 2 + 1)
                if len(raw) > MAX_BYTES * 2:
                    raise ValueError("Response ảnh vượt giới hạn.")
                payload = json.loads(raw)
                observe(payload)
        except HTTPError as error:
            if references and error.code == 422:
                raise ValueError('/generate-image từ chối reference_images. Server cần hỗ trợ tối đa 5 PNG '
                                 'tham chiếu để ghép đủ đầu, thân, hai tay và chân; kiểm tra cấu hình server.') from error
            if error.code == 504:
                raise ValueError('Dịch vụ /generate-image trả HTTP 504 (timeout ở phía dịch vụ). '
                                 'Cần tăng hoặc bỏ giới hạn thời gian của dịch vụ này.') from error
            raise ValueError(f"/generate-image trả HTTP {error.code}; kiểm tra model, API key và server.") from error
        except (URLError, TimeoutError) as error:
            raise ValueError(f"Không kết nối được /generate-image: {error}. Chưa thể kiểm tra sinh ảnh thực tế.") from error
        try:
            if not isinstance(payload, dict):
                raise ValueError("/generate-image phải trả một JSON object.")
            if payload.get("success") is False:
                raise ValueError("/generate-image báo sinh ảnh thất bại.")
            data = base64.b64decode(payload["data"][0]["b64_json"], validate=True)
        except (KeyError, IndexError, TypeError, binascii.Error) as error:
            raise ValueError("/generate-image cần trả data[0].b64_json chứa PNG base64.") from error
        self.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            info = validate_png(data, transparent=transparent)
        except ValueError:
            # Keep the rejected response for diagnosis.
            (self.output_dir / f"{key}.rejected.png").write_bytes(data)
            raise
        path.write_bytes(data)
        character_metadata = payload['data'][0].get('character_metadata', payload.get('character_metadata'))
        extra = {'character_metadata': character_metadata} if isinstance(character_metadata, dict) else {}
        meta_path.write_text(json.dumps({"recipe": recipe, "sha256": hashlib.sha256(data).hexdigest(), **extra,
                                        "validation": info}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path, {**info, "request_key": key, 'resumed': False, **extra}
