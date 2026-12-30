"""Offline accounting checks at the real text/image service boundaries."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from token_usage import (FIELDS, GENERATION_FIELDS, collect_usage, compact_usage,
                         image_generation_usage, operation_usage, phase_usage, track_request,
                         usage_stage)

from .catalog import read_json
from .pipeline import CANVAS
from .test_pipeline import fixture_image


class TokenUsageTests(unittest.TestCase):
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
        responses = iter((invalid, valid))

        def fake_request(prompt, *, observe, **kwargs):
            observe({'usage': usage})
            return next(responses)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            generator = ImageAssetGenerator(root / 'cache', resume=True, usage_stage=None)
            with collect_usage(root, 'character_chat', lambda **event: None, compact=True), \
                    operation_usage('turn'), patch('backend.codex_cli._request', side_effect=fake_request) as api:
                _, generated = generator.generate('pose', transparent=True, requested_size=list(CANVAS))
                _, cached = generator.generate('pose', transparent=True, requested_size=list(CANVAS))
                self.assertFalse(generated['resumed'])
                self.assertTrue(cached['resumed'])
                self.assertIn('failed PNG validation', api.call_args.args[0])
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
