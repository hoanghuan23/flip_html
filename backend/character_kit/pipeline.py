"""Reference images to complete character poses and motion frames.

This is deliberately independent of app routes, shared catalogs and renderers.
"""
import base64
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit

from PIL import Image, ImageDraw, ImageOps
from token_usage import step_usage

from . import prompts
from .file_lock import exclusive_lock
from .models import Identity

CANVAS = (768, 1024)
MARKER = 'character-kit-lab-v1'
REFERENCE_VIEWS = {'back': 'back view', 'left': 'left side view', 'right': 'right side view'}


def work_dir(output):
    output = Path(output)
    return output if '_internal' in output.parts else output / '_internal'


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
        'Alternate views are identity guidance, not a previous preset. '
        'Back/side references may naturally hide the face or far limbs; this is not an incomplete portrait.')


def fit_reference_attachments(prompt, references, bundle_path):
    """Keep every logical reference while respecting the API's five-file limit."""
    references = [Path(path) for path in references]
    if len(references) <= 5:
        return prompt, references
    tiles = []
    for index, path in enumerate(references[4:], 5):
        with Image.open(path) as source:
            tile = source.convert('RGBA')
        tile.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        tiles.append((index, tile))
    columns = math.ceil(math.sqrt(len(tiles)))
    rows = math.ceil(len(tiles) / columns)
    width = max(tile.width for _, tile in tiles)
    height = max(tile.height for _, tile in tiles) + 32
    bundle = Image.new('RGB', (columns * width, rows * height), '#f7f5fc')
    draw = ImageDraw.Draw(bundle)
    for position, (index, tile) in enumerate(tiles):
        x, y = position % columns * width, position // columns * height
        draw.text((x + 8, y + 8), f'Reference {index}', fill='black')
        bundle.paste(tile, (x, y + 32), tile)
    write_bytes(bundle_path, png_bytes(bundle))
    prompt += ('\nATTACHMENT LAYOUT OVERRIDE: Reference numbers in these instructions '
               'are logical reference labels. Attachments 1-4 are References 1-4. '
               'Attachment 5 is a labeled reference board containing References '
               + ', '.join(str(index) for index, _ in tiles)
               + ' in reading order. Use each labeled panel for its original reference role. '
               'The board is a transport layout, not a requested output layout; '
               'do not copy its labels, panels or background. No references were omitted.\n')
    return prompt, [*references[:4], Path(bundle_path)]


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


@contextmanager
def workspace(output, spec, resume):
    """Refuse arbitrary nonempty directories; serialize jobs writing the same kit."""
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(output / '.lock', 'Folder này đang có một tiến trình tạo kit.'):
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
        if not planner.configured():
            raise ValueError('Thiếu CODEX_API_URL, CODEX_API_TOKEN hoặc CODEX_MODEL trong .env.')
        self.planner = planner
        self.output = work_dir(output)
        self.resume = resume
        self.regenerate = set(regenerate)
        self.plan_cache = None
        # Attribute images to the active collector (master, chat or repair).
        self.images = ImageAssetGenerator(self.output / 'cache/images', resume=resume,
                                          usage_stage=None)

    def vision(self, label, prompt, references, schema):
        prompt = reference_view_prompt(prompt, references)
        prompt, references = fit_reference_attachments(
            prompt, references, self.output / 'prompts' / (label + '_references.png'))
        options = {}
        review = label in ('chat_review', 'chat_set_review')
        local = self.planner.codex_cli.enabled()
        if review and not local:
            endpoint = urlsplit(self.planner.API_URL)
            options['api_url'] = urlunsplit(endpoint._replace(
                path=endpoint.path.rstrip('/').rsplit('/', 1)[0] + '/review-image', fragment=''))
            options['reasoning_effort'] = os.getenv('CHARACTER_REVIEW_EFFORT', 'high').strip()
            if options['reasoning_effort'] not in ('low', 'medium', 'high'):
                raise ValueError('CHARACTER_REVIEW_EFFORT phải là low, medium hoặc high.')
        else:
            prompt += '\nSCHEMA:\n' + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        reference_data = [path.read_bytes() for path in references]
        recipe = {'version': prompts.VERSION, 'prompt': prompt,
                  'model': self.planner.MODEL, 'endpoint': options.get('api_url', self.planner.API_URL),
                  'references': [sha(data) for data in reference_data]}
        if local:
            recipe.update(self.planner.codex_cli.identity(), endpoint='codex-cli')
        if review and not local:
            recipe.update(effort=options['reasoning_effort'], schema=schema.model_json_schema())
        key = sha(json.dumps(recipe, sort_keys=True).encode())
        cached = self.output / 'cache/vision' / (key + '.json')
        if label == 'chat_plan' and self.plan_cache is not None:
            cached = self.plan_cache / (key + '.json')
        prompt_path = self.output / 'prompts' / (label + '.txt')
        write_bytes(prompt_path, prompt.encode())
        if self.resume and label not in self.regenerate and cached.exists():
            saved = json.loads(cached.read_text())
            if saved.get('recipe') == recipe:
                return schema.model_validate(saved['result']).model_dump()
        attachments = ['data:image/png;base64,' + base64.b64encode(data).decode('ascii')
                       for data in reference_data]
        from token_usage import request_details, request_metadata
        with step_usage(label, character_stage='character_review' if review else 'character_plan'), request_details(
                work_kind='character_review' if review else ('pose_plan' if label == 'chat_plan' else label),
                asset_id=request_metadata().get('asset_id', str(self.output))):
            try:
                response = self.planner.request_text(prompt, reference_images=attachments, **options)
            except HTTPError as error:
                if review and error.code == 404:
                    raise ValueError('Gateway AI cần endpoint /review-image để kiểm duyệt ảnh nhân vật.') from error
                raise
        write_bytes(self.output / 'responses' / (label + '.txt'), response.encode())
        result = schema.model_validate(self.planner.extract_json(response)).model_dump()
        write_json(cached, {'recipe': recipe, 'result': result})
        return result

    def image(self, label, prompt, references, canvas):
        prompt = reference_view_prompt(prompt, references)
        prompt, references = fit_reference_attachments(
            prompt, references, self.output / 'prompts' / (label + '_references.png'))
        write_bytes(self.output / 'prompts' / (label + '.txt'), prompt.encode())
        self.images.resume = self.resume and label not in self.regenerate
        reference_instructions = (
            'Follow the reference roles in the prompt and use the actual images in the image generation tool. '
            'Preserve character identity, facial structure, hair, proportions and drawing style. '
            'Apply the requested expression, including mouth, eyelids and eyebrows; '
            'the reference facial state is not a fixed identity trait. '
            'Apply explicit USER REQUEST clothing, accessory and prop changes; preserve all other '
            'appearance details from the selected previous pose when provided. Do not copy backgrounds.'
        ) if label.startswith('chat_') else None
        if reference_instructions and 'STATIC FOREGROUND COMPOSITE' in prompt:
            reference_instructions += prompts.STATIC_COMPOSITE_IDENTITY
        with step_usage(label, character_stage='character_images'):
            path, _ = self.images.generate(prompt, transparent=True, requested_size=list(canvas),
                                          reference_images=references, reference_instructions=reference_instructions)
        return Path(path).read_bytes()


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
    for index, (label, frame) in enumerate(items):
        x, y = (index % columns)*width, (index//columns)*height
        tile = background((width-8, height-35))
        thumb = frame.copy()
        thumb.thumbnail(tile.size, Image.Resampling.LANCZOS)
        tile.alpha_composite(thumb, ((tile.width-thumb.width)//2, (tile.height-thumb.height)//2))
        image.alpha_composite(tile, (x+4, y+28))
        draw.text((x+8, y+8), label, fill='black')
    return image


def run(source, output, *, character_id='demo', name='Nhân vật thử nghiệm', pack='smoke',
        stage='master', resume=False, skip_review=False, regenerate=(), service_factory=Service, emit=print,
        reference_views=None):
    """Prepare a complete reference character in two AI calls."""
    check_id(character_id)
    if stage not in ('master', 'all') or pack not in ('smoke', 'basic'):
        raise ValueError('Lựa chọn tạo nhân vật không hợp lệ.')
    if not name.strip() or len(name) > 80:
        raise ValueError('Tên nhân vật phải có 1–80 ký tự.')
    if set(regenerate) - {'identity', 'master'}:
        raise ValueError('Chỉ hỗ trợ tạo lại identity hoặc master.')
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
    from token_usage import collect_usage, operation_usage
    with (workspace(output, spec, resume) as root,
          collect_usage(root / '_internal', 'character_kit_lab', lambda **event: None, compact=True),
          operation_usage('master')):
        report = {'kind': MARKER, 'workflow': 'image', 'status': 'running', 'technical_passed': False,
                  'visual_review': None, 'identity': None,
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
