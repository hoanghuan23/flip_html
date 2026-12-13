"""Character kit lookup, snapshotting and quality gates."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from character_media import bind_script, prepare_media, script_prompt


def png(color):
    stream = io.BytesIO()
    image = Image.new('RGBA', (32, 32))
    image.paste(color, (4, 4, 28, 28))
    image.save(stream, format='PNG')
    return stream.getvalue()


class CharacterMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.style = 'character-cartoon'
        self.kit = 'a' * 32
        self.public = self.root / 'templates/style_kits' / self.style / self.kit / 'kit'
        self.public.mkdir(parents=True)
        (self.public.parent.parent / 'index.json').write_text(json.dumps({
            'characters': [{'id': self.kit, 'name': 'xeko', 'description': 'Cậu bé áo đỏ'}]}), encoding='utf-8')
        self.config = {'character': {'name': 'xeko'}, 'presets': {}, 'animations': {}}
        self.output = self.root / 'storage/previews' / ('b' * 32)
        self.output.mkdir(parents=True)
        self.context = {'id': self.style}

    def save(self):
        (self.public / 'character_presets.json').write_text(json.dumps(self.config), encoding='utf-8')

    def script(self, kind, description):
        return {'assets': [{'id': 'xeko', 'name': 'xeko', 'category': 'character',
                            'kit_id': self.kit, 'render_mode': 'png', 'animation_mode': 'kit_media'}],
                'phases': [{'id': 1, 'duration': 2, 'actions': [{'target': 'xeko', 'type': 'move',
                            'start': 0, 'end': 2}],
                            'character_media': [{'assetId': 'xeko', 'kind': kind,
                                                 'description': description, 'view': 'side_right',
                                                 'start': 0, 'end': 2}]}]}

    def test_mention_binding_and_explicit_cue(self):
        script = self.script('motion', 'chạy sang phải')
        script['assets'][0].pop('kit_id')
        script['assets'][0].pop('animation_mode')
        bind_script(script, '@xeko chạy sang phải', self.style, self.root / 'templates')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)
        self.assertIn('character_media', script_prompt('@xeko chạy sang phải', self.style,
                                                      self.root / 'templates'))

    def test_reuses_reviewed_gif_frames_without_generation(self):
        folder = self.public / 'previews/animations' / ('c' * 32)
        folder.mkdir(parents=True)
        for i, color in enumerate(('red', 'blue')):
            (folder / f'{i}.png').write_bytes(png(color))
        self.config['animations']['c' * 32] = {
            'name': 'Chạy phải', 'kind': 'character-motion-v1', 'description': 'chạy sang phải',
            'view': 'side_right', 'status': 'review_passed', 'loop': True,
            'frames': [{'image': f'previews/animations/{"c" * 32}/{i}.png', 'durationMs': 100}
                       for i in range(2)]}
        self.save()
        script = self.script('motion', 'chạy sang phải')
        rows, definitions = prepare_media(script, self.context, self.output,
                                          request=lambda _: self.fail('Unexpected AI lookup'),
                                          templates=self.root / 'templates')
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(definitions['xeko']['cues']['p1_0']['frames']), 2)
        self.assertTrue((self.output / 'character_media.json').is_file())

    def test_needs_revision_blocks_reuse(self):
        self.config['presets']['custom_test'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'needs_revision', 'image': 'previews/test.png'}
        self.save()
        with self.assertRaisesRegex(ValueError, 'cần chỉnh sửa'):
            prepare_media(self.script('pose', 'đứng nhìn phải'), self.context, self.output,
                          request=lambda _: self.fail('Unexpected AI lookup'),
                          templates=self.root / 'templates')

    def test_missing_pose_is_generated_and_added(self):
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/new.png').write_bytes(png('green'))
            self.config['presets']['custom_new'] = {'kind': 'image', 'description': 'đứng nhìn phải',
                'view': 'side_right', 'status': 'review_passed', 'image': 'previews/new.png'}
            self.save()
            return {'id': 'custom_new', **self.config['presets']['custom_new'], 'kind': 'pose'}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(script['phases'][0]['character_media'][0]['media_id'], 'p1_0')


if __name__ == '__main__':
    unittest.main()
