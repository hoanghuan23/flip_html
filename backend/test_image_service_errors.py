"""Offline failures at the Codex image request boundary."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import codex_cli
from image_asset_generator import ImageAssetGenerator, image_config


class ImageServiceErrorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.generator = ImageAssetGenerator(self.root, resume=True)

    def generate(self):
        return self.generator.generate('sample', transparent=False, requested_size=[32, 32])

    def test_disabled_cli_has_no_fallback(self):
        with patch.object(codex_cli, 'enabled', return_value=False), self.assertRaisesRegex(
                ValueError, 'Cần VIDEO_AI_BACKEND=codex-cli và đăng nhập Codex CLI.'):
            image_config()

    def test_cli_error_is_not_a_png_repair(self):
        with patch.object(codex_cli, 'request', side_effect=codex_cli.CodexError('login failed')) as request:
            with self.assertRaisesRegex(codex_cli.CodexError, 'login failed'):
                self.generate()
            request.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_repair_is_rejected_and_never_cached(self):
        with patch.object(codex_cli, 'request', side_effect=[b'bad', b'still bad']) as request:
            with self.assertRaisesRegex(ValueError, 'PNG'):
                self.generate()
            self.assertEqual(request.call_count, 2)
            self.assertIn('failed PNG validation', request.call_args.args[0])
        rejected, = self.root.iterdir()
        self.assertTrue(rejected.name.endswith('.rejected.png'))
        self.assertEqual(rejected.read_bytes(), b'still bad')
        self.assertEqual(self.generator.stats['generated'], 0)

    def test_cli_error_during_repair_propagates(self):
        with patch.object(codex_cli, 'request', side_effect=[b'bad', codex_cli.CodexError('timeout')]) as request:
            with self.assertRaisesRegex(codex_cli.CodexError, 'timeout'):
                self.generate()
            self.assertEqual(request.call_count, 2)
        self.assertFalse(list(self.root.glob('*.json')))
