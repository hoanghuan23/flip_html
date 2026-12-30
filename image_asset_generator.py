"""Validated image assets, local resizing and exact legacy-cache reuse."""

import hashlib
import io
import json
import os
import time
import tempfile
from threading import Lock
from pathlib import Path

from token_usage import image_generation_usage, usage_stage

from PIL import Image, ImageOps

from backend import codex_cli


class _ImageConfig:
    codex_cli = codex_cli


config = _ImageConfig()

MAX_BYTES = 20 * 1024 * 1024


class ImageServiceError(ValueError):
    """Transport/service failure, not evidence that the painted part is wrong."""
    def __init__(self, message, *, status=None, transient=False, retry_after=0):
        super().__init__(message)
        self.status, self.transient = status, transient
        self.retry_after = retry_after


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
    try:
        # On Windows, a concurrent preview request can briefly hold the target
        # open without sharing deletion. Keep the temporary file until it closes.
        deadline = time.monotonic() + 1
        while True:
            try:
                temporary.replace(path)
                break
            except PermissionError as error:
                if getattr(error, 'winerror', None) not in (5, 32) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def normalize_png(data, size, *, transparent):
    """Resize locally, preserving a sprite's alpha and full silhouette. Never remove backgrounds."""
    info = validate_png(data, transparent=transparent)
    if info['size'] == list(size):
        return data
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert('RGBA' if transparent else 'RGB')
        image = (ImageOps.pad(image, tuple(size), method=Image.Resampling.LANCZOS, color=(0, 0, 0, 0))
                 if transparent else image.resize(tuple(size), Image.Resampling.LANCZOS))
        stream = io.BytesIO()
        image.save(stream, format='PNG')
    result = stream.getvalue()
    validate_png(result, transparent=transparent, expected_size=size)
    return result


def image_config():
    if not config.codex_cli.enabled():
        raise ValueError('Cần VIDEO_AI_BACKEND=codex-cli và đăng nhập Codex CLI.')
    return {'url': 'codex-cli', **config.codex_cli.identity(), 'quality': os.getenv('IMAGE_QUALITY', 'medium')}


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
    def __init__(self, output_dir, configuration=None, *, resume=False, usage_stage='images',
                 request_scope=None, shared_cache_dir=None):
        self.output_dir = Path(output_dir)
        self.shared_cache_dir = Path(shared_cache_dir) if shared_cache_dir else None
        self.config = configuration if configuration is not None else image_config()
        self.resume = resume
        self.usage_stage = usage_stage
        self.request_scope = request_scope
        self._request_locks = {}
        self.stats = {'requests': 0, 'cache_hits': 0, 'generated': 0}

    def generate(self, prompt, *, transparent, requested_size, reference_images=None, legacy_prompts=(),
                 reference_instructions=None):
        self.stats['requests'] += 1
        if (len(requested_size) != 2 or any(type(n) is not int or not 1 <= n <= 8192 for n in requested_size)):
            raise ValueError('Kích thước ảnh phải gồm hai số nguyên trong khoảng 1..8192.')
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
            full_prompt += '\nATTACHED REFERENCES: ' + (reference_instructions or
                           ('Follow the reference roles described in the prompt. '
                            'References may be character parts, completed characters or approved storyboard artwork. '
                            'Use these actual images in the image generation tool; preserve the original '
                            'face, hair silhouette, proportions and default outfit. Do not copy their backgrounds.'))
        recipe = {"version": 2 if references else 1, "endpoint": self.config["url"], "model": self.config["model"],
                  "prompt": full_prompt, "transparent": transparent, "requested_size": list(requested_size)}
        if self.config.get('backend') == 'codex-cli':
            recipe['effort'] = self.config['effort']
        if references:
            recipe['reference_sha256'] = [hashlib.sha256(data).hexdigest() for data in references]
        key = hashlib.sha256(json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        # Different layer IDs can describe the same pixels. Check the cache again
        # after the first writer has finished both the PNG and its metadata.
        with self._request_locks.setdefault(key, Lock()):
            return self._load_or_generate(key, recipe, references, prompt, legacy_prompts)

    def _load_or_generate(self, key, recipe, references, prompt, legacy_prompts):
        full_prompt = recipe['prompt']
        transparent = recipe['transparent']
        requested_size = recipe['requested_size']
        path = self.output_dir / f"{key}.png"
        candidates = [(path, recipe)]
        if self.shared_cache_dir is not None and self.shared_cache_dir.resolve() != self.output_dir.resolve():
            candidates.append((self.shared_cache_dir / path.name, recipe))
        for old_prompt in legacy_prompts:
            old_recipe = {**recipe, 'prompt': old_prompt + full_prompt[len(prompt):]}
            old_key = hashlib.sha256(json.dumps(old_recipe, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            candidates.append((self.output_dir / f'{old_key}.png', old_recipe))
        for candidate, expected in candidates if self.resume else []:
            try:
                metadata = json.loads(candidate.with_suffix('.json').read_text(encoding='utf-8'))
                data = candidate.read_bytes()
                if (isinstance(metadata, dict) and metadata.get('recipe') == expected
                        and metadata.get('sha256') == hashlib.sha256(data).hexdigest()):
                    info = validate_png(data, transparent=transparent)
                    if candidate.parent.resolve() != self.output_dir.resolve():
                        self.output_dir.mkdir(parents=True, exist_ok=True)
                        atomic_write(path, data)
                        atomic_write(path.with_suffix('.json'), candidate.with_suffix('.json').read_bytes())
                        candidate = path
                    self.stats['cache_hits'] += 1
                    return candidate, {**info, 'request_key': candidate.stem, 'resumed': True, 'shared': True}
            except (OSError, ValueError):
                pass
        from token_usage import request_details, request_metadata
        with usage_stage(self.usage_stage), request_details(
                unit_id='image:' + key, asset_id=request_metadata().get('asset_id', key), asset_key=key):
            started = time.monotonic()
            try:
                with image_generation_usage():
                    data = config.codex_cli.request(full_prompt, references=references, image=True,
                                                    transparent=transparent, size=requested_size)
                    return self.save_image(path, data, recipe, {}, key, started)
            except config.codex_cli.CodexError:
                raise
            except ValueError as error:
                from token_usage import retry_usage
                repair = full_prompt + ('\nThe previous output failed PNG validation: ' + str(error)
                                         + '\nRepair this output and inspect it before completing the request.')
                with retry_usage(), image_generation_usage():
                    data = config.codex_cli.request(repair, references=references, image=True,
                                                    transparent=transparent, size=requested_size)
                    return self.save_image(path, data, recipe, {}, key, started)

    def save_image(self, path, original, recipe, payload, key, started):
        size = recipe['requested_size']
        transparent = recipe['transparent']
        try:
            data = normalize_png(original, size, transparent=transparent)
            info = validate_png(data, transparent=transparent, expected_size=size)
        except ValueError:
            atomic_write(path.with_suffix('.rejected.png'), original)
            raise
        # Keep a source only when local resizing actually changes the response.
        source_path = path.with_suffix('.source.png')
        if original != data:
            atomic_write(source_path, original)
        else:
            source_path.unlink(missing_ok=True)
        atomic_write(path, data)
        atomic_write(path.with_suffix('.json'), (json.dumps({"recipe": recipe, "sha256": hashlib.sha256(data).hexdigest(),
                    "validation": info, 'usage': payload.get('usage'), 'metrics': payload.get('metrics'),
                    'elapsed_seconds': round(time.monotonic() - started, 3)},
                    ensure_ascii=False, indent=2) + "\n").encode('utf-8'))
        self.stats['generated'] += 1
        if self.shared_cache_dir is not None and self.shared_cache_dir.resolve() != self.output_dir.resolve():
            shared = self.shared_cache_dir / path.name
            try:
                atomic_write(shared, data)
                atomic_write(shared.with_suffix('.json'), path.with_suffix('.json').read_bytes())
            except OSError:
                # A read-only or sandboxed shared cache must never make a
                # render fail. The render-local cache remains authoritative.
                pass
        return path, {**info, "request_key": key, 'resumed': False}
