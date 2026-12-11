"""Verified, supplied Xeko parts for the trusted Motion Canvas sprite component.

The existing PNGs are copied unchanged; no image model or inferred skeleton is used.
"""
import hashlib
import json
from pathlib import Path

from character_assets import CharacterAssets, catalog_snapshot, local_file
from character_presets import is_template_character, load_character_presets
from image_asset_generator import atomic_write, validate_png

MODE = 'template_kit'
MANIFEST = 'character_kits.json'


def selected_presets(script, asset):
    selected = {asset.get('preset_id')}
    for phase in script['phases']:
        for action in phase['actions']:
            if action['target'] == asset['id']:
                selected.update(action[endpoint].get('preset_id') for endpoint in ('from', 'to'))
    return selected - {None}


def supplied_character(script, asset, context):
    config = context.get('character_library', {}).get('presets') or load_character_presets()
    if not is_template_character(asset, config) or not config.get('kits'):
        return False
    # These calibrations describe the supplied DEFAULT clothing and its side/front
    # parts. Other costumes keep their existing reference-image rendering path.
    choices = selected_presets(script, asset)
    return bool(choices) and all(
        preset in config['presets']
        and config['presets'][preset]['view'] in ('front', 'side_right', 'side_left')
        and (config['presets'][preset]['parts']['suit'].startswith('SUIT/DEFAULT/')
             or config['presets'][preset]['parts']['suit'] in (
                 'SUIT/torso_front.png', 'SUIT/torso_side_left.png', 'SUIT/torso_side_right.png'))
        for preset in choices)


def _definitions(script, snapshot, metadata):
    config = snapshot['presets']
    by_file = {row['source']: row for row in metadata if row.get('role') == 'template_part'}
    definitions = {}
    for asset in script['assets']:
        if asset.get('animation_mode') != MODE:
            continue
        choices = selected_presets(script, asset)
        presets = {key: config['presets'][key] for key in sorted(choices)}
        views = {preset['view'] for preset in presets.values()}
        kits = {key: kit for key, kit in config.get('kits', {}).items() if kit['view'] in views}
        files = set()

        def mapped(parts):
            result = {}
            for key, value in parts.items():
                paths = value if isinstance(value, list) else [value]
                files.update(paths)
                result[key] = [by_file[path]['id'] for path in paths] if isinstance(value, list) else by_file[value]['id']
            return result

        poses = {key: {'view': preset['view'], 'parts': mapped(preset['parts'])}
                 for key, preset in presets.items()}
        motions = {key: {'view': kit['view'], 'parts': mapped(kit['parts'])} for key, kit in kits.items()}
        definitions[asset['id']] = {
            'version': 1, 'templateId': config['character']['id'], 'assetId': asset['id'],
            'defaultPreset': asset['preset_id'], 'presets': poses, 'kits': motions,
            'images': {by_file[path]['id']: {key: by_file[path][key] for key in ('size', 'sha256', 'source', 'visible_bbox')}
                       for path in sorted(files)},
        }
    return definitions


def prepare_characters(script, context, output):
    if not any(a.get('animation_mode') == MODE for a in script['assets']):
        return [], {}
    snapshot = context.get('character_library') or catalog_snapshot()
    # This also checks every source hash against the immutable job snapshot.
    library = CharacterAssets({**context, 'character_library': snapshot,
                               'preset': {'character_policy': {'use_template_references': True}}}, output)
    rows = []
    for relative, expected in sorted(snapshot['files'].items()):
        path = local_file(library.root, relative)
        data = path.read_bytes()
        info = validate_png(data, transparent=True)
        rows.append({**info, 'id': 'template:' + hashlib.sha256(relative.encode()).hexdigest()[:24],
                     'source': relative, 'file': path.relative_to(Path(output).resolve()).as_posix(),
                     'sha256': expected, 'display_size': info['size'], 'transparent': True,
                     'pose': relative, 'role': 'template_part'})
    definitions = _definitions(script, snapshot, rows)
    needed = {key for definition in definitions.values() for key in definition['images']}
    rows = [row for row in rows if row['id'] in needed]
    atomic_write(Path(output) / MANIFEST, json.dumps(definitions, ensure_ascii=False, sort_keys=True).encode())
    return rows, definitions


def load_characters(output, script, context, metadata):
    if not any(a.get('animation_mode') == MODE for a in script['assets']):
        return {}
    snapshot = context.get('character_library') or catalog_snapshot()
    rows = [row for row in metadata if row.get('role') == 'template_part']
    if any(snapshot['files'].get(row['source']) != row['sha256'] for row in rows):
        raise ValueError('Ảnh kit Xeko không khớp thư viện đã chốt cho tác vụ.')
    try:
        expected = _definitions(script, snapshot, rows)
        saved = json.loads((Path(output) / MANIFEST).read_text(encoding='utf-8'))
    except (KeyError, OSError) as error:
        raise ValueError('Thiếu bộ ảnh chạy/nhảy Xeko đã kiểm tra. Hãy dựng lại đồ họa.') from error
    if saved != expected:
        raise ValueError('Bộ kit Xeko đã thay đổi sau khi dựng cảnh.')
    return expected
