import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from backend.image_store import ImageBinding, ImageUpload, decode_image, resolve_images, save_image


class ImageUploadTests(unittest.TestCase):
    def image_bytes(self, fmt):
        output = io.BytesIO()
        Image.new('RGB', (8, 8), 'green').save(output, format=fmt)
        return output.getvalue()

    def data_url(self, raw, mime='image/png'):
        return f'data:{mime};base64,{base64.b64encode(raw).decode("ascii")}'

    def test_detects_supported_formats_independently_of_browser_mime(self):
        for fmt in ('JPEG', 'PNG', 'WEBP'):
            raw = self.image_bytes(fmt)
            for mime in ('image/jpeg', 'image/png', 'image/webp'):
                with self.subTest(format=fmt, mime=mime):
                    self.assertEqual(decode_image(self.data_url(raw, mime)), (raw, fmt.lower()))

    def test_mislabeled_png_preserves_original_jpeg_and_resolves_for_script(self):
        raw = self.image_bytes('JPEG')
        upload = ImageUpload(projectId='project', number=1, kind='illustration',
                             filename='chocanh.png', dataUrl=self.data_url(raw))
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            saved = save_image(storage, upload)
            binding = ImageBinding(number=1, kind='illustration', imageId=saved['id'])
            resolved, = resolve_images(storage, 'project', [binding], 'Hiển thị @image_1.')
            self.assertEqual(resolved['extension'], 'jpg')
            self.assertEqual(resolved['filename'], 'chocanh.png')
            self.assertEqual(resolved['path'].name, 'original.jpg')
            self.assertEqual(resolved['path'].read_bytes(), raw)
            self.assertEqual(saved['sha256'], hashlib.sha256(raw).hexdigest())

    def test_rejects_unsupported_image_content_even_with_allowed_mime(self):
        for fmt in ('GIF', 'BMP'):
            with self.subTest(format=fmt), self.assertRaisesRegex(ValueError, 'Chỉ nhận ảnh JPG'):
                decode_image(self.data_url(self.image_bytes(fmt)))

    def test_rejects_unreadable_image_content(self):
        with self.assertRaisesRegex(ValueError, 'Không đọc được ảnh'):
            decode_image(self.data_url(b'not an image'))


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
