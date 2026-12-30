"""Shared character jobs using the main application image pipeline."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import copy
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.character_kit.pipeline import load_source, sha, write_bytes, write_json
from backend.character_kit.chat import run_chat
from backend.character_kit import prompts
from backend.character_kit.catalog import custom_results, motion_frame_ids, preset_output_id, safe_file
from backend.character_kit.lookup import parse_search, search_library
from character_library import SHARED_LIBRARY, allocate_character_folder, kit_metadata, kit_path, library_root, migrate_character_storage
from .jobs import now
from .character_kit_artwork import artwork_framing, motion_framing
from .users import run_in_slot
from .state import PgState, job_state
from token_usage import capture_calls

BUSY = {'queued', 'running'}


def read_json(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def resolved_path(path):
    """Normalize Windows extended paths before containment checks."""
    value = str(path.resolve())
    if value.startswith('\\\\?\\UNC\\'):
        value = '\\\\' + value[8:]
    elif value.startswith('\\\\?\\'):
        value = value[4:]
    return Path(value)


class KitChat(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=4000)
    basePresetId: str | None = Field(default=None, max_length=100)


def allowed_file(relative):
    if relative in {'source.png', 'master.png', 'character_presets.json', 'report.json'}:
        return True
    return bool(re.fullmatch(
        r'previews/[^/.][^/]*\.png|previews/animations/[a-f0-9]{32}/(?:sprites\.png|contact_sheet\.png|animation\.json)',
        relative))


def published_preview_paths(config):
    paths = {preset['image'] for preset in config.get('presets', {}).values()
             if preset.get('kind') == 'image' and preset.get('image') != 'master.png'}
    for animation in config.get('animations', {}).values():
        paths.update(animation_preview_paths(animation))
    return paths


def animation_preview_paths(animation):
    return {animation['sprite'], animation['manifest'], *(frame['image'] for frame in animation['frames'])}


def prune_previews(root, paths):
    previews = root / 'previews'
    if previews.is_symlink() or not previews.is_dir():
        return
    for path in previews.rglob('*'):
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            if allowed_file(relative) and relative not in paths:
                path.unlink()
    for path in sorted((path for path in previews.rglob('*') if not path.is_symlink() and path.is_dir()),
                       key=lambda path: len(path.parts), reverse=True):
        if not any(path.iterdir()):
            path.rmdir()
    if not any(previews.iterdir()):
        previews.rmdir()


def animation_urls(animation, prefix):
    result = {key: value for key, value in animation.items() if key != 'gif'}
    return {**result, 'sprite': prefix + animation['sprite'], 'manifest': prefix + animation['manifest'],
            'frames': [{**frame, 'image': prefix + frame['image']} for frame in animation['frames']]}


def chat_animation(message, animations):
    if message['role'] == 'assistant' and message.get('image'):
        return message.get('animation') or animations.get(message['id'].removeprefix('assistant-'))
    return message.get('animation')


def run_direct_chat(*args, **kwargs):
    return run_chat(*args, **kwargs, reference_only=True)


class CharacterKitStudio:
    def __init__(self, templates, *, storage=None, chat_runner=run_direct_chat, recover=True):
        self.root = library_root(Path(templates).resolve())
        self.work_root = (Path(storage).resolve() if storage else self.root.parent) / 'character_kit_requests'
        migrate_character_storage(templates, self.work_root.parent)
        self.state = job_state(self.work_root.parent, 'character_kits')
        self.chat_runner = chat_runner
        self.lock = threading.RLock()
        self.closed = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='character-kit')
        if not recover:
            # A preview worker only publishes its kit. Startup recovery belongs to the server.
            return
        if isinstance(self.state, PgState):
            for job in self.state.list():
                if job['status'] in BUSY:
                    job = self.state.read(job['id'])
                    self.state.replay_calls(job['id'], self.workspace_directory(job['kitId']) / 'kit/_internal')
                    job.update(status='interrupted', updatedAt=now(),
                               error='Máy chủ đã khởi động lại. Bấm Tạo lại để hoàn thành lượt đã lưu.')
                    self.set_assistant(job, job['messages'], status='interrupted', text=job['error'])
                    self.state.write(job['id'], job)
        else:
            for base in (self.root, self.work_root):
                for path in base.glob('*/job.json'):
                    if path.is_symlink() or not resolved_path(path).is_relative_to(resolved_path(base)):
                        continue
                    job = read_json(path)
                    if job['status'] in BUSY:
                        job.update(status='interrupted', updatedAt=now(),
                                   error='Máy chủ đã khởi động lại. Bấm Tạo lại để hoàn thành lượt đã lưu.')
                        write_json(path, job)
                        self.update_assistant(path.parent, job, status='interrupted', text=job['error'])
        for metadata_path in self.root.glob('*/outputs.json'):
            metadata = read_json(metadata_path, {})
            if any(value.get('hidden') for value in metadata.values()):
                try:
                    image = (read_json(metadata_path.parent / 'ai.json')
                             or read_json(metadata_path.parent / 'image.json', {}))
                    self.sync_public(SHARED_LIBRARY, image['id'])
                except (FileNotFoundError, KeyError, OSError, ValueError):
                    pass  # A damaged old kit must not prevent other kits from loading.
        self.rebuild_library()

    @property
    def stopping(self):
        return self.closed

    def library_style(self, style_id, kit_id):
        if (not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', style_id)
                or not re.fullmatch(r'[a-f0-9]{32}', kit_id)):
            raise FileNotFoundError
        return SHARED_LIBRARY

    def public_directory(self, kit_id):
        return kit_path(self.root, kit_id, self.work_root)

    def workspace_directory(self, kit_id):
        return kit_path(self.work_root, kit_id, self.root)

    def rebuild_library(self):
        self.rebuild_index(SHARED_LIBRARY)

    def directory(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', style_id) or not re.fullmatch(r'[a-f0-9]{32}', kit_id):
            raise FileNotFoundError
        for base in (self.work_root, self.root):
            try:
                directory = kit_path(base, kit_id, self.root, self.work_root)
            except FileNotFoundError:
                continue
            if (not resolved_path(directory).is_relative_to(resolved_path(base)) or directory.is_symlink()
                    or (directory / 'kit').is_symlink()):
                raise FileNotFoundError
            if (directory / 'image.json').is_file() or (base == self.root and (directory / 'ai.json').is_file()):
                return directory
        raise FileNotFoundError

    def ensure_workspace(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        directory = self.directory(style_id, kit_id)
        if (directory / 'image.json').is_file():
            return directory
        # Published outputs remain usable if the separate processing cache is cleared.
        target = self.workspace_directory(kit_id)
        shutil.copytree(directory / 'kit', target / 'kit', dirs_exist_ok=True)
        write_json(target / 'image.json', read_json(directory / 'ai.json'))
        return target

    def create_reference(self, style_id, filename, raw):
        """Processing input lives outside the published library."""
        style_id = SHARED_LIBRARY
        with tempfile.TemporaryDirectory(prefix='kit-reference-') as temporary:
            path = Path(temporary) / 'upload'
            path.write_bytes(raw)
            source = load_source(path)
        with self.lock:
            if self.closed:
                raise HTTPException(503, 'Máy chủ đang dừng. Hãy thử lại.')
            kit_id = uuid.uuid4().hex
            public = allocate_character_folder(self.root.parent, filename, self.work_root)
            directory = self.work_root / public.name
            image = {'id': kit_id, 'styleId': style_id, 'origin': 'reference',
                     'name': Path(filename).stem.strip()[:80] or 'Nhân vật', 'filename': filename,
                     'folder': public.name,
                     'format': 'png', 'size': len(source), 'createdAt': now(),
                     'imageUrl': f'/api/styles/{style_id}/kits/{kit_id}/files/source.png'}
            try:
                write_bytes(directory / 'kit/source.png', source)
                write_json(directory / 'image.json', image)
                self.sync_public(style_id, kit_id)
                self.rebuild_index(style_id)
            except OSError:
                shutil.rmtree(directory, ignore_errors=True)
                shutil.rmtree(public, ignore_errors=True)
                raise
            return image

    def generated_items(self, style_id):
        with self.lock:
            style = self.root
            items = []
            names = {item['id'] for base in (style, self.work_root) for _, item in kit_metadata(base)}
            for kit_id in sorted(names):
                try:
                    directory = self.directory(style_id, kit_id)
                    item = read_json(self.public_directory(kit_id) / 'ai.json')
                    if item is None:
                        reference = read_json(directory / 'image.json')
                        if reference and reference.get('origin') == 'reference':
                            item = reference
                        else:
                            results = custom_results(directory / 'kit')
                            if not results:
                                continue
                            item = self.generated_metadata(style_id, kit_id, directory, results[-1]['image'])
                    outputs = [row for row in self.output_items(style_id, kit_id)
                               if row['status'] == 'review_passed']
                except FileNotFoundError:
                    # An incomplete old kit must not hide newer, usable kits.
                    continue
                if outputs:
                    if item.get('status') == 'needs_revision' or not allowed_file(item.get('preview') or ''):
                        item = {**item, **{key: outputs[-1][key] for key in
                                ('preview', 'imageUrl', 'format', 'size', 'filename', 'status')}}
                    items.append({**item, 'outputs': outputs})
            return sorted(items, key=lambda item: (item['createdAt'], item['id']))

    def session_items(self, style_id):
        """Chat sessions include unpublished references and published characters."""
        with self.lock:
            public = self.root
            work = self.work_root
            names = {item['id'] for base in (public, work) for _, item in kit_metadata(base)}
            sessions = []
            for kit_id in sorted(names):
                try:
                    directory = self.directory(style_id, kit_id)
                    published = read_json(self.public_directory(kit_id) / 'ai.json')
                    item = published or read_json(directory / 'image.json')
                    if item is None:
                        continue
                    chat = self.get_chat(directory, kit_id)
                    # An uploaded character is selectable before its first chat or generated pose.
                    if not published and item.get('origin') != 'reference' and not chat.get('messages'):
                        continue
                    job = self.get_job(directory, kit_id, {})
                    sessions.append({'id': kit_id, 'name': item['name'],
                                     'createdAt': item['createdAt'],
                                     'status': job.get('status', item.get('status', 'uploaded'))})
                except (FileNotFoundError, KeyError, json.JSONDecodeError):
                    continue
            return sorted(sessions, key=lambda item: (item['createdAt'], item['id']), reverse=True)

    def output_items(self, style_id, kit_id):
        """One library card per completed request; motion frames stay together."""
        style_id = self.library_style(style_id, kit_id)
        directory = self.directory(style_id, kit_id)
        public = self.public_directory(kit_id)
        root = public / 'kit'
        config = read_json(root / 'character_presets.json', {})
        metadata = self.output_metadata(style_id, kit_id)
        character = read_json(public / 'ai.json') or read_json(directory / 'image.json')
        results = {row['presetId']: row for row in custom_results(directory / 'kit')}
        frame_ids = motion_frame_ids(config)
        outputs = []

        original = directory / 'kit/source.png'
        if character.get('origin') in {'reference', 'ai'} and original.is_file():
            saved = metadata.get('original', {})
            if not saved.get('hidden'):
                outputs.append({**character, 'id': kit_id, 'outputId': 'original',
                                'name': saved.get('name') or character['name'] + ' - ảnh gốc',
                                'createdAt': saved.get('createdAt') or character['createdAt'],
                                'filename': 'source.png', 'format': 'png', 'size': original.stat().st_size,
                                'framing': artwork_framing(original), 'preview': 'source.png', 'status': 'review_passed',
                                'imageUrl': f'/api/styles/{style_id}/kits/{kit_id}/files/source.png'})

        def append(output_id, preset_id, relative, spec, *, motion=False):
            saved = metadata.get(output_id, {})
            if saved.get('hidden'):
                return
            path = safe_file(root, relative)
            result = results.get(preset_id, {})
            prefix = f'/api/styles/{style_id}/kits/{kit_id}/files/'
            motion_paths = [safe_file(root, frame['image']) for frame in spec['frames']] if motion else []
            framing = motion_framing(motion_paths) if motion else artwork_framing(path)
            size = sum(frame.stat().st_size for frame in set(motion_paths)) if motion else path.stat().st_size
            outputs.append({**character, 'id': kit_id, 'outputId': output_id, 'presetId': preset_id,
                            'name': saved.get('name') or spec.get('name') or result.get('name') or spec['description'][:80],
                            'createdAt': saved.get('createdAt') or result.get('createdAt') or character['createdAt'],
                            'filename': path.name, 'format': path.suffix[1:], 'size': size,
                            'framing': framing, 'status': spec.get('status', 'review_passed'),
                            'preview': relative,
                            'imageUrl': prefix + relative,
                            **({'animation': animation_urls(spec, prefix)} if motion else {})})

        for key, preset in config.get('presets', {}).items():
            if key != 'master' and key not in frame_ids and preset.get('kind') == 'image':
                append(preset_output_id(kit_id, key), key, preset['image'], preset)
        for turn, animation in config.get('animations', {}).items():
            first = animation['frames'][0]
            append(turn, first['presetId'], first['image'], animation, motion=True)
        return sorted(outputs, key=lambda item: (item['createdAt'], item['outputId']))

    def update_output(self, style_id, kit_id, output_id, *, name=None, hidden=False):
        style_id = self.library_style(style_id, kit_id)
        with self.lock:
            directory = self.directory(style_id, kit_id)
            self.idle(directory, kit_id)
            output = next((item for item in self.output_items(style_id, kit_id)
                           if item['outputId'] == output_id), None)
            if output is None:
                raise FileNotFoundError
            path = self.public_directory(kit_id) / 'outputs.json'
            metadata = read_json(path, {})
            metadata[output_id] = {**metadata.get(output_id, {}),
                                   'name': name or output['name'], 'createdAt': output['createdAt'],
                                   'hidden': hidden}
            write_json(path, metadata)
            if hidden:
                self.sync_public(style_id, kit_id)
                self.rebuild_index(style_id)
            return {**output, 'name': name or output['name']}

    def output_metadata(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        metadata = read_json(self.public_directory(kit_id) / 'outputs.json', {})
        deleted = read_json(self.workspace_directory(kit_id) / 'deleted_outputs.json', [])
        return {**metadata, **{output_id: {'hidden': True} for output_id in deleted}}

    def visible_config(self, kit_id, config, metadata):
        """Keep private results for chat history, but exclude deleted outputs from publication."""
        from .character_kit.composition import actor_contract

        visible = copy.deepcopy(config)
        hidden = {key for key, value in metadata.items() if value.get('hidden')}
        removed_frames = set()
        for turn in hidden:
            animation = visible.get('animations', {}).pop(turn, None)
            if animation:
                removed_frames.update(frame['presetId'] for frame in animation['frames'])
        visible['presets'] = {key: preset for key, preset in visible.get('presets', {}).items()
                              if key not in removed_frames and preset_output_id(kit_id, key) not in hidden}
        for item in (*visible['presets'].values(), *visible.get('animations', {}).values()):
            if 'composition' in item:
                contract = actor_contract(item['composition'])
                if contract is None:
                    item.pop('composition')
                else:
                    item['composition'] = contract
        if visible.get('default_preset') not in visible['presets']:
            visible['default_preset'] = next(iter(visible['presets']), None)
        return visible

    def sync_public(self, style_id, kit_id):
        """Publish live outputs and remove obsolete files from the shared library."""
        style_id = self.library_style(style_id, kit_id)
        directory = self.directory(style_id, kit_id)
        target = self.public_directory(kit_id)
        metadata_path = target / 'outputs.json'
        public_metadata = read_json(metadata_path, {})
        hidden = {key for key, value in public_metadata.items() if value.get('hidden')}
        if hidden:
            directory = self.ensure_workspace(style_id, kit_id)
            deleted_path = directory / 'deleted_outputs.json'
            deleted = set(read_json(deleted_path, [])) | hidden
            write_json(deleted_path, sorted(deleted))
            write_json(metadata_path, {key: value for key, value in public_metadata.items()
                                       if key not in hidden})
        source = directory / 'kit'
        config = read_json(source / 'character_presets.json', {})
        image = read_json(directory / 'image.json') or read_json(target / 'ai.json')
        if not config:
            config = {'version': 1, 'character': {'id': 'kit-' + kit_id, 'name': image['name'],
                                                'description': ''},
                      'presets': {}, 'animations': {}}
        metadata = self.output_metadata(style_id, kit_id)
        visible = self.visible_config(kit_id, config, metadata)
        frame_ids = motion_frame_ids(visible)
        has_outputs = any(key != 'master' and key not in frame_ids and preset.get('kind') == 'image'
                          for key, preset in visible['presets'].items()) or bool(visible.get('animations'))
        public_kit = target / 'kit'
        if public_kit.is_symlink() or not resolved_path(public_kit).is_relative_to(resolved_path(self.root)):
            raise FileNotFoundError
        reference = source / 'source.png'
        has_reference = (image.get('origin') == 'reference' and reference.is_file()
                         and not metadata.get('original', {}).get('hidden'))
        if not has_outputs and not has_reference:
            (target / 'ai.json').unlink(missing_ok=True)
            if public_kit.is_dir():
                prune_previews(public_kit, set())
                for relative in ('source.png', 'master.png', 'character_presets.json', 'report.json'):
                    (public_kit / relative).unlink(missing_ok=True)
                if not any(public_kit.iterdir()):
                    public_kit.rmdir()
            return
        for animation in visible.get('animations', {}).values():
            animation.pop('gif', None)
        paths = published_preview_paths(visible)
        published_reference = public_kit / 'source.png'
        if reference.is_file() and not metadata.get('original', {}).get('hidden'):
            if reference != published_reference:
                write_bytes(published_reference, reference.read_bytes())
        else:
            published_reference.unlink(missing_ok=True)
        for relative in sorted(paths):
            if not allowed_file(relative):
                raise ValueError('Đường dẫn kết quả AI không hợp lệ.')
            if source != public_kit:
                write_bytes(public_kit / relative, safe_file(source, relative).read_bytes())
        for animation in visible.get('animations', {}).values():
            manifest = animation.get('manifest')
            if manifest:
                path = safe_file(public_kit, manifest)
                if path.is_file():
                    content = read_json(path)
                    content.pop('composition', None)
                    content.pop('gif', None)
                    if 'composition' in animation:
                        content['composition'] = animation['composition']
                    write_json(path, content)
        # Readers can resolve every new entry as soon as the manifest revision is visible.
        write_json(public_kit / 'character_presets.json', visible)
        prune_previews(public_kit, paths)
        outputs = self.output_items(style_id, kit_id)
        latest = next((output for output in reversed(outputs) if output['outputId'] != 'original'), None)
        if latest:
            image = self.generated_metadata(style_id, kit_id, directory, latest['preview'])
            image['status'] = (visible.get('animations', {}).get(latest['outputId'], {})
                               or visible['presets'].get(latest['presetId'], {})).get('status', 'review_passed')
        else:
            image = {**image, 'preview': 'source.png'}
        write_json(target / 'ai.json', image)

    def generated_metadata(self, style_id, kit_id, directory, relative):
        style_id = self.library_style(style_id, kit_id)
        image = read_json(directory / 'image.json') or read_json(directory / 'ai.json')
        path = safe_file(directory / 'kit', relative)
        return {**image, 'origin': 'ai', 'filename': path.name, 'format': path.suffix[1:], 'size': path.stat().st_size,
                'preview': relative, 'imageUrl': f'/api/styles/{style_id}/kits/{kit_id}/files/{relative}'}

    def publish(self, style_id, kit_id, result):
        """Commit generated images/config only; source and AI caches stay private."""
        style_id = self.library_style(style_id, kit_id)
        self.directory(style_id, kit_id)
        target = self.public_directory(kit_id)
        metadata_path = target / 'outputs.json'
        metadata = read_json(metadata_path, {})
        metadata.setdefault(result['turnId'], {'name': result['name'], 'createdAt': result['createdAt']})
        write_json(metadata_path, metadata)
        self.sync_public(style_id, kit_id)

    def remove_workspace(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        path = self.workspace_directory(kit_id)
        if path.exists():
            if path.is_symlink() or not resolved_path(path).is_relative_to(resolved_path(self.work_root)):
                raise FileNotFoundError
            shutil.rmtree(path)

    def rebuild_index(self, style_id, *, restore=True):
        """Derived lookup only: each kit's config is the source of truth."""
        from character_library import library_lock
        style_id = SHARED_LIBRARY
        with self.lock, library_lock(self.root.parent):
            style = self.root
            rows = []
            # A saved session can outlive missing publication metadata/config.
            # Restore its visible outputs before deriving the character lookup.
            for metadata in sorted(self.work_root.glob('*/image.json')) if restore else ():
                public = style / metadata.parent.name
                if (public / 'ai.json').is_file() and (public / 'kit/character_presets.json').is_file():
                    continue
                reference = read_json(metadata, {})
                has_reference = (reference.get('origin') == 'reference'
                                 and (metadata.parent / 'kit/source.png').is_file())
                if ((not (metadata.parent / 'kit/character_presets.json').is_file() and not has_reference)
                        or self.get_job(metadata.parent, reference['id'], {}).get('status') in BUSY):
                    continue
                try:
                    self.sync_public(style_id, reference['id'])
                except (FileNotFoundError, KeyError, OSError, ValueError):
                    continue  # One incomplete session must not hide usable characters.
            paths = {path.parent for pattern in ('*/image.json', '*/ai.json') for path in style.glob(pattern)}
            for public in sorted(paths):
                image = read_json(public / 'ai.json') or read_json(public / 'image.json')
                directory = self.directory(style_id, image['id'])
                config = read_json(public / 'kit/character_presets.json', {})
                if not config:
                    continue
                job = self.get_job(directory, image['id'], {})
                rows.append({'id': image['id'], 'name': image['name'],
                             'description': config['character']['description'],
                             'status': job.get('status', image.get('status', 'uploaded')),
                             'config': public.name + '/kit/character_presets.json'})
            if rows:
                write_json(style / 'index.json', {'version': 1, 'styleId': style_id, 'characters': rows})
            elif (style / 'index.json').exists():
                (style / 'index.json').unlink()

    def get_job(self, directory, kit_id, default=None):
        if isinstance(self.state, PgState):
            key = uuid.uuid5(uuid.NAMESPACE_URL, f'agent-video:{self.state.user}:character:{kit_id}').hex
            try:
                return self.state.read(key)
            except FileNotFoundError:
                return default
        return read_json(directory / 'job.json', default)

    def get_chat(self, directory, kit_id):
        if isinstance(self.state, PgState):
            return {'messages': self.get_job(directory, kit_id, {}).get('messages', [])}
        return read_json(directory / 'chat.json', {'messages': []})

    def save_job(self, directory, job, chat=None):
        if isinstance(self.state, PgState):
            key = uuid.uuid5(uuid.NAMESPACE_URL, f"agent-video:{self.state.user}:character:{job['kitId']}").hex
            record = {**job, 'id': key}
            if chat is not None:
                record['messages'] = chat['messages']
            self.state.write(key, record)
        else:
            if chat is not None:
                write_json(directory / 'chat.json', chat)
            write_json(directory / 'job.json', job)

    def idle(self, directory, kit_id):
        if self.closed:
            raise HTTPException(503, 'Máy chủ đang dừng. Hãy thử lại.')
        job = self.get_job(directory, kit_id, {})
        if job.get('status') in BUSY:
            raise HTTPException(409, 'Nhân vật đang được xử lý. Hãy chờ hoàn tất.')
        return job

    @staticmethod
    def set_assistant(job, messages, **values):
        turn = job.get('activeTurnId')
        if job.get('workKind') == 'chat' and turn:
            for message in messages:
                if message['id'] == 'assistant-' + turn:
                    message.update(values)

    def update_assistant(self, directory, job, **values):
        kit_id = job.get('kitId') or directory.name
        chat = self.get_chat(directory, kit_id)
        self.set_assistant(job, chat['messages'], **values)
        self.save_job(directory, job, chat)

    def file(self, style_id, kit_id, relative):
        style_id = self.library_style(style_id, kit_id)
        root = self.directory(style_id, kit_id) / 'kit'
        if not allowed_file(relative) or any(part.startswith('.') for part in relative.split('/')):
            raise FileNotFoundError
        public = self.public_directory(kit_id) / 'kit'
        if relative.startswith('previews/'):
            config = read_json(public / 'character_presets.json', {})
            chat = self.get_chat(self.directory(style_id, kit_id), kit_id)['messages']
            chat_previews = {message['image'] for message in chat if message.get('image')}
            animations = read_json(root / 'character_presets.json', {}).get('animations', {})
            for message in chat:
                animation = chat_animation(message, animations)
                if animation:
                    chat_previews.update(animation_preview_paths(animation))
            if relative not in published_preview_paths(config) and relative not in chat_previews:
                raise FileNotFoundError
        path = safe_file(public, relative) if relative not in {'source.png', 'master.png'} and (public / relative).is_file() else safe_file(root, relative)
        if not path.is_file():
            raise FileNotFoundError
        return path

    def view(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        with self.lock:
            directory = self.directory(style_id, kit_id)
            image = read_json(self.public_directory(kit_id) / 'ai.json') or read_json(directory / 'image.json')
            job = self.get_job(directory, kit_id, {'status': 'uploaded', 'events': [], 'error': None})
            root = directory / 'kit'
            config = read_json(root / 'character_presets.json', {})
            public = self.public_directory(kit_id)
            output_metadata = self.output_metadata(style_id, kit_id)
            visible = self.visible_config(kit_id, config, output_metadata)
            prefix = f'/api/styles/{style_id}/kits/{kit_id}/files/'
            original = read_json(directory / 'image.json')
            reference = None
            if original and original.get('origin') != 'ai':
                if (root / 'source.png').is_file():
                    reference = {**original, 'imageUrl': prefix + 'source.png', 'format': 'png',
                                 'size': (root / 'source.png').stat().st_size}
                elif (directory / ('original.' + original['format'])).is_file():
                    reference = original
            chat = copy.deepcopy(self.get_chat(directory, kit_id)['messages'])
            for message in chat:
                if message['role'] == 'assistant' and message.get('status') in {'failed', 'interrupted'}:
                    message['text'] = message['text'].replace('Bấm Chạy tiếp', 'Bấm Tạo lại')
                animation = chat_animation(message, config.get('animations', {}))
                if animation:
                    message['animation'] = animation_urls(animation, prefix)
                    message['image'] = animation['frames'][0]['image']
                if message.get('image') and allowed_file(message['image']):
                    message['image'] = prefix + message['image']
                else:
                    message.pop('image', None)
            names = {result['presetId']: result['name'] for result in custom_results(root)}
            presets = [{'id': key, 'name': names.get(key, key),
                        **value, 'imageUrl': prefix + value['image']}
                       for key, value in visible.get('presets', {}).items() if value.get('kind') == 'image' and key != 'master']
            animations = [{'id': key, **animation_urls(value, prefix)}
                          for key, value in visible.get('animations', {}).items()]
            if image.get('origin') == 'ai' and not allowed_file(image.get('preview') or '') and animations:
                animation = next(reversed(visible['animations'].values()))
                image = self.generated_metadata(style_id, kit_id, directory, animation['frames'][0]['image'])
            retry_identity = (job['status'] == 'unsupported'
                              and read_json(root / '_internal/direct_identity_version.json', {}).get('version')
                              != prompts.DIRECT_IDENTITY_VERSION)
            error = job.get('error')
            if error:
                error = error.replace('Bấm Chạy tiếp', 'Bấm Tạo lại')
            return {'kit': image, 'reference': reference, 'status': job['status'], 'error': error,
                    'events': job.get('events', []), 'chat': chat, 'presets': presets, 'animations': animations,
                    'canChat': image['format'] != 'svg' and (job['status'] != 'unsupported' or retry_identity),
                    'canResume': job['status'] in {'failed', 'interrupted'} and job.get('workKind') == 'chat',
                    'configUrl': prefix + 'character_presets.json' if (public / 'kit/character_presets.json').is_file() else None}

    def enqueue(self, directory, job, chat):
        job.update(status='queued', updatedAt=now(), error=None, events=[])
        self.save_job(directory, job, chat)
        self.rebuild_index(job['styleId'])
        self.executor.submit(run_in_slot, self, 'character_kits', self.work, job['styleId'], job['kitId'])

    def prepare_source(self, directory, image):
        """Register the uploaded reference; no reference pose is generated."""
        root = directory / 'kit'
        if not (root / 'source.png').is_file():
            if image.get('origin') == 'ai':
                config = read_json(root / 'character_presets.json')
                preset = config['presets'][config['default_preset']]
                source_path = safe_file(root, preset['image'])
            else:
                source_path = directory / ('original.' + image['format'])
            source = load_source(source_path)
            write_bytes(root / 'source.png', source)
        marker = root / '_internal/experiment.json'
        if not marker.exists():
            write_json(marker, {'kind': 'character-kit-lab-v1', 'workflow': 'direct_reference',
                                'character_id': 'kit-' + image['id'], 'name': image['name'],
                                'source_sha256': sha((root / 'source.png').read_bytes())})
            write_json(root / '_internal/storage_version.json', {'version': 2})

    def chat(self, style_id, kit_id, request):
        style_id = self.library_style(style_id, kit_id)
        with self.lock:
            directory = self.directory(style_id, kit_id)
            job = self.idle(directory, kit_id)
            if not self.view(style_id, kit_id)['canChat']:
                raise HTTPException(409, 'Hãy chọn ảnh nhân vật PNG, JPG hoặc WEBP phù hợp để tạo kit.')
            text = request.text.strip()
            if not text:
                raise ValueError('Hãy mô tả tư thế hoặc hành động bạn muốn tạo.')
            search = parse_search(text)
            if search is None and request.basePresetId:
                config = read_json(directory / 'kit/character_presets.json', {'presets': {}})
                if request.basePresetId not in config['presets']:
                    raise ValueError('Preset tham chiếu không tồn tại trong nhân vật này.')
            directory = self.ensure_workspace(style_id, kit_id)
            if search is None:
                self.prepare_source(directory, read_json(directory / 'image.json'))
            turn = uuid.uuid4().hex
            created = now()
            chat = self.get_chat(directory, kit_id)
            history = [{key: message[key] for key in ('role', 'text', 'presetId') if key in message}
                       for message in chat['messages'] if message.get('status') not in ('failed', 'interrupted')][-16:]
            write_json(directory / 'chat_requests' / (turn + '.json'),
                       {'id': turn, 'text': text, 'basePresetId': request.basePresetId,
                        'history': history, 'createdAt': created})
            chat['messages'].extend([
                {'id': 'user-' + turn, 'role': 'user', 'text': text, 'createdAt': created},
                {'id': 'assistant-' + turn, 'role': 'assistant', 'text': 'Đang chờ xử lý…',
                 'status': 'queued', 'turnId': turn, 'createdAt': created}])
            previous_status = job.get('status', 'uploaded')
            if previous_status == 'unsupported':
                previous_status = 'uploaded'
            if previous_status in {'failed', 'interrupted'}:
                results = custom_results(directory / 'kit')
                previous_status = results[-1]['status'] if results else 'uploaded'
            job.update(styleId=style_id, kitId=kit_id, workKind='chat', activeTurnId=turn,
                       previousStatus=previous_status, createdAt=job.get('createdAt', created))
            self.enqueue(directory, job, chat)
            return self.view(style_id, kit_id)

    def resume(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        with self.lock:
            directory = self.directory(style_id, kit_id)
            job = self.idle(directory, kit_id)
            if job.get('workKind') != 'chat':
                raise HTTPException(409, 'Hãy gửi mô tả trong chat để tạo tư thế hoặc hành động mới.')
            if job.get('status') not in {'failed', 'interrupted'}:
                raise HTTPException(409, 'Chỉ tạo lại được lượt bị lỗi hoặc gián đoạn.')
            chat = self.get_chat(directory, kit_id)
            self.set_assistant(job, chat['messages'], status='queued', text='Đang chờ tạo lại…')
            self.enqueue(directory, job, chat)
            return self.view(style_id, kit_id)

    def sync_name(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        directory = self.ensure_workspace(style_id, kit_id)
        path = directory / 'kit/character_presets.json'
        public = self.public_directory(kit_id)
        metadata = read_json(public / 'ai.json') or read_json(public / 'image.json') or read_json(directory / 'image.json')
        working_image = read_json(directory / 'image.json')
        working_image['name'] = metadata['name']
        write_json(directory / 'image.json', working_image)
        config = read_json(path)
        if config:
            config['character']['name'] = metadata['name']
            write_json(path, config)
        if public != directory and (public / 'ai.json').exists():
            public_path = public / 'kit/character_presets.json'
            public_config = read_json(public_path)
            if public_config:
                public_config['character']['name'] = metadata['name']
                write_json(public_path, public_config)
        self.rebuild_index(style_id)

    def work(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        from character_library import kit_lock
        with kit_lock(self.work_root.parent, style_id, kit_id):
            return self._work_unlocked(style_id, kit_id)

    def _work_unlocked(self, style_id, kit_id):
        style_id = self.library_style(style_id, kit_id)
        with self.lock:
            if self.closed:
                return
            directory = self.directory(style_id, kit_id)
            job = self.get_job(directory, kit_id)
            job.update(status='running', updatedAt=now())
            self.update_assistant(directory, job, status='running', text='AI đang xử lý yêu cầu…')
            self.rebuild_index(style_id)
        def emit(message):
            with self.lock:
                current = self.get_job(directory, kit_id)
                current['events'] = (current['events'] + [{'at': now(), 'message': message}])[-100:]
                current['updatedAt'] = now()
                self.save_job(directory, current)
        try:
            root = directory / 'kit'
            error = None
            request = read_json(directory / 'chat_requests' / (job['activeTurnId'] + '.json'))
            database = isinstance(self.state, PgState)
            with (capture_calls('character_chat', lambda call: self.state.save_call(job['id'], call))
                  if database else nullcontext()):
                search = parse_search(request['text'])
                if search is not None:
                    from .agent.text_request import request_text
                    from token_usage import collect_usage, operation_usage, usage_stage

                    emit('Đang tìm trong thư viện nhân vật…')
                    with (collect_usage(root / '_internal', 'character_chat', lambda **event: None,
                                        compact=True, forward_to_parent=True),
                          operation_usage(request['id']), usage_stage('character_plan')):
                        message = search_library(self.public_directory(kit_id) / 'kit', kit_id, search,
                                                 request=request_text)
                    result = {'operation': 'reply', 'message': message}
                elif database and getattr(self.chat_runner, 'uses_worker', False):
                    result = self.chat_runner(root, request, emit=emit, state=self.state, job_id=job['id'])
                else:
                    result = self.chat_runner(root, request, emit=emit)
            with self.lock:
                chat = self.get_chat(directory, kit_id)
                if result['operation'] == 'reply':
                    status = result.get('status', job.get('previousStatus', 'uploaded'))
                    error = result['message'] if status == 'unsupported' else None
                    self.set_assistant(job, chat['messages'], status='unsupported' if error else 'succeeded',
                                          text=result['message'])
                else:
                    self.publish(style_id, kit_id, result)
                    animation = result.get('animation')
                    image = animation['frames'][0]['image'] if animation else result['image']
                    self.set_assistant(job, chat['messages'], status=result['status'], text=result['message'],
                                          presetId=result['presetId'], name=result['name'], image=image,
                                          review=result['report']['visual_review'], animation=animation,
                                          cycleChecks=result['report'].get('cycle_checks', []))
                    status = result['status']
                current = self.get_job(directory, kit_id)
                current.update(status=status, error=error, updatedAt=now())
                if isinstance(self.state, PgState):
                    current['storageStatus'] = 'completed'
                self.save_job(directory, current, chat)
                self.sync_name(style_id, kit_id)
        except Exception as error:
            with self.lock:
                current = self.get_job(directory, kit_id)
                message = str(error).replace(str(self.root.parent.parent), '[dự án]')
                current.update(status='failed', error=message, updatedAt=now())
                self.update_assistant(directory, current, status='failed',
                                      text='Chưa tạo xong. Bấm Tạo lại để thử lại lượt này.')
                self.rebuild_index(style_id)

    def close(self):
        with self.lock:
            self.closed = True
        # Finish the in-flight write before releasing application resources. Queued jobs
        # remain persisted and become interrupted on the next server startup.
        self.executor.shutdown(wait=True, cancel_futures=True)
