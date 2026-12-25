"""Style-independent illustration cues and exact uploaded image overlays."""
import hashlib
import json
from pathlib import Path
import re
import io
import math
from PIL import Image, ImageOps
from script_analysis import ILLUSTRATION_MENTION as MENTION


INTRO = re.compile(r'(?:khi\s+(?:nói|nhắc(?:\s+đến)?)\s+)([^,;.]+)', re.I)
QUOTED_INTRO = re.compile(
    r'(?:khi\s+(?:nói|nhắc|đọc)(?:\s+đến)?|đến|từ)\s+[“"]([^”"]+)[”"]', re.I)
DISPLAY = re.compile(r'(?:hiện|hiển thị|mở|đưa lên|thay bằng|chuyển sang).{0,32}(?:ảnh minh họa|thẻ|ảnh|@image_)', re.I)
APPEAR = re.compile(r'\b(?:xuất hiện|hiện|hiển thị)\b', re.I)
HIDE = re.compile(r'\b(?:thu|ẩn|đóng)\s+(?:ảnh|thẻ)\b', re.I)
BACKGROUND = re.compile(
    r'@image_([1-9][0-9]*)\b\s+(?:được\s+)?(?:(?:dùng|sử dụng)\s+)?'
    r'làm\s+(?:ảnh\s+)?nền\b', re.I)


def background_id(number):
    return f'UPLOADED_BACKGROUND_{number}'


def phase_backgrounds(script, phase):
    """Uploaded backgrounds belong only to the phase that explicitly selects them."""
    from whiteboard import active
    if active(phase):
        return {phase['stage']['background']} & {a['id'] for a in script['assets'] if a['category'] == 'background'}
    number = phase.get('background_image')
    return {asset['id'] for asset in script['assets'] if asset['category'] == 'background'
            and (asset.get('illustration_number') == number if number is not None
                 else 'illustration_number' not in asset)}


def _attach_background(script, phase, visual, available):
    matches = list(BACKGROUND.finditer(visual))
    numbers = {int(match[1]) for match in matches}
    if len(numbers) > 1:
        raise ValueError(f'Phase {phase["name"]}: chỉ chọn một ảnh dùng làm nền cho mỗi phase.')
    if numbers:
        number = numbers.pop()
        if number not in available:
            raise ValueError(f'@image_{number} chưa có trong Ảnh minh họa.')
        aid = background_id(number)
        existing = next((asset for asset in script['assets'] if asset['id'] == aid), None)
        if existing is None:
            script['assets'].append({
                'id': aid, 'name': f'Ảnh nền @image_{number}', 'category': 'background',
                'description': 'Ảnh nền tải lên, giữ nguyên nội dung và tỷ lệ, không cắt ảnh; '
                               'hiện suốt phase phía sau nhân vật.',
                'illustration_number': number,
            })
        elif existing.get('illustration_number') != number:
            raise ValueError(f'ID ảnh nền bị trùng: {aid}.')
        phase['background_image'] = number
        # Uploads are attached after planning and have no model-authored layer.
        layers = phase.get('scene_design', {}).get('layers')
        if layers and not any(aid in layer['asset_ids'] for layer in layers):
            layers.insert(0, {'id': aid, 'asset_ids': [aid], 'render_mode': 'png',
                              'description': 'Ảnh nền tải lên, giữ nguyên nội dung và tỷ lệ.'})
    return {match.start() for match in matches}


def uploaded_background(output, number):
    """Load the job's immutable upload as PNG without generating or resizing it."""
    from image_asset_generator import atomic_write, validate_png
    output = Path(output)
    manifest_path = output / 'references.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else []
    item = next((item for item in manifest
                 if item['number'] == number and item['kind'] == 'illustration'), None)
    if item is None:
        raise ValueError(f'@image_{number} chưa có trong Ảnh minh họa.')
    relative = Path(item['src'])
    source = (output / relative).resolve()
    if relative.is_absolute() or not source.is_relative_to((output / 'assets/illustrations').resolve()):
        raise ValueError('Đường dẫn ảnh nền không hợp lệ.')
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != item['sha256']:
        raise ValueError(f'Ảnh nền @image_{number} đã thay đổi. Hãy tạo lại đồ họa.')
    with Image.open(io.BytesIO(raw)) as original:
        # Apply EXIF orientation for JPEGs. Keep all pixels and the original aspect ratio.
        image = ImageOps.exif_transpose(original).convert('RGBA')
        stream = io.BytesIO()
        image.save(stream, format='PNG')
    data = stream.getvalue()
    info = validate_png(data)
    target = output / 'assets/illustrations' / f'background_{number}.png'
    atomic_write(target, data)
    return target, {**info, 'resumed': True, 'source_sha256': item['sha256']}


def _spoken_cue(label, speech):
    words = label.strip().split()
    for end in range(len(words), 0, -1):
        candidate = ' '.join(words[:end])
        match = re.search(re.escape(candidate), speech, re.I)
        if match:
            return match[0]
    return None


def attach_events(script, sources, references, *, content=''):
    """Resolve visual commands from detailed text; never put tokens in speech."""
    available = {item['number']: item for item in references if item['kind'] == 'illustration'}
    if not sources:
        # A general brief without phase headings applies its explicit background to all phases.
        for phase in script['phases']:
            _attach_background(script, phase, content, available)
        return
    for phase, source in zip(script['phases'], sources):
        visual = source['animation']
        speech = phase.get('voiceover', '')
        events = []
        background_mentions = _attach_background(script, phase, visual, available)
        for mention in MENTION.finditer(visual):
            number = int(mention[1])
            if number not in available:
                raise ValueError(f'@image_{number} chưa có trong Ảnh minh họa.')
            if mention.start() in background_mentions:
                continue
            clause_start = max(visual.rfind(';', 0, mention.start()), visual.rfind('.', 0, mention.start()),
                               visual.rfind('。', 0, mention.start()), visual.rfind('\n', 0, mention.start())) + 1
            before = visual[clause_start:mention.start()]
            after = re.split(r'[;.。\n]', visual[mention.end():], maxsplit=1)[0]
            if (not DISPLAY.search(before + visual[mention.start():mention.end()])
                    and not DISPLAY.search(after) and not APPEAR.search(after)
                    and not re.search(r'\bthay\b.*\bbằng\s+ảnh\s*$', before, re.I)):
                continue
            # A cue can precede the image by a sentence ("Đến …, xóa … . Ảnh …").
            # Keep it within this source instruction, never inherit another scene's cue.
            instruction_start = visual.rfind('\n', 0, mention.start()) + 1
            cues = list(QUOTED_INTRO.finditer(visual[instruction_start:mention.start()]))
            if not cues:
                cues = list(QUOTED_INTRO.finditer(after))
            if not cues:
                cues = list(INTRO.finditer(before)) or list(INTRO.finditer(after))
            cue = _spoken_cue(cues[-1][1], speech) if cues else None
            if not cue:
                raise ValueError(f'Không tìm được cụm lời đọc cho @image_{number} trong phase {phase["name"]}.')
            if len(re.findall(re.escape(cue), speech, re.I)) != 1:
                raise ValueError(f'Cụm lời đọc {cue!r} không duy nhất trong phase {phase["name"]}.')
            position = re.search(r'\b(?:ở\s+)?(?:nửa|bên)\s+(trái|phải)\b', after, re.I)
            caption = re.search(r'(?:chú thích|ghi|có nhãn)\s+[“"]([^”"]+)[”"]', after, re.I)
            default_caption = '' if position else cues[-1][1].strip()
            event = {'operation': 'show' if not events else 'replace', 'number': number,
                     'cue': cue, 'caption': caption[1] if caption else default_caption}
            if position:
                event['bounds'] = [130 if position[1].lower() == 'trái' else 1010, 160, 780, 620]
            events.append(event)
        if HIDE.search(visual):
            events.append({'operation': 'hide', 'fraction': 0.0 if HIDE.search(visual).start() < 30 else .96})
        phase['illustration_events'] = events


def validate_events(script, references):
    available = {r['number'] for r in references if r['kind'] == 'illustration'}
    for index, phase in enumerate(script['phases'], 1):
        number = phase.get('background_image')
        if number is not None:
            if type(number) is not int or number not in available or phase_backgrounds(script, phase) != {background_id(number)}:
                raise ValueError(f'Phase {index}: ảnh nền không hợp lệ hoặc chưa có trong Ảnh minh họa.')
            if any(action['target'] == background_id(number) for action in phase['actions']):
                raise ValueError(f'Phase {index}: ảnh nền tải lên là nền tĩnh, không đặt action cho ảnh nền.')
        for event in phase.get('illustration_events', []):
            op = event.get('operation')
            if op not in ('show', 'replace', 'hide'):
                raise ValueError(f'Phase {index}: thao tác ảnh không hợp lệ.')
            if op == 'hide':
                continue
            number, cue = event.get('number'), event.get('cue')
            if number not in available or not isinstance(cue, str) or cue not in phase.get('voiceover', ''):
                raise ValueError(f'Phase {index}: ảnh hoặc mốc lời đọc không hợp lệ.')
            bounds = event.get('bounds')
            if bounds is not None and (not isinstance(bounds, list) or len(bounds) != 4
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in bounds)
                    or not 0 <= bounds[0] < bounds[0] + bounds[2] <= 1920
                    or not 0 <= bounds[1] < bounds[1] + bounds[3] <= 1080):
                raise ValueError(f'Phase {index}: vị trí ảnh minh họa không hợp lệ.')
