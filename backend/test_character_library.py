"""Storage migration preserves media, history, old URLs and interrupted moves."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.test_style_kits import raster
from character_library import migrate_character_storage, legacy_styles, character_slug, kit_path


class CharacterLibraryMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.templates = self.root / 'templates'
        self.storage = self.root / 'storage'

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')

    def legacy(self, style, kit_id):
        public = self.templates / 'style_kits' / style / kit_id
        work = self.storage / 'character_kit_requests' / style / kit_id
        image = {'id': kit_id, 'styleId': style, 'name': style, 'origin': 'reference',
                 'filename': 'source.png', 'format': 'png', 'size': len(raster()),
                 'createdAt': '2026-12-16',
                 'imageUrl': f'/api/styles/{style}/kits/{kit_id}/files/source.png'}
        config = {'character': {'id': kit_id, 'name': style, 'description': 'Nhân vật'},
                  'presets': {}, 'animations': {}, 'default_preset': None}
        self.write(public / 'ai.json', image)
        self.write(public / 'kit/character_presets.json', config)
        self.write(work / 'image.json', image)
        self.write(work / 'kit/character_presets.json', config)
        (public / 'kit/source.png').write_bytes(raster())
        (work / 'kit/source.png').write_bytes(raster())
        self.write(work / 'job.json', {'styleId': style, 'kitId': kit_id, 'status': 'review_passed', 'events': []})
        self.write(work / 'chat.json', {'messages': [{'id': 'hello', 'role': 'user', 'text': 'Giữ lịch sử'}]})
        self.write(work / 'kit/_internal/request.json', {'source': str(work / 'kit/source.png')})
        self.write(public.parent / 'index.json', {'characters': [{'id': kit_id, 'name': style}]})
        return public, work

    def test_startup_flattens_all_styles_preserving_history_and_old_urls(self):
        for style, kit_id in [('3d-technical-animation', 'a' * 32), ('shared', 'b' * 32)]:
            self.legacy(style, kit_id)
        with TestClient(create_app(self.storage, templates_root=self.templates)) as client:
            for style, kit_id in [('3d-technical-animation', 'a' * 32), ('shared', 'b' * 32)]:
                public = self.templates / 'character_kits' / kit_id
                work = self.storage / 'character_kit_requests' / kit_id
                self.assertEqual((public / 'kit/source.png').read_bytes(), raster())
                self.assertEqual((work / 'kit/source.png').read_bytes(), raster())
                self.assertEqual(json.loads((work / 'job.json').read_text())['styleId'], 'shared')
                request = json.loads((work / 'kit/_internal/request.json').read_text())
                self.assertEqual(Path(request['source']), work / 'kit/source.png')
                old_url = f'/api/styles/{style}/kits/{kit_id}'
                self.assertEqual(client.get(old_url + '/files/source.png').content, raster())
                detail = client.get(old_url)
                self.assertEqual(detail.status_code, 200, detail.text)
                self.assertEqual(detail.json()['chat'][0]['text'], 'Giữ lịch sử')
                self.assertEqual(detail.json()['kit']['styleId'], 'shared')
            self.assertEqual(len(client.get('/api/styles/shared/characters').json()['characters']), 2)
            # Even old clients write directly to the flat library.
            uploaded = client.post('/api/styles/character-cartoon/kits', json={
                'filename': 'new.png', 'dataUrl': 'data:image/png;base64,' + base64.b64encode(raster()).decode()})
            self.assertEqual(uploaded.status_code, 201, uploaded.text)
            self.assertTrue((self.templates / 'character_kits' / uploaded.json()['folder'] / 'image.json').is_file())
        self.assertFalse((self.templates / 'style_kits').exists())
        self.assertEqual(len(list((self.storage / 'character_kit_requests').iterdir())), 2)
        migrate_character_storage(self.templates, self.storage)
        self.assertIn('3d-technical-animation', legacy_styles(self.templates))

    def test_safe_filename_slugs_and_legacy_id_lookups(self):
        for filename, expected in [('Đặng Văn A.JPG', 'dang-van-a'), ('../Gấu Nâu.png', 'gau-nau'),
                                   ('C:\\uploads\\Nhân vật.webp', 'nhan-vat'), ('CON.png', 'con-nv'),
                                   ('😺.png', 'nhan-vat')]:
            with self.subTest(filename=filename):
                self.assertEqual(character_slug(filename), expected)
        kit_id = 'a' * 32
        legacy = self.templates / 'character_kits' / kit_id
        self.write(legacy / 'image.json', {'id': kit_id})
        self.assertEqual(kit_path(legacy.parent, kit_id), legacy)

    def test_duplicate_ids_abort_before_moving_or_overwriting_any_kit(self):
        first, _ = self.legacy('character-cartoon', 'a' * 32)
        second, _ = self.legacy('nguoi-que', 'a' * 32)
        with self.assertRaisesRegex(ValueError, 'Trùng ID'):
            migrate_character_storage(self.templates, self.storage)
        self.assertEqual((first / 'kit/source.png').read_bytes(), raster())
        self.assertEqual((second / 'kit/source.png').read_bytes(), raster())
        self.assertFalse((self.templates / 'character_kits' / ('a' * 32)).exists())

    def test_interrupted_metadata_update_can_resume_without_copying_media(self):
        public, work = self.legacy('nguoi-que', 'c' * 32)
        from character_library import _write
        calls = 0
        def interrupt(path, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('Interrupted metadata update')
            return _write(path, data)
        with patch('character_library._write', side_effect=interrupt), self.assertRaises(OSError):
            migrate_character_storage(self.templates, self.storage)
        self.assertFalse(public.exists())
        self.assertFalse(work.exists())
        migrate_character_storage(self.templates, self.storage)
        migrated = self.templates / 'character_kits' / ('c' * 32)
        self.assertEqual((migrated / 'kit/source.png').read_bytes(), raster())
        self.assertEqual(json.loads((migrated / 'ai.json').read_text())['styleId'], 'shared')
        self.assertFalse((self.templates / 'style_kits').exists())
