import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from backend.test_graphics import graphics_script, png_response
from backend.still_previews import still_prompt, legacy_still_prompt, build_stills
from character_assets import reference_prompt
from image_asset_generator import ImageAssetGenerator, normalize_png, validate_png
from image_motion_ai import asset_prompt, legacy_asset_prompt, image_specs
from render_style import load_render_style
from token_usage import collect_usage, track_request


CONFIG = {'url': 'http://localhost/generate-image', 'model': 'fixture', 'key': 'test', 'quality': 'medium'}


class ImageOptimizationTests(unittest.TestCase):
    def test_new_prompt_skips_other_poses_and_animation_skill_prose(self):
        script = graphics_script()
        asset = image_specs(script)[0]
        asset['poses'] = [{'id': 'unused', 'description': 'UNRELATED_POSE'}]
        prompt = asset_prompt(script, asset, 'SELECTED_POSE')
        self.assertIn('SELECTED_POSE', prompt)
        for removed in ('UNRELATED_POSE', 'COMPLETE POSE SET', 'HTML animation adaptation', 'STYLE PRESET'):
            self.assertNotIn(removed, prompt)

    def test_new_prompt_reuses_exact_legacy_png_without_writing_or_network(self):
        script = graphics_script()
        asset = image_specs(script)[0]
        context = load_render_style('character-cartoon')
        old = legacy_asset_prompt(script, asset, asset['base_pose'], context)
        new = asset_prompt(script, asset, asset['base_pose'], context)
        with tempfile.TemporaryDirectory() as directory:
            generator = ImageAssetGenerator(directory, CONFIG, resume=True)
            with patch('image_asset_generator.urlopen', return_value=io.BytesIO(png_response())):
                original, _ = generator.generate(old, transparent=True, requested_size=[512, 512])
            before = {p: p.read_bytes() for p in Path(directory).iterdir()}
            with patch('image_asset_generator.urlopen', side_effect=AssertionError('must reuse legacy')):
                target, info = generator.generate(new, transparent=True, requested_size=[512, 512], legacy_prompts=[old])
            self.assertEqual(target, original)
            self.assertTrue(info['resumed'])
            self.assertEqual(before, {p: p.read_bytes() for p in Path(directory).iterdir()})

    def test_usage_counts_one_response_once_and_separates_images_from_html(self):
        payload = {'usage': {'input_tokens': 120, 'cached_input_tokens': 80, 'output_tokens': 30},
                   'metrics': {'model_steps': 2, 'image_tool_calls': 1},
                   'data': json.loads(png_response())['data']}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with collect_usage(output, 'animation', lambda **kwargs: None):
                with patch('image_asset_generator.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())):
                    generator = ImageAssetGenerator(output / 'images', CONFIG, resume=True)
                    generator.generate('one', transparent=True, requested_size=[64, 64])
                    generator.generate('one', transparent=True, requested_size=[64, 64])
                with track_request() as observe:
                    observe({'usage': payload['usage']})
                    observe({'usage': payload['usage']})
            usage = json.loads((output / 'token_usage.json').read_text())
            self.assertEqual(usage['images']['requests'], 1)
            self.assertEqual(usage['images']['total_tokens'], 150)
            self.assertEqual(usage['images']['fresh_input_tokens'], 40)
            self.assertEqual(usage['images']['image_tool_calls'], 1)
            self.assertEqual(usage['images']['model_steps'], 2)
            self.assertEqual(usage['animation']['total_tokens'], 150)
            self.assertEqual(usage['animation']['requests'], 1)
            self.assertEqual(usage['animation']['unknown_model_steps_requests'], 1)

    def test_resize_is_local_preserves_alpha_and_full_silhouette(self):
        original = Image.new('RGBA', (200, 100))
        original.paste((0, 255, 0, 255), (10, 10, 190, 90))
        stream = io.BytesIO()
        original.save(stream, format='PNG')
        resized = normalize_png(stream.getvalue(), [100, 100], transparent=True)
        info = validate_png(resized, transparent=True, expected_size=[100, 100])
        self.assertEqual(info['alpha_range'], [0, 255])
        left, top, right, bottom = info['visible_bbox']
        self.assertGreaterEqual(top, 25)
        self.assertLessEqual(bottom, 75)
        self.assertGreaterEqual(left, 0)
        self.assertLessEqual(right, 100)

    def test_still_excludes_other_phases_narration_and_unrelated_assets(self):
        script = graphics_script()
        script['phases'][1]['description'] = 'UNRELATED_SCENE'
        script['assets'].append({'id': 'UNUSED', 'name': 'UNUSED_NAME', 'description': 'UNRELATED_DESIGN'})
        script['phases'][0]['voiceover'] = 'UNRELATED_VOICEOVER'
        prompt = still_prompt(script, script['phases'][0], load_render_style('character-cartoon'))
        self.assertNotIn('UNRELATED_', prompt)
        self.assertIn('PHASE TO ILLUSTRATE', prompt)

    def test_old_storyboard_cache_survives_new_prompt_format(self):
        script = graphics_script()
        context = load_render_style('character-cartoon')
        # Disable character templates for this cloud-only fixture.
        context['preset']['character_policy']['use_template_references'] = False
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            generator = ImageAssetGenerator(output / 'generated_stills', CONFIG, resume=True)
            with patch('image_asset_generator.urlopen', side_effect=lambda *args, **kwargs: io.BytesIO(png_response())):
                for phase in script['phases']:
                    generator.generate(legacy_still_prompt(script, phase, context), transparent=False, requested_size=[1920, 1080])
            with patch('image_asset_generator.image_config', return_value=CONFIG), \
                    patch('image_asset_generator.urlopen', side_effect=AssertionError('legacy still must be reused')):
                build_stills(script, output, context, lambda *args: None)
