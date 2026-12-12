"""Reference images -> canonical pose; legacy compositing stays available for old presets.

This is deliberately independent of app routes, shared catalogs and renderers.
"""
import base64
from contextlib import contextmanager
import hashlib
import html
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageOps
from token_usage import step_usage

from . import prompts
from .part_storage import layer_path, work_dir
from .models import Identity, Landmarks, Review

CANVAS = (768, 1024)
SLOTS = ('arm_L', 'legs_pair', 'suit', 'arm_R', 'head')
STANDING_ORDER = ['legs_pair', 'suit', 'arm_L', 'arm_R', 'head']
ANCHORS = {'head': 'neck', 'suit': 'neck', 'arm_L': 'shoulder_L',
           'arm_R': 'shoulder_R', 'legs_pair': 'hip'}
MARKER = 'character-kit-lab-v1'
REFERENCE_VIEWS = {'back': 'back view', 'left': 'left side view', 'right': 'right side view'}


def source_references(root):
    root = Path(root)
    return [root / 'source.png', *(root / '_internal/references' / (view + '.png')
            for view in REFERENCE_VIEWS if (root / '_internal/references' / (view + '.png')).is_file())]


def reference_view_prompt(prompt, references):
    views = [f'Reference {index}: {REFERENCE_VIEWS[path.stem]}.'
             for index, reference in enumerate(references, 1)
             if (path := Path(reference)).parent.name == 'references' and path.stem in REFERENCE_VIEWS]
    if not views:
        return prompt
    primary = [f'Reference {index}: primary identity reference (use its actual view).'
               for index, path in enumerate(references, 1) if Path(path).name == 'source.png']
    return prompt + '\nMULTI-VIEW REFERENCES (these roles override generic reference numbers above):\n' + '\n'.join(primary + views) + (
        '\nThese are different views of the SAME character, not multiple characters. '
        'Use them to preserve identity and asymmetrical details. Preserve original '
        'clothing and props unless USER REQUEST explicitly changes them; a selected '
        'previous pose defines the current appearance for edits. '
        'Determine the original view from the primary identity reference. '
        'Keep the requested output view and pose; do not combine views into panels. '
        'Alternate views are identity guidance, not a previous preset or isolated head layer. '
        'Back/side references may naturally hide the face or far limbs; this is not an incomplete portrait.')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    from image_asset_generator import atomic_write
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode())


def write_bytes(path, value):
    from image_asset_generator import atomic_write
    atomic_write(path, value)


def png_bytes(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def load_source(path):
    path = Path(path)
    if path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError('Ảnh đầu vào tối đa 5 MB.')
    try:
        with Image.open(path) as source:
            if source.format not in ('PNG', 'JPEG', 'WEBP') or getattr(source, 'n_frames', 1) != 1:
                raise ValueError('Bản thử nghiệm nhận PNG, JPG, WEBP tĩnh; SVG chưa hỗ trợ.')
            if source.width * source.height > 32_000_000:
                raise ValueError('Ảnh đầu vào tối đa 32 triệu điểm ảnh.')
            source.load()
            image = ImageOps.exif_transpose(source).convert('RGBA')
            image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            if not image.getchannel('A').getbbox():
                raise ValueError('Ảnh đầu vào hoàn toàn trong suốt.')
            return png_bytes(image)
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Không đọc được ảnh đầu vào.') from error


def check_id(character_id):
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', character_id):
        raise ValueError('ID chỉ dùng chữ thường ASCII, số và dấu gạch ngang.')


def selected_presets(pack):
    if pack not in ('smoke', 'basic'):
        raise ValueError('Pack phải là smoke hoặc basic.')
    return ['front_happy'] if pack == 'smoke' else list(prompts.PRESETS)


def needed_parts(presets):
    needed = {'suit', 'legs'}
    for preset in presets:
        needed.update(prompts.PRESETS[preset][1:])
    # Generate happy head first so later heads can share its silhouette.
    return [key for key in prompts.PARTS if key in needed]


@contextmanager
def workspace(output, spec, resume):
    """Refuse arbitrary nonempty directories; serialize jobs writing the same kit."""
    import fcntl
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with (output / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Folder này đang có một tiến trình tạo kit.') from error
        marker = output / '_internal/experiment.json'
        if marker.exists():
            previous = json.loads(marker.read_text())
            if previous != spec:
                raise ValueError('Ảnh/tham số khác lần chạy trước. Hãy dùng folder output mới.')
            if not resume:
                raise ValueError('Folder đã có kết quả. Thêm --resume hoặc dùng output mới.')
        else:
            if any(path.name != '.lock' for path in output.iterdir()):
                raise ValueError('Output phải là folder trống hoặc kết quả của chính thí nghiệm này.')
            write_json(marker, spec)
            write_json(output / '_internal/storage_version.json', {'version': 2})
        yield output


class Service:
    """Adapter for the project's existing /generate and /generate-image services."""
    def __init__(self, output, resume=False, regenerate=()):
        import plant_kurzge as planner
        from image_asset_generator import ImageAssetGenerator
        if not planner.API_URL or not planner.API_KEY or not planner.MODEL:
            raise ValueError('Thiếu CODEX_API_URL, CODEX_API_TOKEN hoặc CODEX_MODEL trong .env.')
        self.planner = planner
        self.output = work_dir(output)
        self.resume = resume
        self.regenerate = set(regenerate)
        # Attribute images to the active collector (master, chat or repair).
        self.images = ImageAssetGenerator(self.output / 'cache/images', resume=resume,
                                          usage_stage=None)

    def vision(self, label, prompt, references, schema):
        prompt = reference_view_prompt(prompt, references)
        prompt += '\nSCHEMA:\n' + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        recipe = {'version': prompts.VERSION, 'prompt': prompt,
                  'model': self.planner.MODEL, 'endpoint': self.planner.API_URL,
                  'references': [sha(Path(path).read_bytes()) for path in references]}
        key = sha(json.dumps(recipe, sort_keys=True).encode())
        cached = self.output / 'cache/vision' / (key + '.json')
        prompt_path = self.output / 'prompts' / (label + '.txt')
        write_bytes(prompt_path, prompt.encode())
        if self.resume and label not in self.regenerate and cached.exists():
            saved = json.loads(cached.read_text())
            if saved.get('recipe') == recipe:
                return schema.model_validate(saved['result']).model_dump()
        attachments = ['data:image/png;base64,' + base64.b64encode(Path(path).read_bytes()).decode()
                       for path in references]
        with step_usage(label):
            response = self.planner.request_text(prompt, reference_images=attachments)
        write_bytes(self.output / 'responses' / (label + '.txt'), response.encode())
        result = schema.model_validate(self.planner.extract_json(response)).model_dump()
        write_json(cached, {'recipe': recipe, 'result': result})
        return result

    def image(self, label, prompt, references, canvas):
        # The image service accepts five references. Keep pose/part references
        # before filling the remaining slots with alternate source views.
        if len(references) > 5:
            primary = [path for path in references if Path(path).parent.name != 'references']
            alternate = [path for path in references if Path(path).parent.name == 'references']
            references = [*primary, *alternate[:max(0, 5 - len(primary))]]
        prompt = reference_view_prompt(prompt, references)
        write_bytes(self.output / 'prompts' / (label + '.txt'), prompt.encode())
        self.images.resume = self.resume and label not in self.regenerate
        reference_instructions = (
            'Follow the reference roles in the prompt and use the actual images in the image generation tool. '
            'Preserve character identity, face, hair, proportions and drawing style. '
            'Apply explicit USER REQUEST clothing, accessory and prop changes; preserve all other '
            'appearance details from the selected previous pose when provided. Do not copy backgrounds.'
        ) if label.startswith('chat_') else None
        with step_usage(label):
            path, _ = self.images.generate(prompt, transparent=True, requested_size=list(canvas),
                                          reference_images=references, reference_instructions=reference_instructions)
        return Path(path).read_bytes()


def extract_layer(raw, role, landmarks, canvas):
    from image_asset_generator import validate_png
    info = validate_png(raw, transparent=True, expected_size=canvas)
    with Image.open(io.BytesIO(raw)) as source:
        image = source.convert('RGBA')
    # Crop only truly transparent margins, retaining antialiasing and hidden overlap.
    bbox = image.getchannel('A').getbbox()
    x, y, right, bottom = bbox
    cropped = image.crop(bbox)
    anchor = landmarks[ANCHORS[role]]
    joint = [round(anchor[0] * (canvas[0] - 1), 2), round(anchor[1] * (canvas[1] - 1), 2)]
    z = SLOTS.index(role)
    alpha = image.getchannel('A')
    radius = 20
    region = alpha.crop((max(0, int(joint[0])-radius), max(0, int(joint[1])-radius),
                         min(canvas[0], int(joint[0])+radius+1), min(canvas[1], int(joint[1])+radius+1)))
    issues = []
    # A faint stray pixel near the joint is not a connected sleeve/attachment.
    occupied = sum(count for value, count in enumerate(region.histogram()) if value >= 128)
    if occupied < max(4, region.width * region.height * .04):
        issues.append({'severity': 'error', 'detail': 'Bộ phận không chạm vùng điểm gắn dự kiến.'})
    if x == 0 or y == 0 or right == canvas[0] or bottom == canvas[1]:
        issues.append({'severity': 'warning', 'detail': 'Hình chạm mép canvas; cần kiểm tra cắt cụt.'})
    return png_bytes(cropped), {
        'role': role, 'canvas_offset': [x, y], 'size': list(cropped.size),
        'anchor_canvas': joint, 'pivot': [round(joint[0]-x, 2), round(joint[1]-y, 2)],
        'z': z, 'full_canvas': list(canvas), 'visible_bbox': info['visible_bbox'],
        'checks': issues,
    }


def build_config(character_id, name, identity, presets):
    poses = {}
    for preset in presets:
        description, head, left, right = prompts.PRESETS[preset]
        parts = {'head': prompts.PARTS[head][1], 'suit': prompts.PARTS['suit'][1],
                 'arm_L': prompts.PARTS[left][1], 'arm_R': prompts.PARTS[right][1],
                 'legs_pair': prompts.PARTS['legs'][1]}
        poses[preset] = {'description': description, 'view': identity.get('view', 'front'), 'parts': parts,
                         'layer_order': list(STANDING_ORDER)}
    return {'version': 1, 'character': {'id': character_id, 'name': name,
                                     'description': identity['description'] + ' ' + identity['outfit']},
            'default_preset': 'front_happy', 'kits': {}, 'presets': poses}


def paint_order(preset):
    order = preset.get('layer_order', list(SLOTS))
    if (not isinstance(order, list) or len(order) != len(SLOTS)
            or not all(isinstance(slot, str) for slot in order) or set(order) != set(SLOTS)):
        raise ValueError('Thứ tự lớp phải chứa đủ năm bộ phận, không trùng lặp.')
    return order


def assemble(output, preset, layout):
    from .catalog import safe_file
    if preset.get('kind') == 'image':
        with Image.open(safe_file(output, preset['image'])) as source:
            return source.convert('RGBA')
    canvas = Image.new('RGBA', tuple(layout['canvas']))
    for slot in paint_order(preset):
        relative = preset['parts'][slot]
        part = layout['parts'][relative]
        with Image.open(safe_file(output, relative)) as layer:
            canvas.alpha_composite(layer.convert('RGBA'), tuple(part['canvas_offset']))
    return canvas


def background(size):
    image = Image.new('RGBA', size, '#f7f5fc')
    draw = ImageDraw.Draw(image)
    for y in range(0, size[1], 16):
        for x in range(0, size[0], 16):
            if (x//16+y//16) % 2:
                draw.rectangle((x, y, x+15, y+15), fill='#e8e4f0')
    return image


def sheet(items, columns=3):
    width, height = 240, 350
    image = Image.new('RGBA', (columns*width, ((len(items)+columns-1)//columns)*height), 'white')
    draw = ImageDraw.Draw(image)
    for index, (label, layer) in enumerate(items):
        x, y = (index % columns)*width, (index//columns)*height
        tile = background((width-8, height-35))
        thumb = layer.copy()
        thumb.thumbnail(tile.size, Image.Resampling.LANCZOS)
        tile.alpha_composite(thumb, ((tile.width-thumb.width)//2, (tile.height-thumb.height)//2))
        image.alpha_composite(tile, (x+4, y+28))
        draw.text((x+8, y+8), label, fill='black')
    return image


def gallery(output, name, config, part_keys, status):
    from .catalog import custom_results
    def card(label, path):
        return (f'<figure><div class="art"><img src="{html.escape(path, quote=True)}" '
                f'alt="{html.escape(label, quote=True)}"></div><figcaption>{html.escape(label)}</figcaption></figure>')
    before = card('Ảnh gốc', 'source.png') + card('Dáng chuẩn AI tạo', 'master.png')
    names = {result['presetId']: result['name'] for result in custom_results(output)}
    poses = ''.join(card(names.get(key, key), f'previews/{key}.png') for key in config['presets'])
    layout = json.loads((output / 'layout.json').read_text())
    active = {relative for preset in config['presets'].values() for relative in preset['parts'].values()}
    parts = ''.join(card(part.get('part_key') or part['role'], part['source_layer'])
                    for relative, part in layout['parts'].items() if relative in active)
    page = f'''<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(name)} · Character kit lab</title>
<style>body{{font:16px system-ui;background:#faf9fd;color:#242033;margin:32px auto;max-width:1200px;padding:0 16px}}
h1{{font-size:28px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}}
figure{{margin:0;border:1px solid #ded8ed;border-radius:12px;overflow:hidden;background:white}}
.art{{height:310px;background-color:#fff;background-image:conic-gradient(#ece8f3 25%,transparent 0 50%,#ece8f3 0 75%,transparent 0);background-size:24px 24px;display:flex;justify-content:center}}
img{{max-width:100%;height:100%;object-fit:contain}}figcaption{{padding:12px;overflow-wrap:anywhere}}a{{color:#6b42cd}}</style>
<h1>{html.escape(name)} · Bộ kit thử nghiệm</h1>
<p>Trạng thái: <strong>{html.escape(status)}</strong>. Xem ảnh ráp để đánh giá điểm nối, tỷ lệ, nhận diện và quần áo.</p>
<p><a href="report.json">Báo cáo kiểm tra</a> · <a href="character_presets.json">Preset JSON</a> · <a href="layout.json">Thông số ráp</a></p>
<h2>Đối chiếu nguồn</h2><div class="grid">{before}</div>
<h2>Ráp từ đúng các bộ phận đã xuất</h2><div class="grid">{poses}</div>
<h2>Lớp PNG trên canvas gốc</h2><div class="grid">{parts}</div>
<p>Đây là kiểm chứng ảnh tĩnh. Config chưa được cài vào ứng dụng hay kiểm chứng chuyển động.</p></html>'''
    write_bytes(output / 'index.html', page.encode())


def run(source, output, *, character_id='demo', name='Nhân vật thử nghiệm', pack='smoke',
        stage='master', resume=False, skip_review=False, regenerate=(), service_factory=Service, emit=print,
        reference_views=None):
    """Prepare a reference character in two AI calls; never generate isolated parts."""
    check_id(character_id)
    if stage not in ('master', 'all') or pack not in ('smoke', 'basic'):
        raise ValueError('Lựa chọn tạo nhân vật không hợp lệ.')
    if not name.strip() or len(name) > 80:
        raise ValueError('Tên nhân vật phải có 1–80 ký tự.')
    if set(regenerate) - {'identity', 'master'}:
        raise ValueError('Chỉ hỗ trợ tạo lại identity hoặc master; luồng mới không tách bộ phận.')
    if regenerate and not resume:
        raise ValueError('--regenerate cần đi cùng --resume.')
    source_data = load_source(source)
    reference_views = reference_views or {}
    if set(reference_views) - REFERENCE_VIEWS.keys():
        raise ValueError('Góc nhìn tham chiếu phải là back, left hoặc right.')
    reference_data = {view: load_source(reference_views[view]) for view in REFERENCE_VIEWS if view in reference_views}
    # Retain the marker schema so old jobs can resume with their original references.
    spec = {'kind': MARKER, 'version': prompts.VERSION, 'source_sha256': sha(source_data),
            'character_id': character_id, 'name': name, 'pack': pack, 'canvas': list(CANVAS)}
    if reference_data:
        spec['reference_views_sha256'] = {view: sha(data) for view, data in reference_data.items()}
    from .part_storage import migrate_kit
    migrate_kit(output)
    from token_usage import collect_usage, operation_usage
    with (workspace(output, spec, resume) as root,
          collect_usage(root / '_internal', 'character_kit_lab', lambda **event: None, compact=True),
          operation_usage('master')):
        report = {'kind': MARKER, 'workflow': 'image', 'status': 'running', 'technical_passed': False,
                  'visual_review': None, 'identity': None, 'parts': {},
                  'limitations': ['Ảnh tạo bằng AI cần được kiểm tra nhận diện và trang phục bằng mắt.']}
        write_json(root / 'report.json', report)
        try:
            service = service_factory(root, resume=resume, regenerate=regenerate)
            write_bytes(root / 'source.png', source_data)
            for view, data in reference_data.items():
                write_bytes(root / '_internal/references' / (view + '.png'), data)
            references = source_references(root)
            emit('1. Phân tích ảnh gốc…')
            identity = service.vision('identity', prompts.IDENTITY, references, Identity)
            write_json(root / '_internal/identity.json', identity)
            report['identity'] = identity
            if not identity['supported']:
                report['status'] = 'unsupported'
            else:
                emit('2. Tạo dáng chuẩn để làm tham chiếu…')
                prompt = prompts.MASTER + '\nIDENTITY:\n' + json.dumps(identity, ensure_ascii=False)
                raw = service.image('master', prompt, references, CANVAS)
                from image_asset_generator import validate_png
                validate_png(raw, transparent=True, expected_size=CANVAS)
                write_bytes(root / 'master.png', raw)
                report.update(status='master_ready', technical_passed=True)
            write_json(root / 'report.json', report)
            return report
        except Exception as error:
            report.update(status='failed', error=f'{type(error).__name__}: {error}')
            write_json(root / 'report.json', report)
            raise
