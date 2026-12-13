import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from backend.still_previews import build_stills
from backend.test_graphics import graphics_script, png_response
from png_assets import PNGAssetLibrary, image_specs
from render_style import load_render_style
from token_usage import collect_usage


class CharacterPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.png = base64.b64decode(json.loads(png_response())['data'][0]['b64_json'])
        self.context = load_render_style('character-cartoon')
        self.script = graphics_script()
        self.script['assets'][0].update(category='character', name='Nhân vật')
        for phase in self.script['phases']:
            phase['actions'][0]['motion'] = 'rigid'

    def build(self, output):
        output.mkdir()
        (output / 'kich_ban.json').write_text(json.dumps(self.script))
        build_stills(self.script, output, self.context, lambda *args: None)

    def test_generates_character_images_per_job(self):
        calls = []
        def respond(request, **kwargs):
            calls.append(json.loads(request.data))
            return io.BytesIO(png_response())
        with patch('image_asset_generator.urlopen', side_effect=respond):
            self.build(self.root / 'first')
            self.build(self.root / 'second')
        character_calls = [p for p in calls if 'Generate exactly ONE PNG illustration asset' in p['prompt']]
        self.assertEqual(len(character_calls), 2)
        self.assertTrue(all(not p.get('reference_images') for p in character_calls))
        still_calls = [p for p in calls if 'Generate ONE complete static' in p['prompt']]
        self.assertEqual(len(still_calls), 0)

    def test_image_generator_calls_api_again_for_the_same_prompt(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'generated', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'})
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            first, _ = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            second, _ = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
        self.assertEqual(first, second)
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(call.kwargs['timeout'] is None for call in request.call_args_list))

    def test_retry_uses_only_matching_valid_images_from_the_same_job(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'job/generated_images', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'}, resume=True)
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            path, first = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            same, resumed = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            self.assertEqual(path, same)
            self.assertFalse(first['resumed'])
            self.assertTrue(resumed['resumed'])
            self.assertEqual(request.call_count, 1)
            path.write_bytes(b'corrupt')
            _, rebuilt = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            generator.generate('different prompt', transparent=True, requested_size=[32, 32])
        self.assertFalse(rebuilt['resumed'])
        self.assertEqual(request.call_count, 3)

    def test_gateway_timeout_is_reported_as_a_service_limit(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'generated', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'})
        error = HTTPError('http://localhost/generate-image', 504, 'Gateway Timeout', {}, io.BytesIO())
        with patch('image_asset_generator.urlopen', side_effect=error), \
                self.assertRaisesRegex(ValueError, 'HTTP 504.*phía dịch vụ'):
            generator.generate('prompt', transparent=True, requested_size=[32, 32])

    def test_animation_resumes_character_within_job(self):
        output = self.root / 'animation'
        output.mkdir()
        requests = []

        def respond(request, **kwargs):
            requests.append(json.loads(request.data))
            return io.BytesIO(png_response())

        with patch('image_asset_generator.urlopen', side_effect=respond):
            for _ in range(2):
                PNGAssetLibrary(self.script, output,
                         style_context=self.context).prepare()
        character_requests = [row for row in requests
                              if 'Generate exactly ONE PNG illustration asset' in row['prompt']]
        self.assertEqual(len(character_requests), 1)

    def test_png_review_generates_character_poses_without_composed_stills(self):
        for phase, pose in zip(self.script['phases'], ('vẫy tay', 'chỉ tay')):
            phase['actions'] = [{'target': 'CLOUD', 'type': 'morph',
                                 'from': {'pose': 'default'}, 'to': {'pose': pose},
                                 'start': 0, 'end': 1, 'easing': 'linear', 'note': '',
                                 'motion': 'presentation'}]
        requests = []

        def respond(request, **kwargs):
            requests.append(json.loads(request.data))
            return io.BytesIO(png_response())

        with patch('image_asset_generator.urlopen', side_effect=respond):
            self.build(self.root / 'preview-only')
        character_requests = [row for row in requests if 'Generate exactly ONE PNG illustration asset' in row['prompt']]
        still_requests = [row for row in requests if 'Generate ONE complete static' in row['prompt']]
        self.assertEqual(len(character_requests), 3)
        self.assertEqual(len(still_requests), 0)
        self.assertEqual([len(row.get('reference_images', [])) for row in character_requests], [0, 1, 1])

    def test_png_review_counts_shared_images_once_across_phases_and_retries(self):
        output = self.root / 'preview-usage'
        output.mkdir()
        (output / 'kich_ban.json').write_text(json.dumps(self.script))
        fresh = json.loads(png_response())
        fresh.update(usage={'input_tokens': 120, 'cached_input_tokens': 80, 'output_tokens': 30},
                     metrics={'model_steps': 1, 'image_tool_calls': 1})
        responses = [io.BytesIO(json.dumps(fresh).encode())]
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        with patch('image_asset_generator.image_config', return_value=config), \
                patch('image_asset_generator.urlopen', side_effect=responses) as request:
            for _ in range(2):
                with collect_usage(output, 'images', lambda **event: None,
                                   phase_ids=[p['id'] for p in self.script['phases']]):
                    build_stills(self.script, output, self.context, lambda *args: None)
        request_count = 1
        self.assertEqual(request.call_count, request_count)
        stages = json.loads((output / 'token_usage.json').read_text())
        self.assertEqual(set(stages), {'images'})
        usage = stages['images']
        self.assertEqual(usage['requests'], request_count)
        self.assertEqual(usage['input_tokens'], 120)
        self.assertEqual(usage['cached_input_tokens'], 80)
        self.assertEqual(usage['fresh_input_tokens'], 40)
        self.assertEqual(usage['output_tokens'], 30)
        self.assertEqual(usage['total_tokens'], 150)
        self.assertEqual(usage['model_steps'], 1)
        self.assertEqual(usage['image_tool_calls'], 1)
        self.assertEqual(usage['unknown_requests'], 0)
        self.assertEqual(usage['shared']['requests'], 1)
        self.assertEqual(usage['shared']['input_tokens'], 120)
        for phase in self.script['phases']:
            row = usage['phases'][str(phase['id'])]
            self.assertEqual(row['requests'], 0)
            self.assertEqual(row['input_tokens'], 0)
