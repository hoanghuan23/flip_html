import json
from pathlib import Path
import tempfile
import unittest

from scripts.compare_video_usage import compare


class UsageComparisonTests(unittest.TestCase):
    def test_latest_snapshot_only_and_unknown_counts_stay_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            before = root / 'before.json'
            before.write_text(json.dumps({'animation': {'phases': {'1': {
                'requests': 1, 'input_tokens': 100, 'cached_input_tokens': 80,
                'fresh_input_tokens': 20, 'output_tokens': 4, 'total_tokens': 104}}}}))
            after = root / 'usage_calls.jsonl'
            base = {'id': 'a', 'stage': 'animation', 'phase': '1', 'thread_id': 't'}
            rows = [{**base, 'journal_event': 'progress', 'input_tokens': 4},
                    {**base, 'journal_event': 'final', 'input_tokens': 10,
                     'cached_input_tokens': 8, 'fresh_input_tokens': 2, 'output_tokens': 2,
                     'usage_complete': True},
                    {'id': 'b', 'stage': 'animation', 'phase': '2', 'journal_event': 'started'}]
            after.write_text('\n'.join(json.dumps(row) for row in rows) + '\n{broken')
            result = compare(before, after, ['1', '2'])
            self.assertEqual(result['after']['animation:1']['requests'], 1)
            self.assertEqual(result['after']['animation:1']['total_tokens'], 12)
            self.assertIsNone(result['after']['animation:1']['model_steps'])
            self.assertEqual(result['after']['animation:2']['incomplete_requests'], 1)
            self.assertIsNone(result['after']['animation:2']['input_tokens'])
