"""Style and render-engine inputs shared by CLI and generation prompts."""
import json
from pathlib import Path
import hashlib

STYLES_ROOT = Path(__file__).resolve().parent / 'skills' / 'styles'
ENGINES_ROOT = Path(__file__).resolve().parent / 'skills' / 'render-engine'
LEARNABLE_2D_STYLES = frozenset(('character-cartoon', 'art-svg', 'data-visualization'))


def code_only_script(script):
    """Image support follows the screenplay's assets, never the visual style."""
    return (all(asset.get('render_mode') == 'code' and asset.get('illustration_number') is None
                for asset in script['assets'])
            and not any(phase.get('illustration_events') or phase.get('background_image')
                        for phase in script['phases']))


def render_engine_for_style(style_id):
    if not style_id:
        return style_id
    from backend.models import load_style_config
    entry = next((row for row in load_style_config()['styles'] if row['id'] == style_id), {})
    return entry.get('render_engine', 'motion-canvas') if entry else style_id


def script_planning_rules(style_id):
    context = style_id if isinstance(style_id, dict) else None
    if (context or {}).get('render_engine') == 'three-motion' or (context is None and render_engine_for_style(style_id) == 'three-motion'):
        context = context or load_render_style(style_id)
        if context.get('schema_version') == 'three-motion-v2':
            from three_v2_schema import planning_rules
            return planning_rules() + '\nSTYLE:\n' + context.get('engine_skill', '')
        from three_schema import planning_rules
        return (planning_rules(context['model_catalog'])
                + '\nRENDERER CAPABILITIES AND CAMERA GUIDANCE:\n'
                + context.get('engine_skill', ''))
    if (context or {}).get('render_engine') == 'motion-canvas' or (context is None and render_engine_for_style(style_id) == 'motion-canvas'):
        from motion_canvas_motion import SCRIPT_RULES
        from motion_policy import MOTION_RULES
        context = context or load_render_style(style_id)
        if context.get('id') not in LEARNABLE_2D_STYLES:
            return context.get('planning_rules', '') + SCRIPT_RULES + MOTION_RULES
        # Feed reusable visual/motion defaults to planning as well as scene
        # generation. In particular Character Cartoon has no planning.md.
        # Never copy SKILL's renderer-output instructions into a screenplay prompt.
        preset = context.get('preset', {})
        defaults = {key: preset[key] for key in ('background', 'visual', 'palette', 'composition', 'animation')
                    if key in preset}
        style_defaults = ('\nSELECTED 2D STYLE DEFAULTS (appearance, composition and motion only):\n'
                          + json.dumps(defaults, ensure_ascii=False)
                          + '\nApply these defaults when the user has not given an explicit requirement. '
                            'Keep source data, speech and character-kit identity. Rendering methods and '
                            'schema follow the authoritative rules below, regardless of legacy style defaults.\n')
        return context.get('planning_rules', '') + style_defaults + SCRIPT_RULES + MOTION_RULES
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
               'asset_mode': 'mixed', 'style_revision': entry.get('revision', 1)}
    if entry.get('preview_path'):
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
    elif entry.get('render_engine') == 'three-motion':
        from three_motion import runtime_fingerprint
        context.update(render_engine='three-motion', runtime_revision=runtime_fingerprint(),
                       schema_version='three-motion-v2',
                       engine_skill=(ENGINES_ROOT / 'three-motion/SKILL.md').read_text(encoding='utf-8'),
                       references={})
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
