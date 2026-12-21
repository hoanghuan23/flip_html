"""Private kit media produced for a preview, pending a decision in Skill chat."""

from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import shutil

from character_library import SHARED_LIBRARY
from render_style import LEARNABLE_2D_STYLES

from .character_kit.catalog import safe_file, restore_custom
from .character_kit.pipeline import write_bytes, write_json
from .character_kit_gif import export_motion_gif
from .character_kit_studio import published_preview_paths, read_json
from .output_paths import output_id
from .phase_edits import EditConflict, checked_id
from .state import preview_record

BINDINGS = '_internal/kit_media_bindings.json'


def review_snapshot(output, context, enabled):
    if enabled and output.parent.name == 'previews' and context.get('id') in LEARNABLE_2D_STYLES:
        return output_id(output)
    return None


def staged_kit(storage, snapshot_id, kit_id):
    return Path(storage) / 'kit_media_reviews' / checked_id(snapshot_id) / checked_id(kit_id)


def stage_source(root, original):
    if (root / 'source.png').is_file():
        if (original / 'source.png').read_bytes() != (root / 'source.png').read_bytes():
            raise EditConflict('Ảnh gốc của kit đã thay đổi. Hãy tạo lại đồ họa.')
        return
    for relative in ('character_presets.json', '_internal/experiment.json',
                     '_internal/identity.json', '_internal/direct_identity_version.json', 'source.png'):
        path = original / relative
        if path.is_file():
            write_bytes(root / relative, path.read_bytes())


def stage_reference(root, public, animation_id):
    published = read_json(public / 'character_presets.json', {})
    motion = published.get('animations', {}).get(animation_id)
    if motion is None:
        raise EditConflict('GIF tham chiếu đã thay đổi. Hãy tạo lại đồ họa.')
    config = read_json(root / 'character_presets.json', published)
    config.setdefault('animations', {})[animation_id] = motion
    write_bytes(safe_file(root, motion['sprite']), safe_file(public, motion['sprite']).read_bytes())
    write_json(root / 'character_presets.json', config)


def cache_identity(source, target):
    for relative in ('_internal/identity.json', '_internal/direct_identity_version.json'):
        path = source / relative
        if path.is_file():
            write_bytes(target / relative, path.read_bytes())



def record_path(root, turn_id):
    return root / 'proposals' / (checked_id(turn_id) + '.json')


def record_candidate(root, snapshot_id, kit_id, result):
    turn_id = result['turnId']
    animation = result.get('animation')
    poses = result.get('poses', [result])
    config = {'presets': {pose['presetId']: pose['preset'] for pose in poses}}
    if animation:
        config['animations'] = {turn_id: animation}
        export_motion_gif(root, animation)
    files = {relative: hashlib.sha256(safe_file(root, relative).read_bytes()).hexdigest()
             for relative in published_preview_paths(config)}
    reference = {'id': turn_id, 'originSnapshotId': snapshot_id, 'kitId': kit_id}
    write_json(record_path(root, turn_id), {
        **reference, 'status': 'pending', 'createdAt': result['createdAt'],
        'kind': 'motion' if animation else 'pose', 'name': result['name'],
        'entryId': turn_id if animation else result['presetId'],
        'presetIds': list(config['presets']), 'files': files,
        'sourceHash': hashlib.sha256((root / 'source.png').read_bytes()).hexdigest(),
    })
    return reference


def staged_entries(root):
    from character_media import _entries

    pending = {record['entryId']: {key: record[key] for key in ('id', 'originSnapshotId', 'kitId')}
               for path in (root / 'proposals').glob('*.json')
               if (record := read_json(path))['status'] == 'pending'}
    return [{**entry, 'proposal': pending[entry['id']]}
            for entry in _entries(read_json(root / 'character_presets.json', {}))
            if entry['id'] in pending]


def cue_signature(cue):
    parts = {key: value for key, value in cue.items() if key not in (
        'media_id', 'start', 'end', 'sceneReferences', 'continuityReference')}
    parts['supportHashes'] = [row['sha256'] for row in cue.get('sceneReferences', [])]
    parts['continuityHash'] = cue.get('continuityReference', {}).get('sha256')
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_bindings(output):
    return read_json(output / BINDINGS, {})


def rendered_file(output, row):
    path = safe_file(output, row['file'])
    if not path.is_relative_to((output / 'assets').resolve()):
        raise ValueError('Tệp xem trước nằm ngoài thư mục tài nguyên.')
    if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
        raise ValueError('Ảnh xem trước đã thay đổi.')
    return path


def pending_review(storage, snapshot):
    from character_media import MANIFEST

    output, _ = preview_record(storage, snapshot['id'])
    bindings = read_bindings(output)
    items = {}
    counts, numbers = {'pose': 0, 'motion': 0}, {}
    if bindings:
        script = read_json(output / 'kich_ban.json')
        definitions = read_json(output / MANIFEST, {})
        media = {row['id']: row for row in read_json(output / 'png_assets.json', {}).get('assets', [])}
        assets = {asset['id']: asset for asset in script['assets']}
        for phase in script['phases']:
            for index, cue in enumerate(phase.get('character_media', [])):
                cue_id = f'p{phase["id"]}_{index}'
                binding = bindings.get(cue_id)
                if not binding:
                    continue
                aid = cue['assetId']
                saved = definitions.get(aid, {}).get('cues', {}).get(cue_id, {})
                if saved.get('kind') != cue['kind'] or assets[aid].get('kit_id') != binding['kitId']:
                    continue
                root = staged_kit(storage, binding['originSnapshotId'], binding['kitId'])
                record = read_json(record_path(root, binding['id']), {})
                kind = record.get('kind')
                if kind != cue['kind']:
                    continue
                if record['id'] not in numbers:
                    counts[kind] += 1
                    numbers[record['id']] = counts[kind]
                if record['status'] != 'pending':
                    continue
                asset_id = saved['gif'] if cue['kind'] == 'motion' else saved['frames'][0]
                row = media.get(asset_id)
                if not row or row['sha256'] not in record['files'].values():
                    continue
                try:
                    path = rendered_file(output, row)
                except (OSError, ValueError):
                    continue
                items.setdefault(binding['id'], {
                    **{key: record[key] for key in ('id', 'kind', 'name', 'kitId', 'originSnapshotId')},
                    'characterName': assets[aid]['name'], 'number': numbers[record['id']],
                    'previewUrl': f"/api/previews/{snapshot['id']}/{path.relative_to(output).as_posix()}",
                })
    identity = hashlib.sha256(json.dumps([snapshot['id'], list(items)]).encode()).hexdigest()[:32]
    return {'id': identity, 'snapshotId': snapshot['id'], 'items': list(items.values())}


def discard_files(root, record):
    config_path = root / 'character_presets.json'
    config = read_json(config_path, {})
    for preset_id in record['presetIds']:
        config.get('presets', {}).pop(preset_id, None)
    config.get('animations', {}).pop(record['id'], None)
    if config.get('default_preset') not in config.get('presets', {}):
        config['default_preset'] = next(iter(config.get('presets', {})), None)
    write_json(config_path, config)
    if record['kind'] == 'motion':
        folder = safe_file(root, 'previews/animations/' + record['id'])
        if folder.is_dir():
            shutil.rmtree(folder)
    for relative in record['files']:
        safe_file(root, relative).unlink(missing_ok=True)
    turn = root / '_internal/chat' / record['id']
    if turn.is_dir():
        report = root / 'report.json'
        if read_json(report, {}) == read_json(turn / 'result.json', {}).get('report'):
            report.unlink(missing_ok=True)
        shutil.rmtree(turn)


def approve_files(manager, root, record):
    kit_id = record['kitId']
    directory = manager.ensure_workspace(SHARED_LIBRARY, kit_id)
    target = directory / 'kit'
    if hashlib.sha256((target / 'source.png').read_bytes()).hexdigest() != record['sourceHash']:
        raise EditConflict('Ảnh gốc của kit đã thay đổi. Hãy tạo lại GIF hoặc tư thế.')
    if manager.output_metadata(SHARED_LIBRARY, kit_id).get(record['id'], {}).get('hidden'):
        raise EditConflict('Kết quả đã bị xóa khỏi kit.')
    turn = f"_internal/chat/{record['id']}/result.json"
    result = read_json(root / turn)
    if result['status'] != 'review_passed' or result['turnId'] != record['id']:
        raise ValueError('Kết quả chưa đạt kiểm tra.')
    for relative, expected in record['files'].items():
        if hashlib.sha256(safe_file(root, relative).read_bytes()).hexdigest() != expected:
            raise ValueError('Tệp đang chờ đã thay đổi sau kiểm tra.')
    if not (target / '_internal/identity.json').is_file():
        cache_identity(root, target)
    for relative in record['files']:
        write_bytes(safe_file(target, relative), safe_file(root, relative).read_bytes())
    write_json(safe_file(target, turn), result)
    restore_custom(target)
    manager.publish(SHARED_LIBRARY, kit_id, result)
    manager.rebuild_index(SHARED_LIBRARY)


def decide(storage, manager, items, decision, request_id):
    from character_media import kit_lock

    # Match the lock order of the kit's own chat worker.
    with ExitStack() as locks:
        for kit_id in sorted({item['kitId'] for item in items}):
            locks.enter_context(kit_lock(storage, SHARED_LIBRARY, kit_id))
        if manager:
            locks.enter_context(manager.lock)
        records = []
        for item in items:
            root = staged_kit(storage, item['originSnapshotId'], item['kitId'])
            path = record_path(root, item['id'])
            record = read_json(path)
            if not record:
                raise EditConflict('Kết quả đang chờ không còn tồn tại.')
            if record['status'] != 'pending' and (record.get('requestId') != request_id or record['status'] != decision):
                raise EditConflict('Danh sách tư thế và GIF đã thay đổi. Hãy chọn lại.')
            records.append((root, path, record))
        for root, path, record in records:
            if record['status'] == 'pending':
                if decision == 'saved':
                    if manager is None:
                        raise EditConflict('Không mở được thư viện nhân vật.')
                    approve_files(manager, root, record)
                record = {**record, 'status': decision, 'requestId': request_id}
                write_json(path, record)
            discard_files(root, record)
