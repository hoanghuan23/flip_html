"""Phase membership and integrity checks for the PNGs reviewed before animation."""
import hashlib
import json
from pathlib import Path
import re

from image_asset_generator import validate_png
from backend.illustrations import phase_backgrounds

MANIFEST = 'asset_previews.json'
IMAGE_SPECS_VERSION = 2


def review_spec_version(output):
    path = Path(output) / MANIFEST
    if not path.is_file():
        return IMAGE_SPECS_VERSION
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict):
        raise ValueError('Danh sách PNG thành phần không hợp lệ.')
    # Old review manifests refer to the original shot-scoped physical IDs.
    version = manifest.get('image_specs_version', 1)
    if version not in (1, IMAGE_SPECS_VERSION):
        raise ValueError('Phiên bản danh sách PNG thành phần không được hỗ trợ.')
    return version


def review_specs(output, script):
    from png_assets import image_specs
    return image_specs(script, legacy=review_spec_version(output) == 1)


def phase_images(script, specs):
    """Include static subjects, morph endpoints and poses carried from prior phases."""
    current = {asset['id']: asset['id'] for asset in specs}
    states = []
    phases = []
    for phase in script['phases']:
        if phase.get('branch_from'):
            current = dict(states[phase['branch_from'] - 1])
        text = json.dumps({key: phase.get(key) for key in (
            'name', 'description', 'initial_state', 'final_state', 'camera', 'actions', 'source',
        )}, ensure_ascii=False)
        selected = {action['target'] for action in phase['actions']}
        for asset in specs:
            if asset.get('explicit_membership') and phase['id'] in asset.get('phase_ids', []):
                selected.add(asset['id'])
            names = [asset['id'], asset.get('name', ''), *(p['id'] for p in asset['poses'])]
            if any(re.search(r'(?<![\w-])' + re.escape(name) + r'(?![\w-])', text, re.I)
                   for name in names if name):
                selected.add(asset['id'])
        backgrounds = phase_backgrounds(script, phase)
        selected.difference_update(a['id'] for a in specs if a['category'] == 'background'
                                   and a['id'] not in backgrounds and not a.get('explicit_membership'))
        if not any(a['category'] == 'background' and a['id'] in selected for a in specs):
            selected.update(backgrounds)
        images = []
        for asset in specs:
            if asset.get('phase_ids') and phase['id'] not in asset['phase_ids']:
                continue
            poses = {asset['base_pose']: asset['id'],
                     **{p['description']: p['id'] for p in asset['poses']}}
            morphs = sorted((a for a in phase['actions']
                             if a['target'] == asset.get('source_id', asset['id']) and a['type'] == 'morph'),
                            key=lambda action: action['end'])
            needed = {current[asset['id']]}
            for action in morphs:
                for state in [action['from'], *action.get('via', []), action['to']]:
                    pose = state.get('pose')
                    if pose in poses:
                        needed.add(poses[pose])
            needed.update(p['id'] for p in asset['poses'] if p['id'] in text)
            if asset['id'] in selected:
                for aid, pose in [(asset['id'], asset['base_pose']),
                                  *((p['id'], p['description']) for p in asset['poses'])]:
                    if aid in needed:
                        images.append({'id': aid, 'assetId': asset.get('source_id', asset['id']), 'name': asset['name'],
                                       'category': asset['category'], 'pose': pose,
                                       'transparent': asset['transparent'],
                                       **({'illustrationNumber': asset['illustration_number']}
                                          if 'illustration_number' in asset else {})})
            for action in morphs:
                pose = action['to'].get('pose')
                if pose in poses:
                    current[asset['id']] = poses[pose]
        phases.append({'id': str(phase['id']), 'name': phase['name'], 'assets': images})
        states.append(dict(current))
    return phases


def load_review_images(output, script, *, complete=False, digest=None, specs=None):
    """Return only verified PNG files inside this job's assets directory."""
    output = Path(output)
    path = output / MANIFEST
    if not path.exists() and not complete:
        return {}
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or manifest.get('version') != 1 or not isinstance(manifest.get('assets'), list):
        raise ValueError('Danh sách PNG thành phần không hợp lệ.')
    expected = {aid: (asset, pose) for asset in (review_specs(output, script) if specs is None else specs)
                for aid, pose in [(asset['id'], asset['base_pose']),
                                  *((p['id'], p['description']) for p in asset['poses'])]}
    result = {}
    for row in manifest['assets']:
        if digest is not None and row['sha256'] != digest:
            continue
        aid = row['id']
        if aid not in expected or aid in result:
            raise ValueError('PNG thành phần không khớp kịch bản.')
        asset, pose = expected[aid]
        relative = Path(row['file'])
        source = (output / relative).resolve()
        if (relative.is_absolute() or source.suffix != '.png'
                or not source.is_relative_to((output / 'assets').resolve())):
            raise ValueError('Đường dẫn PNG thành phần không hợp lệ.')
        data = source.read_bytes()
        if row['pose'] != pose or hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('PNG thành phần đã thay đổi. Hãy tạo lại đồ họa.')
        info = validate_png(data, transparent=asset['transparent'])
        if info['size'] != row['size']:
            raise ValueError('Kích thước PNG thành phần đã thay đổi.')
        result[aid] = (source, {**info, 'resumed': True, 'file': row['file'], 'sha256': row['sha256'],
                                'recipe': row.get('recipe')})
    if complete and result.keys() != expected.keys():
        raise ValueError('Cần đủ PNG thành phần của tất cả phase trước khi xác nhận.')
    return result
