"""Append immutable chat presets while allowing the original kit to be rebuilt."""
import json
import math
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def safe_file(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('Đường dẫn bộ phận không hợp lệ.')
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Đường dẫn nằm ngoài bộ kit.')
    aliases = root / '_internal/path_aliases.json'
    if not aliases.exists():
        aliases = root / '_part_aliases.json'
    if not path.exists():
        from .part_storage import canonical_path
        mapped = read_json(aliases).get(relative) if aliases.is_file() else None
        mapped = mapped or canonical_path(relative)
        if mapped:
            path = (root / mapped).resolve()
            if not path.is_relative_to(root):
                raise ValueError('Đường dẫn chuyển đổi nằm ngoài bộ kit.')
    return path


def custom_results(root):
    results = []
    for path in (Path(root) / '_internal/chat').glob('*/result.json'):
        result = read_json(path)
        results.extend(result.get('poses', [result]))
    return sorted(results, key=lambda row: row['createdAt'])


def reusable_part(config, layout, base_id, source_id, slot):
    """Reuse requires the same view, joint and an intact, checked source layer."""
    presets = config['presets']
    if base_id not in presets or source_id not in presets:
        raise ValueError('Preset dùng lại bộ phận không tồn tại.')
    base, source = presets[base_id], presets[source_id]
    if base['view'] != source['view']:
        raise ValueError('Bộ phận dùng lại phải có cùng góc nhìn.')
    target_part = layout['parts'][base['parts'][slot]]
    source_part = layout['parts'][source['parts'][slot]]
    if source_part['role'] != slot or source_part['full_canvas'] != target_part['full_canvas']:
        raise ValueError('Bộ phận dùng lại không khớp loại hoặc canvas.')
    if math.dist(source_part['anchor_canvas'], target_part['anchor_canvas']) > 1.5:
        raise ValueError('Điểm gắn bộ phận dùng lại khác tư thế hiện tại.')
    if any(row['severity'] == 'error' for row in source_part.get('checks', [])):
        raise ValueError('Bộ phận nguồn đang có lỗi kỹ thuật; hãy chọn preset khác.')
    return source['parts'][slot]


def restore_custom(root):
    """Layout first, config last. Presets share immutable, unchanged PNGs."""
    from .pipeline import CANVAS, write_json
    root = Path(root)
    results = custom_results(root)
    if not results:
        return
    config_path, layout_path = root / 'character_presets.json', root / 'layout.json'
    if config_path.exists():
        config = read_json(config_path)
    else:
        spec = read_json(root / '_internal/experiment.json')
        identity = read_json(root / '_internal/identity.json')
        config = {'version': 1, 'character': {'id': spec['character_id'], 'name': spec['name'],
                                            'description': identity['description'] + ' ' + identity['outfit']},
                  'default_preset': results[0]['presetId'], 'kits': {}, 'presets': {}}
    layout = read_json(layout_path) if layout_path.exists() else {
        'version': 1, 'mode': 'aligned_canvas', 'canvas': list(CANVAS), 'parts': {},
        'coordinate_system': 'top-left pixels; L/R = anatomical character side'}
    for result in results:
        config['presets'][result['presetId']] = result['preset']
        layout['parts'].update(result['parts'])
        if result.get('landmarks'):
            layout.setdefault('preset_landmarks', {})[result['presetId']] = result['landmarks']
    for path in (root / '_internal/chat').glob('*/result.json'):
        result = read_json(path)
        if 'animation' in result:
            config.setdefault('animations', {})[result['turnId']] = result['animation']
    write_json(layout_path, layout)
    write_json(config_path, config)
