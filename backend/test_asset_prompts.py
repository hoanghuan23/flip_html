"""Asset image requests stay independent of scene staging and unrelated artwork."""
import base64
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.test_graphics import graphics_script, png_response
from image_asset_generator import ImageAssetGenerator
from png_assets import (PNGAssetLibrary, SCENERY_OWNERSHIP, asset_prompt, image_specs,
                        legacy_asset_prompt, migrate_asset_image_cache)
from scene_logic import REAL_WORLD_RULES


def legacy_prompt(prompt):
    """The previous wire format, with the context removed by the prompt reduction."""
    prompt = prompt.replace('\nILLUSTRATION SKILL:', REAL_WORLD_RULES + 'ILLUSTRATION SKILL:', 1)
    prompt = prompt.replace('\nRender ONLY this pose:',
                            '\nSHARED CAST/OBJECT DESIGN CONTEXT: [{"id": "OTHER"}]'
                            '\nRender ONLY this pose:', 1)
    prompt = prompt.replace('\nLogical local canvas:',
                            '\nCAMERA/STATE CONTEXT (choose the view specified for this pose): '
                            '[{"initial_state": "unrelated scene"}]\nLogical local canvas:', 1)
    return prompt.replace(SCENERY_OWNERSHIP,
        '\nSCENERY OWNERSHIP: Do NOT draw any of these independently rendered subjects/objects, '
        'even if the background description mentions their location or support region:\n'
        '[{"id": "OTHER", "description": "separate prop"}]'
        '\nLeave their occupied regions available. Draw only the room/landscape/static environment; '
        'a support supplied as a separate asset must not also be painted into this image.')


class AssetPromptTests(unittest.TestCase):
    def setUp(self):
        self.script = graphics_script()
        self.script['assets'].append({
            'id': 'ROOM', 'name': 'Room', 'category': 'background',
            'description': 'Empty blue room with a wooden floor.',
        })

    def prompts(self, script):
        return {asset['id']: asset_prompt(script, asset, asset['base_pose'])
                for asset in image_specs(script)}

    def test_scene_and_unrelated_asset_edits_preserve_image_cache(self):
        before = self.prompts(self.script)
        changed = copy.deepcopy(self.script)
        changed['phases'][0].update(
            narration='UNRELATED_NARRATION', initial_state='UNRELATED_INITIAL',
            final_state='UNRELATED_FINAL',
            camera={'view': 'top-down', 'detail': 'UNRELATED_CAMERA'},
        )
        changed['phases'][0]['actions'][0]['to'] = {'x': 123, 'y': 456}
        changed['assets'].append({
            'id': 'UNRELATED_PROP', 'name': 'Prop', 'category': 'object',
            'description': 'UNRELATED_DESCRIPTION',
        })
        after = self.prompts(changed)
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        with tempfile.TemporaryDirectory() as directory, patch(
                'image_asset_generator.urlopen',
                side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            generator = ImageAssetGenerator(directory, config, resume=True)
            for aid, prompt in before.items():
                with self.subTest(asset=aid):
                    self.assertEqual(prompt, after[aid])
                    self.assertNotIn('UNRELATED_', after[aid])
                    size = [1920, 1080] if aid == 'ROOM' else [512, 512]
                    generator.generate(prompt, transparent=aid != 'ROOM', requested_size=size)
                    _, info = generator.generate(after[aid], transparent=aid != 'ROOM', requested_size=size)
                    self.assertTrue(info['resumed'])
            self.assertEqual(request.call_count, len(before))

    def test_other_asset_descriptions_do_not_leak_into_background_or_subject(self):
        before = self.prompts(self.script)
        self.script['assets'][0]['description'] = 'CHANGED_SUBJECT_DESIGN'
        subject_changed = self.prompts(self.script)
        self.assertEqual(before['ROOM'], subject_changed['ROOM'])
        self.assertNotEqual(before['CLOUD'], subject_changed['CLOUD'])
        self.script['assets'][1]['description'] = 'CHANGED_BACKGROUND_DESIGN'
        self.assertEqual(subject_changed['CLOUD'], self.prompts(self.script)['CLOUD'])

    def test_requested_pose_identity_geometry_and_style_are_retained(self):
        self.script['assets'][0]['description'] = 'Orange cloud, canvas 150x100.'
        self.script['phases'][0]['actions'].append({
            'target': 'CLOUD', 'type': 'morph',
            'from': {'pose': 'round'}, 'to': {'pose': 'expanded'},
        })
        asset = image_specs(self.script)[0]
        prompt = asset_prompt(self.script, asset, 'expanded')
        for required in ('Orange cloud', 'Render ONLY this pose: expanded',
                         'round', 'Logical local canvas: 150x150',
                         'True transparent alpha', 'ILLUSTRATION SKILL', 'STYLE:'):
            self.assertIn(required, prompt)
        changed = copy.deepcopy(self.script)
        changed['style']['palette'] = {'primary': '#123456'}
        self.assertNotEqual(prompt, asset_prompt(changed, asset, 'expanded'))

    def test_contact_pose_does_not_make_the_prop_part_of_the_character(self):
        self.script['assets'][0].update(category='character',
            description='Small orange robot with a solar panel. '
                        'Các pose cần dùng: đi bộ, cúi quan sát, đứng cầm hạt.')
        asset = image_specs(self.script)[0]
        prompt = asset_prompt(self.script, asset, 'Walking, holding a glowing seed')
        self.assertIn('Render ONLY this pose: Walking, holding a glowing seed', prompt)
        self.assertIn('draw empty hands shaped for the requested contact', prompt)
        self.assertIn('props belong to their own animation layers, including their glow', prompt)
        self.assertIn('not permission to copy its props or effects', prompt)
        self.assertNotIn('Các pose cần dùng', prompt)
        self.assertNotIn('đứng cầm hạt', prompt)

    def test_character_does_not_reuse_recipe_without_prop_ownership_rules(self):
        self.script['assets'][0]['category'] = 'character'
        # This test concerns PNG cache ownership, not articulated locomotion.
        for phase in self.script['phases']:
            phase['actions'][0]['motion'] = 'rigid'
        asset = image_specs(self.script)[0]
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        with tempfile.TemporaryDirectory() as directory, patch(
                'image_asset_generator.image_config', return_value=config), patch(
                'image_asset_generator.urlopen',
                side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            output = Path(directory)
            generator = ImageAssetGenerator(output / 'generated_images', config, resume=True)
            generator.generate(legacy_asset_prompt(self.script, asset, asset['base_pose']),
                               transparent=True, requested_size=[asset['width'], asset['height']])
            PNGAssetLibrary(self.script, output).prepare()
            # One legacy image, a fresh character and a background. A legacy
            # fallback would incorrectly skip the fresh character request.
            self.assertEqual(request.call_count, 3)
            PNGAssetLibrary(self.script, output).prepare()
            self.assertEqual(request.call_count, 3)

    def test_legacy_cache_reuses_subject_and_background_without_requests(self):
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        with tempfile.TemporaryDirectory() as directory, patch(
                'image_asset_generator.urlopen',
                side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            generator = ImageAssetGenerator(directory, config, resume=True)
            for asset in image_specs(self.script):
                prompt = asset_prompt(self.script, asset, asset['base_pose'])
                generator.generate(legacy_prompt(prompt), transparent=asset['transparent'],
                                   requested_size=[asset['width'], asset['height']])
            originals = {p: p.read_bytes() for p in Path(directory).iterdir()}
            self.assertEqual(migrate_asset_image_cache(directory), 2)
            self.assertEqual(migrate_asset_image_cache(directory), 0)
            for path, content in originals.items():
                self.assertEqual(path.read_bytes(), content)
            for asset in image_specs(self.script):
                _, info = generator.generate(
                    asset_prompt(self.script, asset, asset['base_pose']),
                    transparent=asset['transparent'], requested_size=[asset['width'], asset['height']])
                self.assertTrue(info['resumed'])
            self.assertEqual(request.call_count, 2)

    def test_legacy_cache_requires_matching_design_and_generation_parameters(self):
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        asset = image_specs(self.script)[0]
        prompt = asset_prompt(self.script, asset, asset['base_pose'])
        for change in ('design', 'pose', 'style', 'size', 'alpha', 'model', 'endpoint', 'reference'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory, patch(
                    'image_asset_generator.urlopen',
                    side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
                reference = Path(directory) / 'reference.png'
                # A real PNG reference must participate in both prompt and cache identity.
                reference.write_bytes(base64.b64decode(json.loads(png_response())['data'][0]['b64_json']))
                generator = ImageAssetGenerator(directory, config, resume=True)
                generator.generate(legacy_prompt(prompt), transparent=True,
                                   requested_size=[512, 512], reference_images=[reference])
                self.assertEqual(migrate_asset_image_cache(directory), 1)
                _, info = generator.generate(prompt, transparent=True, requested_size=[512, 512],
                                             reference_images=[reference])
                self.assertTrue(info['resumed'])
                changed = copy.deepcopy(self.script)
                if change == 'design':
                    changed['assets'][0]['description'] += ' NEW DESIGN'
                elif change == 'style':
                    changed['style']['palette'] = {'primary': '#123456'}
                modified_asset = image_specs(changed)[0]
                modified_prompt = asset_prompt(changed, modified_asset,
                    'different pose' if change == 'pose' else modified_asset['base_pose'])
                modified_config = {**config}
                if change in ('model', 'endpoint'):
                    modified_config['url' if change == 'endpoint' else 'model'] += '-other'
                _, info = ImageAssetGenerator(directory, modified_config, resume=True).generate(
                    modified_prompt, transparent=change != 'alpha',
                    requested_size=[640, 640] if change == 'size' else [512, 512],
                    reference_images=[] if change == 'reference' else [reference])
                self.assertFalse(info['resumed'])
                self.assertEqual(request.call_count, 2)

    def test_damaged_legacy_cache_is_not_migrated(self):
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        prompt = self.prompts(self.script)['CLOUD']
        with tempfile.TemporaryDirectory() as directory, patch(
                'image_asset_generator.urlopen',
                side_effect=lambda *a, **k: io.BytesIO(png_response())):
            generator = ImageAssetGenerator(directory, config, resume=True)
            path, _ = generator.generate(legacy_prompt(prompt), transparent=True, requested_size=[512, 512])
            path.write_bytes(b'corrupt PNG')
            (Path(directory) / 'broken.json').write_text('{')
            self.assertEqual(migrate_asset_image_cache(directory), 0)


if __name__ == '__main__':
    unittest.main()
