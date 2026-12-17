import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from image_asset_generator import ImageAssetGenerator, ImageServiceError
from token_usage import collect_usage


CONFIG = {'url': 'http://localhost/generate-image', 'model': 'fixture',
          'key': 'private-diagnostic-key', 'quality': 'medium'}


class ImageServiceErrorTests(unittest.TestCase):
    def fail_request(self, directory, body, status=502):
        error = HTTPError(CONFIG['url'], status, 'Gateway error', {}, io.BytesIO(body))
        with patch('image_asset_generator.urlopen', side_effect=error):
            with self.assertRaises(ImageServiceError) as caught:
                ImageAssetGenerator(Path(directory) / 'images', CONFIG).generate(
                    'sample', transparent=False, requested_size=[32, 32])
        return caught.exception

    def test_gateway_detail_and_usage_survive_the_same_error_response(self):
        payload = {'detail': 'Codex image generation failed',
                   'usage': {'input_tokens': 120, 'cached_input_tokens': 80, 'output_tokens': 30},
                   'metrics': {'model_steps': 2, 'image_tool_calls': 1}}
        with tempfile.TemporaryDirectory() as directory:
            with collect_usage(Path(directory), 'style', lambda **event: None):
                error = self.fail_request(directory, json.dumps(payload).encode())
            self.assertIn('HTTP 502: Codex image generation failed', str(error))
            self.assertEqual(error.status, 502)
            self.assertTrue(error.transient)
            row = json.loads((Path(directory) / 'token_usage.json').read_text())['images']
            self.assertEqual(row['requests'], 1)
            self.assertEqual(row['unknown_requests'], 0)
            self.assertEqual(row['total_tokens'], 150)
            self.assertEqual(row['image_tool_calls'], 1)
            self.assertEqual(row['model_steps'], 2)
            self.assertFalse((Path(directory) / 'images').exists())

    def test_details_are_redacted_normalized_and_bounded_without_a_collector(self):
        body = json.dumps({'detail': CONFIG['key'] + '\n' + 'x' * 1000}).encode()
        with tempfile.TemporaryDirectory() as directory:
            error = self.fail_request(directory, body)
        self.assertNotIn(CONFIG['key'], str(error))
        self.assertIn('[REDACTED]', str(error))
        self.assertNotIn('\n', str(error))
        self.assertLess(len(str(error)), 550)

    def test_non_json_oversized_or_non_string_details_use_the_fallback(self):
        for body in (b'<html>proxy failure</html>', b'x' * 65537,
                     b'{"detail":[{"msg":"invalid"}]}', b'[]', b''):
            with self.subTest(body=body[:40]), tempfile.TemporaryDirectory() as directory:
                error = self.fail_request(directory, body)
                self.assertIn('kiểm tra model, API key và server', str(error))
                self.assertNotIn('<html>', str(error))

    def test_timeout_keeps_its_explanation_and_auth_errors_are_not_transient(self):
        with tempfile.TemporaryDirectory() as directory:
            error = self.fail_request(directory, b'{"detail":"Upstream timed out"}', status=504)
            self.assertIn('timeout ở phía dịch vụ', str(error))
            self.assertIn('Upstream timed out', str(error))
            error = self.fail_request(directory, b'{"detail":"Unauthorized"}', status=401)
            self.assertFalse(error.transient)
            self.assertIn('HTTP 401: Unauthorized', str(error))


if __name__ == '__main__':
    unittest.main()
