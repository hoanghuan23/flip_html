"""Contact measurements, timed checks and repair using offline vision and browser fixtures."""
import base64
import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import contact_alignment as contacts
import motion_canvas_motion as mc
from backend.test_character_media import png
from backend.test_motion_canvas import fake_compile
from backend.test_scripts import ACCEPTED
from backend.test_shot_pipeline import kit_shot
from character_media import composition_for_cue
from plant_kurzge import generate_script
from png_assets import asset_prompt, image_specs
from render_style import load_render_context
from scene_design import design_errors


MEASURED = json.dumps({'anchors': [
    {'contact': 'elbow', 'actor': [750, 500], 'target': [1160, 540]},
    {'contact': 'feet', 'actor': [500, 900], 'target': [960, 860]}], 'guidance': 'Tựa bàn.'})
FAIL = json.dumps({'passed': True, 'summary': 'Lệch', 'issues': [
    {'target': 'elbow', 'severity': 'error', 'detail': 'Raise elbow 90px'}]})
PASS = json.dumps({'passed': True, 'summary': 'Đạt', 'issues': []})


class ContactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ))
        for name in ('MOTION_CANVAS_REFERENCE_IMAGES', 'CODEX_SUPPORTS_REFERENCE_IMAGES'):
            os.environ.pop(name, None)
        (self.root / 'assets').mkdir()
        self.script = kit_shot()
        self.phase = self.script['phases'][0]
        self.cue = self.phase['character_media'][0]
        self.cue['media_id'] = 'p1_0'
        self.saved = {'frames': ['actor_red', 'actor_blue'], 'composition': {'version': 2}}
        self.media = {'actor': {'cues': {'p1_0': self.saved}}}
        self.assets = [
            self.asset('actor_red', 'actor', png('red'), role='kit_media_frame'),
            self.asset('actor_blue', 'actor', png('blue'), role='kit_media_frame'),
            self.asset('tableau', 'layer', png('orange'), asset_ids=['room', 'support'], phase_ids=[1])]

    def asset(self, name, aid, data, **extra):
        file = 'assets/' + name + '.png'
        (self.root / file).write_bytes(data)
        return dict(id=name, assetId=aid, file=file, sha256=hashlib.sha256(data).hexdigest(), **extra)

    def plan(self, request):
        return contacts.prepare(self.root, self.phase, 1, self.assets, self.media, request)

    def depth_design(self):
        design = self.phase['scene_design']
        actor, desk, room = design['layers']
        design['layers'] = [room, actor, desk]
        design['occlusions'] = [dict(actor='actor', occluder='support', behind='thighs',
                                      in_front='elbow above desktop')]
        return design

    def test_foreground_must_be_separate_and_reaches_both_image_recipes(self):
        design = self.depth_design()
        self.assertFalse(design_errors(self.script))
        shot = composition_for_cue(self.script, self.phase, self.cue)['shot']
        self.assertEqual(shot['occlusions'], design['occlusions'])
        for spec in image_specs(self.script):
            prompt = asset_prompt(self.script, spec, 'default', load_render_context('character-cartoon'))
            self.assertEqual('Foreground occluder' in prompt, spec['id'] == 'support')
        room, actor, desk = design['layers']
        design['layers'] = [room, desk, actor]
        self.assertTrue(design_errors(self.script))
        design['layers'] = [actor, dict(desk, id='merged', asset_ids=['room', 'support'])]
        self.assertTrue(design_errors(self.script))
        design['layers'] = [room, actor, desk]
        design['occlusions'][0]['occluder'] = 'unknown'
        self.assertTrue(design_errors(self.script))

    def test_script_retry_identifies_the_missing_foreground_interaction(self):
        self.depth_design()
        self.script.update(input_type='general_script', research={'status': 'not_required', 'sources': []}, warnings=[])
        self.phase.update(voiceover='Nhân vật tựa khuỷu tay lên bàn.', annotations=[], duration_status='estimated', sound='')
        broken = copy.deepcopy(self.script)
        cue = broken['phases'][0]['character_media'][0]
        cue['interactions'] = [item for item in cue['interactions'] if item['assetId'] != 'support']

        with patch('plant_kurzge.request_text', side_effect=[
                ACCEPTED, json.dumps(broken), json.dumps(self.script)]) as request:
            result = generate_script('Nhân vật ngồi tựa khuỷu tay lên bàn.')

        self.assertEqual(result, self.script)
        self.assertEqual(request.call_count, 3)
        repair = request.call_args.args[0].split('LẦN TRƯỚC BỊ LỖI', 1)[1]
        self.assertIn('Phase 1: scene_design', repair)
        self.assertIn('interactions của cue có assetId="actor"', repair)
        self.assertIn('assetId="support" và owner="scene"', repair)

    def test_foreground_obligations_and_masked_runtime_inspection(self):
        self.depth_design()
        self.assets[2:] = [self.asset('room', 'room', png('green')),
                           self.asset('table_view', 'support', png('orange'))]
        mask = dict(image='table_view', polygon=[[0, 500], [1000, 500], [1000, 900], [0, 900]])
        measured = json.dumps(dict(json.loads(MEASURED), occlusions=[mask]))
        request = Mock(side_effect=[MEASURED, measured])
        plan = self.plan(request)
        self.assertEqual(request.call_count, 2)
        self.assertIn('occlusions={', contacts.instructions(plan))
        self.assertIn('table_view', contacts.instructions(plan))
        folder = self.root / 'checks/phase_1/attempt_1'
        with patch.object(mc, 'run_tool', side_effect=self.browser):
            with self.assertRaisesRegex(ValueError, 'requires occlusions'):
                mc.check_page('', self.phase, self.root, review_dir=folder, contact_plan=plan, request=request)
        report = self.browser([], payload={'reviewDir': folder, 'contactTimes': plan['times']}, timeout=1)
        report['samples'] = [{'t': t, 'media': {'subject:actor': {'cue': 'p1_0', 'occluders': ['table_view']}}}
                             for t in plan['times']]
        contacts.review(self.root, folder, plan, report, Mock(return_value=PASS))
        self.assertEqual(report['visualReview'], 'contacts_passed')
        for polygon in ([[0,0], [1,1], [2,2]], [[0,0], [0,1001], [100,100]]):
            with self.assertRaises(ValueError):
                contacts.Occlusion(image='room', polygon=polygon)

    def test_contact_intervals_png_margins_and_cache(self):
        self.cue.update(start=1, end=5)
        self.cue['interactions'][0].update(start=.25, end=.75)
        self.phase['actions'] = [dict(target='actor', start=2, end=3, via=[{}])]
        request = Mock(side_effect=['{}', MEASURED, MEASURED])
        plan = self.plan(request)
        self.assertEqual(plan['times'], [2.3, 2.5, 3, 3.7])
        measurement, = plan['measurements']
        self.assertEqual(measurement['supports'], [{'image': 'tableau', 'members': ['room', 'support']}])
        self.assertEqual(measurement['fit'], {'height': 800, 'position': [0, 0], 'residual_px': [0, 0]})
        self.assertEqual(self.plan(request), plan)
        self.assertEqual(request.call_count, 2)
        self.assets[2] = self.asset('room', 'room', png('yellow'))
        self.plan(request)
        self.assertEqual(request.call_count, 3)
        (self.root / self.assets[2]['file']).write_bytes(png('purple'))
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.plan(request)

    def test_no_measurement_for_baked_actors_unrelated_assets_or_opt_out(self):
        request = Mock()
        for kind in ('fixed_layer', 'static_composite'):
            self.saved['composition'] = {kind: ['room']}
            self.assertIsNone(self.plan(request))
        self.saved['composition'] = {}
        with patch.dict(os.environ, CODEX_SUPPORTS_REFERENCE_IMAGES='0'):
            self.assertIsNone(self.plan(request))
        self.assets[2]['phase_ids'] = [2]
        self.assertIsNone(self.plan(request))
        request.assert_not_called()

    def test_portrait_alignment_for_seated_character_with_transparent_margins(self):
        points = [('elbow', 1095, 763, 1170, 644), ('seat', 924, 853, 894, 783),
                  ('heel', 977, 954, 978, 954), ('foot', 1084, 949, 1151, 945)]
        anchors = [contacts.Anchor(contact=k, actor=[(x-990)*1000/427.5+500, (y-685)*1000/570+500],
                                   target=[u, v]) for k, x, y, u, v in points]
        self.assertIsNone(contacts._fit(anchors[:1], (768, 1024)))
        fit = contacts._fit(anchors, (768, 1024))
        self.assertAlmostEqual(fit['height'], 924, delta=2)
        self.assertEqual(list(map(round, fit['position'])), [40, -24])
        self.assertLess(max(fit['residual_px']), 8)

    def test_seat_and_desk_follow_measured_pose_without_scaling_to_script_joints(self):
        from PIL import Image
        pose = Image.new('RGBA', (768, 1024))
        pose.paste('black', (209, 151, 576, 926))
        furniture = {'seat': Image.new('RGBA', (600, 960), 'orange'),
                     'desk': Image.new('RGBA', (1860, 680), 'brown')}
        measured = contacts.SeatedAlignment(
            centerX=1110, bottomY=955, visibleHeight=630, soles=[[330, 903], [680, 903]],
            furniture=[dict(image='seat', contact='hip', actor=[505, 688], surface=[500, 565],
                            baseY=894, floorY=955),
                       dict(image='desk', contact='elbow', actor=[290, 624], surface=[350, 225],
                            baseY=935, floorY=965)], guidance='Keep both feet clear.')
        solved = contacts._seat_fit(measured, pose, furniture)
        self.assertTrue(any(row['layers'] == ['seat', 'desk'] for row in solved['legOverlaps']))
        self.assertAlmostEqual(solved['fit']['height'], 1024*630/775, delta=.1)
        self.assertAlmostEqual(solved['anchors'][-1]['target'][1], 722, delta=1)
        for obj, placement, anchor in zip(measured.furniture, solved['placements'], solved['anchors'][2:]):
            width, height = placement['width'], placement['height']
            x, y = placement['position']
            self.assertAlmostEqual(width / height, furniture[obj.image].width / furniture[obj.image].height, places=3)
            self.assertAlmostEqual(y+540+(obj.baseY/1000-.5)*height, obj.floorY, delta=.1)
            self.assertAlmostEqual(y+540+(obj.surface[1]/1000-.5)*height, anchor['target'][1], delta=.15)
            self.assertAlmostEqual(x+960+(obj.surface[0]/1000-.5)*width, anchor['target'][0], delta=.15)
        measured.occlusions = [contacts.Occlusion(image='desk', polygon=[
            [220, 150], [890, 150], [890, 660], [220, 660]])]
        with self.assertRaisesRegex(ValueError, 'mặt nạ che điểm tựa'):
            contacts._seat_fit(measured, pose, furniture)
        measured.furniture[0].baseY = 400
        with self.assertRaisesRegex(ValueError, 'thấp hơn'):
            contacts._seat_fit(measured, pose, furniture)

    def test_seated_alignment_retries_missing_support_and_uses_physical_id(self):
        self.saved.clear()
        self.saved.update(frames=['pose'], composition={'shot': {'fit_to_pose': ['support']}})
        self.cue['interactions'][1]['relation'] = 'support'
        self.assets = [self.asset('pose', 'actor', png('blue'), role='kit_media_frame'),
                       self.asset('room', 'room', png('red')),
                       self.asset('variant', 'support', png('yellow'))]
        answer = dict(centerX=950, bottomY=900, visibleHeight=550, soles=[[450, 860], [550, 860]],
                      furniture=[dict(image='variant', contact='hip', actor=[500, 650], surface=[500, 450],
                                      baseY=875, floorY=900)], guidance='Seat behind the actor')
        request = Mock(side_effect=[json.dumps(dict(answer, furniture=[dict(answer['furniture'][0], image='wrong')])),
                                    json.dumps(answer)])
        plan = self.plan(request)
        self.assertEqual(plan['measurements'][0]['placements'][0]['image'], 'variant')
        self.assertIn('fitToPose', contacts.instructions(plan))
        self.assertEqual(self.plan(request), plan)
        self.assertEqual(request.call_count, 2)

    def browser(self, command, *, payload, timeout):
        folder = Path(payload['reviewDir'])
        folder.mkdir(parents=True, exist_ok=True)
        frames = []
        for t in sorted(set(payload.get('contactTimes', []) + payload.get('visualReviewTimes', []))):
            path = folder / f'frame-{t}.png'
            path.write_bytes(png('green'))
            frames.append({'t': t, 'file': str(path.relative_to(self.root))})
        return {'passed': True, 'reviewFrames': frames}

    def build(self, request):
        library = SimpleNamespace(script=self.script, metadata=self.assets)
        with patch('png_assets.PNGAssetLibrary.prepare', return_value=library), \
             patch('character_media.load_media', return_value=self.media), \
             patch.object(mc, 'compile_scene', side_effect=fake_compile), \
             patch.object(mc, 'run_tool', side_effect=self.browser):
            mc.build_preview(self.script, self.root, request, style_context=load_render_context('character-cartoon'))

    def test_browser_pass_alone_cannot_publish_and_retry_sees_failed_pixels(self):
        request = Mock(side_effect=[MEASURED, '{"code":"low"}', FAIL, '{"code":"fixed"}', PASS])
        self.build(request)
        self.assertEqual((self.root / 'phase_1.tsx').read_text(), 'fixed')
        report = json.loads((self.root / 'phase_1.check.json').read_text())
        self.assertEqual(report['visualReview'], 'contacts_passed')
        self.assertTrue(report['contactReviews'][0]['passed'])
        self.assertIn('CONTACT ALIGNMENT', request.call_args_list[1].args[0])
        retry = request.call_args_list[3]
        self.assertIn('Raise elbow 90px', retry.args[0])
        board = self.root / 'checks/phase_1/attempt_1/contacts.png'
        self.assertEqual(base64.b64decode(retry.kwargs['reference_images'][-1].split(',')[1]), board.read_bytes())
        self.build(request)
        self.assertEqual(request.call_count, 5)

    def test_contact_rejections_fail_after_four_attempts(self):
        request = Mock(side_effect=[MEASURED] + ['{"code":"low"}', FAIL]*4)
        with self.assertRaisesRegex(ValueError, 'Phase 1.*4 lượt.*Raise elbow 90px'):
            self.build(request)
        self.assertEqual(request.call_count, 9)
        self.assertTrue((self.root / 'checks/phase_1/attempt_4/contacts.json').exists())
        self.assertFalse((self.root / 'phase_1.html').exists())

    def test_late_motion_is_reviewed_even_when_first_board_passes(self):
        self.cue.update(start=0, end=6)
        self.phase['actions'] = [dict(target='actor', start=0, end=6, via=[{}]*5)]
        plan = self.plan(Mock(return_value=MEASURED))
        self.assertEqual(plan['times'], [.9, 1, 2, 3, 4, 5, 5.1])
        folder = self.root / 'checks/phase_1/attempt_1'
        report = self.browser([], payload={'reviewDir': folder, 'contactTimes': plan['times']}, timeout=1)
        with self.assertRaises(contacts.ContactMismatch):
            contacts.review(self.root, folder, plan, report, Mock(side_effect=[PASS, FAIL]))
        self.assertNotIn('contactReviews', report)
        report['reviewFrames'].pop()
        with self.assertRaisesRegex(ValueError, 'Thiếu khung'):
            contacts.review(self.root, folder, plan, report, Mock(return_value=PASS))

    def test_cartoon_design_shares_the_existing_contact_review_requests(self):
        from cartoon_review import review_scene

        folder = self.root / 'checks' / 'phase_1' / 'attempt_1'
        plan = {'times': [0, 1, 2, 3, 4, 5], 'measurements': []}
        visual = {'times': [.5, 2.5], 'instructions': 'Check focal hierarchy.', 'reasons': ['bố cục chủ đạo']}
        report = self.browser([], payload={'reviewDir': folder, 'contactTimes': plan['times'],
                                         'visualReviewTimes': visual['times']}, timeout=1)
        request = Mock(return_value=PASS)
        review_scene(self.root, folder, report, visual, plan, request)
        self.assertEqual(request.call_count, 2)
        self.assertIn('Check focal hierarchy.', request.call_args.args[0])
        self.assertEqual(report['cartoonReview']['times'], sorted(plan['times'] + visual['times']))

    def test_low_opacity_only_allowed_during_planned_fade(self):
        self.cue.update(kind='motion', start=0, end=2)
        self.phase['actions'][0].update(start=0, end=.4)
        check, = mc.motion_checks(self.script, 1)
        self.assertEqual(check['fades'], [[0, .4]])
        subprocess.run(['node', '-e', """
const {reviewMotion} = require('./frontend/scripts/motion-quality.cjs');
const assert = require('node:assert/strict');
const check = JSON.parse(process.argv[1]);
const frame = (t, opacity, appearance = String(t)) => ({
  t, subjects: {[check.key]: [{key:'frame', opacity, appearance}]},
  media: {[check.key]: {assetId:check.target, frame:t}}});
const samples = [frame(0,0), frame(.03,.002), frame(.25,.6), frame(1,1)];
assert.ok(reviewMotion(check, samples).passed);
assert.ok(!reviewMotion({...check, fades:[]}, samples).passed);
assert.ok(!reviewMotion(check, samples.slice(0,2)).passed);
assert.ok(!reviewMotion(check, [...samples,frame(1.1,.002)]).passed);
assert.ok(!reviewMotion(check, [frame(0,1,'same'), frame(1,1,'same')]).passed);
""", json.dumps(check)], cwd=mc.ROOT, check=True)


class OcclusionBrowserTests(unittest.TestCase):
    def test_alpha_and_near_surface_follow_world_and_cue(self):
        from backend.app import chrome_available
        from PIL import Image
        if not chrome_available():
            self.skipTest('Chrome unavailable')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        code = """import {makeScene2D, Img, Node} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {KitMedia, characterMedia} from '@flip/media';
import {asset} from '@flip/assets';
export default makeScene2D(function* (view) {
  const actor = createRef<KitMedia>();
  view.add(<Node x={120} scale={1.25}>
    <Img src={asset("desk")} width={480} height={480} />
    <KitMedia ref={actor} media={characterMedia("actor")} cue="sit" height={640}
      occlusions={[{cue:"sit",image:"desk",polygon:[[0,500],[1000,500],[1000,1000],[0,1000]]}]} />
  </Node>);
  yield* waitFor(.5);
  actor().show('stand');
  yield* waitFor(.5);
});"""
        def uri(data):
            return 'data:image/png;base64,' + base64.b64encode(data).decode()
        assets = {'actor': uri(png('red')), 'desk': uri(png('blue'))}
        cue = dict(kind='pose', frames=['actor'], durations=[100], size=[32, 32], loop=False)
        media = {'actor': dict(assetId='actor', kitId='example', cues={'sit': cue, 'stand': cue})}
        compiled = mc.compile_scene(code, 1, root, assets=assets, media=media)
        phase = {'duration': 1, 'name': 'Depth'}
        page = mc.scene_page(phase, compiled['bundle'], 'test')
        report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
            payload=dict(html=page, duration=1, root=str(root), contactTimes=[.25, .75],
                         reviewDir=str(root / 'check'), inspectionTargets=['subject:actor']))
        self.assertTrue(report['passed'], report['errors'])
        for t in (.25, .75):
            frame = next(row for row in report['reviewFrames'] if row['t'] == t)
            with Image.open(root / frame['file']) as image:
                self.assertEqual(image.getpixel((1080, 430))[:3], (255, 0, 0))  # visible arm
                self.assertEqual(image.getpixel((1080, 650))[:3], (0, 0, 255) if t < .5 else (255, 0, 0))
                self.assertEqual(image.getpixel((1080, 805))[:3], (255, 0, 0))  # transparent gap
