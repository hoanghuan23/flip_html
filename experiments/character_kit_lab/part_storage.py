"""Organized kit assets, shared immutable parts and migration from older layouts."""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re

GROUPS = {'head': 'HEAD', 'suit': 'SUIT', 'arm_L': 'HAND', 'arm_R': 'HAND', 'legs_pair': 'LEG'}
LEGACY_BASE = {
    'SUIT/DEFAULT/torso_front.png': 'SUIT/torso_front.png',
    'HAND/07_ARM/down_L.png': 'HAND/front_down_L.png',
    'HAND/07_ARM/down_R.png': 'HAND/front_down_R.png',
    'HAND/07_ARM/up_L.png': 'HAND/front_up_L.png',
    'HAND/07_ARM/up_R.png': 'HAND/front_up_R.png',
    'HAND/02_GESTURE/wave_R.png': 'HAND/front_wave_R.png',
    'HAND/02_GESTURE/point_R.png': 'HAND/front_point_R.png',
    'LEG/01_PAIRS/stand_front.png': 'LEG/stand_front.png',
}
PRIVATE_DIRS = {'_chat': 'chat', '_cache': 'cache', 'prompts': 'prompts', 'responses': 'responses',
                '_arm_candidates': 'arm_candidates', '_part_candidates': 'part_candidates',
                'arm_candidates': 'arm_candidates', 'part_candidates': 'part_candidates',
                '_storage_backup': 'backups', '_deleted_presets': 'deleted_presets'}
PRIVATE_FILES = {'experiment.json', 'identity.json', 'landmarks.json', 'token_usage.json', 'parts_sheet.png'}


def work_dir(output):
    output = Path(output)
    return output if '_internal' in output.parts else output / '_internal'


def custom_part_path(slot, turn_id):
    if slot not in GROUPS or not re.fullmatch(r'[a-f0-9]{32}', turn_id):
        raise ValueError('Bộ phận hoặc ID phiên bản không hợp lệ.')
    return f'parts/{GROUPS[slot]}/{slot}_{turn_id[:12]}.png'


def layer_path(relative):
    return '_internal/layers/' + relative.removeprefix('parts/')


def canonical_path(relative):
    """Translate old public paths and processing directories, without touching file contents."""
    if relative == '_part_aliases.json':
        return '_internal/path_aliases.json'
    if relative in PRIVATE_FILES:
        return '_internal/' + relative
    first, separator, tail = relative.partition('/')
    if first in PRIVATE_DIRS:
        if first == '_chat':
            tail = '/'.join(PRIVATE_DIRS.get(part, part) for part in tail.split('/'))
        return '_internal/' + PRIVATE_DIRS[first] + (separator + tail if separator else '')
    if first == 'assembled':
        return 'previews/' + tail
    if first == 'animations':
        return 'previews/animations/' + tail
    if relative == 'contact_sheet.png':
        return 'previews/contact_sheet.png'
    if first == 'layers':
        return layer_path(canonical_path(tail))
    if first == 'CUSTOM':
        custom = re.fullmatch(r'([a-f0-9]{32})/(head|suit|arm_L|arm_R|legs_pair)\.png', tail)
        return custom_part_path(custom[2], custom[1]) if custom else relative
    if first in set(GROUPS.values()):
        part = LEGACY_BASE.get(relative, relative)
        custom = re.fullmatch(r'(HEAD|HAND|LEG|SUIT)/custom_([a-f0-9]{32})_(head|suit|arm_L|arm_R|legs_pair)\.png', part)
        return custom_part_path(custom[3], custom[2]) if custom else 'parts/' + part
    return relative


def rewrite_paths(value, aliases):
    def mapped(text):
        if text in aliases:
            return aliases[text]
        if '/files/' in text:
            prefix, relative = text.split('/files/', 1)
            return prefix + '/files/' + aliases.get(relative, relative)
        return text
    if isinstance(value, str):
        return mapped(value)
    if isinstance(value, list):
        return [rewrite_paths(item, aliases) for item in value]
    if isinstance(value, dict):
        return {mapped(key): rewrite_paths(item, aliases) for key, item in value.items()}
    return value


@contextmanager
def migration_lock(root):
    import fcntl
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Bộ kit đang được xử lý. Hãy chờ hoàn tất trước khi chuyển thư mục.') from error
        yield


def same_part(left, right):
    """Sharing pixels also requires the same canvas placement and joint geometry; order belongs to the preset."""
    keys = ('role', 'sha256', 'full_sha256', 'canvas_offset', 'size', 'anchor_canvas', 'pivot', 'full_canvas', 'view')
    return all(left.get(key) == right.get(key) for key in keys)


def shared_part(root, cropped, full, metadata, candidates):
    """Find an intact public asset with identical pixels and placement."""
    for relative, existing in candidates.items():
        if relative.startswith('parts/') and same_part(metadata, existing):
            from .catalog import safe_file
            if (safe_file(root, relative).read_bytes() == cropped and
                    safe_file(root, existing['source_layer']).read_bytes() == full):
                return relative, {**existing, **metadata, 'source_layer': existing['source_layer']}
    return None


def store_part(root, slot, turn_id, cropped, full, metadata, candidates):
    """Return an existing compatible asset, or write one immutable pair of PNGs."""
    from .pipeline import sha, write_bytes
    metadata = {**metadata, 'sha256': sha(cropped), 'full_sha256': sha(full)}
    shared = shared_part(root, cropped, full, metadata, candidates)
    if shared:
        return shared
    relative = custom_part_path(slot, turn_id)
    full_relative = layer_path(relative)
    for path, data in ((Path(root) / relative, cropped), (Path(root) / full_relative, full)):
        if path.exists() and path.read_bytes() != data:
            raise ValueError('Ảnh đích đã có nội dung khác; dừng để giữ dữ liệu.')
        write_bytes(path, data)
    return relative, {**metadata, 'source_layer': full_relative, 'turn_id': turn_id, 'part_key': None}


def compact_parts(root, aliases, documents, backup):
    """Share exact copies and put distinct, unused historical assets in the private archive."""
    from .pipeline import write_bytes, write_json
    layout_path, config_path = root / 'layout.json', root / 'character_presets.json'
    if not layout_path.exists() or not config_path.exists():
        return 0
    layout, config = json.loads(layout_path.read_text()), json.loads(config_path.read_text())
    active = {relative for preset in config['presets'].values() for relative in preset['parts'].values()}
    replacements, unique, removals = {}, {}, []
    # Prefer assets used by retained presets when a deleted version contains the same PNGs.
    for relative, meta in sorted(layout['parts'].items(), key=lambda item: (item[0] not in active, item[0])):
        cropped, full = root / relative, root / meta['source_layer']
        if not cropped.is_file() or not full.is_file():
            continue
        digest = hashlib.sha256(cropped.read_bytes()).hexdigest()
        full_digest = hashlib.sha256(full.read_bytes()).hexdigest()
        if digest != meta.get('sha256') or full_digest != meta.get('full_sha256'):
            raise ValueError('Ảnh nguồn không khớp metadata; dừng gom ảnh trùng.')
        match = next((other for other, prior in unique.items() if same_part(meta, prior)), None)
        if match is None:
            unique[relative] = meta
        else:
            replacements[relative] = match
            replacements[meta['source_layer']] = unique[match]['source_layer']
            removals.extend([cropped, full])
    active = {replacements.get(relative, relative) for relative in active}
    moves = []
    for relative, meta in unique.items():
        if relative in active or not relative.startswith('parts/'):
            continue
        archived = '_internal/archive/' + relative
        archived_layer = '_internal/archive/layers/' + relative.removeprefix('parts/')
        replacements[relative] = archived
        replacements[meta['source_layer']] = archived_layer
        moves.extend([(root / relative, root / archived), (root / meta['source_layer'], root / archived_layer)])
    # Preflight every archive destination before changing any references.
    for source, target in moves:
        if target.exists() and target.read_bytes() != source.read_bytes():
            raise ValueError('Ảnh lưu trữ đã có nội dung khác; dừng để giữ dữ liệu.')
    for source, target in moves:
        write_bytes(target, source.read_bytes())
    for old in list(replacements):
        while replacements.get(replacements[old]) and replacements[old] != replacements[replacements[old]]:
            replacements[old] = replacements[replacements[old]]
    changed = 0
    for path in documents:
        if not path.exists():
            continue
        old = json.loads(path.read_text())
        new = rewrite_paths(old, replacements)
        if new != old:
            relative = path.relative_to(root) if path.is_relative_to(root) else Path('job-chat.json')
            saved = backup / relative
            if not saved.exists():
                write_bytes(saved, path.read_bytes())
            write_json(path, new)
            changed += 1
    gallery = root / 'index.html'
    if gallery.exists():
        page = gallery.read_text()
        for old, new in replacements.items():
            page = page.replace('"' + old + '"', '"' + new + '"')
        write_bytes(gallery, page.encode())
    aliases.update(replacements)
    for old in list(aliases):
        aliases[old] = replacements.get(aliases[old], aliases[old])
    for path in set(removals + [source for source, target in moves]):
        if path.exists():
            path.unlink()
    return changed


def migrate_kit(root):
    """Preflight collisions, relocate files, update references, then retire old paths.

    Snapshots of changed documents live under _internal/backups/organized-v2.
    Cache recipes, prompts, API responses and PNG bytes remain intact.
    """
    from .pipeline import write_bytes, write_json
    root = Path(root).resolve()
    marker = root / '_internal/experiment.json'
    if not marker.exists():
        marker = root / 'experiment.json'
    if not marker.is_file():
        return {'files': 0, 'documents': 0}
    if json.loads(marker.read_text())['kind'] != 'character-kit-lab-v1':
        raise ValueError('Folder này không phải bộ kit của Character Kit Lab.')
    with migration_lock(root):
        version = root / '_internal/storage_version.json'
        if version.exists() and json.loads(version.read_text()).get('version') == 2:
            return {'files': 0, 'documents': 0}
        paths = sorted(path for path in root.rglob('*') if path.is_file() and path.name != '.lock')
        if any(path.is_symlink() or not path.resolve().is_relative_to(root) for path in paths):
            raise ValueError('File trong bộ kit nằm ngoài folder kit.')
        if (root / 'layout.json').exists():
            from .catalog import safe_file
            layout = json.loads((root / 'layout.json').read_text())
            for relative, meta in layout['parts'].items():
                for name, key in ((relative, 'sha256'), (meta['source_layer'], 'full_sha256')):
                    path = safe_file(root, name)
                    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != meta.get(key):
                        raise ValueError('Ảnh nguồn không khớp metadata; dừng chuyển để giữ dữ liệu.')
        old_alias = root / '_part_aliases.json'
        alias_path = root / '_internal/path_aliases.json'
        aliases = json.loads((alias_path if alias_path.exists() else old_alias).read_text()) if alias_path.exists() or old_alias.exists() else {}
        moves, destinations = [], {}
        for path in paths:
            old = path.relative_to(root).as_posix()
            new = canonical_path(old)
            if new == old:
                continue
            target = root / new
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if ((target.exists() and target.read_bytes() != path.read_bytes()) or
                    (new in destinations and destinations[new] != digest)):
                raise ValueError(f'Ảnh đích đã có nội dung khác: {new}. Dừng để giữ nguyên dữ liệu.')
            destinations[new] = digest
            moves.append((path, target))
            aliases[old] = new
        # Flatten aliases inherited from earlier storage layouts.
        for old in list(aliases):
            target = canonical_path(aliases[old])
            visited = {old}
            while target in aliases and target not in visited:
                visited.add(target)
                target = aliases[target]
            aliases[old] = target
        for source, target in moves:
            if not target.exists():
                write_bytes(target, source.read_bytes())
        documents = [root / name for name in ('character_presets.json', 'layout.json', 'report.json')]
        documents += list((root / '_internal/chat').rglob('result.json'))
        documents += list((root / '_internal/chat').rglob('context.json'))
        documents += list((root / 'previews/animations').glob('*/animation.json'))
        # Web conversation URLs live next to the kit.
        if (root.parent / 'chat.json').exists():
            documents.append(root.parent / 'chat.json')
        changed = 0
        backup = root / '_internal/backups/organized-v2'
        for path in documents:
            if not path.exists():
                continue
            old = json.loads(path.read_text())
            new = rewrite_paths(old, aliases)
            if old != new:
                relative = path.relative_to(root) if path.is_relative_to(root) else Path('job-chat.json')
                saved = backup / relative
                if not saved.exists():
                    write_bytes(saved, path.read_bytes())
                write_json(path, new)
                changed += 1
        gallery = root / 'index.html'
        if gallery.exists():
            old = gallery.read_text(encoding='utf-8')
            new = old
            for source, target in sorted(aliases.items(), key=lambda row: -len(row[0])):
                new = new.replace('"' + source + '"', '"' + target + '"')
            if old != new:
                write_bytes(backup / 'index.html', gallery.read_bytes())
                write_bytes(gallery, new.encode())
                changed += 1
        changed += compact_parts(root, aliases, documents, backup)
        write_json(alias_path, aliases)
        # All destinations and references are in place before retiring old files.
        for source, target in moves:
            source.unlink()
        for directory in sorted((p for p in root.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass
        if gallery.exists() and (root / 'layout.json').exists() and (root / 'character_presets.json').exists():
            from .pipeline import gallery as write_gallery
            config = json.loads((root / 'character_presets.json').read_text())
            report = json.loads((root / 'report.json').read_text()) if (root / 'report.json').exists() else {}
            write_gallery(root, config['character']['name'], config, (), report.get('status', 'awaiting_visual_review'))
        write_json(version, {'version': 2})
        return {'files': len(moves), 'documents': changed}


def main():
    parser = argparse.ArgumentParser(description='Gom ảnh vào parts/, previews/ và _internal/; không gọi AI.')
    parser.add_argument('--kit', type=Path)
    parser.add_argument('--runs', type=Path, default=Path(__file__).resolve().parent / 'runs/web')
    args = parser.parse_args()
    for root in [args.kit] if args.kit else sorted(args.runs.glob('*/kit')):
        job_path = root.parent / 'job.json'
        if job_path.exists() and json.loads(job_path.read_text()).get('status') in ('running', 'queued'):
            print(f'Bỏ qua lượt đang chạy: {root.parent.name}')
            continue
        result = migrate_kit(root)
        print(f'{root.parent.name}: {result["files"]} file, {result["documents"]} tài liệu cập nhật.')


if __name__ == '__main__':
    main()
