"""Style and render-engine inputs shared by CLI and generation prompts."""
import json
from pathlib import Path
import re
import hashlib

STYLES_ROOT = Path(__file__).resolve().parent / 'skills' / 'styles'
ENGINES_ROOT = Path(__file__).resolve().parent / 'skills' / 'render-engine'
TEMPLATES_ROOT = Path(__file__).resolve().parent / 'skills' / 'templates'


def code_only_style(style_id):
    if isinstance(style_id, dict) and 'asset_mode' in style_id:
        return style_id['asset_mode'] == 'code'
    if isinstance(style_id, dict):
        style_id = style_id.get('id')
    from backend.models import load_style_config
    return any(row['id'] == style_id and row.get('asset_mode') == 'code'
               for row in load_style_config()['styles'])


def render_engine_for_style(style_id):
    if not style_id:
        return style_id
    from backend.models import load_style_config
    entry = next((row for row in load_style_config()['styles'] if row['id'] == style_id), {})
    return entry.get('render_engine', 'motion-canvas') if entry else style_id


def script_planning_rules(style_id):
    context = style_id if isinstance(style_id, dict) else None
    if (context or {}).get('render_engine') == 'motion-canvas' or (context is None and render_engine_for_style(style_id) == 'motion-canvas'):
        from motion_canvas_motion import SCRIPT_RULES, CODE_ONLY_SCRIPT_RULES
        from motion_policy import MOTION_RULES
        context = context or load_render_style(style_id)
        rules = CODE_ONLY_SCRIPT_RULES if code_only_style(context) else SCRIPT_RULES
        return rules + context.get('planning_rules', '') + MOTION_RULES
    return ''


def load_render_style(style_id):
    from backend.models import STYLE_LOCK
    with STYLE_LOCK:
        return _load_render_style(style_id)


def _load_render_style(style_id):
    from backend.models import load_style_config
    config = load_style_config()
    entry = next((row for row in config['styles'] if row['id'] == style_id), None)
    if entry is None:
        raise ValueError(f'Phong cách {style_id!r} chưa được đăng ký.')
    root = STYLES_ROOT.parent.parent.resolve()
    def read_source(field):
        path = (root / entry[field]).resolve()
        if not any(path.is_relative_to(folder.resolve()) for folder in (STYLES_ROOT, ENGINES_ROOT)):
            raise ValueError('Đường dẫn nằm ngoài skills/styles và skills/render-engine.')
        return path.read_text(encoding='utf-8')
    try:
        skill = read_source('skill_path')
        preset = json.loads(read_source('style_path'))
    except (OSError, KeyError, ValueError) as error:
        raise ValueError(f'Không đọc được cấu hình phong cách {style_id}.') from error
    if not skill.strip() or not isinstance(preset, dict) or preset.get('id') != style_id:
        raise ValueError(f'Cấu hình phong cách {style_id} không hợp lệ.')
    context = {'id': style_id, 'skill': skill, 'preset': preset,
               'asset_mode': entry.get('asset_mode', 'mixed'), 'style_revision': entry.get('revision', 1)}
    if context['asset_mode'] != 'code' and entry.get('preview_path'):
        preview = (root / entry['preview_path']).resolve()
        if not preview.is_relative_to(STYLES_ROOT.resolve()):
            raise ValueError('Ảnh mẫu nằm ngoài skills/styles.')
        if preview.is_file():
            context['style_reference'] = {'file': preview.relative_to(root).as_posix(),
                                          'sha256': hashlib.sha256(preview.read_bytes()).hexdigest()}
    if entry.get('render_engine', 'motion-canvas') == 'motion-canvas':
        from motion_canvas_motion import runtime_fingerprint
        context['render_engine'] = 'motion-canvas'
        context['runtime_revision'] = runtime_fingerprint()
        context['engine_skill'] = (ENGINES_ROOT / 'motion-canvas/SKILL.md').read_text(encoding='utf-8')
        context['references'] = {'contract.md': (ENGINES_ROOT / 'motion-canvas/references/contract.md').read_text(encoding='utf-8')}
    if style_id == 'data-visualization':
        context['references']['charts.md'] = (STYLES_ROOT / style_id / 'references/charts.md').read_text(encoding='utf-8')
        context['planning_rules'] = (STYLES_ROOT / style_id / 'references/planning.md').read_text(encoding='utf-8')
    if style_id == 'art-svg':
        context['references'].update({
            name: (STYLES_ROOT / style_id / 'references' / name).read_text(encoding='utf-8')
            for name in ('matching.md', 'style.md', 'figures.md', 'scenes.md', 'verify.md')})
        context['planning_rules'] = (STYLES_ROOT / style_id / 'references/planning.md').read_text(encoding='utf-8')
    return context


def load_render_context(style_id, category_id=None):
    from backend.models import load_style_config
    config = load_style_config()
    category_id = category_id or config['default_category']
    category = next((row for row in config['categories'] if row['id'] == category_id), None)
    if category is None or style_id not in category['allowed_styles']:
        raise ValueError('Phong cách không được phép trong nhóm chủ đề đã chọn.')
    context = load_render_style(style_id)
    if context['preset'].get('character_policy', {}).get('use_template_references'):
        from character_assets import catalog_snapshot
        context['character_library'] = catalog_snapshot()
    return context


def style_prompt(context):
    return ('SELECTED ILLUSTRATION STYLE: ' + context['id'] + '\n'
            + context['skill'] + '\nSTYLE PRESET:\n'
            + json.dumps(context['preset'], ensure_ascii=False)
            + '\nPRIORITY: Follow the selected style and actual character reference images. '
              'Preserve the supplied identity, proportions, costume and facial expression; '
              'change only what the script explicitly requests. The script controls subjects, '
              'camera, actions and timing. Never introduce the template character into a scene '
              'that does not request him. Do not copy unrelated examples from the skill.\n')


def image_style_prompt(context=None):
    """Only visual instructions; animation workflows and skill prose cost no image tokens."""
    context = context if context is not None else load_render_style('character-cartoon')
    preset = context.get('preset', {})
    fields = ('visual', 'palette', 'character_policy', 'prompt')
    visual = {key: preset[key] for key in fields if key in preset}
    # Custom styles without a structured preset retain their supplied instructions.
    return ('ILLUSTRATION SKILL: ' + context.get('id', 'custom') + '\n'
            + (json.dumps(visual, ensure_ascii=False, separators=(',', ':'))
               if visual else context.get('skill', '')))


def animation_style_prompt(context=None):
    """Style for composing existing sprites, without image-generation workflows."""
    context = context if context is not None else load_render_style('character-cartoon')
    preset = context.get('preset', {})
    fields = ('visual', 'palette', 'composition', 'character_policy', 'prompt')
    settings = {key: preset[key] for key in fields if key in preset}
    name = preset.get('name', context['id'])
    adaptation = re.search(r'(?ms)^## (?:HTML|Motion Canvas) animation adaptation\s*\n(.*?)(?=^## |\Z)',
                           context.get('skill', ''))
    return (f'SELECTED ILLUSTRATION STYLE: {name} Style ({context["id"]})\n'
            + (json.dumps(settings, ensure_ascii=False, separators=(',', ':'))
               if settings else context.get('skill', ''))
            + ('\n' + adaptation.group(1).strip() if settings and adaptation else '')
            + '\nPreserve supplied sprite identity, proportions and colors. '
              'The phase controls subjects, camera, actions and timing.\n')


def caption_colors(context):
    preset = context.get('preset', {})
    valid = lambda color: isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color)
    background = preset.get('background', '#ffffff')
    if not valid(background):
        background = '#ffffff'

    def luminance(color):
        values = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
        return sum(v * w for v, w in zip(linear, (.2126, .7152, .0722)))

    def contrast(color):
        low, high = sorted((luminance(color), luminance(background)))
        return (high + .05) / (low + .05)

    colors = [c.get('hex') for c in preset.get('palette', []) if isinstance(c, dict) and valid(c.get('hex'))]
    ink = max(colors, key=contrast) if colors else '#111111'
    if contrast(ink) < 4.5:
        ink = max(('#111111', '#ffffff'), key=contrast)
    return background, ink
