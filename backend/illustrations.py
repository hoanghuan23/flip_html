"""Style-independent illustration cues and exact uploaded image overlays."""
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import io
import math
from PIL import Image, ImageOps, ImageDraw, ImageFont


MENTION = re.compile(r'@image_([1-9][0-9]*)\b')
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


def reference_data(output, references):
    data = {}
    for item in references:
        if item['kind'] != 'illustration':
            continue
        raw = (output / item['src']).read_bytes()
        mime = {'jpg': 'jpeg', 'png': 'png', 'webp': 'webp'}[item['src'].rsplit('.', 1)[-1]]
        data[item['number']] = 'data:image/' + mime + ';base64,' + base64.b64encode(raw).decode()
    return data


def still_with_illustration(data, phase, output, manifest):
    events = phase.get('illustration_events', [])
    if not events:
        return data
    moment = .55 * phase['duration']
    shown = None
    for event in events:
        if event['operation'] == 'hide':
            at = event.get('time', event.get('fraction', 0) * phase['duration'])
        else:
            at = event.get('time', phase['duration'] * phase['voiceover'].index(event['cue']) / len(phase['voiceover']))
        if at <= moment:
            shown = None if event['operation'] == 'hide' else event
    if not shown:
        return data
    item = next((r for r in manifest if r['number'] == shown['number']), None)
    if not item:
        raise ValueError(f'Ảnh @image_{shown["number"]} không còn trong preview.')
    with Image.open(io.BytesIO(data)) as base_source, Image.open(output / item['src']) as photo_source:
        base = base_source.convert('RGB')
        width, height = base.size
        card_width, photo_height = int(width * .29), int(height * .43)
        x, y = width - card_width - int(width * .03), int(height * .06)
        draw = ImageDraw.Draw(base)
        draw.rounded_rectangle((x-12, y-12, x+card_width+12, y+photo_height+78),
                               radius=18, fill='white', outline='#D71920', width=4)
        photo = ImageOps.fit(photo_source.convert('RGB'), (card_width, photo_height))
        base.paste(photo, (x, y))
        font = ImageFont.truetype('arial.ttf', 29) if __import__('os').name == 'nt' else ImageFont.truetype('DejaVuSans.ttf', 29)
        draw.text((x+4, y+photo_height+19), shown.get('caption', ''), fill='#222222', font=font)
        target = io.BytesIO()
        base.save(target, format='PNG')
        return target.getvalue()


def overlay_fragment(phase, references):
    """Pure time-seek overlay shared by SVG, 3D and map phase HTML."""
    events = phase.get('illustration_events', [])
    if not events:
        return ''
    used = {e['number'] for e in events if e['operation'] != 'hide'}
    images = {str(number): references[number] for number in used}
    payload = json.dumps({'events': events, 'images': images}, ensure_ascii=False).replace('<', '\\u003c')
    return ('<style id="illustration-style">#illustration-card{position:absolute;right:3%;top:7%;width:26%;'
            'padding:12px;background:#fff;border:3px solid #d71920;border-radius:20px;box-shadow:0 12px 25px #0004;'
            'z-index:40;display:none;font:700 clamp(14px,2vw,28px) system-ui;color:#202020}'
            '#illustration-card img{width:100%;aspect-ratio:4/3;object-fit:contain;border-radius:10px;display:block}'
            '#illustration-card.placed{padding:0;border:0;border-radius:0;box-shadow:none;background:transparent}'
            '#illustration-card.placed img{height:100%;aspect-ratio:auto;border-radius:0}'
            '#illustration-card.placed:has(span:not(:empty)) img{height:calc(100% - 48px)}'
            '#illustration-card span{display:block;padding:8px 3px 2px}</style>'
            '<div id="illustration-card"><img alt=""><span></span></div>'
            '<script type="application/json" id="illustration-data">' + payload + '</script>'
            '<script>(function(){const d=JSON.parse(document.getElementById("illustration-data").textContent),'
            'card=document.getElementById("illustration-card"),photo=card.querySelector("img"),label=card.querySelector("span");'
            'function draw(t){let current=null;for(const e of d.events){const at=e.time??0;if(at>t)break;'
            'if(e.operation==="hide")current=null;else current=e}'
            'card.removeAttribute("style");card.classList.toggle("placed",!!current?.bounds);'
            'card.style.display=current?"block":"none";if(current){if(current.bounds){const [x,y,w,h]=current.bounds;'
            'Object.assign(card.style,{left:x/1920*100+"%",top:y/1080*100+"%",width:w/1920*100+"%",height:h/1080*100+"%",right:"auto"})}'
            'photo.src=d.images[current.number];photo.alt="@image_"+current.number;'
            'label.textContent=current.caption||""}}'
            'const old=window.renderAt;window.renderAt=function(t){if(old)old(t);draw(t)};'
            'addEventListener("preview-seek",e=>draw(e.detail));'
            'addEventListener("message",e=>{if(e.source===parent&&e.data&&Number.isFinite(e.data.t))draw(e.data.t)});'
            'const ready=Object.values(d.images).map(src=>{const img=new Image();img.src=src;return img.decode()});'
            'window.previewReady=Promise.all([window.previewReady,...ready]);'
            'draw(0)})();</script>')
