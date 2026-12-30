"""Readable character folders with stable IDs and legacy storage migration."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import time
import unicodedata

from image_asset_generator import atomic_write

SHARED_LIBRARY = 'shared'
KIT_ID = re.compile(r'[a-f0-9]{32}')
STYLE_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')


def library_root(templates):
    return Path(templates) / 'character_kits'


def character_slug(filename):
    stem = Path(filename.replace('\\', '/').rsplit('/', 1)[-1]).stem
    value = unicodedata.normalize('NFKD', stem.lower().replace('đ', 'd'))
    value = value.encode('ascii', 'ignore').decode('ascii')
    slug = re.sub(r'[^a-z0-9]+', '-', value).strip('-')[:80].rstrip('-') or 'nhan-vat'
    if re.fullmatch(r'con|prn|aux|nul|com[1-9]|lpt[1-9]', slug):
        slug += '-nv'
    return slug


def allocate_character_folder(templates, filename, work_root=None):
    """Reserve a readable folder, adding a number only when the name is taken."""
    templates = Path(templates)
    root = library_root(templates)
    slug = character_slug(filename)
    with library_lock(templates):
        root.mkdir(parents=True, exist_ok=True)
        number = 1
        while True:
            folder = slug if number == 1 else f'{slug}-{number}'
            target = root / folder
            if not target.exists() and not target.is_symlink() and not (
                    work_root is not None and (Path(work_root) / folder).exists()):
                target.mkdir()
                return target
            number += 1


def kit_metadata(root):
    """Read committed metadata; folder names are independent of character IDs."""
    root = Path(root)
    for filename in ('image.json', 'ai.json'):
        for path in sorted(root.glob('*/' + filename)):
            if (path.is_symlink() or path.parent.is_symlink()
                    or not path.resolve().is_relative_to(root.resolve())):
                continue
            try:
                item = json.loads(path.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError):
                continue
            if isinstance(item, dict) and KIT_ID.fullmatch(item.get('id', '')):
                yield path, item


def kit_path(root, kit_id, *related_roots):
    """Resolve stable API IDs to named folders, including legacy UUID folders."""
    if not isinstance(kit_id, str) or not KIT_ID.fullmatch(kit_id):
        raise FileNotFoundError
    root = Path(root)
    folders = {path.parent.name for base in (root, *related_roots)
               for path, item in kit_metadata(base) if item['id'] == kit_id}
    if len(folders) > 1:
        raise ValueError(f'Có nhiều thư mục nhân vật cùng ID {kit_id}.')
    path = root / next(iter(folders), kit_id)
    if (path.is_symlink() or (path / 'kit').is_symlink()
            or not path.resolve().is_relative_to(root.resolve())):
        raise FileNotFoundError
    # A filename consisting of another kit's UUID must not alias that kit.
    for filename in ('image.json', 'ai.json'):
        metadata = path / filename
        if metadata.is_symlink():
            raise FileNotFoundError
        if metadata.is_file():
            item = json.loads(metadata.read_text(encoding='utf-8'))
            if not isinstance(item, dict) or item.get('id') != kit_id:
                raise FileNotFoundError
    return path


def legacy_styles(templates):
    path = library_root(templates) / 'legacy_styles.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []


def _write(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'))


@contextmanager
def library_lock(templates):
    templates.mkdir(parents=True, exist_ok=True)
    with (templates / '.character-library.lock').open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            if not handle.tell():
                handle.write(b'0')
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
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


def _buckets(root):
    return sorted(path for path in root.glob('*') if path.is_dir()
                  and not KIT_ID.fullmatch(path.name) and STYLE_ID.fullmatch(path.name)
                  and not (path / 'image.json').exists() and not (path / 'ai.json').exists()
                  and not (path / 'kit').is_dir())


def migrate_character_storage(templates, storage=None):
    """Move legacy kits without overwriting data; rerunning completes partial moves.

    Media files move unchanged. Metadata and cached absolute paths are updated
    after moving, while old style API aliases remain usable by stable kit ID.
    """
    templates = Path(templates).resolve()
    public = library_root(templates)
    old_public = templates / 'style_kits'
    work = (Path(storage).resolve() if storage else templates) / 'character_kit_requests'
    if not old_public.exists() and not _buckets(work):
        return
    with library_lock(templates):
        moves, aliases, indexes, buckets = [], set(legacy_styles(templates)), [], []
        for source_root, target_root in ((old_public, public), (work, work)):
            if source_root.is_symlink() or target_root.is_symlink():
                raise ValueError('Thư mục thư viện nhân vật không được là symlink.')
            for bucket in _buckets(source_root):
                if bucket.is_symlink():
                    raise ValueError('Thư mục nhân vật cũ không được là symlink.')
                aliases.add(bucket.name)
                buckets.append(bucket)
                index = bucket / 'index.json'
                if source_root == old_public and index.is_file():
                    indexes.extend(json.loads(index.read_text(encoding='utf-8')).get('characters', []))
                for source in sorted(bucket.iterdir()):
                    if KIT_ID.fullmatch(source.name) and source.is_dir():
                        if source.is_symlink() or any(path.is_symlink() for path in source.rglob('*')):
                            raise ValueError(f'Nhân vật {source.name} chứa symlink; chưa chuyển dữ liệu.')
                        moves.append((source, target_root / source.name))
        # Check every target before the first move. Duplicate IDs require manual
        # resolution; choosing one would silently lose another character's data.
        targets = set()
        for source, target in moves:
            if target in targets or target.exists():
                raise ValueError(f'Trùng ID nhân vật {source.name}; chưa chuyển dữ liệu.')
            targets.add(target)
        if not moves and not buckets:
            return
        _write(public / 'legacy_styles.json', sorted(aliases))
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)

        # These substitutions also repair metadata after a process stopped
        # between a directory move and its metadata update.
        path_patterns = [
            (re.compile(re.escape(old_public.as_posix()) + r'/[A-Za-z0-9_-]+/([a-f0-9]{32})(?=/|$)'), public.as_posix()),
            (re.compile(re.escape(work.as_posix()) + r'/[A-Za-z0-9_-]+/([a-f0-9]{32})(?=/|$)'), work.as_posix()),
        ]
        def rewrite(value):
            if isinstance(value, dict):
                return {key: SHARED_LIBRARY if key == 'styleId' else rewrite(item)
                        for key, item in value.items()}
            if isinstance(value, list):
                return [rewrite(item) for item in value]
            if isinstance(value, str):
                if value.startswith((str(old_public), str(work))):
                    value = value.replace('\\', '/')
                value = re.sub(r'/api/styles/[A-Za-z0-9_-]+/kits/', '/api/styles/shared/kits/', value)
                for pattern, target in path_patterns:
                    value = pattern.sub(lambda match: target + '/' + match[1], value)
            return value
        for root in (public, work):
            for directory in root.glob('*'):
                if not KIT_ID.fullmatch(directory.name) or not directory.is_dir() or directory.is_symlink():
                    continue
                for path in directory.rglob('*.json'):
                    if path.is_symlink():
                        continue
                    try:
                        before = json.loads(path.read_text(encoding='utf-8'))
                    except (ValueError, UnicodeError):
                        continue  # Preserve damaged old cache files for inspection.
                    after = rewrite(before)
                    if after != before:
                        _write(path, after)
        existing = public / 'index.json'
        if existing.is_file():
            indexes.extend(json.loads(existing.read_text(encoding='utf-8')).get('characters', []))
        if indexes:
            _write(existing, {'version': 1, 'styleId': SHARED_LIBRARY,
                              'characters': list({row['id']: row for row in indexes}.values())})
        for bucket in buckets:
            index = bucket / 'index.json'
            if bucket.parent == old_public and index.is_file():
                index.unlink()  # Derived indexes have been combined above.
            if not any(bucket.iterdir()):
                bucket.rmdir()
        if old_public.is_dir() and not any(old_public.iterdir()):
            old_public.rmdir()


def character_catalog(root):
    index = Path(root) / 'index.json'
    if not index.is_file() or index.is_symlink():
        return []
    data = json.loads(index.read_text(encoding='utf-8'))
    return [row for row in data.get('characters', []) if KIT_ID.fullmatch(row.get('id', ''))]


@contextmanager
def kit_lock(storage, style_id, kit_id):
    """Serialize library writes across preview, edit and kit workers."""
    if not isinstance(kit_id, str) or not re.fullmatch(r'[a-f0-9]{32}', kit_id):
        raise ValueError('ID nhân vật không hợp lệ.')
    path = Path(storage) / 'character_kit_locks' / (kit_id + '.lock')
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


def default_character_kits(style):
    return style.get('preset', {}).get('default_character_kits', {}) if isinstance(style, dict) else {}
