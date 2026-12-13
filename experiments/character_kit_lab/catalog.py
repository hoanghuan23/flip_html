"""Append immutable chat presets while allowing the original kit to be rebuilt."""
import json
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


def restore_custom(root):
    """Publish complete PNG presets and motion manifests from saved chat results."""
    from .pipeline import write_json
    root = Path(root)
    results = [result for result in custom_results(root)
               if result.get('preset', {}).get('kind') == 'image'
               and result.get('image') and (root / result['image']).is_file()]
    if not results:
        return
    config_path = root / 'character_presets.json'
    if config_path.exists():
        config = read_json(config_path)
    else:
        spec = read_json(root / '_internal/experiment.json')
        identity = read_json(root / '_internal/identity.json')
        config = {'version': 1, 'character': {'id': spec['character_id'], 'name': spec['name'],
                                            'description': identity['description'] + ' ' + identity['outfit']},
                  'default_preset': results[0]['presetId'], 'kits': {}, 'presets': {}}
    for result in results:
        config['presets'][result['presetId']] = result['preset']
    for path in (root / '_internal/chat').glob('*/result.json'):
        result = read_json(path)
        if 'animation' in result:
            animation = result['animation']
            if (animation.get('sprite') and animation.get('frames')
                    and (root / animation['sprite']).is_file()
                    and all(frame.get('image') and (root / frame['image']).is_file()
                            for frame in animation.get('frames', []))):
                config.setdefault('animations', {})[result['turnId']] = animation
    write_json(config_path, config)
