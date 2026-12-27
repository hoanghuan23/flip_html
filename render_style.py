"""Style and render-engine inputs shared by CLI and generation prompts."""
import json
import os
from pathlib import Path
import hashlib
from style_capabilities import capabilities, contract

STYLES_ROOT = Path(__file__).resolve().parent / 'skills' / 'styles'
ENGINES_ROOT = Path(__file__).resolve().parent / 'skills' / 'render-engine'


def code_only_script(script, phase=None):
    """Image support follows the screenplay's assets, never the visual style."""
    from scene_design import phase_layers
    phases = [phase] if phase is not None else script['phases']
    methods = [layer['render_mode'] for phase in phases for layer in phase_layers(script, phase)]
    return (all(mode == 'code' for mode in methods)
            and not any(phase.get('illustration_events') or phase.get('background_image')
                        for phase in phases))


def render_engine_for_style(style_id):
    if not style_id:
        return style_id
    from backend.models import load_style_config
    entry = next((row for row in load_style_config()['styles'] if row['id'] == style_id), {})
    return entry.get('render_engine', 'motion-canvas') if entry else style_id


def script_planning_rules(style_id):
    if not style_id:
        return ''
    if not isinstance(style_id, dict) and render_engine_for_style(style_id) == style_id:
        return ''
    from render_engines import engine_for_context
    from motion_policy import MOTION_RULES
    from scene_design import COMPOSITION_RULES
    context = style_id if isinstance(style_id, dict) else load_render_style(style_id)
    rules = engine_for_context(context).SCRIPT_RULES
    preset = context.get('preset', {})
    defaults = {key: preset[key] for key in ('background', 'visual', 'palette', 'composition', 'animation')
                if key in preset}
    heading = '2D STYLE' if context.get('render_engine', 'motion-canvas') == 'motion-canvas' else '3D STYLE'
    style_defaults = ('\nSELECTED ' + heading + ' DEFAULTS (appearance, composition and motion only):\n'
                      + json.dumps(defaults, ensure_ascii=False)
                      + '\nApply these defaults when the user has not given an explicit requirement. '
                        'Keep source data, speech and character-kit identity. Rendering methods and '
                        'schema follow the authoritative rules below, regardless of legacy style defaults.\n')
    cartoon_design = (COMPOSITION_RULES if context.get('visual_design_rules') else '')
    voices = preset.get('character_voices', {})
    speech_rules = ('\nCHARACTER VOICES (VieNeu):\n' + json.dumps(voices, ensure_ascii=False)
                    + '\nFor a phase spoken by one character, set phase.speaker to the exact character name '
                      'or asset ID. Do not infer the speaker from the cast or who appears first. '
                      'For multiple speakers in one phase, put each turn on its own voiceover line '
                      'with a canonical speaker prefix, e.g. An: ... then Bình: ... . '
                      'Keep authored scene boundaries and source speech. Speaker prefixes select voices '
                      'and are not spoken. Unattributed narration uses the default narrator voice.\n') if voices else ''
    return (context.get('planning_rules', '') + style_defaults + rules + MOTION_RULES
            + cartoon_design + context.get('visual_planning_rules', '') + context.get('character_motion_rules', '')
            + contract(context, include_summary=True) + speech_rules)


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
    context = {'id': style_id, 'style_name': entry['name'], 'skill': skill, 'preset': preset,
               'asset_mode': 'mixed', 'style_revision': entry.get('revision', 1)}
    if entry.get('preview_path'):
        preview = (root / entry['preview_path']).resolve()
        if not preview.is_relative_to(STYLES_ROOT.resolve()):
            raise ValueError('Ảnh mẫu nằm ngoài skills/styles.')
        if preview.is_file():
            context['style_reference'] = {'file': preview.relative_to(root).as_posix(),
                                          'sha256': hashlib.sha256(preview.read_bytes()).hexdigest()}
    from render_engines import engine_for_context
    engine_id = context['render_engine'] = entry.get('render_engine', 'motion-canvas')
    capabilities(context)
    engine_dir = ENGINES_ROOT / engine_id
    context['runtime_revision'] = engine_for_context(context).runtime_fingerprint()
    context['engine_skill'] = (engine_dir / 'SKILL.md').read_text(encoding='utf-8')
    context['references'] = {'contract.md': (engine_dir / 'references/contract.md').read_text(encoding='utf-8')}
    folder = (root / entry['skill_path']).resolve().parent
    def read_local(directory, name, suffix):
        if not isinstance(name, str) or Path(name).name != name or Path(name).suffix != suffix:
            raise ValueError(f'Tài liệu phong cách không hợp lệ: {name!r}.')
        path = (folder / directory / name).resolve()
        if not path.is_relative_to(folder):
            raise ValueError('Tài liệu nằm ngoài thư mục phong cách.')
        return path.read_text(encoding='utf-8')

    for name in preset.get('references', ()):
        source = read_local('references', name, '.md')
        if name in ('visual-design.md', 'character-motion.md') and style_id == 'character-cartoon' and (
                os.getenv('VIDEO_CARTOON_QUALITY', '0') != '1'):
            continue
        if name == 'visual-design.md' and style_id == 'character-cartoon':
            planning, marker, render_and_review = source.partition('\n## Dựng Canvas\n')
            drawing, review_marker, review = render_and_review.partition('\n## Kiểm duyệt\n')
            if not marker or not review_marker:
                raise ValueError('Quy tắc Visual Design cần các phần Lập bố cục, Dựng Canvas và Kiểm duyệt.')
            context.update(visual_planning_rules=planning, visual_design_rules=drawing, visual_review_rules=review)
        elif name == 'character-motion.md' and style_id == 'character-cartoon':
            context['character_motion_rules'] = source
        elif name in ('input.md', 'planning.md', 'assets.md', 'review.md'):
            context[f'{name[:-3]}_rules'] = source
        else:
            if name == 'contract.md':
                raise ValueError('Tên contract.md dành riêng cho renderer.')
            context['references'][name] = source
    if preset.get('examples'):
        suffix = '.tsx' if engine_id == 'motion-canvas' else '.js'
        context['examples'] = {name: read_local('examples', name, suffix) for name in preset['examples']}
    topics = preset.get('phase_topics', {})
    if (not isinstance(topics, dict) or any(
            name not in context['references'] | context.get('examples', {})
            or not isinstance(words, list) or any(not isinstance(word, str) or not word.strip() for word in words)
            for name, words in topics.items())):
        raise ValueError('phase_topics cần trỏ đến tài liệu dựng cảnh đã khai báo.')
    if topics:
        context['phase_topics'] = topics
    for field in ('input', 'planning', 'assets', 'review'):
        key = f'{field}_rules'
        if preset.get(key):
            context[key] = context.get(key, '') + '\n' + preset[key]
    return context


def scene_documents(context, phase, subjects):
    haystack = json.dumps([phase, subjects], ensure_ascii=False).casefold()
    topics = context.get('phase_topics', {})
    def relevant(name):
        return name not in topics or any(token.casefold() in haystack for token in topics[name])
    references = [value for name, value in context.get('references', {}).items() if relevant(name)]
    examples = [value for name, value in context.get('examples', {}).items() if relevant(name)]
    return '\n'.join(references), '\n'.join(examples)


def load_render_context(style_id, category_id=None):
    from backend.models import load_style_config, normalize_style_category
    config = load_style_config()
    category_id = normalize_style_category(category_id) or config['default_category']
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


def image_style_prompt(context=None, *, scenery=False):
    """Only visual instructions; animation workflows and skill prose cost no image tokens."""
    context = context if context is not None else load_render_style('character-cartoon')
    preset = context.get('preset', {})
    fields = ('visual', 'palette', 'character_policy', 'prompt')
    visual = {key: preset[key] for key in fields if key in preset}
    if scenery and visual:
        # Character-specific examples, expressions and wardrobe can leak into empty scenery.
        appearance = preset.get('visual', {})
        visual = {'palette': preset.get('palette', []),
                  'visual': {k: v for k, v in appearance.items() if k in (
                      'linework', 'lighting', 'background_detail', 'shading', 'texture', 'color',
                      'dimension', 'rendering', 'outline', 'coloring', 'materials', 'palette', 'background')}
                  if isinstance(appearance, dict) else appearance}
    # Custom styles without a structured preset retain their supplied instructions.
    rules = capabilities(context)
    return ('ILLUSTRATION SKILL: ' + context.get('id', 'custom') + '\n'
            + (json.dumps(visual, ensure_ascii=False, separators=(',', ':'))
               if visual else context.get('skill', ''))
            + ('\n' + context['assets_rules'] if context.get('assets_rules') else '')
            + ('\nDepict no characters in this illustration.' if rules and rules.other_characters == 'none'
               and rules.character_kit == 'none' else ''))
