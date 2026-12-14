"""Character kit lookup, snapshotting and quality gates."""
import io
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from character_media import _generate, bind_script, prepare_media, script_prompt
from token_usage import collect_usage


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

    def test_edit_can_add_a_named_character(self):
        script = self.script('pose', 'đứng nhìn phải')
        script['assets'] = []
        bind_script(script, 'Thêm @xeko đứng nhìn phải', self.style,
                    self.root / 'templates', add_missing=True)
        self.assertEqual(script['assets'][0]['id'], 'xeko')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)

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

    def test_missing_saved_pixels_are_treated_as_missing_media(self):
        self.config['presets']['custom_broken'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/missing.png'}
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/replacement.png').write_bytes(png('blue'))
            entry = {'kind': 'pose', 'description': 'đứng nhìn phải', 'view': 'side_right',
                     'status': 'review_passed', 'image': 'previews/replacement.png'}
            self.config['presets']['custom_replacement'] = {**entry, 'kind': 'image'}
            self.save()
            return {'id': 'custom_replacement', **entry}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)

    def test_generated_pose_is_published_back_to_character_library(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DESCRIPTION, offline_pose
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'pose', 'description': DESCRIPTION, 'view': 'front'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_pose):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'style_kits' / self.style / reference['id'] / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        self.assertTrue((published / entry['image']).is_file())
        self.assertIn(entry['id'], json.loads((published / 'character_presets.json').read_text())['presets'])

    def test_generated_motion_is_published_as_gif(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import offline_motion
        from experiments.character_kit_lab.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'motion', 'description': 'chạy sang phải', 'view': 'side_right'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_motion):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'style_kits' / self.style / reference['id'] / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        config = json.loads((published / 'character_presets.json').read_text())
        gif = published / config['animations'][entry['id']]['gif']
        self.assertTrue(gif.is_file())
        with Image.open(gif) as opened:
            self.assertGreater(opened.n_frames, 1)

    def test_new_reference_pose_and_gif_count_toward_video_images_once(self):
        import plant_kurzge as planner
        from backend.character_kit_studio import CharacterKitStudio
        from experiments.character_kit_lab.pipeline import CANVAS
        from experiments.character_kit_lab.test_chat import CycleFixtureService, new_plan, run_plan
        from experiments.character_kit_lab.test_pipeline import IDENTITY, fixture_image

        configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture',
                         'key': 'test', 'quality': 'medium'}
        for kind in ('pose', 'motion'):
            with self.subTest(kind=kind):
                templates = self.root / kind / 'templates'
                storage = self.root / kind / 'storage'
                manager = CharacterKitStudio(templates, storage=storage)
                try:
                    reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
                finally:
                    manager.close()
                plan = (new_plan(description='đứng nhìn phải', view='side_right') if kind == 'pose'
                        else run_plan())
                plan['view'] = 'side_right'
                cue = {'kind': kind, 'description': plan['description'], 'view': plan['view']}
                text_results = iter([{**IDENTITY, 'view': 'front'}, plan,
                                     {'passed': True, 'summary': 'Fixture only.', 'issues': []}])
                raw = (fixture_image('master') if kind == 'pose' else
                       CycleFixtureService(None).image('chat_cycle_sheet', '', [],
                                                        (CANVAS[0] * 3, CANVAS[1] * 2)))

                def text_response(*args, **kwargs):
                    return io.BytesIO(json.dumps({'success': True, 'result': json.dumps(next(text_results)),
                        'usage': {'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 20}}).encode())

                image_response = json.dumps({'success': True,
                    'data': [{'b64_json': base64.b64encode(raw).decode()}],
                    'usage': {'input_tokens': 200, 'cached_input_tokens': 50, 'output_tokens': 100},
                    'metrics': {'model_steps': 1, 'image_tool_calls': 1}}).encode()
                output = storage / 'previews' / ('d' * 32)
                output.mkdir(parents=True)
                with patch.object(planner, 'API_URL', 'http://fixture/generate'), \
                        patch.object(planner, 'API_KEY', 'test'), patch.object(planner, 'MODEL', 'fixture'), \
                        patch.object(planner, 'urlopen', side_effect=text_response) as text_api, \
                        patch('image_asset_generator.image_config', return_value=configuration), \
                        patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(image_response)) as image_api:
                    with collect_usage(output, 'images', lambda **event: None):
                        _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
                    path = output / 'token_usage.json'
                    usage = json.loads(path.read_text())
                    row = usage['images']
                    self.assertEqual(set(usage), {'images'})
                    self.assertEqual(row['requests'], 4)
                    self.assertEqual(row['input_tokens'], 500)
                    self.assertEqual(row['output_tokens'], 160)
                    self.assertEqual(row['cached_input_tokens'], 230)
                    self.assertEqual(row['image_tool_calls'], 1)
                    self.assertEqual(row['unknown_requests'], 0)
                    script = self.script(kind, cue['description'])
                    script['assets'][0]['kit_id'] = reference['id']
                    with collect_usage(output, 'images', lambda **event: None):
                        prepare_media(script, self.context, output, templates=templates)
                    self.assertEqual(json.loads(path.read_text()), usage)
                    self.assertEqual((text_api.call_count, image_api.call_count), (3, 1))
                kit_usage = json.loads((storage / 'character_kit_requests' / self.style /
                    reference['id'] / 'kit/_internal/token_usage.json').read_text())
                self.assertEqual(sum(row['input_tokens'] for row in kit_usage['character_chat'].values()), 500)

    def test_motion_frames_compile_and_seek_on_scene_timeline(self):
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, scene_page, check_page
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        frames = {}
        for name, color in [('first', 'red'), ('second', 'blue')]:
            frames[name] = 'data:image/png;base64,' + base64.b64encode(png(color)).decode()
        definition = {'xeko': {'assetId': 'xeko', 'kitId': self.kit,
                      'cues': {'p1_0': {'kind': 'motion', 'frames': ['first', 'second'],
                                       'durations': [100, 100], 'loop': True}}}}
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0"/>);
 yield* actor().play("p1_0",1);
});'''
        compiled = compile_scene(code, 1, self.output, assets=frames, media=definition)
        phase = {'id': 1, 'name': 'Kit media', 'duration': 1}
        page = scene_page(phase, compiled['bundle'], 'media-test')
        check = {'action': 0, 'target': 'xeko', 'key': 'subject:xeko', 'type': 'move',
                 'start': 0, 'end': 1, 'articulated': True, 'kit_media': True}
        report = check_page(page, phase, self.output, motion=[check])
        self.assertTrue(report['passed'], report['errors'])
        hashes = [row['hash'] for row in report['samples']]
        self.assertGreater(len(set(hashes)), 1)

    def test_preview_uses_reviewed_pose_from_library(self):
        from backend.app import chrome_available
        from backend.test_scripts import screenplay
        from generate_kurzge import build_preview
        from motion_canvas_motion import ENGINE_ROOT
        from render_style import load_render_context
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        (self.public / 'previews').mkdir()
        (self.public / 'previews/still.png').write_bytes(png('green'))
        self.config['presets']['custom_still'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/still.png'}
        self.save()
        script = screenplay()
        script['assets'] = self.script('pose', 'đứng nhìn phải')['assets']
        script['phases'][0]['duration'] = 1
        script['phases'][0]['actions'][0].update(target='xeko', start=0, end=1,
                                                  **{'from': {'x': 960, 'y': 540},
                                                     'to': {'x': 1160, 'y': 540}})
        script['phases'][0]['character_media'] = [{**self.script('pose', 'đứng nhìn phải')['phases'][0]['character_media'][0],
                                                    'end': 1}]
        script['total_duration'] = 1
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0" position={[0,0]}/>);
 yield* actor().position([200,0],1);
});'''
        with patch('character_media.TEMPLATES', self.root / 'templates'):
            result = build_preview(script, self.output, lambda _: json.dumps({'code': code}),
                                   style_context=load_render_context(self.style), resume=False)
        self.assertTrue(result)
        self.assertTrue((self.output / 'character_media.json').is_file())
        self.assertTrue((self.output / 'phase_1.html').is_file())
        self.assertTrue(json.loads((self.output / 'phase_1.check.json').read_text())['passed'])


if __name__ == '__main__':
    unittest.main()
