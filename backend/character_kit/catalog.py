"""Append immutable chat presets while allowing the original kit to be rebuilt."""
import json
from pathlib import Path
import re
import uuid


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def safe_file(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('Đường dẫn ảnh kit không hợp lệ.')
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Đường dẫn nằm ngoài bộ kit.')
    return path


def motion_frame_ids(config):
    return {frame['presetId'] for motion in config.get('animations', {}).values()
            for frame in motion.get('frames', []) if 'presetId' in frame}


def preset_output_id(kit_id, preset_id):
    output_id = preset_id.removeprefix('custom_')
    return output_id if re.fullmatch(r'[a-f0-9]{32}', output_id) else uuid.uuid5(uuid.UUID(kit_id), preset_id).hex


def media_entries(config):
    frame_ids = motion_frame_ids(config)
    return ([{**preset, 'id': key, 'kind': 'pose'}
             for key, preset in config.get('presets', {}).items()
             if preset.get('kind') == 'image' and key != 'master' and key not in frame_ids]
            + [{**motion, 'id': key, 'kind': 'motion'}
               for key, motion in config.get('animations', {}).items()])


def media_frames(entry):
    if entry['kind'] == 'pose':
        return [entry['image']], [100]
    frames = entry.get('frames', [])
    return [frame['image'] for frame in frames], [frame.get('durationMs', 100) for frame in frames]


def media_files_available(root, entry):
    try:
        paths, _ = media_frames(entry)
        return bool(paths) and all(safe_file(root, relative).is_file() for relative in paths)
    except (KeyError, ValueError, FileNotFoundError):
        return False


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
