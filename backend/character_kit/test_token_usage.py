"""Offline accounting checks at the real text/image service boundaries."""
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from token_usage import (FIELDS, GENERATION_FIELDS, collect_usage, compact_usage,
                         image_generation_usage, operation_usage, phase_usage, track_request,
                         usage_stage)

from .catalog import read_json
from .chat import run_chat
from .pipeline import CANVAS, run
from .test_chat import CycleFixtureService, new_plan, run_plan
from .test_pipeline import IDENTITY, fixture_image


class TokenUsageTests(unittest.TestCase):
    def test_real_adapters_group_master_edit_and_six_frames_without_double_counting_cache(self):
        import plant_kurzge as planner
        text_usage = {'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 20}
        image_usage = {'input_tokens': 200, 'cached_input_tokens': 50, 'output_tokens': 100}
        review = {'passed': True, 'summary': 'Fixture only.', 'issues': []}
        text_results = iter([{**IDENTITY, 'view': 'front'}, new_plan(), review, run_plan(), review])
        cycle = CycleFixtureService(None).image('chat_cycle_sheet', '', [], (CANVAS[0] * 3, CANVAS[1] * 2))
        image_results = iter([fixture_image('master'), fixture_image('master'), cycle])

        def text_response(*args, **kwargs):
            return io.BytesIO(json.dumps({'success': True, 'result': json.dumps(next(text_results)),
                                         'usage': text_usage}).encode())

        def image_response(*args, **kwargs):
            return io.BytesIO(json.dumps({'success': True, 'data': [
                {'b64_json': base64.b64encode(next(image_results)).decode()}],
                'usage': image_usage, 'metrics': {'model_steps': 1, 'image_tool_calls': 1}}).encode())

        configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture', 'key': 'test', 'quality': 'medium'}
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(planner, 'API_URL', 'http://fixture/generate'), \
                patch.object(planner, 'API_KEY', 'test'), patch.object(planner, 'MODEL', 'fixture'), \
                patch.object(planner, 'urlopen', side_effect=text_response) as text_api, \
                patch('image_asset_generator.image_config', return_value=configuration), \
                patch('image_asset_generator.urlopen', side_effect=image_response) as image_api:
            root = Path(temporary)
            source, kit = root / 'input.png', root / 'kit'
            source.write_bytes(fixture_image('master'))
            run(source, kit, emit=lambda message: None)
            # A full cached resume must retain the original usage unchanged.
            run(source, kit, resume=True, emit=lambda message: None)
            requests = [
                {'id': 'a' * 32, 'text': 'Đổi sang áo đỏ.', 'basePresetId': None,
                 'history': [], 'createdAt': '2026-12-11T10:00:00+00:00'},
                {'id': 'b' * 32, 'text': 'Tạo dáng chạy 6 ảnh.', 'basePresetId': None,
                 'history': [], 'createdAt': '2026-12-11T10:01:00+00:00'}]
            video = root / 'video'
            video.mkdir()
            events = []
            with collect_usage(video, 'images', lambda **event: events.append(event)):
                for request in requests:
                    run_chat(kit, request, emit=lambda message: None)
            video_usage = read_json(video / 'token_usage.json')
            images = video_usage['images']
            self.assertEqual(set(video_usage), {'images'})
            self.assertEqual(images['requests'], 6)
            self.assertEqual(images['input_tokens'], 800)
            self.assertEqual(images['output_tokens'], 280)
            self.assertEqual(images['cached_input_tokens'], 340)
            self.assertEqual(images['fresh_input_tokens'], 460)
            self.assertEqual(images['total_tokens'], 1080)
            self.assertEqual(images['image_tool_calls'], 2)
            self.assertEqual(images['shared']['requests'], 6)
            self.assertNotIn('operations', images)
            self.assertEqual(events[-1]['tokenUsage'], video_usage)
            path = kit / '_internal/token_usage.json'
            usage = read_json(path)
            self.assertEqual(set(usage), {'character_kit_lab', 'character_chat'})
            master = usage['character_kit_lab']['master']
            self.assertEqual(master, {'input_tokens': 300, 'output_tokens': 120,
                                     'cached_input_tokens': 110, 'generation_attempts': 1,
                                     'generation_failures': 0, 'generation_retries': 0})
            chat = usage['character_chat']
            self.assertEqual(set(chat), {request['id'] for request in requests})
            for request in requests:
                operation = chat[request['id']]
                self.assertEqual(set(operation), set((*FIELDS, *GENERATION_FIELDS)))
                self.assertEqual(operation['input_tokens'], 400)
                self.assertEqual(operation['output_tokens'], 140)
                self.assertEqual(operation['cached_input_tokens'], 170)
                self.assertEqual(operation['generation_attempts'], 1)
                self.assertEqual(operation['generation_failures'], 0)
                self.assertEqual(operation['generation_retries'], 0)
            with collect_usage(video, 'images', lambda **event: None):
                for request in requests:
                    run_chat(kit, request, emit=lambda message: None)
            self.assertEqual(read_json(path), usage)
            self.assertEqual(read_json(video / 'token_usage.json'), video_usage)
            self.assertEqual((text_api.call_count, image_api.call_count), (5, 3))

    def test_forwarded_failures_and_retries_keep_parent_attribution(self):
        measured = {'input_tokens': 100, 'cached_input_tokens': 25, 'output_tokens': 20}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            kit = root / 'kit'
            kit.mkdir()
            for fails in (True, False):
                with collect_usage(root, 'images', lambda **event: None, phase_ids=[7]), \
                        phase_usage(7), operation_usage('video-operation'), \
                        collect_usage(kit, 'character_chat', lambda **event: None,
                                      compact=True, forward_to_parent=True), \
                        operation_usage('kit-turn'), usage_stage('kit-only'):
                    try:
                        with image_generation_usage(), track_request() as observe:
                            observe({'usage': measured,
                                     'metrics': {'model_steps': 1, 'image_tool_calls': 1}})
                            if fails:
                                raise ValueError('interrupted')
                    except ValueError:
                        pass
            stages = read_json(root / 'token_usage.json')
            self.assertEqual(set(stages), {'images'})
            row = stages['images']
            self.assertEqual(row['requests'], 2)
            self.assertEqual(row['input_tokens'], 200)
            self.assertEqual(row['output_tokens'], 40)
            self.assertEqual(row['image_tool_calls'], 2)
            self.assertEqual(row['phases']['7']['requests'], 2)
            self.assertEqual(row['shared']['requests'], 0)
            self.assertEqual(set(row['operations']), {'video-operation'})

    def test_forwarded_missing_usage_stays_unknown(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            kit = root / 'kit'
            kit.mkdir()
            with collect_usage(root, 'images', lambda **event: None), \
                    collect_usage(kit, 'character_chat', lambda **event: None,
                                  compact=True, forward_to_parent=True), operation_usage('turn'):
                with self.assertRaises(ValueError), track_request():
                    raise ValueError('no usage')
            row = read_json(root / 'token_usage.json')['images']
            self.assertEqual(row['requests'], 1)
            self.assertEqual(row['unknown_requests'], 1)
            self.assertIsNone(read_json(kit / 'token_usage.json')['character_chat']['turn']['input_tokens'])

    def test_failures_and_retries_are_preserved_across_resume(self):
        measured = {'input_tokens': 100, 'cached_input_tokens': 25, 'output_tokens': 20}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                with collect_usage(root, 'character_chat', lambda **event: None, compact=True), \
                        operation_usage('turn'), image_generation_usage(), track_request() as observe:
                    observe({'usage': measured})
                    raise ValueError('interrupted')
            row = read_json(root / 'token_usage.json')['character_chat']['turn']
            self.assertEqual(row['generation_attempts'], 1)
            self.assertEqual(row['generation_failures'], 1)
            self.assertEqual(row['generation_retries'], 0)
            with collect_usage(root, 'character_chat', lambda **event: None, compact=True), \
                    operation_usage('turn'), image_generation_usage(), track_request() as observe:
                observe({'usage': measured})
            row = read_json(root / 'token_usage.json')['character_chat']['turn']
            self.assertEqual(row, {'input_tokens': 200, 'output_tokens': 40,
                                   'cached_input_tokens': 50, 'generation_attempts': 2,
                                   'generation_failures': 1, 'generation_retries': 1})

    def test_invalid_image_is_a_failed_attempt_and_cache_is_not_an_attempt(self):
        from image_asset_generator import ImageAssetGenerator
        from .pipeline import png_bytes
        from PIL import Image
        valid = fixture_image('master')
        invalid = png_bytes(Image.open(io.BytesIO(valid)).convert('RGB'))
        usage = {'input_tokens': 100, 'cached_input_tokens': 25, 'output_tokens': 20}
        responses = [io.BytesIO(json.dumps({'success': True, 'usage': usage, 'data': [
            {'b64_json': base64.b64encode(raw).decode()}]}).encode()) for raw in (invalid, valid)]
        configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture', 'key': 'test', 'quality': 'medium'}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            generator = ImageAssetGenerator(root / 'cache', configuration, resume=True, usage_stage=None)
            with collect_usage(root, 'character_chat', lambda **event: None, compact=True), \
                    operation_usage('turn'), patch('image_asset_generator.urlopen', side_effect=responses) as api:
                with self.assertRaises(ValueError):
                    generator.generate('pose', transparent=True, requested_size=list(CANVAS))
                generator.generate('pose', transparent=True, requested_size=list(CANVAS))
                generator.generate('pose', transparent=True, requested_size=list(CANVAS))
            row = read_json(root / 'token_usage.json')['character_chat']['turn']
            self.assertEqual(row['input_tokens'], 200)
            self.assertEqual(row['generation_attempts'], 2)
            self.assertEqual(row['generation_failures'], 1)
            self.assertEqual(row['generation_retries'], 1)
            self.assertEqual(api.call_count, 2)

    def test_missing_usage_is_null_instead_of_zero_cost(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with collect_usage(root, 'character_chat', lambda **event: None, compact=True), \
                    operation_usage('turn'), image_generation_usage():
                with self.assertRaises(ValueError), track_request():
                    raise ValueError('no usage')
                with track_request() as observe:
                    observe({'usage': {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 0}})
            row = read_json(root / 'token_usage.json')['character_chat']['turn']
            self.assertTrue(all(row[key] is None for key in FIELDS))

    def test_migration_removes_details_without_inventing_old_failure_counts(self):
        totals = {'input_tokens': 100, 'output_tokens': 20, 'cached_input_tokens': 25,
                  'requests': 2, 'unknown_requests': 0}
        legacy = {'character_chat': {**totals, 'operations': {
            'completed': {**totals, 'output_image_count': 6, 'steps': {
                'chat_plan': {'requests': 1}, 'chat_cycle_sheet': {'requests': 1}}},
            'failed': {**totals, 'steps': {'chat_pose': {'requests': 2}}}}}}
        result = compact_usage(legacy)
        self.assertEqual(set(result['character_chat']['completed']), set((*FIELDS, *GENERATION_FIELDS)))
        self.assertEqual(result['character_chat']['completed']['generation_attempts'], 1)
        self.assertEqual(result['character_chat']['completed']['generation_failures'], 0)
        self.assertEqual(result['character_chat']['failed']['generation_retries'], 1)
        self.assertIsNone(result['character_chat']['failed']['generation_failures'])
        self.assertEqual(compact_usage(result), result)
        self.assertEqual(compact_usage({'character_chat': totals})['character_chat']['unattributed']['input_tokens'], 100)


if __name__ == '__main__':
    unittest.main()
