"""Resolve complete character poses and motion from the style kit library."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path

from backend.jobs import ROOT, now
from experiments.character_kit_lab.catalog import safe_file
from image_asset_generator import atomic_write, validate_png

TEMPLATES = ROOT / 'skills' / 'templates'
MENTION = re.compile(r'(?<![\w@])@([A-Za-z0-9_-]+)\b', re.I)
MANIFEST = 'character_media.json'


@contextmanager
def kit_lock(storage, style_id, kit_id):
    """Serialize library writes across preview, edit and kit workers."""
    path = Path(storage) / 'character_kit_requests' / style_id / kit_id / '.media.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            if not path.stat().st_size:
                handle.write(b'0')
                handle.flush()
            deadline = time.monotonic() + 300
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Kit đang được xử lý quá lâu. Hãy thử lại.')
                    time.sleep(.2)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def plain(value):
    value = unicodedata.normalize('NFKD', str(value).casefold()).replace('đ', 'd')
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in value if not unicodedata.combining(c))))


def catalog(style_id, templates=None):
    root = Path(templates or TEMPLATES) / 'style_kits' / style_id
    index = root / 'index.json'
    if not index.is_file():
        return []
    data = json.loads(index.read_text(encoding='utf-8'))
    return [row for row in data.get('characters', []) if re.fullmatch(r'[a-f0-9]{32}', row.get('id', ''))]


def mentions(text, style_id, templates=None):
    found = {}
    rows = catalog(style_id, templates)
    for match in MENTION.finditer(text):
        handle = plain(match[1])
        choices = [row for row in rows if plain(row['name']) == handle]
        if not choices:
            raise ValueError(f'Không tìm thấy nhân vật @{match[1]} trong thư viện kit của phong cách này.')
        if len(choices) > 1:
            raise ValueError(f'Có nhiều nhân vật tên @{match[1]}; hãy đổi tên kit để phân biệt.')
        found[handle] = choices[0]
    return found


def script_prompt(text, style_id, templates=None):
    found = mentions(text, style_id, templates)
    if not found:
        return ''
    return ('\nCHARACTER KIT MEDIA CONTRACT: @names below are exact characters from the '
            'selected style library. Use each named character as ONE character asset. '
            'Set assets[].kit_id to its exact id, render_mode="png", animation_mode="kit_media". '
            'For EACH visible phase provide character_media entries with assetId, kind '
            '("pose" or "motion"), description in Vietnamese, view '
            '(front, side_left or side_right), start and end in phase seconds. '
            'Describe each requested pose or full action, including direction and expression. '
            'Use motion for running, walking, jumping or other changing actions; pose for still '
            'body positions or expressions. A motion cue covers its full action interval. '
            'The library resolves or creates complete PNG/GIF outputs later, so do not use '
            'template_kit, part sprites, preset_id or body assembly. '
            'Keep unrelated props as independent assets.\nMATCHED CHARACTERS:\n'
            + json.dumps({name: {'kit_id': row['id'], 'name': row['name'],
                                 'description': row.get('description', '')}
                          for name, row in found.items()}, ensure_ascii=False))


def bind_script(script, text, style_id, templates=None, *, add_missing=False, strict=False):
    found = mentions(text, style_id, templates)
    if not found:
        if strict and any(asset.get('animation_mode') == 'kit_media' for asset in script.get('assets', [])):
            raise ValueError('Kịch bản dùng nhân vật kit chưa được gọi bằng @ trong văn bản đầu vào.')
        return script
    for asset in script.get('assets', []):
        name = plain(asset.get('name', ''))
        aid = plain(asset.get('id', ''))
        row = found.get(name) or found.get(aid)
        if row:
            asset.update(kit_id=row['id'], render_mode='png', animation_mode='kit_media')
            asset.pop('template_id', None)
            asset.pop('preset_id', None)
    bound = {asset['id'] for asset in script['assets'] if asset.get('kit_id')}
    if add_missing:
        for handle, row in found.items():
            if row['id'] not in {asset.get('kit_id') for asset in script['assets']}:
                aid = handle.replace('-', '_')
                if any(asset['id'] == aid for asset in script['assets']):
                    aid = 'kit_' + row['id'][:12]
                script['assets'].append({'id': aid, 'name': row['name'], 'category': 'character',
                                         'description': row.get('description', row['name']),
                                         'kit_id': row['id'], 'render_mode': 'png',
                                         'animation_mode': 'kit_media'})
                bound.add(aid)
    if len({script_asset.get('kit_id') for script_asset in script['assets']} & {row['id'] for row in found.values()}) < len(found):
        raise ValueError('Kịch bản chưa gắn đủ nhân vật @ từ thư viện kit.')
    if strict and any(asset.get('animation_mode') == 'kit_media' and asset.get('kit_id') not in
                      {row['id'] for row in found.values()} for asset in script['assets']):
        raise ValueError('Kịch bản dùng nhân vật kit chưa được gọi bằng @ trong văn bản đầu vào.')
    validate_cues(script)
    requested = {asset['id'] for asset in script['assets'] if asset.get('kit_id') in {row['id'] for row in found.values()}}
    if requested - {cue['assetId'] for phase in script['phases'] for cue in phase.get('character_media', [])}:
        raise ValueError('Kịch bản chưa mô tả tư thế/hành động cho nhân vật @.')
    return script


def validate_cues(script):
    bound = {asset['id'] for asset in script['assets'] if asset.get('animation_mode') == 'kit_media'}
    for phase in script['phases']:
        cues = phase.get('character_media', [])
        if not isinstance(cues, list):
            raise ValueError('character_media phải là danh sách.')
        for cue in cues:
            if cue.get('assetId') not in bound:
                raise ValueError('character_media phải tham chiếu nhân vật @ đã khai báo.')
            if cue.get('kind') not in ('pose', 'motion') or not str(cue.get('description', '')).strip():
                raise ValueError('Mỗi tư thế/hành động kit cần loại và mô tả rõ ràng.')
            if cue.get('view') not in ('front', 'side_left', 'side_right'):
                raise ValueError('Mỗi tư thế/hành động kit cần góc nhìn hợp lệ.')
            if not (isinstance(cue.get('start'), (int, float)) and isinstance(cue.get('end'), (int, float))
                    and 0 <= cue['start'] < cue['end'] <= phase['duration']):
                raise ValueError('Thời gian tư thế/hành động kit không hợp lệ.')
        visible = {a['target'] for a in phase.get('actions', []) if a.get('target') in bound}
        if visible - {cue['assetId'] for cue in cues}:
            raise ValueError(f'Phase {phase["id"]} thiếu mô tả tư thế/hành động cho nhân vật @.')
    return script


def _entries(config):
    entries = []
    for key, item in config.get('presets', {}).items():
        if item.get('kind') == 'image' and key != 'master':
            entries.append({'id': key, **item, 'kind': 'pose'})
    for key, item in config.get('animations', {}).items():
        entries.append({'id': key, **item, 'kind': 'motion'})
    return entries


def _choose(cue, entries, request):
    choices = [row for row in entries if row['kind'] == cue['kind'] and row.get('view') == cue['view']]
    if not choices:
        return None
    requested = plain(cue['description'])
    exact = [row for row in choices if requested == plain(row['description'])]
    if len(exact) == 1:
        return exact[0]
    prompt = ('Choose an existing character-media output only if its description fully '
              'performs the requested action or depicts the requested still pose. Match '
              'direction, view, expression and the substantive action. Synonyms are valid; '
              'a different action or mere component frame is not. Return JSON {"id": string|null}. '
              'No prose.\nREQUEST: ' + json.dumps(cue, ensure_ascii=False)
              + '\nCANDIDATES: ' + json.dumps([{'id': row['id'], 'description': row['description']}
                                                for row in choices], ensure_ascii=False))
    from plant_kurzge import extract_json
    selected = extract_json(request(prompt)).get('id')
    return next((row for row in choices if row['id'] == selected), None)


def _generate(style_id, kit_id, cue, storage, templates, emit):
    with kit_lock(storage, style_id, kit_id):
        public = Path(templates) / 'style_kits' / style_id / kit_id / 'kit'
        config_path = public / 'character_presets.json'
        if config_path.is_file():
            config = json.loads(config_path.read_text(encoding='utf-8'))
            exact = [row for row in _entries(config) if row['kind'] == cue['kind']
                     and row.get('view') == cue['view']
                     and plain(row['description']) == plain(cue['description'])]
            if exact and _entry_files_available(public, exact[0]):
                return exact[0]
        return _generate_locked(style_id, kit_id, cue, storage, templates, emit)


def _generate_locked(style_id, kit_id, cue, storage, templates, emit):
    from backend.character_kit_studio import CharacterKitStudio, read_json, run_direct_chat
    manager = CharacterKitStudio(templates, storage=storage)
    try:
        directory = manager.ensure_workspace(style_id, kit_id)
        root = directory / 'kit'
        if not (root / 'source.png').is_file():
            raise ValueError(f'Kit {kit_id} thiếu ảnh gốc. Hãy tải lại ảnh gốc cho nhân vật trước khi dựng.')
        request = {'id': uuid.uuid4().hex,
                   'text': ('Tạo GIF hành động: ' if cue['kind'] == 'motion' else 'Tạo ảnh tư thế tĩnh: ')
                           + cue['description'] + '. Góc nhìn: ' + cue['view'],
                   'basePresetId': None, 'sourceOnly': True, 'history': [], 'createdAt': now()}
        manager.prepare_source(directory, read_json(directory / 'image.json'))
        result = run_direct_chat(root, request, emit=emit)
        if result.get('operation') != 'create' or bool(result.get('animation')) != (cue['kind'] == 'motion'):
            raise ValueError('AI chưa tạo đúng loại ảnh/GIF được yêu cầu.')
        manager.publish(style_id, kit_id, result)
        manager.rebuild_index(style_id)
        config = read_json(root / 'character_presets.json')
        selected = next(row for row in _entries(config) if row['id'] ==
                        (result['turnId'] if cue['kind'] == 'motion' else result['presetId']))
        return selected
    finally:
        manager.close()


def _frames(root, entry):
    if entry['kind'] == 'pose':
        return [entry['image']], [100]
    return [frame['image'] for frame in entry['frames']], [frame.get('durationMs', 100) for frame in entry['frames']]


def _entry_files_available(root, entry):
    try:
        paths, _ = _frames(root, entry)
        return bool(paths) and all(safe_file(root, relative).is_file() for relative in paths)
    except (KeyError, ValueError, FileNotFoundError):
        return False


def prepare_media(script, context, output, *, request=None, templates=None, emit=lambda message: None):
    """Resolve and snapshot media; called before scenes are compiled."""
    from plant_kurzge import request_text
    request = request or request_text
    output = Path(output).resolve()
    assets = {a['id']: a for a in script['assets'] if a.get('animation_mode') == 'kit_media'}
    if not assets:
        return [], {}
    templates = Path(templates or TEMPLATES)
    validate_cues(script)
    style_id = context['id']
    definitions, rows = {}, []
    for phase in script['phases']:
        for index, cue in enumerate(phase.get('character_media', [])):
            aid = cue['assetId']
            if aid not in assets:
                raise ValueError('Tư thế/hành động kit tham chiếu nhân vật không hợp lệ.')
            kit_id = assets[aid]['kit_id']
            public = Path(templates) / 'style_kits' / style_id / kit_id / 'kit'
            config_file = public / 'character_presets.json'
            if not config_file.is_file():
                raise ValueError(f'Kit {kit_id} không có cấu hình đã xuất bản.')
            config = json.loads(config_file.read_text(encoding='utf-8'))
            entry = _choose(cue, _entries(config), request)
            if entry and entry.get('status') != 'review_passed':
                raise ValueError(f'Kết quả "{entry.get("name", entry["id"])}" của kit {config["character"]["name"]} cần chỉnh sửa trước khi dùng cho video.')
            if entry and not _entry_files_available(public, entry):
                entry = None
            if entry is None:
                entry = _generate(style_id, kit_id, cue, output.parent.parent, templates, emit)
                if entry.get('status') != 'review_passed':
                    raise ValueError(f'Kết quả mới cho kit {config["character"]["name"]} cần chỉnh sửa trước khi dùng cho video.')
                config = json.loads(config_file.read_text(encoding='utf-8'))
            cue_id = f'p{phase["id"]}_{index}'
            target = definitions.setdefault(aid, {'assetId': aid, 'kitId': kit_id, 'cues': {}})
            frame_ids = []
            paths, durations = _frames(public, entry)
            for relative in paths:
                source = safe_file(public, relative)
                raw = source.read_bytes()
                info = validate_png(raw, transparent=True) if source.suffix == '.png' else None
                if info is None:
                    raise ValueError('Khung hình kit phải là PNG.')
                digest = hashlib.sha256(raw).hexdigest()
                frame_id = 'kitmedia_' + kit_id[:8] + '_' + digest[:16]
                destination = output / 'assets/characters/media' / (digest + '.png')
                atomic_write(destination, raw)
                frame_ids.append(frame_id)
                if not any(row['id'] == frame_id for row in rows):
                    rows.append({**info, 'id': frame_id, 'assetId': aid, 'file': destination.relative_to(output).as_posix(),
                                 'sha256': digest, 'display_size': info['size'], 'transparent': True,
                                 'role': 'kit_media_frame', 'pose': entry['description']})
            target['cues'][cue_id] = {'kind': cue['kind'], 'description': entry['description'],
                                       'frames': frame_ids, 'durations': durations,
                                       'loop': bool(entry.get('loop', False))}
            cue['media_id'] = cue_id
    if definitions:
        atomic_write(output / MANIFEST, json.dumps(definitions, ensure_ascii=False, sort_keys=True).encode())
    return rows, definitions


def load_media(output, script, metadata):
    output = Path(output).resolve()
    if not any(a.get('animation_mode') == 'kit_media' for a in script['assets']):
        return {}
    definitions = json.loads((output / MANIFEST).read_text(encoding='utf-8'))
    rows = {row['id']: row for row in metadata if row.get('role') == 'kit_media_frame'}
    for aid, definition in definitions.items():
        for cue in definition['cues'].values():
            for frame_id in cue['frames']:
                row = rows[frame_id]
                path = (output / row['file']).resolve()
                if not path.is_relative_to(output / 'assets') or hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
                    raise ValueError('Ảnh kit đã thay đổi sau khi chuẩn bị đồ họa.')
    return definitions
