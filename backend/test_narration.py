"""VieNeu tests ported from main without the removed graphics renderers."""
import io
from importlib.metadata import PackageNotFoundError
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

from backend.narration import get_tts, synthesize, tts_config


class NarrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as output:
            output.setparams((1, 2, 1000, 0, 'NONE', 'not compressed'))
            output.writeframes(b'\x00\x00' * 1710)
        cls.wav = buffer.getvalue()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        get_tts.cache_clear()
        self.addCleanup(get_tts.cache_clear)
        settings = patch.dict('os.environ', {'VIENEU_VOICE': ''})
        settings.start()
        self.addCleanup(settings.stop)
        version = patch('backend.narration.version', return_value='3.8.5')
        version.start()
        self.addCleanup(version.stop)

    def engine(self):
        tts = Mock()
        tts.save.side_effect = lambda audio, path: Path(path).write_bytes(self.wav)
        return patch('backend.narration.get_tts', return_value=tts)

    def test_tts_cache_and_invalid_cache_regeneration(self):
        with self.engine() as factory:
            path, metadata = synthesize('Độ cao 550 km.', self.root)
            synthesize('Độ cao 550 km.', self.root)
            tts = factory.return_value
            tts.infer.assert_called_once_with(text='Độ cao 550 km.', voice='Hải Đăng')
            self.assertEqual(factory.call_count, 1)
            self.assertEqual(path.suffix, '.wav')
            self.assertAlmostEqual(metadata['duration'], 1.71)
            self.assertEqual(metadata['provider'], 'vieneu')
            self.assertIsNone(metadata['alignment'])
            path.write_bytes(b'broken')
            synthesize('Độ cao 550 km.', self.root)
            self.assertEqual(tts.infer.call_count, 2)
            metadata_path = path.with_suffix('.json')
            saved = json.loads(metadata_path.read_text())
            saved['duration'] += 1
            metadata_path.write_text(json.dumps(saved))
            synthesize('Độ cao 550 km.', self.root)
            self.assertEqual(tts.infer.call_count, 3)
            with patch.dict('os.environ', {'VIENEU_VOICE': 'Minh Quân'}):
                other, _ = synthesize('Độ cao 550 km.', self.root)
            self.assertNotEqual(path, other)
            tts.infer.assert_called_with(text='Độ cao 550 km.', voice='Minh Quân')
            with patch('backend.narration.version', return_value='3.8.6'):
                upgraded, _ = synthesize('Độ cao 550 km.', self.root)
            self.assertNotEqual(path, upgraded)

    def test_tts_model_is_loaded_once_and_initialization_errors_are_clear(self):
        module = Mock()
        with patch.dict('sys.modules', {'vieneu': module}):
            self.assertIs(get_tts(), get_tts())
            module.Vieneu.assert_called_once_with()
            get_tts.cache_clear()
            module.Vieneu.side_effect = RuntimeError('model unavailable')
            with self.assertRaisesRegex(ValueError, 'khởi tạo được VieNeu'):
                get_tts()
        with patch('backend.narration.version', side_effect=PackageNotFoundError):
            with self.assertRaisesRegex(ValueError, 'pip install'):
                tts_config()

    def test_tts_errors_do_not_publish_broken_audio_or_metadata(self):
        with self.engine() as factory:
            tts = factory.return_value
            tts.infer.side_effect = RuntimeError('internal model error')
            with self.assertRaisesRegex(ValueError, 'VIENEU_VOICE'):
                synthesize('text', self.root)
            tts.infer.side_effect = None
            tts.save.side_effect = lambda audio, path: Path(path).write_bytes(b'broken wav')
            with self.assertRaisesRegex(ValueError, 'ffprobe'):
                synthesize('text', self.root)
            self.assertEqual(list(self.root.iterdir()), [])
            tts.save.side_effect = OSError('disk full')
            with self.assertRaisesRegex(ValueError, 'cache'):
                synthesize('text', self.root)
            self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
