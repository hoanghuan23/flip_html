import json
from pathlib import Path
import tempfile
import unittest

from backend.image_store import ImageBinding, resolve_images


class OptionalImageTests(unittest.TestCase):
    def test_missing_unmentioned_upload_is_optional_but_explicit_mention_requires_it(self):
        binding = ImageBinding(number=1, kind='illustration', imageId='a' * 32)
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            self.assertEqual(resolve_images(storage, 'project', [binding], 'Giải thích hình tròn.'), [])
            with self.assertRaisesRegex(ValueError, '@image_1 không còn trên server'):
                resolve_images(storage, 'project', [binding], 'Hiển thị @image_1.')
            with self.assertRaisesRegex(ValueError, 'Chưa tải ảnh minh họa'):
                resolve_images(storage, 'project', [], 'Hiển thị @image_1.')

            image = storage / 'images/project' / binding.imageId
            image.mkdir(parents=True)
            (image / 'image.json').write_text(json.dumps({
                'projectId': 'project', 'number': 1, 'kind': 'illustration',
                'extension': 'png', 'sha256': '0' * 64,
            }), encoding='utf-8')
            self.assertEqual(resolve_images(storage, 'project', [binding], 'Giải thích hình tròn.'), [])
            with self.assertRaisesRegex(ValueError, '@image_1 không còn trên server'):
                resolve_images(storage, 'project', [binding], 'Hiển thị @image_1.')


if __name__ == '__main__':
    unittest.main()
