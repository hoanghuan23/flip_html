import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from backend.test_graphics import graphics_script, png_response
from backend.test_scene_design import designed_shot
from backend.test_still_previews import review_script
from image_asset_generator import ImageAssetGenerator, normalize_png, validate_png
from png_assets import PNGAssetLibrary, _ImageConcurrency, asset_prompt, legacy_asset_prompt, image_specs
from render_style import load_render_style
from token_usage import collect_usage, phase_usage, track_request


CONFIG = {'url': 'http://localhost/generate-image', 'model': 'fixture', 'key': 'test', 'quality': 'medium'}


class ImageOptimizationTests(unittest.TestCase):
    def test_parallel_requests_publish_on_completion_but_preserve_manifest_order_and_usage(self):
        start = threading.Barrier(3, timeout=5)
        first_ready = threading.Event()
        published, progress = [], []
        payload = json.loads(png_response())
        payload['usage'] = dict(input_tokens=10, cached_input_tokens=2, output_tokens=3)
        payload['metrics'] = dict(image_tool_calls=1, model_steps=1)

        def respond(request, **kwargs):
            start.wait()
            if not json.loads(request.data)['transparent']:
                self.assertTrue(first_ready.wait(5))
            return io.BytesIO(json.dumps(payload).encode())

        def ready(row):
            published.append(row['id'])
            first_ready.set()

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), \
                patch('image_asset_generator.image_config', return_value=CONFIG), \
                patch('image_asset_generator.urlopen', side_effect=respond):
            os.environ.pop('IMAGE_MAX_WORKERS', None)
            output = Path(directory)
            library = PNGAssetLibrary(review_script(), output, on_progress=lambda *args: progress.append(args))
            with collect_usage(output, 'animation', lambda **kw: None), phase_usage('scene'):
                library.prepare(on_asset=ready)
            self.assertNotEqual(published[0], 'DESERT')
            self.assertEqual(progress, [('images', i, 3) for i in range(4)])
            self.assertEqual([r['id'] for r in library.metadata], ['DESERT', 'CLOUD', 'CACTUS'])
            usage = json.loads((output / 'token_usage.json').read_text())['images']['phases']['scene']
            self.assertEqual((usage['requests'], usage['total_tokens'], usage['image_tool_calls']), (3, 39, 3))

    def test_retry_reuses_finished_images_and_new_jobs_have_distinct_wire_requests(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, IMAGE_MAX_WORKERS='1'), \
                patch('image_asset_generator.image_config', return_value=CONFIG), \
                patch('image_asset_generator.urlopen') as api:
            script = review_script()
            output = Path(directory) / ('a' * 32)
            api.side_effect = [io.BytesIO(png_response()), ValueError('interrupted')]
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                PNGAssetLibrary(script, output).prepare()
            self.assertEqual(api.call_count, 2)
            self.assertFalse((output / 'png_assets.json').exists())
            failed = api.call_args.args[0].data
            api.side_effect = lambda *a, **k: io.BytesIO(png_response())
            PNGAssetLibrary(script, output).prepare()
            self.assertEqual(api.call_count, 4)
            self.assertEqual(api.call_args_list[2].args[0].data, failed)
            PNGAssetLibrary(script, Path(directory) / ('b' * 32)).prepare()
            self.assertEqual(api.call_count, 7)
            self.assertNotEqual(api.call_args_list[4].args[0].data, api.call_args_list[0].args[0].data)
            self.assertNotEqual(api.call_args_list[5].args[0].data, failed)

    def test_duplicate_requests_share_one_png_across_parallel_layers(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, IMAGE_MAX_WORKERS='3'), \
                patch('image_asset_generator.image_config', return_value=CONFIG), \
                patch('png_assets.asset_prompt', return_value='Identical artwork'), \
                patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as api:
            output = Path(directory)
            library = PNGAssetLibrary(review_script(), output).prepare()
            # The two transparent objects share a recipe. The opaque background has its own.
            self.assertEqual(api.call_count, 2)
            self.assertEqual(len(library.metadata), 3)
            self.assertEqual(len(list((output / 'generated_images').glob('*.json'))), 2)

    def test_parallel_failure_stops_queue_and_keeps_inflight_success_for_retry(self):
        started = threading.Barrier(2, timeout=5)
        failed = threading.Event()

        def respond(request, **kwargs):
            started.wait()
            if json.loads(request.data)['transparent']:
                failed.set()
                raise ValueError('interrupted')
            self.assertTrue(failed.wait(5))
            return io.BytesIO(png_response())

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, IMAGE_MAX_WORKERS='2'), \
                patch('image_asset_generator.image_config', return_value=CONFIG), \
                patch('image_asset_generator.urlopen', side_effect=respond) as api:
            output = Path(directory)
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                PNGAssetLibrary(review_script(), output).prepare()
            self.assertEqual(api.call_count, 2)
            self.assertFalse((output / 'png_assets.json').exists())
            api.reset_mock()
            api.side_effect = lambda *a, **k: io.BytesIO(png_response())
            PNGAssetLibrary(review_script(), output).prepare()
            self.assertEqual(api.call_count, 2)
            self.assertTrue(all(json.loads(call.args[0].data)['transparent'] for call in api.call_args_list))

    def test_invalid_worker_count_fails_before_generation(self):
        with tempfile.TemporaryDirectory() as directory, patch('png_assets.ImageAssetGenerator') as factory:
            for value in ['0', '-1', '1.5', 'many']:
                with self.subTest(value=value), patch.dict(os.environ, IMAGE_MAX_WORKERS=value):
                    with self.assertRaisesRegex(ValueError, 'IMAGE_MAX_WORKERS'):
                        PNGAssetLibrary(review_script(), Path(directory)).prepare()
            factory.assert_not_called()

    def test_worker_setting_above_four_runs_only_available_sources(self):
        script = review_script()
        for index in range(3):
            script['assets'].append(dict(script['assets'][-1], id=f'PROP_{index}'))
        barrier = threading.Barrier(6, timeout=5)

        def respond(request, **kwargs):
            barrier.wait()
            return io.BytesIO(png_response())

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, IMAGE_MAX_WORKERS='10'), \
                patch('image_asset_generator.image_config', return_value=CONFIG), \
                patch('image_asset_generator.urlopen', side_effect=respond) as api:
            PNGAssetLibrary(script, Path(directory)).prepare()
            self.assertEqual(api.call_count, 6)

    def test_overload_burst_reduces_once_then_recovers_on_new_requests(self):
        concurrency = _ImageConcurrency(10)
        with patch('png_assets.time.monotonic', return_value=100):
            concurrency.throttle(0, 9)
            concurrency.throttle(0, 2)
        self.assertEqual(concurrency.resume_at, 109)
        self.assertEqual(concurrency.limit, 5)
        for _ in range(5):
            concurrency.succeeded(0)
        self.assertEqual(concurrency.limit, 5)
        for _ in range(3):
            concurrency.succeeded(1)
        self.assertEqual(concurrency.limit, 6)
        for _ in range(20):
            concurrency.succeeded(1)
        self.assertEqual(concurrency.limit, 10)

    def test_service_backoff_retries_same_request_and_counts_every_attempt(self):
        for status in (429, 502, 503):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory, \
                    patch('image_asset_generator.image_config', return_value=CONFIG), \
                    patch('image_asset_generator.urlopen') as api, patch('png_assets.time.sleep') as sleep:
                output = Path(directory)
                api.side_effect = [HTTPError(CONFIG['url'], status, 'Busy', {'Retry-After': '7'}, io.BytesIO()),
                                   HTTPError(CONFIG['url'], status, 'Busy', {}, io.BytesIO()),
                                   io.BytesIO(png_response())]
                progress = []
                with collect_usage(output, 'animation', lambda **kwargs: None):
                    PNGAssetLibrary(graphics_script(), output, on_progress=lambda *args: progress.append(args)).prepare()
                self.assertEqual(api.call_count, 3)
                self.assertEqual(len({call.args[0].data for call in api.call_args_list}), 1)
                self.assertEqual([round(call.args[0]) for call in sleep.call_args_list], [7, 4])
                self.assertEqual(progress, [('images', 0, 1), ('images', 1, 1)])
                usage = json.loads((output / 'token_usage.json').read_text())
                self.assertEqual(usage['images']['requests'], 3)

    def test_retry_limit_and_permanent_errors_stop_the_queue(self):
        for status, attempts in [(503, 3), (401, 1)]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory, \
                    patch('image_asset_generator.image_config', return_value=CONFIG), \
                    patch('image_asset_generator.urlopen') as api, patch('png_assets.time.sleep'):
                api.side_effect = [HTTPError(CONFIG['url'], status, 'Failed', {}, io.BytesIO())
                                   for _ in range(attempts)]
                with self.assertRaisesRegex(ValueError, f'CLOUD.*HTTP {status}'):
                    PNGAssetLibrary(graphics_script(), Path(directory)).prepare()
                self.assertEqual(api.call_count, attempts)

    def test_views_and_poses_reference_the_first_image_of_their_own_source(self):
        script = designed_shot()
        second = copy.deepcopy(script['phases'][0])
        second['id'] = 2
        second['scene_design']['camera']['orientation'] = 'reverse view'
        script['phases'].append(second)
        with tempfile.TemporaryDirectory() as directory, patch('png_assets.ImageAssetGenerator') as factory, \
                patch('png_assets._check_layers'):
            output = Path(directory)
            paths = {}

            def render(prompt, reference_images, **kwargs):
                source = next(name for name in ('actor', 'support', 'room') if f'"id": "{name}' in prompt)
                self.assertEqual(reference_images, [paths[source]] if source in paths else [])
                path = output / (hashlib.sha256(prompt.encode()).hexdigest() + '.png')
                path.write_bytes(base64.b64decode(json.loads(png_response())['data'][0]['b64_json']))
                paths.setdefault(source, path)
                return path, {}

            factory.return_value.generate.side_effect = render
            library = PNGAssetLibrary(script, output).prepare()
            self.assertEqual(factory.return_value.generate.call_count, 8)
            self.assertEqual(len(library.metadata), 10)
            self.assertEqual(library.metadata[0]['file'], library.metadata[1]['file'])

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
