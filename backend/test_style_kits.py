import base64
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.app import create_app
from backend.image_store import MAX_IMAGE_BYTES


def data_url(raw, mime):
    return f'data:{mime};base64,' + base64.b64encode(raw).decode()


def raster(fmt='PNG'):
    output = io.BytesIO()
    Image.new('RGB', (32, 48), '#df3535').save(output, format=fmt)
    return output.getvalue()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 80"><rect x="8" y="8" width="24" height="64" fill="red"/></svg>'


class StyleKitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.templates = self.root / 'skills' / 'templates'
        self.storage = self.root / 'storage'
        self.client = TestClient(create_app(self.storage, templates_root=self.templates))
        self.addCleanup(self.client.close)
        self.url = '/api/styles/character-cartoon/kits'

    def upload(self, raw=None, filename='Bình cứu hỏa.png', mime='image/png', url=None):
        return self.client.post(url or self.url, json={
            'filename': filename, 'dataUrl': data_url(raster() if raw is None else raw, mime)})

    def test_raster_uploads_keep_original_pixels_and_can_be_previewed(self):
        for fmt, extension, mime in [('PNG', 'png', 'image/png'), ('JPEG', 'jpg', 'image/jpeg'),
                                     ('WEBP', 'webp', 'image/webp')]:
            with self.subTest(fmt=fmt):
                raw = raster(fmt)
                response = self.upload(raw, f'Bình cứu hỏa.{extension}', mime)
                self.assertEqual(response.status_code, 201, response.text)
                kit = response.json()
                self.assertEqual(kit['name'], 'Bình cứu hỏa')
                self.assertEqual(kit['styleId'], 'shared')
                directory = self.templates / 'character_kits' / kit.get('folder', kit['id'])
                self.assertEqual((directory / ('original.' + kit['format'])).read_bytes(), raw)
                self.assertTrue((directory / 'image.json').is_file())
                preview = self.client.get(kit['imageUrl'])
                self.assertEqual(preview.content, raw)
                self.assertEqual(preview.headers['content-type'], mime)
        self.assertEqual(len(self.client.get(self.url).json()['kits']), 3)
        self.assertFalse((self.storage / 'style_kits').exists())

    def test_svg_is_served_as_a_restricted_vector_image(self):
        response = self.upload(SVG, 'Bình cứu hỏa.svg', 'image/svg+xml')
        self.assertEqual(response.status_code, 201, response.text)
        preview = self.client.get(response.json()['imageUrl'])
        self.assertIn('image/svg+xml', preview.headers['content-type'])
        self.assertIn(b'viewBox="0 0 40 80"', preview.content)
        self.assertIn('sandbox', preview.headers['content-security-policy'])
        self.assertEqual(preview.headers['x-content-type-options'], 'nosniff')

    def test_kits_are_shared_across_styles_and_persist_across_app_instances(self):
        kit = self.upload().json()
        other_url = '/api/styles/data-visualization/kits'
        self.assertEqual(self.client.get(other_url).json(), {'kits': [kit]})
        other = self.upload(url=other_url).json()
        self.assertNotEqual(other['id'], kit['id'])
        wrong_style = kit['imageUrl'].replace('character-cartoon', 'data-visualization')
        self.assertEqual(self.client.get(wrong_style).content, raster())
        renamed = self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': ' Bình chữa cháy '})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        with TestClient(create_app(self.storage, templates_root=self.templates)) as restarted:
            saved = restarted.get(self.url).json()['kits']
            self.assertEqual([item['name'] for item in saved], ['Bình chữa cháy', other['name']])
            self.assertEqual(restarted.get(saved[0]['imageUrl']).content, raster())
            self.assertEqual(restarted.get(other_url).json()['kits'], saved)

    def test_default_templates_directory_is_independent_of_video_storage(self):
        with patch('backend.app.ROOT', self.root), TestClient(create_app(self.storage)) as client:
            response = client.post(self.url, json={'filename': 'kit.png', 'dataUrl': data_url(raster(), 'image/png')})
            self.assertEqual(response.status_code, 201, response.text)
            kit = response.json()
            directory = self.templates / 'character_kits' / kit.get('folder', kit['id'])
            self.assertEqual((directory / 'original.png').read_bytes(), raster())
            self.assertFalse((self.storage / 'style_kits').exists())

    def test_runtime_user_styles_access_the_shared_library(self):
        with patch('backend.models.load_style_config', return_value={'styles': [{'id': 'my-custom-style'}]}):
            url = '/api/styles/my-custom-style/kits'
            response = self.upload(url=url)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(self.client.get(url).json()['kits'][0]['styleId'], 'shared')
            self.assertEqual(self.client.get('/api/styles/shared/kits').json()['kits'], self.client.get(url).json()['kits'])

    def test_shared_namespace_can_manage_legacy_kits_without_copying(self):
        kit = self.upload().json()
        shared = '/api/styles/shared/kits'
        self.assertEqual(self.client.get(shared).json()['kits'], [kit])
        renamed = self.client.post(shared + '/' + kit['id'] + '/name', json={'name': 'Tên chung'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(self.client.get(self.url).json()['kits'][0]['name'], 'Tên chung')
        self.assertFalse((self.templates / 'style_kits/shared' / kit['id']).exists())
        new = self.upload(url=shared).json()
        self.assertEqual(new['styleId'], 'shared')
        self.assertEqual(len(self.client.get(self.url).json()['kits']), 2)
        self.assertEqual(self.client.post(shared + '/' + kit['id'] + '/delete').status_code, 200)
        self.assertEqual(self.client.get(self.url).json()['kits'], [new])
        self.assertEqual(self.client.get(kit['imageUrl']).status_code, 404)

    def test_new_folders_follow_upload_names_and_number_duplicates_across_styles(self):
        first = self.upload(filename='Gấu Nâu.png').json()
        second = self.upload(filename='gau nau.png', url='/api/styles/data-visualization/kits').json()
        third = self.upload(filename='GẤU NÂU.png').json()
        self.assertEqual([kit['folder'] for kit in (first, second, third)],
                         ['gau-nau', 'gau-nau-2', 'gau-nau-3'])
        for kit in (first, second, third):
            self.assertEqual((self.templates / 'character_kits' / kit['folder'] / 'original.png').read_bytes(), raster())
            self.assertEqual(self.client.get(kit['imageUrl']).content, raster())
        renamed = self.client.post(self.url + '/' + first['id'] + '/name', json={'name': 'Tên mới'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()['folder'], 'gau-nau')
        with TestClient(create_app(self.storage, templates_root=self.templates)) as restarted:
            self.assertEqual(len(restarted.get(self.url).json()['kits']), 3)
            self.assertEqual(restarted.get(first['imageUrl']).content, raster())
        self.assertFalse((self.templates / 'character_kits' / first['id']).exists())

    def test_bad_images_are_rejected_without_creating_library_entries(self):
        cases = [(b'not an image', 'bad.png', 'image/png'),
                 (raster('GIF'), 'bad.gif', 'image/gif'),
                 (b'<html/>', 'bad.svg', 'image/svg+xml'),
                 (b'<svg', 'bad.svg', 'image/svg+xml'),
                 (b'x' * (MAX_IMAGE_BYTES + 1), 'huge.png', 'image/png')]
        for raw, filename, mime in cases:
            with self.subTest(filename=filename):
                self.assertEqual(self.upload(raw, filename, mime).status_code, 422)
        self.assertEqual(self.client.get(self.url).json(), {'kits': []})

    def test_svg_executable_content_and_external_references_are_rejected(self):
        bodies = ['<script>alert(1)</script>', '<foreignObject><p>HTML</p></foreignObject>',
                  '<rect onload="alert(1)"/>', '<image href="https://example.com/a.png"/>',
                  '<set attributeName="href" to="javascript:alert(1)"/>']
        for body in bodies:
            raw = ('<svg xmlns="http://www.w3.org/2000/svg">' + body + '</svg>').encode()
            with self.subTest(body=body):
                self.assertEqual(self.upload(raw, 'unsafe.svg', 'image/svg+xml').status_code, 422)
        dtd = b'<!DOCTYPE svg [<!ENTITY x "entity">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>'
        self.assertEqual(self.upload(dtd, 'entity.svg', 'image/svg+xml').status_code, 422)
        self.assertEqual(self.client.get(self.url).json(), {'kits': []})

    def test_missing_styles_ids_and_blank_names(self):
        for url in ['/api/styles/unknown-style/kits', '/api/styles/../kits']:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.upload(url='/api/styles/unknown-style/kits').status_code, 404)
        kit = self.upload().json()
        for name in ['', '  ', 'x' * 81]:
            self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': name}).status_code, 422)
        self.assertEqual(self.client.get(self.url + '/not-an-id/image').status_code, 404)

    def test_failed_storage_write_is_not_listed_as_a_successful_upload(self):
        with patch('backend.style_kits.write_metadata', side_effect=OSError('disk full')):
            self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(self.client.get(self.url).json(), {'kits': []})
        self.assertEqual(list((self.templates / 'character_kits').iterdir()), [])

    def test_delete_removes_original_image_metadata_and_directory_permanently(self):
        kept = self.upload(filename='keep.png').json()
        for fmt, extension, mime in [('PNG', 'png', 'image/png'), ('JPEG', 'jpg', 'image/jpeg'),
                                     ('WEBP', 'webp', 'image/webp'), (None, 'svg', 'image/svg+xml')]:
            with self.subTest(extension=extension):
                kit = self.upload(SVG if fmt is None else raster(fmt), f'delete.{extension}', mime).json()
                directory = self.templates / 'character_kits' / kit.get('folder', kit['id'])
                response = self.client.post(self.url + '/' + kit['id'] + '/delete')
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {'id': kit['id']})
                self.assertFalse(directory.exists())
                self.assertEqual(self.client.get(kit['imageUrl']).status_code, 404)
                self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/name', json={'name': 'gone'}).status_code, 404)
        with TestClient(create_app(self.storage, templates_root=self.templates)) as restarted:
            self.assertEqual(restarted.get(self.url).json()['kits'], [kept])
            self.assertEqual(restarted.get(kept['imageUrl']).status_code, 200)

    def test_delete_is_shared_across_styles_and_rejects_missing_or_invalid_ids(self):
        kit = self.upload().json()
        other_url = '/api/styles/data-visualization/kits'
        other = self.upload(url=other_url).json()
        for url in ['/api/styles/unknown-style/kits/' + kit['id'] + '/delete',
                    self.url + '/not-an-id/delete', self.url + '/' + '0' * 32 + '/delete']:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.client.post(other_url + '/' + kit['id'] + '/delete').status_code, 200)
        self.assertEqual(self.client.post(self.url + '/' + kit['id'] + '/delete').status_code, 404)
        self.assertEqual(self.client.get(other_url).json()['kits'], [other])
        self.assertEqual(self.client.get(other['imageUrl']).status_code, 200)

    def test_delete_storage_error_is_reported_and_can_be_retried(self):
        kit = self.upload().json()
        url = self.url + '/' + kit['id'] + '/delete'
        with patch('backend.style_kits.shutil.rmtree', side_effect=OSError('permission denied')):
            self.assertEqual(self.client.post(url).status_code, 503)
        self.assertEqual(self.client.get(self.url).json()['kits'], [kit])
        self.assertEqual(self.client.get(kit['imageUrl']).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 200)


if __name__ == '__main__':
    unittest.main()
