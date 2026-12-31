"""Load a registered style (skill, preset, references) for the Codex video agent."""
import json
import os
from pathlib import Path
import hashlib
from style_capabilities import capabilities

STYLES_ROOT = Path(__file__).resolve().parent / 'skills' / 'styles'
ENGINES_ROOT = Path(__file__).resolve().parent / 'skills' / 'render-engine'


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
    engine_id = context['render_engine'] = entry.get('render_engine', 'motion-canvas')
    capabilities(context)
    # Renderer notes are reference material only; Codex chooses the renderer itself.
    engine_dir = ENGINES_ROOT / engine_id
    context['references'] = {}
    if (engine_dir / 'SKILL.md').is_file():
        context['engine_skill'] = (engine_dir / 'SKILL.md').read_text(encoding='utf-8')
    if (engine_dir / 'references/contract.md').is_file():
        context['references']['contract.md'] = (engine_dir / 'references/contract.md').read_text(encoding='utf-8')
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


def load_render_context(style_id, category_id=None):
    from backend.models import load_style_config, normalize_style_category
    config = load_style_config()
    category_id = normalize_style_category(category_id) or config['default_category']
    category = next((row for row in config['categories'] if row['id'] == category_id), None)
    if category is None or style_id not in category['allowed_styles']:
        raise ValueError('Phong cách không được phép trong nhóm chủ đề đã chọn.')
    context = load_render_style(style_id)
    return context
 