import base64
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

from backend import models
from backend.animation_edit_worker import PhaseEdit, Plan, build_scenes
from backend.app import chrome_available
from backend.bundled_styles import REMOVED_V2_STYLES, seed_bundled_styles
from backend.test_motion_canvas import short_script
from generate_kurzge import build_preview
from render_hyperframes import collect_scenes, prepare_project
from render_style import STYLES_ROOT, load_render_context, script_planning_rules
import three_motion as three


CODE = '''
import {Color, Mesh, MeshBasicMaterial, SphereGeometry} from 'three';
export default stage => {
  stage.scene.background = new Color('#192945');
  const cloud = stage.subject('CLOUD', new Mesh(new SphereGeometry(.64, 18, 12),
    new MeshBasicMaterial({color:'#85cee8'})));
  stage.scene.add(cloud);
  return t => {
    cloud.position.x = -1.12 + 2 * t;
    stage.label('Đám mây', 120, 142);
  };
};
'''


class ExplainerCatalogTests(unittest.TestCase):
    def test_bundled_styles_have_local_preview_and_context(self):
        catalog = models.load_style_config()
        entries = [entry for entry in catalog['styles'] if entry.get('builtin_pack') == 'explainer']
        self.assertEqual([entry['id'] for entry in entries], ['desktop-stickman-studio'])
        self.assertTrue(REMOVED_V2_STYLES.isdisjoint(row['id'] for row in catalog['styles']))
        for entry in entries:
            with self.subTest(style=entry['id']):
                context = load_render_context(entry['id'], 'education_entertainment')
                self.assertEqual(context['render_engine'], entry['render_engine'])
                self.assertTrue(context['style_reference']['sha256'])
                self.assertTrue(context['examples'])
                self.assertIn('Lập cảnh', script_planning_rules(context))
                upstream = context['preset']['upstream']
                folder = three.ROOT / entry['style_path']
                metadata = json.loads((folder.parent / upstream['metadata']).read_text(encoding='utf-8'))
                self.assertEqual(metadata['id'], upstream['id'])
                self.assertTrue((folder.parent / upstream['guide']).is_file())

    def test_seed_adds_missing_builtins_and_preserves_volume(self):
        catalog = models.load_style_config()
        existing = {**catalog, 'styles': [row for row in catalog['styles'] if not row.get('builtin_pack')]}
        ids = {row['id'] for row in existing['styles']}
        existing['categories'] = [{**category, 'allowed_styles': [style for style in category['allowed_styles'] if style in ids]}
                                  for category in catalog['categories']]
        existing['categories'].append({**existing['categories'][0], 'id': 'education_entertainment'})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'package'
            source.mkdir()
            (source / 'styles').mkdir()
            (source / 'style_config.json').write_text(json.dumps(catalog), encoding='utf-8')
            target = root / 'volume'
            target.mkdir()
            for item in (style for style in catalog['styles'] if style.get('builtin_pack')):
                shutil.copytree(STYLES_ROOT / item['id'], source / 'styles' / item['id'])
            user_file = target / 'user-preview.png'
            user_file.write_bytes(b'published artwork')
            config = root / 'style_config.json'
            config.write_text(json.dumps(existing), encoding='utf-8')
            with (
                patch.dict(os.environ, {'VIDEO_STYLE_PACK_ROOT': str(source)}),
                patch('backend.bundled_styles.STYLES_ROOT', target),
                patch.object(models, 'STYLE_CONFIG_PATH', config),
            ):
                seed_bundled_styles()
                first = config.read_bytes()
                seed_bundled_styles()
                self.assertEqual(config.read_bytes(), first)
                self.assertEqual(user_file.read_bytes(), b'published artwork')
                self.assertEqual(models.load_style_config()['styles'], catalog['styles'])
                self.assertEqual(models.load_style_config()['categories'], catalog['categories'])

    def test_upgrade_removes_retired_styles_and_preserves_custom_styles(self):
        catalog = models.load_style_config()
        existing = json.loads(json.dumps(catalog))
        existing['version'] = 1
        for identifier in sorted(REMOVED_V2_STYLES | {'custom-style'}):
            existing['styles'].append({'id': identifier, 'name': identifier})
            existing['categories'][0]['allowed_styles'].append(identifier)
        existing['default_style'] = 'art-svg'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / 'style_config.json'
            config.write_text(json.dumps(existing), encoding='utf-8')
            (root / 'desktop-stickman-studio').mkdir()
            with (
                patch.dict(os.environ, {'VIDEO_STYLE_PACK_ROOT': str(STYLES_ROOT.parent.parent / 'config')}),
                patch('backend.bundled_styles.STYLES_ROOT', root),
                patch.object(models, 'STYLE_CONFIG_PATH', config),
            ):
                seed_bundled_styles()
                first = config.read_bytes()
                seed_bundled_styles()
                self.assertEqual(config.read_bytes(), first)
                updated = models.load_style_config()
                self.assertEqual(updated['version'], 2)
                self.assertEqual(updated['default_style'], 'character-cartoon')
                expected = [row['id'] for row in catalog['styles']] + ['custom-style']
                self.assertEqual([row['id'] for row in updated['styles']], expected)
                self.assertEqual(updated['categories'][0]['allowed_styles'], expected)


@unittest.skipUnless(chrome_available() and (three.ROOT / 'frontend/node_modules/three/package.json').is_file(),
                     'Chrome and the local Three toolchain are required')
class ThreeRendererTests(unittest.TestCase):
    def test_seek_compile_edit_publish_and_prepare_export(self):
        context = {'id': 'test-three-style', 'skill': 'Render a simple 3D scene.', 'preset': {},
                   'render_engine': 'three-js', 'asset_mode': 'mixed', 'style_revision': 1,
                   'runtime_revision': three.runtime_fingerprint(),
                   'engine_skill': (three.ENGINE_ROOT / 'SKILL.md').read_text(encoding='utf-8'),
                   'references': {'contract.md': (three.ENGINE_ROOT / 'references/contract.md').read_text(encoding='utf-8')}}
        script = short_script()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            preview = root / 'preview'
            request = lambda prompt, **_: json.dumps({'code': CODE})
            original = build_preview(script, preview, request, style_context=context)
            script = json.loads((preview / 'kich_ban.json').read_text(encoding='utf-8'))
            three.validate_published(preview, script, original, context)
            edit = PhaseEdit(id=1, instruction='Đổi nhãn', textChecks=[{'text': 'Mây xanh', 'state': 'present'}])
            plan = Plan(intent='edit', message='Đã đổi nhãn', phases=[edit])
            updated = build_scenes(preview, script, context, [CODE], [], {}, plan, {1: edit}, {1},
                                   lambda prompt, **_: json.dumps({'code': CODE.replace('Đám mây', 'Mây xanh')}),
                                   lambda **_: None)
            self.assertIn('Mây xanh', (preview / 'phase_1.tsx').read_text(encoding='utf-8'))
            three.validate_published(preview, script, updated, context)
            manifest = prepare_project(collect_scenes([preview]), root / 'hyperframes', 30)
            self.assertEqual(manifest['scenes'][0]['kind'], 'three-js')

    def test_compiler_requires_manifest_ids(self):
        broken = CODE.replace('const cloud', 'stage.model("not-in-catalog"); const cloud')
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, 'exact local manifest ID'):
                three.compile_scene(broken, 1.25, Path(temporary))

    def test_character_png_frames_follow_scene_time(self):
        frames = [Image.new('RGB', (36, 46), '#134052') for _ in range(2)]
        assets = {}
        for index, frame in enumerate(frames):
            paint = ImageDraw.Draw(frame)
            paint.ellipse((6, 5, 31, 27), fill='#eca756')
            paint.line((20, 26, 4+23*index, 36), fill='white', width=7)
            output = io.BytesIO()
            frame.save(output, format='PNG')
            assets[str(index)] = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()
        media = {'actor': {'assetId': 'actor', 'kitId': 'fixture',
                           'cues': {'wave': {'kind': 'motion', 'frames': list(assets),
                                             'durations': [200, 200], 'loop': True}}}}
        code = '''export default stage => {
          const kit = stage.kit("actor", 2.6);
          stage.scene.add(stage.subject("actor", kit.root));
          return t => { kit.show("wave", t, 1.25); };
        };'''
        phase = {'name': 'Kit motion', 'duration': 1.25}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            compiled = three.compile_scene(code, 1.25, folder, assets=assets, media=media)
            page = three.scene_page(phase, compiled['bundle'], '0' * 64)
            report = three.check_page(page, phase, folder, motion=[{
                'action': 1, 'key': 'subject:actor', 'target': 'actor', 'start': 0, 'end': 1.25,
                'type': 'morph', 'articulated': True, 'kit_media': True,
            }])
            self.assertTrue(report['motionReports'][0]['passed'])
