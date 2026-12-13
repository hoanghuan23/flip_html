"""Storage migration preserves pixels, frozen references, cache data and shared assets."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .catalog import read_json, restore_custom, safe_file
from .chat import run_chat
from .part_storage import LEGACY_BASE, migrate_kit, rewrite_paths
from .pipeline import assemble, png_bytes, run, write_json
from .test_chat import ChatFixtureService
from .test_pipeline import FixtureService, fixture_image, legacy_fixture


def make_legacy(root):
    """Convert a fresh organized fixture to the original nested output layout."""
    inverse = {new: old for old, new in LEGACY_BASE.items()}
    layout = read_json(root / 'layout.json')
    mapping = {}
    for relative, meta in layout['parts'].items():
        if meta.get('turn_id'):
            old = f'CUSTOM/{meta["turn_id"]}/{meta["role"]}.png'
        else:
            flat = relative.removeprefix('parts/')
            old = inverse.get(flat, flat)
        mapping[relative] = old
        mapping[meta['source_layer']] = 'layers/' + old
    version = root / '_internal/storage_version.json'
    version.unlink(missing_ok=True)
    for path in list(root.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in mapping:
            continue
        if relative.startswith('_internal/chat/'):
            mapping[relative] = relative.replace('_internal/chat/', '_chat/', 1)
        elif relative.startswith('_internal/cache/'):
            mapping[relative] = relative.replace('_internal/cache/', '_cache/', 1)
        elif relative.startswith('_internal/'):
            mapping[relative] = relative.removeprefix('_internal/')
        elif relative == 'previews/contact_sheet.png':
            mapping[relative] = 'contact_sheet.png'
        elif relative.startswith('previews/animations/'):
            mapping[relative] = relative.removeprefix('previews/')
        elif relative.startswith('previews/'):
            mapping[relative] = relative.replace('previews/', 'assembled/', 1)
    documents = [root / name for name in ('character_presets.json', 'layout.json', 'report.json')]
    documents += list((root / '_internal/chat').rglob('result.json'))
    documents += list((root / '_internal/chat').rglob('context.json'))
    for path in documents:
        if path.exists():
            write_json(path, rewrite_paths(read_json(path), mapping))
    for source, target in mapping.items():
        path = root / source
        if path.exists():
            destination = root / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            path.rename(destination)
    for directory in sorted((p for p in root.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return mapping


class PartStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'input.png'
        self.source.write_bytes(fixture_image('master'))
        self.kit = self.root / 'kit'

    def build(self, pack='basic'):
        return legacy_fixture(self.source, self.kit, pack=pack)

    def chat(self):
        request = {'id': 'a' * 32, 'text': 'Mặt buồn.', 'history': [], 'basePresetId': None,
                   'createdAt': '2026-12-11T10:00:00+00:00'}
        return run_chat(self.kit, request, service_factory=ChatFixtureService, emit=lambda message: None)

    def test_new_outputs_separate_assets_previews_and_processing_data(self):
        self.build()
        self.chat()
        config = read_json(self.kit / 'character_presets.json')
        for preset in config['presets'].values():
            for slot, relative in preset.get('parts', {}).items():
                self.assertEqual(len(Path(relative).parts), 3)
                self.assertEqual(Path(relative).parts[:2], ('parts', {'head': 'HEAD', 'suit': 'SUIT',
                    'arm_L': 'HAND', 'arm_R': 'HAND', 'legs_pair': 'LEG'}[slot]))
                self.assertTrue((self.kit / relative).is_file())
        self.assertEqual({p.name for p in self.kit.iterdir() if p.is_dir()}, {'parts', 'previews', '_internal'})
        for filename in ('experiment.json', 'identity.json', 'token_usage.json'):
            self.assertTrue((self.kit / '_internal' / filename).is_file())
            self.assertFalse((self.kit / filename).exists())

    def test_migration_preserves_pixels_context_usage_and_old_urls(self):
        self.build()
        self.chat()
        config_before = read_json(self.kit / 'character_presets.json')
        layout_before = read_json(self.kit / 'layout.json')
        expected = {key: png_bytes(assemble(self.kit, preset, layout_before))
                    for key, preset in config_before['presets'].items()}
        originals = {path: (self.kit / path).read_bytes() for preset in config_before['presets'].values()
                     for path in preset.get('parts', {}).values()}
        usage = (self.kit / '_internal/token_usage.json').read_bytes()
        cache = self.kit / '_internal/cache/images/recipe.json'
        write_json(cache, {'recipe': {'literal': 'HEAD/keep-this-original-prompt.png'}})
        cache_bytes = cache.read_bytes()
        mapping = make_legacy(self.kit)
        turn_cache = self.kit / '_chat' / ('a' * 32) / '_cache/images/recipe.json'
        write_json(turn_cache, {'recipe': {'prompt': 'unchanged frozen chat request'}})
        turn_cache_bytes = turn_cache.read_bytes()
        with patch('image_asset_generator.urlopen', side_effect=AssertionError('No AI calls during migration')):
            result = migrate_kit(self.kit)
        self.assertGreater(result['files'], 0)
        config = read_json(self.kit / 'character_presets.json')
        layout = read_json(self.kit / 'layout.json')
        self.assertEqual(set(config['presets']), set(config_before['presets']))
        for key, preset in config['presets'].items():
            self.assertEqual(png_bytes(assemble(self.kit, preset, layout)), expected[key])
        for path, raw in originals.items():
            self.assertEqual(safe_file(self.kit, mapping[path]).read_bytes(), raw)
        self.assertEqual((self.kit / '_internal/token_usage.json').read_bytes(), usage)
        self.assertEqual(cache.read_bytes(), cache_bytes)
        self.assertEqual((self.kit / '_internal/chat' / ('a' * 32) / 'cache/images/recipe.json').read_bytes(),
                         turn_cache_bytes)
        self.assertEqual({p.name for p in self.kit.iterdir() if p.is_dir()}, {'parts', 'previews', '_internal'})
        self.assertTrue((self.kit / '_internal/backups/organized-v2/character_presets.json').is_file())
        context = read_json(self.kit / '_internal/chat' / ('a' * 32) / 'context.json')
        self.assertTrue(context['config']['presets']['front_happy']['parts']['arm_R'].startswith('parts/HAND/'))
        restore_custom(self.kit)
        self.assertEqual(read_json(self.kit / 'character_presets.json'), config)
        self.assertEqual(migrate_kit(self.kit), {'files': 0, 'documents': 0})

    def test_conflicting_target_stops_before_changing_documents(self):
        self.build(pack='smoke')
        make_legacy(self.kit)
        config = (self.kit / 'character_presets.json').read_bytes()
        target = self.kit / 'parts/HAND/front_down_L.png'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'existing file must survive')
        with self.assertRaisesRegex(ValueError, 'nội dung khác'):
            migrate_kit(self.kit)
        self.assertEqual(target.read_bytes(), b'existing file must survive')
        self.assertEqual((self.kit / 'character_presets.json').read_bytes(), config)
        self.assertTrue((self.kit / 'HAND/07_ARM/down_L.png').exists())

    def test_manually_migrated_old_output_resumes_without_requiring_new_identity(self):
        self.build(pack='smoke')
        make_legacy(self.kit)
        migrate_kit(self.kit)
        report = run(self.source, self.kit, pack='smoke', resume=True, service_factory=FixtureService,
                     emit=lambda message: None)
        self.assertEqual(report['status'], 'master_ready')
        self.assertEqual(read_json(self.kit / 'character_presets.json')['presets']['front_happy']['parts']['arm_R'],
                         'parts/HAND/front_down_R.png')

    def test_master_regeneration_preserves_legacy_presets_without_splitting_parts(self):
        self.build(pack='smoke')
        config_before = read_json(self.kit / 'character_presets.json')
        originals = {relative: (self.kit / relative).read_bytes()
                     for relative in config_before['presets']['front_happy']['parts'].values()}
        service = FixtureService(self.kit)
        report = run(self.source, self.kit, pack='smoke', resume=True, regenerate=['master'],
                     service_factory=lambda *a, **kw: service, emit=lambda message: None)
        self.assertEqual(report['status'], 'master_ready')
        self.assertEqual(service.calls, [('identity', 1), ('master', 1)])
        self.assertEqual(read_json(self.kit / 'character_presets.json'), config_before)
        for relative, data in originals.items():
            self.assertEqual((self.kit / relative).read_bytes(), data)


if __name__ == '__main__':
    unittest.main()
