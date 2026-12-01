"""Uploaded backgrounds use exact local pixels throughout review and animation."""
import base64
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from PIL import Image

from asset_review import phase_images
from backend.illustrations import (attach_events, background_id, uploaded_background,
                                   validate_events)
from backend.script_worker import run_script
from backend.scripts import project_script
from backend.still_previews import build_stills, load_stills
from backend.test_graphics import graphics_script, phase_svg, png_response
from generate_kurzge import clean_svg, write_phase
from image_motion_ai import NS, Renderer, image_specs, phase_prompt, prompt_library
from render_style import load_render_style


class IllustrationCueTests(unittest.TestCase):
    def test_ancient_records_resolve_three_exact_uploads_and_spoken_cues(self):
        script = graphics_script()
        phase = script['phases'][0]
        phase['voiceover'] = ('Những ghi chép về bệnh dại đầu tiên đã xuất hiện những phiến đá cổ. '
                              'Aristotle cũng từng mô tả bệnh nhân dại. Trong khi Celsus phát hiện nước bọt chó.')
        visual = (
            '1. **Cảnh 3.1 — Những phiến đá cổ.** Khi đọc “Những ghi chép về bệnh dại đầu tiên”, '
            'ảnh @image_3 dùng làm chú giải các phiến đá cổ xuất hiện ở nửa trái. Xeko ở nửa phải.\n'
            '2. **Cảnh 3.2 — Aristotle.** Đến “Aristotle cũng từng mô tả”, thay cảnh trước bằng '
            'ảnh @image_4 chú giải Aristotle ở bên trái, có nhãn “Aristotle”.\n'
            '3. **Cảnh 3.3 — Celsus.** Đến “Trong khi Celsus”, xóa ảnh Aristotle và Xeko. '
            'Ảnh @image_5 chú giải Celsus xuất hiện ở bên trái, có nhãn “Celsus”.')
        refs = [{'number': n, 'kind': 'illustration'} for n in (3, 4, 5)]
        attach_events(script, [{'animation': visual}, {'animation': 'CLOUD chuyển động.'}], refs)
        validate_events(script, refs)
        events = phase['illustration_events']
        self.assertEqual([e['number'] for e in events], [3, 4, 5])
        self.assertEqual([e['operation'] for e in events], ['show', 'replace', 'replace'])
        self.assertEqual([e['cue'] for e in events], ['Những ghi chép về bệnh dại đầu tiên',
                                                   'Aristotle cũng từng mô tả', 'Trong khi Celsus'])
        self.assertTrue(all(e['bounds'] == [130, 160, 780, 620] for e in events))
        self.assertEqual([e['caption'] for e in events], ['', 'Aristotle', 'Celsus'])
        self.assertEqual(script['phases'][1]['illustration_events'], [])
        prompt = phase_prompt(script, 1, prompt_library(script, index=1))
        self.assertIn('Không lấy asset/pose từ phase trước', prompt)
        self.assertIn('"number": 3', prompt)

    def test_quoted_read_until_and_from_cues_and_missing_cue(self):
        for intro in ('Khi đọc đến', 'Khi đọc', 'Khi nói', 'Khi nhắc đến', 'Đến', 'Từ'):
            with self.subTest(intro=intro):
                script = graphics_script()
                script['phases'][0]['voiceover'] = 'Nghĩ tới chó đầu tiên.'
                attach_events(script, [{'animation': f'{intro} “chó đầu tiên”, ảnh @image_2 hiện ở nửa phải.'}],
                              [{'number': 2, 'kind': 'illustration'}])
                event = script['phases'][0]['illustration_events'][0]
                self.assertEqual(event['cue'], 'chó đầu tiên')
                self.assertEqual(event['bounds'], [1010, 160, 780, 620])
        with self.assertRaisesRegex(ValueError, 'Không tìm được cụm lời đọc'):
            attach_events(graphics_script(), [{'animation': 'Khi đọc “Không có”, ảnh @image_2 xuất hiện.'}],
                          [{'number': 2, 'kind': 'illustration'}])

    def test_prior_phase_artwork_cannot_substitute_for_an_uploaded_illustration(self):
        script = graphics_script()
        script['assets'].append({'id': 'OLD_TIMELINE', 'name': 'Old timeline', 'category': 'object',
                                 'description': 'Only belongs to the previous phase.'})
        script['phases'][0]['description'] = 'OLD_TIMELINE is visible.'
        script['phases'][1]['illustration_events'] = [
            {'operation': 'show', 'number': 3, 'cue': 'Mây', 'bounds': [130, 160, 780, 620]}]
        tree = ET.fromstring(phase_svg(script['phases'][1]))
        description = tree.find(f'{{{NS}}}desc')
        contract = json.loads(description.text)
        contract['instances'].append({'id': 'wrong-image3', 'asset': 'OLD_TIMELINE',
                                      'space': 'annotation-space', 'mode': 'overlay',
                                      'reason': 'Placeholder for @image_3.'})
        description.text = json.dumps(contract)
        tree.find(f'{{{NS}}}g[@id="artwork"]').append(
            ET.Element(f'{{{NS}}}use', {'id': 'wrong-image3', 'href': '#OLD_TIMELINE'}))
        with tempfile.TemporaryDirectory() as directory:
            renderer = Renderer(script, Path(directory), None, clean_svg)
            renderer.library = (f'<svg xmlns="{NS}"><defs>'
                                '<g id="CLOUD"/><g id="OLD_TIMELINE"/></defs></svg>')
            with self.assertRaisesRegex(ValueError, 'Không dùng đồ họa phase trước thay ảnh chú giải'):
                renderer.clean_phase(ET.tostring(tree, encoding='unicode'), 2)

    def test_upload_overlays_seek_backward_and_keep_original_aspect_ratio(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            references = {}
            for number, color in ((3, 'red'), (4, 'green'), (5, 'blue')):
                stream = io.BytesIO()
                Image.new('RGB', (100, 200), color).save(stream, format='PNG')
                references[number] = 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()
            phase = {'name': 'Ghi chép cổ xưa', 'duration': 12, 'illustration_events': [
                {'operation': 'show' if n == 3 else 'replace', 'number': n, 'time': t,
                 'caption': '', 'bounds': [130, 160, 780, 620]}
                for n, t in ((3, 0), (4, 4), (5, 8))]}
            write_phase(output, 1, phase, '<svg xmlns="http://www.w3.org/2000/svg"></svg>', {},
                        background='#ffffff', references=references)
            browser_script = r'''
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./scripts/chrome-path.cjs');
(async () => {
  const browser = await puppeteer.launch({executablePath: chromePath(), headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage']});
  try {
    const page = await browser.newPage();
    await page.setViewport({width: 1920, height: 1080});
    await page.goto(require('node:url').pathToFileURL(require('node:fs').readFileSync(0, 'utf8')).href);
    await page.evaluate(() => window.previewReady);
    const results = [];
    for (const t of [1, 5, 9, 5, 1]) {
      await page.evaluate(t => window.renderAt(t), t);
      await page.evaluate(() => document.querySelector('#illustration-card img').decode());
      results.push((await page.screenshot()).toString('base64'));
    }
    // The parent's seek path also updates images, without calling renderAt.
    await page.evaluate(() => { window.renderAt(9); window.postMessage({t: 1}, '*'); });
    await page.waitForFunction(() => document.querySelector('#illustration-card img').alt === '@image_3');
    process.stdout.write(JSON.stringify(results));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
'''
            result = subprocess.run(['node', '-e', browser_script], input=str(output / 'phase_1.html'),
                                    capture_output=True, text=True, timeout=30,
                                    cwd=Path(__file__).resolve().parent.parent / 'frontend')
            self.assertEqual(result.returncode, 0, result.stderr)
            for frame, color in zip(json.loads(result.stdout), [(255, 0, 0), (0, 128, 0), (0, 0, 255),
                                                                (0, 128, 0), (255, 0, 0)]):
                with Image.open(io.BytesIO(base64.b64decode(frame))) as screenshot:
                    self.assertEqual(screenshot.getpixel((520, 400))[:3], color)
                    # Portrait upload fits inside the box, with white side margins.
                    self.assertEqual(screenshot.getpixel((150, 400))[:3], (255, 255, 255))


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        self.script = graphics_script()
        self.references = [{'number': n, 'kind': 'illustration'} for n in (1, 2)]

    def attach(self, *visuals):
        attach_events(self.script, [{'animation': visual} for visual in visuals], self.references)
        validate_events(self.script, self.references)

    def seed_upload(self, number=1, fmt='PNG'):
        original = Image.new('RGB', (120, 80), '#ffcc00')
        original.paste('#0055ff', (0, 0, 60, 80))
        data = io.BytesIO()
        original.save(data, format=fmt)
        raw = data.getvalue()
        path = self.output / 'assets/illustrations' / f'image_{number}.{fmt.lower()}'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        manifest_path = self.output / 'references.json'
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else []
        manifest.append({'number': number, 'kind': 'illustration',
                         'src': path.relative_to(self.output).as_posix(),
                         'sha256': hashlib.sha256(raw).hexdigest()})
        manifest_path.write_text(json.dumps(manifest))
        return path

    def test_background_does_not_require_speech_and_is_scoped_to_phase(self):
        self.attach('Ảnh @image_1 dùng làm nền. CLOUD chuyển động.', 'CLOUD chuyển động.')
        self.assertEqual(self.script['phases'][0]['background_image'], 1)
        self.assertNotIn('background_image', self.script['phases'][1])
        self.assertEqual(self.script['phases'][0]['illustration_events'], [])
        rows = phase_images(self.script, image_specs(self.script))
        self.assertIn(background_id(1), {a['id'] for a in rows[0]['assets']})
        self.assertNotIn(background_id(1), {a['id'] for a in rows[1]['assets']})
        first = json.loads(prompt_library(self.script, index=1))
        second = json.loads(prompt_library(self.script, index=2))
        self.assertIn(background_id(1), {a['id'] for a in first['assets']})
        self.assertNotIn(background_id(1), {a['id'] for a in second['assets']})

    def test_ui_preserves_phase_uploads_from_source_events_and_background_without_duplicates(self):
        first, second = self.script['phases']
        first['source'] = {'animation': 'Ảnh @image_1 làm chú giải. Hiện lại @image_1.'}
        first['background_image'] = 2
        first['illustration_events'] = [
            {'operation': 'show', 'number': 1, 'cue': 'Mây'},
            {'operation': 'replace', 'number': 10, 'cue': 'trôi'},
            {'operation': 'hide'},
        ]
        second['source'] = {'animation': 'Chỉ Xeko xuất hiện.'}
        original = copy.deepcopy(self.script)
        scenes = project_script(self.script)['scenes']
        self.assertEqual(scenes[0]['illustrationNumbers'], [1, 2, 10])
        self.assertEqual(scenes[1]['illustrationNumbers'], [])
        self.assertEqual(self.script, original)

    def test_background_and_timed_card_can_coexist_and_backgrounds_can_change(self):
        self.script['phases'][0]['voiceover'] = 'Xin chào. Mây trôi qua.'
        self.attach('Dùng ảnh @image_1 làm nền. Khi nói Mây, hiển thị ảnh @image_2.',
                    'Ảnh @image_2 được sử dụng làm nền.')
        self.assertEqual([p['background_image'] for p in self.script['phases']], [1, 2])
        self.assertEqual(self.script['phases'][0]['illustration_events'], [
            {'operation': 'show', 'number': 2, 'cue': 'Mây', 'caption': 'Mây'}])
        rows = phase_images(self.script, image_specs(self.script))
        self.assertEqual([{a['id'] for a in row['assets'] if a['category'] == 'background'}
                          for row in rows], [{background_id(1)}, {background_id(2)}])

    def test_plain_brief_background_applies_to_all_generated_phases_once(self):
        attach_events(self.script, [], self.references, content='Ảnh @image_1 dùng làm nền.')
        validate_events(self.script, self.references)
        self.assertEqual([p['background_image'] for p in self.script['phases']], [1, 1])
        self.assertEqual(len([a for a in self.script['assets'] if 'illustration_number' in a]), 1)

    def test_previous_phase_keeps_foreground_but_drops_replaced_background(self):
        self.attach('Ảnh @image_1 dùng làm nền.', 'Ảnh @image_2 dùng làm nền.')
        previous = ('<svg xmlns="http://www.w3.org/2000/svg"><g id="artwork">'
                    f'<use id="old-background" href="#{background_id(1)}"/>'
                    '<use id="cloud" href="#CLOUD"/></g></svg>')
        prompt = phase_prompt(self.script, 2, prompt_library(self.script, index=2, previous=previous), previous)
        self.assertNotIn(background_id(1), prompt)
        self.assertIn(background_id(2), prompt)
        self.assertIn('id="cloud"', prompt)

    def test_missing_upload_wrong_kind_and_ambiguous_background_are_rejected(self):
        for references in ([], [{'number': 1, 'kind': 'reference'}]):
            with self.subTest(references=references), self.assertRaisesRegex(ValueError, 'Ảnh minh họa'):
                attach_events(copy.deepcopy(self.script), [{'animation': 'Ảnh @image_1 dùng làm nền.'}], references)
        with self.assertRaisesRegex(ValueError, 'chỉ chọn một ảnh'):
            self.attach('Ảnh @image_1 dùng làm nền; ảnh @image_2 dùng làm nền.')

    def test_png_jpeg_webp_preserve_pixels_dimensions_and_original_files(self):
        for fmt in ('PNG', 'JPEG', 'WEBP'):
            with self.subTest(fmt=fmt):
                original_path = self.seed_upload(number={'PNG': 1, 'JPEG': 2, 'WEBP': 3}[fmt], fmt=fmt)
                raw = original_path.read_bytes()
                path, info = uploaded_background(self.output, {'PNG': 1, 'JPEG': 2, 'WEBP': 3}[fmt])
                with Image.open(original_path) as original, Image.open(path) as png:
                    self.assertEqual(png.size, original.size)
                    self.assertEqual(png.convert('RGB').tobytes(), original.convert('RGB').tobytes())
                self.assertEqual(info['size'], [120, 80])
                self.assertEqual(original_path.read_bytes(), raw)

    def test_changed_upload_and_path_outside_illustrations_are_rejected(self):
        path = self.seed_upload()
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            uploaded_background(self.output, 1)
        manifest = json.loads((self.output / 'references.json').read_text())
        manifest[0]['src'] = '../outside.png'
        (self.output / 'references.json').write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'Đường dẫn'):
            uploaded_background(self.output, 1)

    def test_worker_saves_background_from_original_script(self):
        self.seed_upload()
        content = ('Phase 1: Giới thiệu\nHoạt ảnh: Ảnh @image_1 dùng làm nền. CLOUD di chuyển.\n'
                   'Audio: Xin chào.\nPhase 2: Kết thúc\nHoạt ảnh: CLOUD tiếp tục di chuyển.\nAudio: Tạm biệt.')
        (self.output / 'input.txt').write_text(content, encoding='utf-8')
        protocol = io.StringIO()
        with patch('backend.script_worker.planner.generate_script', return_value=self.script), \
                patch.multiple('backend.script_worker.planner', API_URL='test', API_KEY='test', MODEL='test'), \
                contextlib.redirect_stdout(protocol):
            run_script(self.output)
        self.assertEqual(json.loads(protocol.getvalue().splitlines()[-1]), {'status': 'succeeded'})
        saved = json.loads((self.output / 'kich_ban.json').read_text())
        self.assertEqual(saved['phases'][0]['background_image'], 1)
        self.assertNotIn('background_image', saved['phases'][1])

    def test_review_and_animation_use_upload_without_generating_background(self):
        original = self.seed_upload()
        self.attach('Ảnh @image_1 dùng làm nền.', 'Ảnh @image_1 dùng làm nền.')
        (self.output / 'kich_ban.json').write_text(json.dumps(self.script))
        context = load_render_style('character-cartoon')
        with patch('image_asset_generator.urlopen', return_value=io.BytesIO(png_response())) as api, \
                contextlib.redirect_stdout(io.StringIO()):
            build_stills(self.script, self.output, context, lambda *args: None)
        self.assertEqual(api.call_count, 1)  # CLOUD only, never the uploaded background.
        rows = load_stills(self.output, complete=True)
        self.assertTrue(all(row['complete'] for row in rows))
        self.assertTrue(all(any(a['id'] == background_id(1) for a in row['assets']) for row in rows))
        self.assertTrue(all(next(a for a in row['assets'] if a['id'] == background_id(1))
                            ['illustrationNumber'] == 1 for row in rows))
        with patch('image_asset_generator.ImageAssetGenerator.generate', side_effect=AssertionError('no new images')), \
                contextlib.redirect_stdout(io.StringIO()):
            renderer = Renderer(self.script, self.output, None, clean_svg, style_context=context).prepare()
        library = ET.fromstring(renderer.library)
        image = library.find(f'.//{{{NS}}}g[@id="{background_id(1)}"]/{{{NS}}}image')
        data = base64.b64decode(image.get('href').split(',', 1)[1])
        with Image.open(original) as source, Image.open(io.BytesIO(data)) as png:
            self.assertEqual(source.convert('RGBA').tobytes(), png.tobytes())
        self.assertEqual(image.get('preserveAspectRatio'), 'xMidYMid meet')

        raw = phase_svg(self.script['phases'][0])
        parsed = ET.fromstring(raw)
        contract = parsed.find(f'{{{NS}}}desc')
        details = json.loads(contract.text)
        details['instances'].insert(0, {'id': 'uploaded-background', 'asset': background_id(1),
                                      'space': 'slides', 'mode': 'environment', 'reason': 'Uploaded slide.'})
        contract.text = json.dumps(details)
        artwork = parsed.find(f'{{{NS}}}g[@id="artwork"]')
        artwork.insert(0, ET.Element(f'{{{NS}}}use', {'id': 'uploaded-background', 'href': '#' + background_id(1)}))
        svg = renderer.clean_phase(ET.tostring(parsed, encoding='unicode'), 1)
        write_phase(self.output, 1, self.script['phases'][0], svg, self.script)
        self.assertIn('data:image/png;base64,', (self.output / 'phase_1.html').read_text())
        self.assertTrue(json.loads((self.output / 'phase_1.logic.json').read_text())['passed'])
        # Verify the actual player after seeking forward and backward, including
        # the white margins and the foreground PNG painted in front of the slide.
        browser_script = r'''
const fs = require('node:fs');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./scripts/chrome-path.cjs');
(async () => {
  const browser = await puppeteer.launch({executablePath: chromePath(), headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage']});
  try {
    const page = await browser.newPage();
    await page.setViewport({width: 1920, height: 1080});
    await page.goto(require('node:url').pathToFileURL(fs.readFileSync(0, 'utf8')).href);
    await page.evaluate(() => window.previewReady);
    const frames = [];
    for (const t of [0, 1.5, 0.75, 0]) {
      await page.evaluate(t => window.renderAt(t), t);
      frames.push((await page.screenshot()).toString('base64'));
    }
    process.stdout.write(JSON.stringify(frames));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
'''
        result = subprocess.run(['node', '-e', browser_script],
                                input=str(self.output / 'phase_1.html'), capture_output=True,
                                text=True, timeout=30, cwd=Path(__file__).resolve().parent.parent / 'frontend')
        self.assertEqual(result.returncode, 0, result.stderr)
        for time, frame in zip((0, 1.5, .75, 0), json.loads(result.stdout)):
            with Image.open(io.BytesIO(base64.b64decode(frame))) as screenshot:
                self.assertEqual(screenshot.getpixel((20, 800))[:3], (255, 255, 255))
                self.assertEqual(screenshot.getpixel((200, 800))[:3], (0, 85, 255))
                self.assertEqual(screenshot.getpixel((1700, 800))[:3], (255, 204, 0))
                self.assertEqual(screenshot.getpixel((400 + int(time / 1.5 * 500), 320))[:3], (147, 215, 213))
        # Cached SVG must still validate and retain the exact selected background.
        self.assertIn(background_id(1), renderer.clean_phase(svg, 1))
        prompt = phase_prompt(self.script, 1, prompt_library(self.script, index=1))
        self.assertIn('ẢNH NỀN TẢI LÊN', prompt)
        self.assertNotIn('data:image', prompt)
        artwork[0].set('transform', 'scale(2)')
        with self.assertRaisesRegex(ValueError, 'Ảnh nền tải lên phải'):
            renderer.clean_phase(ET.tostring(parsed, encoding='unicode'), 1)


if __name__ == '__main__':
    unittest.main()
