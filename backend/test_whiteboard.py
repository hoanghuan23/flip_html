"""Presenter planning, phase isolation and render geometry, using local fixtures only."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import test_scripts as sample
from backend.character_kit.chat import screenplay_plan
from backend.illustrations import attach_events, validate_events
from character_composition import prepare_composition
from character_media import validate_cues
from png_assets import image_specs
from render_style import load_render_style
import whiteboard as wb

HOST = {'id': wb.HOST, 'kit_id': 'a' * 32, 'name': 'Xeko', 'category': 'character',
        'description': 'Xeko', 'render_mode': 'png', 'animation_mode': 'kit_media'}


def example(count=1):
    script = sample.planned_screenplay()
    script['whiteboard'] = {'outfit': 'áo phi hành gia trắng', 'background': 'khoang tàu'}
    script['phases'] = [{**copy.deepcopy(script['phases'][0]), 'id': index + 1} for index in range(count)]
    script['total_duration'] = sum(p['duration'] for p in script['phases'])
    return script


def backdrop(width=1490, *, marked=False):
    from PIL import Image, ImageDraw

    canvas = Image.new('RGB', (1920, 1080), '#2c4c80')
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((382, 92, 412 + width, 960), fill='#88482a')
    draw.rectangle((396, 108, 395 + width, 943), fill='#faf8f4')
    if marked:
        draw.rectangle((750, 310, 970, 370), fill='#262626')
    buffer = io.BytesIO()
    canvas.save(buffer, format='PNG')
    return buffer.getvalue()


class WhiteboardTests(unittest.TestCase):
    def test_worker_binds_host_without_mention_and_keeps_user_speech(self):
        config = load_render_style('character-cartoon')
        self.assertTrue(wb.enabled(config))
        self.assertFalse(wb.enabled({'id': 'character-cartoon'}))
        self.assertFalse(wb.enabled(load_render_style('data-visualization')))
        self.assertEqual(wb.lesson_text('@Xeko mặc đồ bay. @image_1', config), 'Xeko mặc đồ bay. @image_1')
        draft = example()
        content = 'Giải thích vì sao có mưa và đồng bộ khẩu hình theo lời dẫn.'
        decision = json.dumps({**json.loads(sample.ACCEPTED), 'visual_requirements': [
            {'subject': 'character', 'group': 'mouth', 'mode': 'narration', 'source': content},
        ]})
        replies = [decision] + [json.dumps(draft)] * 3
        with tempfile.TemporaryDirectory() as folder, patch.object(wb, 'presenter', return_value=HOST), \
                patch.multiple(sample.planner, API_URL='mock', API_KEY='mock', MODEL='mock'), \
                patch.object(sample.planner, 'request_text', side_effect=replies) as ask, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            root = Path(folder)
            (root / 'render_config.json').write_text(json.dumps(config))
            (root / 'input.txt').write_text(content, encoding='utf-8')
            sample.run_worker(root)
            self.assertEqual(json.loads(output.getvalue().splitlines()[-1])['status'], 'succeeded', output.getvalue()[-400:])
            script = json.loads((root / 'kich_ban.json').read_text())
        self.assertEqual(ask.call_count, 2)
        self.assertIn('whiteboard', ask.call_args.args[0])
        phase = script['phases'][0]
        self.assertEqual(phase['voiceover'], draft['phases'][0]['voiceover'])
        self.assertEqual(phase['stage']['layout'], wb.LAYOUT)
        self.assertTrue(phase['stage']['board_in_background'])
        validate_cues(script, require_layers=True)
        cue, = phase['character_media']
        self.assertEqual(cue['speech'], 'narration')
        self.assertEqual(cue['end'], phase['duration'])
        direct = screenplay_plan({'sourceOnly': True, 'screenplayCue': cue, 'text': cue['description']})
        self.assertTrue(direct['lock_feet'] and direct['loop'])
        self.assertTrue(all('áo phi hành gia trắng' in pose['pose_instruction'] for pose in direct['pose_set']))

    def test_per_phase_overrides_reuse_scenery_and_return_to_video_outfit(self):
        script = example(4)
        first, second, third, fourth = script['phases']
        second['whiteboard'] = {'outfit': 'áo khoác đỏ'}
        third['whiteboard'] = {'background': 'giàn phóng'}
        wb.apply_stage(script, host=HOST)
        self.assertEqual(first['stage'], second['stage'])
        self.assertEqual(first['stage'], fourth['stage'])
        self.assertNotEqual(first['stage'], third['stage'])
        self.assertIn('áo khoác đỏ', second['character_media'][0]['description'])
        self.assertEqual(first['character_media'], third['character_media'])
        self.assertEqual(first['character_media'], fourth['character_media'])
        self.assertEqual(sample.planner.validate_generated(script), [])
        with tempfile.TemporaryDirectory() as folder:
            normalized = prepare_composition(script, Path(folder))
            layers = [row for row in image_specs(normalized) if row['category'] == 'background']
            self.assertEqual([row['phase_ids'] for row in layers], [[1, 2, 4], [3]])
        before = copy.deepcopy(first)
        second['whiteboard']['background'] = 'phòng thí nghiệm'
        wb.apply_stage(script, phases=[second])
        self.assertEqual(first, before)
        self.assertEqual(sum(c['assetId'] == wb.HOST for c in second['character_media']), 1)
        self.assertNotEqual(first['stage'], second['stage'])

    def test_fixed_stage_rejects_layout_change_but_preserves_lesson_narration(self):
        from style_capabilities import input_issues
        context = load_render_style('character-cartoon')
        self.assertTrue(input_issues(context, 'Xeko đứng bên phải'))
        self.assertTrue(input_issues(context, 'Ẩn Xeko'))
        self.assertEqual(input_issues(context, 'Xeko mặc áo đỏ, nền là công trường.'), [])
        self.assertEqual(input_issues(context, 'Phase 1: Ví dụ\nHoạt ảnh: Hình trên bảng.\nAudio: Xeko đứng bên phải.'), [])

    def test_uploaded_background_replaces_scenery_and_overlay_stays_on_board(self):
        script = example()
        phase = script['phases'][0]
        images = [{'kind': 'illustration', 'number': 1}]
        attach_events(script, [], images, content='@image_1 dùng làm nền')
        phase['illustration_events'] = [{'operation': 'show', 'number': 1, 'cue': 'mây',
                                         'bounds': [0, 20, 600, 300]}]
        wb.apply_stage(script, host=HOST)
        validate_events(script, images)
        self.assertEqual(phase['stage']['background'], 'UPLOADED_BACKGROUND_1')
        self.assertFalse(any(asset['id'].startswith(wb.SCENERY) for asset in script['assets']))
        self.assertEqual(phase['illustration_events'][0]['bounds'], wb.ILLUSTRATION)
        self.assertNotIn(wb.HOST, str(wb.lesson_phase(phase)))

    def test_fixed_layout_uses_union_of_alpha_bounds_across_arm_frames(self):
        phase = {'id': 1, 'stage': {'background': 'BG'}}
        assets = [{'id': 'BG'}, {'id': 'lower', 'visible_bbox': [95, 90, 340, 920]},
                  {'id': 'point', 'visible_bbox': [95, 90, 520, 920]}]
        cue = {'size': [600, 1024], 'frames': ['lower', 'point']}
        layout = wb.resources(phase, assets, {wb.HOST: {'cues': {'p1_0': cue}}})
        x, y, width, height = layout['board']
        self.assertAlmostEqual(width / 1920, .78, places=3)
        self.assertEqual([x, y, height], [384, 108, 864])
        scale = layout['height'] / 1024
        center = layout['position'][0] + 960
        self.assertGreater(center + (95 - 300) * scale, 0)
        self.assertLess(center + (520 - 300) * scale, x)

    def test_backdrop_generation_uses_one_asset_and_retries_invalid_board(self):
        from unittest.mock import Mock
        from png_assets import asset_prompt, backdrop_metadata, generate_backdrop

        script = example(2)
        wb.apply_stage(script, host=HOST)
        background, = [a for a in image_specs(script) if a['category'] == 'background']
        self.assertEqual(background['phase_ids'], [1, 2])
        prompt = asset_prompt(script, background, background['base_pose'], load_render_style('character-cartoon'))
        self.assertIn(wb.BACKDROP_RULES, prompt)
        self.assertIn('khoang tàu', prompt)
        with tempfile.TemporaryDirectory() as folder:
            invalid, valid = [Path(folder) / name for name in ('marked.png', 'empty.png')]
            invalid.write_bytes(backdrop(marked=True))
            valid.write_bytes(backdrop())
            self.assertIsNone(wb.measure_board(backdrop(width=1100)))
            self.assertIsNone(wb.measure_board(invalid.read_bytes()))
            with self.assertRaisesRegex(ValueError, '75–80%'):
                backdrop_metadata(background, invalid.read_bytes())
            generator = Mock()
            generator.generate.side_effect = [(invalid, {}), (valid, {})]
            result, _ = generate_backdrop(generator, prompt, [1920, 1080], [])
            self.assertEqual(generator.generate.call_count, 2)
            self.assertEqual(result, valid)
            self.assertEqual(backdrop_metadata(background, valid.read_bytes())['board_bounds'],
                             [396, 108, 1490, 836])

    def test_phase_edit_changes_one_attribute_and_preserves_other_phases(self):
        from backend.phase_edit_worker import EditPlan, prepare_edit
        from backend.animation_edit_worker import Plan, prepare_candidate
        script = example(3)
        wb.apply_stage(script, host=HOST)
        context = load_render_style('character-cartoon')
        from png_assets import normalize_assets
        script = normalize_assets(script, context)
        original = copy.deepcopy(script)
        change = EditPlan(intent='edit', message='Chỉnh áo', whiteboard={'outfit': 'áo blouse trắng'})
        updated, _ = prepare_edit(script, 2, change, '@xeko đổi áo', context['id'], context=context)
        self.assertEqual(original, script)
        self.assertEqual(updated['phases'][0], script['phases'][0])
        self.assertEqual(updated['phases'][2], script['phases'][2])
        edited = updated['phases'][1]
        self.assertEqual(edited['stage'], script['phases'][1]['stage'])
        self.assertIn('áo blouse trắng', edited['character_media'][0]['description'])
        plan = Plan(intent='edit', message='Nền mới', phases=[{
            'id': 2, 'fields': {'whiteboard': {'background': 'phòng khám'}}, 'instruction': 'Đổi nền'}])
        final, _ = prepare_candidate(updated, plan, [], context)
        self.assertEqual(final['phases'][1]['character_media'], edited['character_media'])
        self.assertNotEqual(final['phases'][1]['stage'], edited['stage'])
        self.assertEqual(final['phases'][0], script['phases'][0])
        self.assertEqual(final['phases'][2], script['phases'][2])

    def test_ambiguous_or_missing_host_rejected_before_image_generation(self):
        with patch('character_media.catalog', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'Xeko'):
                wb.presenter()
        with patch('character_media.catalog', return_value=[HOST, HOST]):
            with self.assertRaisesRegex(ValueError, 'Xeko'):
                wb.presenter()

    def test_render_prompt_exposes_lesson_only(self):
        import motion_canvas_motion as mc
        script = example()
        wb.apply_stage(script, host=HOST)
        phase = script['phases'][0]
        marker = phase['stage']['background']
        context = load_render_style('character-cartoon')
        prompt = mc.scene_prompt(script, 1, context, None, [{'id': marker}, {'id': 'CLOUD'}])
        self.assertNotIn(wb.HOST, prompt)
        self.assertIn('subject:CLOUD', prompt)
        self.assertNotIn(marker, prompt)
        self.assertIn('CLOUD', prompt)
        self.assertIn(wb.DRAW_RULES, prompt)
        self.assertEqual(phase['character_media'][0]['assetId'], wb.HOST)

    def test_real_board_clips_lesson_and_plays_narrated_presenter_on_seek(self):
        import base64
        from PIL import Image
        from backend.test_character_media import png
        import motion_canvas_motion as mc
        if not (mc.ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
            self.skipTest('Motion Canvas chưa cài đặt')
        from backend.app import chrome_available
        if not chrome_available():
            self.skipTest('Chrome chưa cài đặt')
        script = example()
        wb.apply_stage(script, host=HOST)
        phase = script['phases'][0]
        phase['duration'] = 2
        phase['character_media'][0].update(media_id='p1_0', end=2)
        bg = phase['stage']['background']
        frames = ['a', 'b']
        background = backdrop()
        rows = [{'id': bg, 'board_bounds': wb.measure_board(background)}]
        rows.extend({'id': name, 'visible_bbox': [4, 4, 28, 28]} for name in frames)
        media = {wb.HOST: {'assetId': wb.HOST, 'kitId': HOST['kit_id'], 'cues': {'p1_0': {
            'kind': 'motion', 'size': [32, 32], 'frames': frames, 'durations': [400, 400],
            'loop': True, 'start': 0, 'end': 2,
            'speech': {'states': '0' * 10 + '2' * 50, 'audioEnd': 2, 'smile': False,
                       'patches': [{'rect': [10, 12, 5, 4], 'images': ['a', 'b', 'a']}] * 2}}}}}
        images = {key: 'data:image/png;base64,' + base64.b64encode(data).decode()
                  for key, data in [(bg, background), ('a', png('#e2372d')), ('b', png('#faa834'))]}
        context = load_render_style('character-cartoon')
        resources = mc.phase_resources(script, phase, context, rows, images, media)
        code = """import {makeScene2D, Rect} from '@motion-canvas/2d';
export default makeScene2D(function* (view) {
    view.add(<Rect key="subject:CLOUD" size={[5000,5000]} fill="#164722"/>);
});"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiled = mc.compile_scene(code, 2, root, **resources)
            page = mc.scene_page(phase, compiled['bundle'], 'test')
            key = 'subject:' + wb.HOST
            report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')], payload={
                'html': page, 'root': directory, 'duration': 2, 'fpses': [30],
                'screenshot': str(root / 'frame.png'), 'screenshotTime': 0,
                'sampleTimes': [0, .1, .5, .9], 'inspectionTargets': [key]})
            self.assertTrue(report['passed'], report['errors'])
            sampled = {round(row['t'], 2): row['media'][key] for row in report['samples']}
            self.assertEqual([sampled[t]['frame'] for t in (0, .5, .9)], [0, 1, 0])
            self.assertEqual([sampled[t]['mouth'] for t in (0, .5)], [0, 2])
            with Image.open(root / 'frame.png') as frame:
                self.assertEqual(frame.getpixel((189, 840))[:3], (226, 55, 45))
                self.assertEqual(frame.getpixel((390, 540))[:3], (136, 72, 42))
                self.assertEqual(frame.getpixel((1133, 540))[:3], (22, 71, 34))
                self.assertEqual(frame.getpixel((1874, 540))[:3], (250, 248, 244))
