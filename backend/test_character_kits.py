"""The supplied Xeko gait must survive planning, packaging and offline replay."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from backend.test_scripts import screenplay
from character_assets import ASSET_ROOT
from character_kits import load_characters
from motion_canvas_motion import build_preview, check_page, compile_scene, motion_checks, scene_page, validate_published
from png_assets import PNGAssetLibrary, embedded_assets, normalize_assets
from render_style import load_render_context


def kit_script():
    script = screenplay()
    script['assets'][0].update(id='XEKO', name='Xeko', category='character', template_id='xeko',
                               preset_id='side_run_right', render_mode='code')
    phases = []
    for index, (name, before, after) in enumerate([
        ('Chạy', 'side_run_right', 'side_run_right'),
        ('Nhảy', 'side_takeoff_right', 'side_land_right'),
        ('Ăn mừng', 'side_stand_right', 'side_celebrate_right'),
        ('Cười', 'front_cheer', 'front_laught'),
    ], 1):
        phase = copy.deepcopy(script['phases'][0])
        phase.update(id=index, name=name, duration=2)
        phase['actions'] = [{
            'target': 'XEKO', 'type': 'morph', 'motion': 'articulated', 'start': 0, 'end': 1.5,
            'from': {'pose': 'Trước ' + name, 'preset_id': before},
            'to': {'pose': 'Sau ' + name, 'preset_id': after},
            'easing': 'linear', 'note': 'Dùng các ảnh bộ phận đã cung cấp.',
        }]
        phases.append(phase)
    script.update(phases=phases, total_duration=8)
    return script


def scene(preset, actions):
    return '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef,waitFor} from '@motion-canvas/core';
import {KitCharacter,character} from '@flip/kit';
export default makeScene2D(function* (view) {
 const actor=createRef<KitCharacter>();
 view.fill('#e8f5e9');
 view.add(<KitCharacter ref={actor} character={character("XEKO")}
   preset="''' + preset + '''" height={400} position={[0,300]}/>);
 ''' + actions + '''
});'''


class SuppliedCharacterTests(unittest.TestCase):
    def test_old_code_asset_uses_supplied_kit_without_mutating_source(self):
        source = kit_script()
        normalized = normalize_assets(source, load_render_context('character-cartoon'))
        self.assertEqual(source['assets'][0]['render_mode'], 'code')
        self.assertEqual(normalized['assets'][0]['render_mode'], 'png')
        self.assertEqual(normalized['assets'][0]['animation_mode'], 'template_kit')
        self.assertEqual(normalized['phases'], source['phases'])
        self.assertEqual(normalize_assets(normalized, {}), normalized)
        source['assets'][0].update(name='Người khác', template_id='other')
        self.assertEqual(normalize_assets(source, {})['assets'][0]['render_mode'], 'code')

    def test_snapshot_and_packaging_keep_every_original_run_frame_without_image_ai(self):
        context = load_render_context('character-cartoon')
        snapshot = context['character_library']
        paths = snapshot['presets']['kits']['side_run_right']['parts']
        frames = paths['leg_L_poses'] + paths['leg_R_poses'] + paths['arm_poses']
        self.assertTrue(all(path in snapshot['files'] for path in frames))
        with tempfile.TemporaryDirectory() as temporary, patch('png_assets.ImageAssetGenerator') as generator:
            output = Path(temporary)
            script = normalize_assets(kit_script(), context)
            library = PNGAssetLibrary(script, output, style_context=context).prepare()
            generator.assert_not_called()
            definitions = load_characters(output, script, context, library.metadata)
            images = embedded_assets(output, library.metadata)
            self.assertIn('side_run_right', definitions['XEKO']['kits'])
            for source in frames:
                row = next(row for row in library.metadata if row['source'] == source)
                self.assertEqual((output / row['file']).read_bytes(), (ASSET_ROOT / source).read_bytes())
                self.assertIn(row['id'], images)
            changed = output / library.metadata[0]['file']
            changed.write_bytes(changed.read_bytes() + b'changed')
            with self.assertRaisesRegex(ValueError, 'PNG đã thay đổi'):
                embedded_assets(output, library.metadata)

    def test_changed_kit_manifest_is_rejected(self):
        context = load_render_context('character-cartoon')
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            script = normalize_assets(kit_script(), context)
            library = PNGAssetLibrary(script, output, style_context=context).prepare()
            manifest = output / 'character_kits.json'
            data = json.loads(manifest.read_text())
            data['XEKO']['defaultPreset'] = 'front_cheer'
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'kit Xeko đã thay đổi'):
                load_characters(output, script, context, library.metadata)

    def test_crowd_replicas_have_unique_keys_under_the_verified_primary_root(self):
        context = load_render_context('character-cartoon')
        script = normalize_assets(kit_script(), context)
        script['phases'] = [script['phases'][-1]]
        script['phases'][0]['id'] = 1
        script['total_duration'] = 2
        script['phases'][0]['actions'].insert(0, {
            'target': 'XEKO', 'type': 'move', 'motion': 'rigid', 'start': 0, 'end': 1.5,
            'from': {'x': 960, 'y': 840}, 'to': {'x': 1100, 'y': 840}, 'easing': 'linear',
        })
        code = scene('front_cheer', '''yield* all(
 actor().position.x(140,1.5), actor().poseTo("front_laught",1.5)); yield* waitFor(.5);''')
        code = code.replace('createRef,waitFor', 'all,createRef,waitFor').replace(
            'position={[0,300]}/>', '''position={[0,300]}>
 <KitCharacter key="crowd:XEKO:2" character={character("XEKO")}
   preset="front_cheer" height={200} position={[-220,0]}/>
 </KitCharacter>''')
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            library = PNGAssetLibrary(script, output, style_context=context).prepare()
            definitions = load_characters(output, script, context, library.metadata)
            compiled = compile_scene(code, 2, output, assets=embedded_assets(output, library.metadata),
                                     characters=definitions)
            page = scene_page(script['phases'][0], compiled['bundle'], 'crowd')
            report = check_page(page, script['phases'][0], output, motion=motion_checks(script, 1))
            self.assertTrue(report['passed'], report)
            self.assertEqual(len(report['motionReports']), 2)

    def test_real_run_jump_celebration_and_laugh_use_original_pngs_and_seek(self):
        context = load_render_context('character-cartoon')
        script = kit_script()
        codes = [scene('side_run_right', 'yield* actor().run(2);'),
                 scene('side_run_right', 'yield* actor().run(.2); yield* actor().jump(1.5); yield* actor().run(.3);'),
                 scene('side_stand_right', 'yield* actor().poseTo("side_celebrate_right",1.5); yield* waitFor(.5);'),
                 scene('front_cheer', 'yield* actor().poseTo("front_laught",1); yield* actor().laugh(1);')]
        with tempfile.TemporaryDirectory() as temporary, patch('png_assets.ImageAssetGenerator') as generator:
            output = Path(temporary)
            request = Mock(side_effect=[json.dumps({'code': code}) for code in codes])
            fingerprint = build_preview(script, output, request, style_context=context)
            generator.assert_not_called()
            self.assertEqual(request.call_count, 4)
            self.assertIn('SUPPLIED TEMPLATE CHARACTER API', request.call_args.args[0])
            self.assertNotIn('data:image/', request.call_args.args[0])
            normalized = normalize_assets(script, context)
            validate_published(output, script, fingerprint, context)
            for index in range(1,5):
                report = json.loads((output / f'phase_{index}.check.json').read_text())
                self.assertTrue(report['passed'], report)
            self.assertTrue(any(check.get('running') for check in motion_checks(normalized, 1)))

            # The same old failure (one short gait followed by a hold) is rejected.
            metadata = json.loads((output / 'png_assets.json').read_text())['assets']
            images = embedded_assets(output, metadata)
            definitions = load_characters(output, normalized, context, metadata)
            frozen = scene('side_run_right', 'yield* actor().run(.4); yield* waitFor(1.6);')
            compiled = compile_scene(frozen, 2, output, assets=images, characters=definitions)
            page = scene_page(normalized['phases'][0], compiled['bundle'], 'frozen')
            with self.assertRaisesRegex(ValueError, 'running cycle'):
                check_page(page, normalized['phases'][0], output, motion=motion_checks(normalized, 1))
            # Native geometry is not allowed to substitute for the supplied mascot.
            native = codes[0].replace('KitCharacter ref={actor}', 'KitCharacter ref={actor} key="hidden"')
            compiled = compile_scene(native, 2, output, assets=images, characters=definitions)
            page = scene_page(normalized['phases'][0], compiled['bundle'], 'missing')
            with self.assertRaisesRegex(ValueError, 'verified KitCharacter'):
                check_page(page, normalized['phases'][0], output, motion=motion_checks(normalized, 1))

    def test_front_cheer_hands_do_not_snap_down_when_lowering_starts(self):
        self.assert_hands_do_not_snap('front_cheer', 'front_laught')

    def test_side_celebration_hand_does_not_detach_when_lifting_starts(self):
        self.assert_hands_do_not_snap('side_stand_right', 'side_celebrate_right')

    def test_side_rest_uses_lowered_forearms_instead_of_rotated_running_arms(self):
        presets = load_render_context('character-cartoon')['character_library']['presets']['presets']
        self.assertEqual(presets['side_stand_right']['parts']['arm_L'], 'HAND/07_ARM/down_L.png')
        self.assertEqual(presets['side_stand_right']['parts']['arm_R'], 'HAND/07_ARM/down_R.png')
        self.assertEqual(presets['side_celebrate_right']['parts']['arm_L'], 'HAND/07_ARM/down_L.png')

    def test_stopping_commits_the_complete_standing_pose_after_an_overlapping_run(self):
        from PIL import Image, ImageChops

        context = load_render_context('character-cartoon')
        script = normalize_assets(kit_script(), context)
        phase = script['phases'][-1]
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            library = PNGAssetLibrary(script, output, style_context=context).prepare()
            definitions = load_characters(output, script, context, library.metadata)
            images = embedded_assets(output, library.metadata)
            pictures = []
            for preset, actions in [
                ('side_stand_right', 'yield* waitFor(2);'),
                # Reproduce phase 7: the old gait writes over the new pose's
                # sprites and visibility before the pose transition finishes.
                ('side_run_right', '''yield* all(actor().run(.55),
                    chain(waitFor(.2), actor().poseTo('side_stand_right',.45)));
                    yield* waitFor(1.35);'''),
            ]:
                code = scene(preset, actions).replace('createRef,waitFor', 'all,chain,createRef,waitFor')
                compiled = compile_scene(code, 2, output, assets=images, characters=definitions)
                screenshot = output / (preset + '.png')
                check_page(scene_page(phase, compiled['bundle'], 'stop'), phase, output, screenshot=screenshot)
                with Image.open(screenshot) as picture:
                    pictures.append(picture.convert('RGB'))
            self.assertIsNone(ImageChops.difference(*pictures).getbbox(),
                              'The stop retains running arms/legs instead of the complete standing pose')

    def assert_hands_do_not_snap(self, preset, target):
        from PIL import Image

        context = load_render_context('character-cartoon')
        script = normalize_assets(kit_script(), context)
        phase = script['phases'][-1]
        # check_page's screenshot is at .43 * duration: one frame after lowering
        # begins. Track the painted hands, so changing sleeve shading cannot
        # hide a hand jumping from the resting position to the raised sprite.
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            library = PNGAssetLibrary(script, output, style_context=context).prepare()
            definitions = load_characters(output, script, context, library.metadata)
            images = embedded_assets(output, library.metadata)
            screenshots = []
            for name, actions in [
                ('raised', 'yield* waitFor(2);'),
                ('moving', 'yield* waitFor(.8); yield* actor().poseTo("' + target + '",1); yield* waitFor(.2);'),
            ]:
                compiled = compile_scene(scene(preset, actions), 2, output,
                                         assets=images, characters=definitions)
                page = scene_page(phase, compiled['bundle'], 'hands-' + name)
                screenshot = output / (name + '.png')
                check_page(page, phase, output, screenshot=screenshot)
                with Image.open(screenshot) as picture:
                    screenshots.append(picture.convert('RGB'))
            raised, moving = screenshots

            def hand_centres(picture):
                # The fixture fixes the camera and ground point. Exclude the
                # legs below this crop; the largest skin region is the face.
                crop = picture.crop((720, 360, 1200, 760))
                pixels = crop.load()

                def is_skin(pixel):
                    red, green, blue = pixel
                    return (red > 170 and green > 130 and blue > 90
                            and red - green > 10 and green - blue > 10)

                skin = {(x, y) for y in range(crop.height) for x in range(crop.width)
                        if is_skin(pixels[x, y])}
                regions = []
                while skin:
                    pending = [skin.pop()]
                    count = total_x = total_y = 0
                    while pending:
                        x, y = pending.pop()
                        count += 1
                        total_x += x
                        total_y += y
                        for neighbour in [(x-1, y), (x+1, y), (x, y-1), (x, y+1)]:
                            if neighbour in skin:
                                skin.remove(neighbour)
                                pending.append(neighbour)
                    if count >= 35:
                        regions.append((count, total_x / count, total_y / count))
                return sorted(regions, reverse=True)[1:]

            before, after = hand_centres(raised), hand_centres(moving)
            # Even in side view, the relaxed far hand must remain outside the
            # hoodie/bag silhouette while the near hand starts celebrating.
            hand_count = 2
            self.assertGreaterEqual(len(before), hand_count)
            self.assertGreaterEqual(len(after), hand_count)
            if preset == 'side_stand_right':
                for _, x, _ in before[:hand_count]:
                    self.assertGreaterEqual(x, 240, 'A resting hand protrudes behind the back')
            for _, x, y in before[:hand_count]:
                distance = min(((x-new_x)**2 + (y-new_y)**2)**.5 for _, new_x, new_y in after)
                self.assertLess(distance, 10, 'Hand jumps as the pose transition starts')


if __name__ == '__main__':
    unittest.main()
