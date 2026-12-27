"""Real PNG + TypeScript composition, immutable assets and offline replay/export."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from backend.graphics import completed_snapshot
from backend.test_motion_canvas import short_script
from generate_kurzge import build_preview
import motion_canvas_motion as mc
from png_assets import PNGAssetLibrary, embedded_assets
from render_hyperframes import collect_scenes, prepare_project
from render_style import load_render_context

CODE = '''import {makeScene2D, Img, Txt} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {asset} from '@flip/assets';
export default makeScene2D(function* (view) {
  const tree = createRef<Img>();
  view.fill('#fdfcf8');
  view.add(<>
    <Img key={'subject:CLOUD'} ref={tree} src={asset('CLOUD')} size={[240,240]} x={-220}/>
    <Txt text={'Cây xanh · 500 ml'} fontFamily={'Inter'} fontSize={52} fill={'#292824'} y={-320}/>
  </>);
  yield* tree().position.x(220, .5);
  yield* waitFor(.5);
});'''


def fixture_png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new('RGBA', (96, 96))
    ImageDraw.Draw(image).ellipse((12, 8, 84, 88), fill=(80, 120, 80), outline=(28, 28, 28), width=2)
    image.save(path)
    return path, {'resumed': False}


class PNGCompositionTests(unittest.TestCase):
    def test_code_assets_skip_image_requests_in_every_style(self):
        for style in ('character-cartoon', 'data-visualization'):
            with self.subTest(style=style), tempfile.TemporaryDirectory() as directory, \
                    patch('png_assets.ImageAssetGenerator', side_effect=AssertionError('No image service')), \
                    patch('png_assets.uploaded_background', side_effect=AssertionError('No uploaded images')):
                script = short_script()
                script['assets'][0]['render_mode'] = 'code'
                # A stale image-review manifest must not send code assets back to PNG review.
                (Path(directory) / 'asset_previews.json').write_text('{invalid old manifest')
                library = PNGAssetLibrary(script, Path(directory), style_context={'id': style}).prepare()
                self.assertEqual(library.metadata, [])

    def test_pngs_are_generated_once_and_code_assets_are_not_sent_to_image_service(self):
        script = short_script(two=True)
        script['assets'][0]['render_mode'] = 'png'
        script['assets'].append({'id': 'LABEL', 'name': 'Label', 'category': 'ui', 'description': '500 ml', 'render_mode': 'code'})
        context = load_render_context('data-visualization')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            source, info = fixture_png(output / 'generated/source.png')
            with patch('png_assets.ImageAssetGenerator') as generator:
                generator.return_value.generate.return_value = (source, info)
                first = PNGAssetLibrary(script, output, style_context=context).prepare()
                second = PNGAssetLibrary(script, output, style_context=context).prepare()
                self.assertEqual(generator.return_value.generate.call_count, 1)
            self.assertEqual([a['id'] for a in first.metadata], ['CLOUD'])
            self.assertEqual(first.metadata, second.metadata)
            self.assertFalse(list(output.rglob('*.svg')))
            images = embedded_assets(output, first.metadata)
            self.assertEqual(base64.b64decode(images['CLOUD'].split(',')[1]), source.read_bytes())
            (output / first.metadata[0]['file']).write_bytes(b'changed')
            with self.assertRaises(ValueError):
                embedded_assets(output, first.metadata)

    def test_render_feedback_redraws_only_the_rejected_png(self):
        from asset_review import load_review_images

        script = short_script()
        script['assets'][0]['render_mode'] = 'png'
        script['assets'].append({'id': 'LEAF', 'name': 'Leaf', 'category': 'object',
                                 'description': 'A green leaf', 'render_mode': 'png'})
        context = load_render_context('data-visualization')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            original = fixture_png(output / 'fixture.png')
            corrected, info = fixture_png(output / 'corrected.png')
            with Image.open(corrected) as image:
                image.putpixel((35, 35), (0, 200, 0, 255))
                image.save(corrected)
            with patch('png_assets.ImageAssetGenerator') as generator:
                generate = generator.return_value.generate
                generate.return_value = original
                initial = PNGAssetLibrary(script, output, style_context=context).prepare()
                approved = load_review_images(output, initial.script, complete=True)
                leaf_before = approved['LEAF'][1]['sha256']
                cloud_before = approved['CLOUD'][1]['sha256']
                generate.reset_mock()
                generate.return_value = corrected, info
                repaired = PNGAssetLibrary(script, output, style_context=context).prepare(
                    reuse_reviewed=approved, corrections={'CLOUD': 'Sửa màu trên đám mây.'})
                generate.assert_called_once()
                self.assertIn('Sửa màu trên đám mây.', generate.call_args.args[0])
            rows = load_review_images(output, repaired.script, complete=True)
            self.assertEqual(rows['LEAF'][1]['sha256'], leaf_before)
            self.assertNotEqual(rows['CLOUD'][1]['sha256'], cloud_before)

    def test_real_hybrid_scene_seeks_reloads_and_exports_without_svg(self):
        script = short_script()
        script['assets'][0].update(render_mode='png', image_size=[96, 96])
        context = load_render_context('data-visualization')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'previews' / ('c' * 32)
            source, info = fixture_png(root / 'fixture.png')
            request = Mock(return_value=json.dumps({'code': CODE}))
            with patch('png_assets.ImageAssetGenerator') as generator:
                generator.return_value.generate.return_value = (source, info)
                fingerprint = build_preview(script, output, request, style_context=context)
                first = json.loads((output / 'phase_1.check.json').read_text())
                self.assertTrue(first['passed'], first)
                self.assertGreater(len({sample['hash'] for sample in first['samples']}), 1)
                self.assertEqual(build_preview(script, output, request, style_context=context), fingerprint)
                self.assertEqual(generator.return_value.generate.call_count, 1)
                request.assert_called_once()
            prompt = request.call_args.args[0]
            self.assertIn('visible_bbox', prompt)
            self.assertNotIn('data:image/', prompt)
            snapshot = completed_snapshot(root, {'id': output.name, 'config': {'styleId': 'data-visualization'}}, fingerprint)
            self.assertEqual(snapshot['renderer'], mc.VERSION)
            self.assertEqual(snapshot['assetMode'], 'mixed')
            export = root / 'export'
            prepare_project(collect_scenes([output]), export, 30)
            exported_root = export / 'assets/previews/source-001'
            report = mc.check_page((exported_root / 'phase_1.html').read_text(), script['phases'][0], exported_root,
                                   motion=mc.motion_checks(script, 1))
            self.assertEqual([s['hash'] for s in first['samples']], [s['hash'] for s in report['samples']])
            self.assertFalse(list(output.rglob('*.svg')))
            self.assertFalse(list(export.rglob('*.svg')))
            assets = mc.load_assets(output)
            changed = output / assets[0]['file']
            changed.write_bytes(source.read_bytes() + b'changed')
            with self.assertRaisesRegex(ValueError, 'PNG đã thay đổi'):
                mc.validate_published(output, script, fingerprint, context)

    def test_cli_artwork_repair_reuses_compiled_scene_source(self):
        script = short_script()
        script['assets'][0].update(render_mode='png', image_size=[96, 96])
        context = load_render_context('data-visualization')
        calls = {'author': 0, 'review': 0}

        def request(prompt, *, reference_images=None):
            if 'Allowed PNG IDs:' not in prompt:
                calls['author'] += 1
                return json.dumps({'code': CODE})
            self.assertTrue(reference_images)
            calls['review'] += 1
            if calls['review'] == 1:
                return json.dumps({'passed': False, 'summary': 'Màu đám mây sai.', 'issues': [
                    {'target': 'asset:CLOUD', 'severity': 'error', 'detail': 'Sửa màu đám mây.'}]})
            return json.dumps({'passed': True, 'summary': 'Đạt.', 'issues': []})

        with (tempfile.TemporaryDirectory() as directory,
              patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli'}),
              patch('png_assets.ImageAssetGenerator') as generator):
            root = Path(directory)
            output = root / 'previews' / ('d' * 32)
            first = fixture_png(root / 'fixture.png')
            second, info = fixture_png(root / 'corrected.png')
            with Image.open(second) as image:
                image.putpixel((35, 35), (0, 200, 0, 255))
                image.save(second)
            generator.return_value.generate.side_effect = [first, (second, info)]
            fingerprint = build_preview(script, output, request, style_context=context)
            snapshot = completed_snapshot(root, {'id': output.name, 'config': {'styleId': 'data-visualization'}}, fingerprint)
            self.assertTrue(snapshot['complete'])
            self.assertEqual(calls, {'author': 1, 'review': 2})
            self.assertIn('Sửa màu đám mây.', generator.return_value.generate.call_args.args[0])

    def test_compiler_only_accepts_manifest_images_and_rejects_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            source, _ = fixture_png(output / 'source.png')
            uri = 'data:image/png;base64,' + base64.b64encode(source.read_bytes()).decode()
            for invalid in [CODE.replace("asset('CLOUD')", "asset('MISSING')"),
                            CODE.replace("asset('CLOUD')", "'https://example.com/a.png'"),
                            CODE.replace('Img, Txt', 'SVG, Txt'),
                            CODE.replace("'Cây xanh · 500 ml'", "'<svg><path/></svg>'")]:
                with self.subTest(code=invalid), self.assertRaises(ValueError):
                    mc.compile_scene(invalid, 1.25, output, assets={'CLOUD': uri})

    def test_real_illustrations_are_canvas_layers_with_exact_pixels_and_seek(self):
        from backend.test_motion_canvas import CODE as chart_code
        script = short_script()
        script['assets'][0]['render_mode'] = 'code'
        script['phases'][0]['illustration_events'] = [
            {'operation': 'show', 'number': 1, 'time': 0, 'bounds': [100, 100, 300, 300], 'caption': ''},
            {'operation': 'hide', 'time': script['phases'][0]['duration']}]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            source, _ = fixture_png(output / 'assets/illustrations/original.png')
            (output / 'references.json').write_text(json.dumps([{'number': 1, 'kind': 'illustration',
                'src': 'assets/illustrations/original.png', 'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}]))
            with patch('image_asset_generator.image_config', side_effect=AssertionError('No generated images')):
                build_preview(script, output, lambda _: json.dumps({'code': chart_code}),
                              style_context=load_render_context('character-cartoon'))
            screenshot = output / 'composed.png'
            report = mc.check_page((output / 'phase_1.html').read_text(), script['phases'][0], output,
                                   screenshot=screenshot)
            self.assertTrue(report['passed'], report)
            with Image.open(screenshot) as image:
                self.assertEqual(image.getpixel((250, 250))[:3], (80, 120, 80))
