import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from backend.test_analysis import DETAIL, classification, generated
from backend.test_graphics import graphics_script
from motion_canvas_motion import scene_prompt
from plant_kurzge import generate_script, InputRejectedError
from png_assets import image_specs, normalize_assets
from render_style import load_render_style, script_planning_rules
from style_capabilities import (
    capabilities, complete_pose_modes, input_issues, input_rules, motion_profiles, screenplay_issues,
    StyleCapabilities, speech_plan_issues, visual_issues,
)


CODE_CHARACTERS = {'preset': {'capabilities': {
    'character_kit': 'none', 'other_characters': 'code', 'motion': 'code',
}}}


def requirement(subject, group, source, **options):
    return {'subject': subject, 'group': group, 'source': source, **options}


class StyleCapabilitiesTests(unittest.TestCase):
    def test_visual_requirement_prompt_limits_source_to_short_verbatim_excerpt(self):
        rules = input_rules(load_render_style('data-visualization'))

        self.assertIn('source', rules)
        self.assertIn('1000', rules)
        self.assertIn('visual_requirements', rules)

    def test_visual_requirement_length_error_explains_how_to_repair_source(self):
        source = 'x' * 1001

        with self.assertRaisesRegex(ValueError, r'source vượt quá 1000 ký tự'):
            visual_issues(load_render_style('data-visualization'), source, [
                requirement('scene', 'graphics', source),
            ])

    def test_storytelling_style_includes_speaker_camera_grammar_without_affecting_other_styles(self):
        storytelling = script_planning_rules(load_render_style('storytelling-cartoon-2d'))
        character = script_planning_rules(load_render_style('character-cartoon'))

        for phrase in ('medium two-shot', 'over-the-shoulder', 'insert',
                       'shot_id', 'hard cut', 'một đến hai lần'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, storytelling)
        self.assertNotIn('medium two-shot', character)
        self.assertNotIn('over-the-shoulder', character)

    def test_storytelling_dialogue_characters_use_png_mouth_capability(self):
        ctx = load_render_style('storytelling-cartoon-2d')
        rules = capabilities(ctx)

        self.assertEqual(rules.other_characters, 'image')
        self.assertEqual(motion_profiles(rules)['character'], ['image_pose'])
        self.assertIn('png_speaker', script_planning_rules(ctx))

    def test_visual_requirement_group_labels_copied_into_mode_use_default(self):
        ctx = load_render_style('storytelling-cartoon-2d')
        text = 'An đứng cạnh Bình và chỉ vào điện thoại.'
        requirements = [
            {'subject': 'character', 'group': 'pose', 'source': text, 'mode': 'pose'},
            {'subject': 'scene', 'group': 'graphics', 'source': text, 'mode': 'graphics'},
        ]

        self.assertEqual(visual_issues(ctx, text, requirements), [])

    def test_visual_requirement_treats_literal_skip_mode_as_default(self):
        ctx = load_render_style('animated-map-infographics-2d')
        self.assertEqual(visual_issues(ctx, 'Vẽ bản đồ.', [
            requirement('scene', 'graphics', 'Vẽ bản đồ.', mode='bỏ qua'),
        ]), [])

    def test_map_visual_requirements_accept_multiple_groups(self):
        ctx = load_render_style('animated-map-infographics-2d')
        text = 'Vẽ bản đồ có đường bay chuyển động.'
        pair = ['graphics', 'continuous']
        interaction = ['interaction', 'continuous']
        groups = [pair, pair, 'graphics', ['graphics', *interaction], pair, interaction, pair]
        rows = [requirement('scene', group, text) for group in groups]
        self.assertEqual(visual_issues(ctx, text, rows), [])
        self.assertEqual(visual_issues(ctx, text, [
            requirement('scene', pair, text, mode='loop')]), [])
        issues = visual_issues(ctx, text, [requirement('scene', ['graphics', 'body'], text)])
        self.assertIn('chuyển động cơ thể', issues[0])
        for group in ([], ['graphics', 'unknown'], ['graphics', 1]):
            with self.subTest(group=group), self.assertRaises(ValueError):
                visual_issues(ctx, text, [requirement('scene', group, text)])

    def test_grouped_mouth_requirement_still_checks_speech(self):
        ctx = load_render_style('character-cartoon')
        text = 'Nhân vật nói và mỉm cười.'
        rows = [requirement('character', ['expression', 'mouth'], text, mode='narration')]
        self.assertEqual(visual_issues(ctx, text, rows), [])
        self.assertIn('cue speech', speech_plan_issues([], rows)[0])

    def test_builtin_matrix(self):
        policies = {
            'character-cartoon': ('image', 'image', 'image_and_code', True, True),
            'data-visualization': ('none', 'none', 'code', True, False),
        }
        for style_id, expected in policies.items():
            with self.subTest(style=style_id):
                ctx = load_render_style(style_id)
                rules = capabilities(ctx)
                self.assertEqual(tuple(rules.model_dump().values()), expected)
                self.assertEqual(bool(input_issues(ctx, '@xeko')), rules.character_kit == 'none')
                self.assertEqual(input_issues(ctx, '@image_1', [{'kind': 'illustration'}]), [])
                self.assertEqual(bool(input_issues(ctx, '', [{'kind': 'reference'}])), not rules.reference_images)
        for invalid in ({'character_kit': 'rig'}, {'motion': 'code'}, {'unknown': True}):
            with self.assertRaises(ValidationError):
                StyleCapabilities.model_validate(invalid)

    def test_aggregates_known_and_semantic_reasons_in_existing_classification(self):
        ctx = load_render_style('data-visualization')
        reply = classification('visual_script', visual_requirements=[
            requirement('character', 'body', 'Cho thêm một người chạy trong rừng.')])
        with patch.dict('os.environ', {'SCRIPT_DETAILED_SINGLE_CALL': '0'}), \
                patch('plant_kurzge.request_text', return_value=reply) as ask, self.assertRaises(InputRejectedError) as error:
            generate_script('@xeko vẽ sơ đồ. Cho thêm một người chạy trong rừng.', style_context=ctx,
                            uploads=[{'kind': 'reference', 'filename': 'style.png'}])
        self.assertEqual(ask.call_count, 1)
        for message in ('@xeko', 'style.png', 'Cho thêm một người chạy'):
            self.assertIn(message, str(error.exception))

    def test_single_call_rejection(self):
        ctx = load_render_style('data-visualization')
        text = DETAIL.replace('Vệ tinh chuyển động', 'Một người chạy')
        reply = json.dumps({'visual_requirements': [requirement('character', 'body', 'Một người chạy')]})
        with patch.dict('os.environ', {'SCRIPT_DETAILED_SINGLE_CALL': '1'}), \
                patch('plant_kurzge.request_text', return_value=reply) as ask, self.assertRaises(InputRejectedError):
            generate_script(text, style_context=ctx, prompt_suffix=script_planning_rules(ctx))
        self.assertEqual(ask.call_count, 1)
        self.assertIn('visual_requirements', ask.call_args.args[0])
        self.assertEqual(ask.call_args.args[0].count('Visual capabilities by subject and method'), 1)

    def test_invalid_model_draft_retries_without_rejecting_valid_input(self):
        ctx = load_render_style('data-visualization')
        good = generated('detailed_script')
        good['input_validated'] = True
        good['visual_requirements'] = []
        bad = copy.deepcopy(good)
        bad['assets'][0]['category'] = 'character'
        with patch.dict('os.environ', {'SCRIPT_DETAILED_SINGLE_CALL': '1'}), \
                patch('plant_kurzge.request_text', side_effect=[json.dumps(bad), json.dumps(good)]) as ask:
            result = generate_script(DETAIL, style_context=ctx, prompt_suffix=script_planning_rules(ctx))
        self.assertEqual(ask.call_count, 2)
        self.assertIn('không hỗ trợ nhân vật', ask.call_args.args[0])
        self.assertEqual(screenplay_issues(result, ctx), [])
        self.assertNotIn('visual_requirements', result)

    def test_profiles_follow_methods_and_distinguish_narration_from_phonemes(self):
        contexts = [load_render_style('character-cartoon'), CODE_CHARACTERS, load_render_style('data-visualization')]
        self.assertEqual([motion_profiles(capabilities(ctx)) for ctx in contexts], [
            {'kit': ['kit_media'], 'character': ['image_pose'], 'scene': ['scene_code']},
            {'kit': [], 'character': ['code'], 'scene': ['scene_code']},
            {'kit': [], 'character': [], 'scene': ['scene_code']},
        ])
        for actor, gesture in [('lụa', 'khom người và xoay vai'), ('bút-chì', 'vươn người rồi thu chân')]:
            text = f'@{actor} {gesture}, đổi nét mặt và động môi theo câu nói.'
            needs = [requirement('kit', 'body', gesture), requirement('kit', 'expression', 'đổi nét mặt'),
                     requirement('kit', 'mouth', 'động môi theo câu nói', mode='narration')]
            self.assertEqual(visual_issues(contexts[0], text, needs), [])
            self.assertEqual(len(visual_issues(contexts[1], text, needs)), 3)
        source = 'khớp vị trí và hình dạng môi theo từng âm'
        for ctx in contexts:
            self.assertIn('âm vị', visual_issues(ctx, source, [
                requirement('kit', 'mouth', source, mode='phoneme')])[0])
        self.assertEqual(visual_issues(contexts[0], 'nhân vật ngoài Kit nói theo nhịp', [
            requirement('character', 'mouth', 'nói theo nhịp', mode='narration')]), [])
        self.assertTrue(visual_issues(contexts[0], 'nhân vật chuyển động bằng code', [
            requirement('character', 'body', 'chuyển động bằng code', method='code')]))
        self.assertEqual(visual_issues(contexts[2], 'Làm biểu đồ động. Lời đọc nhắc tới bác sĩ.', [
            requirement('scene', 'graphics', 'biểu đồ động')]), [])

    def test_classification_repairs_ungrounded_response_and_ignores_free_text_refusal(self):
        ctx = load_render_style('character-cartoon')
        content = 'Nhân vật từ từ khom vai và đổi nét mặt.'
        invalid = classification('visual_script', visual_requirements=[
            requirement('character', 'mouth', 'hình miệng theo từng âm', mode='phoneme')])
        supported = classification('visual_script', visual_requirements=[
            requirement('character', 'body', 'khom vai'), requirement('character', 'expression', 'đổi nét mặt')],
            unsupported_requirements=['Không hỗ trợ động tác khom vai.'])
        script = generated('visual_script')
        with patch.dict('os.environ', {'SCRIPT_DETAILED_SINGLE_CALL': '0'}), \
                patch('plant_kurzge.request_text', side_effect=[invalid, supported, json.dumps(script)]) as ask:
            self.assertEqual(generate_script(content, style_context=ctx)['input_type'], 'visual_script')
        self.assertEqual(ask.call_count, 3)
        self.assertIn('trích nguyên văn', ask.call_args_list[1].args[0])

    def test_dialogue_only_mentions_do_not_require_a_visible_actor(self):
        ctx = load_render_style('data-visualization')
        text = ('Cảnh 1: Tóm tắt\nVẽ sơ đồ vật thể.\nLời đọc: Nhắc đến @bạn-cũ.\n'
                'Cảnh 2: Kết quả\nHiện một biểu đồ.\nLời đọc: Một người điều hành đọc báo cáo.')
        self.assertEqual(input_issues(ctx, text), [])
        self.assertEqual(visual_issues(ctx, text, [requirement('scene', 'graphics', 'Hiện một biểu đồ.')]), [])
        with self.assertRaisesRegex(ValueError, 'ngoài phần lời đọc'):
            visual_issues(ctx, text, [requirement('character', 'pose', 'Một người điều hành')])

    def test_narration_requirement_repairs_a_draft_without_speech_cues(self):
        ctx = load_render_style('character-cartoon')
        text = '@lá mở miệng theo nhịp lời thoại.'
        reply = classification('visual_script', visual_requirements=[
            requirement('kit', 'mouth', 'mở miệng theo nhịp lời thoại', mode='narration')])
        draft = generated('visual_script')
        draft['assets'][0].update(category='character', kit_id='a' * 32,
                                  animation_mode='kit_media', render_mode='png')
        draft['phases'][0]['character_media'] = [{
            'assetId': 'CLOUD', 'kind': 'pose', 'view': 'front', 'description': 'Nhìn thẳng.',
            'start': 0, 'end': 1,
        }]
        corrected = copy.deepcopy(draft)
        corrected['phases'][0]['character_media'][0]['speech'] = 'narration'
        with patch.dict('os.environ', {'SCRIPT_DETAILED_SINGLE_CALL': '0'}), \
                patch('plant_kurzge.request_text', side_effect=[reply, json.dumps(draft), json.dumps(corrected)]) as ask:
            result = generate_script(text, style_context=ctx)
        self.assertEqual(ask.call_count, 3)
        self.assertIn('Lập cue speech', ask.call_args.args[0])
        self.assertEqual(result['phases'][0]['character_media'][0]['speech'], 'narration')

    def test_edit_planners_check_requirements_before_applying_a_plan(self):
        from backend.animation_edit_worker import plan_edit
        from backend.script_revision_worker import revise

        ctx = load_render_style('data-visualization')
        original = graphics_script()
        source = 'Thêm nhân vật cúi nhìn biểu đồ.'
        response = json.dumps({'visual_requirements': [requirement('character', 'pose', source)]})
        with patch('plant_kurzge.request_text', return_value=response) as ask:
            with self.assertRaisesRegex(InputRejectedError, 'tư thế'):
                revise(original, 'Biểu đồ tăng trưởng', {'instruction': source, 'scope': 'all'}, [], ctx)
        self.assertEqual(ask.call_count, 1)
        plan, candidate, edits = plan_edit({'instruction': source}, original, ctx, ['code'] * len(original['phases']),
                                            [], {}, lambda _: response)
        self.assertEqual(plan.intent, 'clarify')
        self.assertIn(source, plan.message)
        self.assertIs(candidate, original)
        self.assertEqual(edits, {})

    def test_character_png_poses_and_code_only_policy(self):
        script = graphics_script()
        actor = script['assets'][0]
        actor.update(category='character', render_mode='png', animation_mode='image_pose')
        for phase in script['phases']:
            phase['actions'][0].update(type='morph', **{
                'from': {'pose': 'standing'}, 'via': [{'pose': 'kneeling'}], 'to': {'pose': 'standing'}})
        cartoon = load_render_style('character-cartoon')
        self.assertEqual(screenplay_issues(script, cartoon), [])
        self.assertEqual(normalize_assets(script, cartoon)['assets'][0]['render_mode'], 'png')
        self.assertTrue(image_specs(script)[0]['poses'])
        actor.pop('animation_mode')
        complete_pose_modes(script, cartoon)
        self.assertEqual(actor['animation_mode'], 'image_pose')
        self.assertTrue(screenplay_issues(script, CODE_CHARACTERS))
        actor.pop('animation_mode')
        actor['render_mode'] = 'code'
        self.assertEqual(screenplay_issues(script, CODE_CHARACTERS), [])
        self.assertTrue(screenplay_issues(script, cartoon))
        self.assertEqual(screenplay_issues(script, {'preset': {}}), [])

        actor['render_mode'] = 'png'
        for phase in script['phases']:
            phase['actions'][0].update(motion='expression', **{
                'from': {'pose': 'neutral'}, 'via': [{'pose': 'blink'}], 'to': {'pose': 'neutral'}})
        complete_pose_modes(script, cartoon)
        self.assertEqual(actor['animation_mode'], 'image_pose')
        self.assertEqual(screenplay_issues(script, cartoon), [])

    def test_style_docs_are_selected_by_phase_and_kit_data_is_scoped(self):
        ctx = load_render_style('data-visualization')
        script = graphics_script()
        script['phases'][0]['description'] = 'Một sơ đồ có mũi tên.'
        script['phases'][1]['description'] = 'Biểu đồ cột doanh thu.'
        first = scene_prompt(script, 1, ctx, None, media={'unused': {'cues': {}}})
        second = scene_prompt(script, 2, ctx, None)
        self.assertNotIn('COMPLETE CHARACTER KIT MEDIA API', first)
        self.assertNotIn('IMPLEMENTATION EXAMPLES', first)
        self.assertIn('IMPLEMENTATION EXAMPLES', second)
        self.assertIn('STYLE REVIEW BEFORE RETURNING CODE', first)

    def test_bundle_update_keeps_existing_skill_rules(self):
        from backend import bundled_styles, models
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pack = root / 'pack'
            target = root / 'styles'
            pack.mkdir()
            shutil.copytree(source / 'skills/styles', pack / 'styles')
            config = json.loads((source / 'config/style_config.json').read_text(encoding='utf-8'))
            (pack / 'style_config.json').write_text(json.dumps(config), encoding='utf-8')
            for entry in config['styles']:
                entry.pop('bundle_revision', None)
            config_path = root / 'style_config.json'
            config_path.write_text(json.dumps(config), encoding='utf-8')
            data_style = target / 'data-visualization'
            shutil.copytree(pack / 'styles/data-visualization', data_style)
            preset_path = data_style / 'style.json'
            old = json.loads(preset_path.read_text(encoding='utf-8'))
            for key in ('capabilities', 'references', 'examples', 'phase_topics', 'input_rules'):
                old.pop(key, None)
            old['visual']['learned'] = 'Use larger labels.'
            preset_path.write_text(json.dumps(old), encoding='utf-8')
            (data_style / 'references/review.md').unlink()
            original_skill = (data_style / 'SKILL.md').read_bytes() + b'\nKeep all axis labels visible.\n'
            (data_style / 'SKILL.md').write_bytes(original_skill)
            with patch.dict('os.environ', {'VIDEO_STYLE_PACK_ROOT': str(pack)}), \
                    patch.object(models, 'STYLE_CONFIG_PATH', config_path), \
                    patch.object(bundled_styles, 'STYLES_ROOT', target):
                bundled_styles.seed_bundled_styles()
                bundled_styles.seed_bundled_styles()
            updated = json.loads(preset_path.read_text(encoding='utf-8'))
            self.assertFalse(updated['capabilities']['reference_images'])
            self.assertEqual(updated['visual']['learned'], old['visual']['learned'])
            self.assertEqual((data_style / 'SKILL.md').read_bytes(), original_skill)
            self.assertTrue((data_style / 'references/review.md').is_file())
