import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import plant_kurzge as planner
from backend.script_worker import run as run_worker
from backend.test_analysis import classification, generated
from backend.test_scene_design import designed_shot
from render_style import load_render_style, script_planning_rules
from scene_design import image_layers
from token_usage import capture_calls, retry_usage, track_request, usage_stage
from benchmark_script import measure, measure_pipeline, measure_render, summary


SOURCE = ('# Lời mở đầu duy nhất\n'
          'Cảnh 1: Mây xuất hiện\nHoạt ảnh: Mây đi qua nhãn “Mây trắng”.\n'
          'Audio: Mây trắng đi qua.\n\n'
          'Cảnh 2: Quan sát\nMô tả: Mây đứng yên, dùng @image_1 làm nền.\n'
          'Audio:\n\nYêu cầu dựng animation:\nGiữ cùng góc máy.')


def accepted_draft(text=SOURCE):
    script = generated('detailed_script', text)
    script['input_validated'] = True
    script['phases'][-1]['voiceover'] = 'Đám mây đứng yên.'
    return script


@patch.dict(os.environ, {'SCRIPT_DETAILED_SINGLE_CALL': '1'})
class SingleCallTests(unittest.TestCase):
    def test_compact_reply_is_normalized_and_retains_explicit_source(self):
        draft = accepted_draft()
        draft.pop('total_duration')
        original = planner.parse_detailed(SOURCE)
        for phase in draft['phases']:
            for field in ('sound', 'duration_status', 'narration', 'caption', 'annotations', 'voiceover'):
                phase.pop(field)
        draft['phases'][1]['voiceover'] = 'Đám mây đứng yên.'
        stages = []
        with patch.object(planner, 'request_text', return_value=json.dumps(draft)) as ai:
            script = planner.generate_script(SOURCE, on_stage=stages.append)

        ai.assert_called_once()
        prompt = ai.call_args.args[0]
        self.assertEqual(prompt.count(SOURCE), 1)
        self.assertEqual(prompt.count('Mây trắng đi qua.'), 1)
        self.assertIn('input_validated', prompt)
        self.assertNotIn('classifying', stages)
        self.assertNotIn('input_validated', script)
        self.assertNotIn('explicit_visual', script['phases'][0]['source'])
        self.assertEqual(script['phases'][0]['voiceover'], original[0]['voiceover'])
        self.assertEqual(script['phases'][1]['voiceover'], 'Đám mây đứng yên.')
        self.assertEqual([p['name'] for p in script['phases']], [s['name'] for s in original])
        self.assertEqual(script['phases'][0]['annotations'], [])
        self.assertIn('Mây trắng', script['phases'][0]['description'])
        self.assertIn('Giữ cùng góc máy.', script['production_notes'])
        self.assertEqual(planner.validate_generated(script, require_voiceover=True), [])

    def test_non_ascii_asset_ids_are_normalized_with_references(self):
        draft = accepted_draft()
        for phase in draft['phases']:
            for action in phase['actions']:
                action['target'] = 'Mây trắng'
            for annotation in phase['annotations']:
                annotation['target'] = 'Mây trắng'
        draft['assets'][0]['id'] = 'Mây trắng'
        with patch.object(planner, 'request_text', return_value=json.dumps(draft)):
            result = planner.generate_script(SOURCE)

        self.assertEqual(result['assets'][0]['id'], 'May_trang')
        self.assertTrue(all(action['target'] == 'May_trang'
                            for phase in result['phases'] for action in phase['actions']))
        self.assertTrue(all(note['target'] == 'May_trang'
                            for phase in result['phases'] for note in phase['annotations']))

    def test_freeform_scene_and_indirect_image_description_use_classifier(self):
        for content in ('Cảnh 1: Mây\nMây bay ngang bầu trời.',
                        'Cảnh 1: Mây\nHoạt ảnh: Làm theo ảnh này.',
                        'Cảnh 1: Mây\nHoạt ảnh: @image_1'):
            reply = generated('detailed_script', content)
            reply['phases'][0]['voiceover'] = 'Đám mây trên bầu trời.'
            with self.subTest(content=content), patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(reply)]) as ai:
                result = planner.generate_script(content)
                self.assertEqual(result['input_type'], 'detailed_script')
                self.assertEqual(ai.call_count, 2)
                self.assertTrue(ai.call_args_list[0].args[0].startswith('Đánh giá nội dung'))
                self.assertNotIn('input_validated', ai.call_args.args[0])

    def test_uncertain_layout_is_classified_but_never_written_as_another_type(self):
        with patch.object(planner, 'request_text', return_value=classification('general_script')) as ai:
            with self.assertRaisesRegex(planner.InputRejectedError, 'chưa có nội dung mô tả'):
                planner.generate_script('Cảnh 1: Mây\nAudio: Những đám mây.')
            ai.assert_called_once()

    def test_flag_off_keeps_separate_classification(self):
        with patch.dict(os.environ, {'SCRIPT_DETAILED_SINGLE_CALL': '0'}), \
                patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(accepted_draft())]) as ai:
            planner.generate_script(SOURCE)
            self.assertEqual(ai.call_count, 2)
            self.assertNotIn('input_validated', ai.call_args.args[0])

    def test_combined_rejection_does_not_trigger_classification_or_retry(self):
        with patch.object(planner, 'request_text', return_value=json.dumps({
                'rejection_reason': 'Cảnh 1 cần mô tả đối tượng.'})) as ai:
            with self.assertRaisesRegex(planner.InputRejectedError, 'cần mô tả đối tượng'):
                planner.generate_script(SOURCE)
            ai.assert_called_once()

    def test_combined_reply_requires_verdict_and_correct_phase_order(self):
        draft = accepted_draft()
        no_verdict = {key: value for key, value in draft.items() if key != 'input_validated'}
        out_of_order = {**draft, 'phases': list(reversed(draft['phases']))}
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(no_verdict), json.dumps(out_of_order), json.dumps(draft)]) as ai:
            result = planner.generate_script(SOURCE)
        self.assertEqual(ai.call_count, 3)
        self.assertIn('Cần input_validated', ai.call_args_list[1].args[0])
        self.assertIn('phải giữ tên', ai.call_args_list[2].args[0])
        self.assertNotIn('Cần input_validated', ai.call_args_list[2].args[0])
        self.assertEqual([p['name'] for p in result['phases']], ['Mây xuất hiện', 'Quan sát'])

    def test_storytelling_camera_cuts_stay_inside_authored_scenes(self):
        text = ('Cảnh 1: Trò chuyện\nHoạt ảnh: An và Bình ngồi trên ghế. Cắt sang cận cảnh điện thoại.\n'
                'Audio:\nAn: Em đọc tin này rồi.\nBình: Chị cũng đọc rồi.\n'
                'Cảnh 2: Minh họa\nHoạt ảnh: Một thẻ thông tin xuất hiện.\nAudio: Đây là thông tin chính.\n'
                'Cảnh 3: Quay lại công viên\nHoạt ảnh: Bình nhìn sang An.\nAudio: Bình: Em nghĩ sao?\n'
                'Cảnh 4: Kết thúc\nHoạt ảnh: Thẻ kết xuất hiện.\nAudio: Hẹn gặp lại.')
        draft = generated('detailed_script', text)
        draft['input_validated'] = True
        split = {**draft, 'phases': [*draft['phases'], draft['phases'][-1]]}
        style = load_render_style('storytelling-cartoon-2d')
        with patch.object(planner, 'request_text', side_effect=[json.dumps(split), json.dumps(draft)]) as ai:
            result = planner.generate_script(text, prompt_suffix=script_planning_rules(style))

        initial_prompt = ai.call_args_list[0].args[0]
        self.assertIn('Trả đúng 4 phần tử trong phases', initial_prompt)
        self.assertIn('3. Cảnh 3: Quay lại công viên', initial_prompt)
        self.assertIn('các hard cut, góc máy và hình chèn vào mô tả timeline bên trong phase', initial_prompt)
        self.assertIn('bản nháp có 5 phase', ai.call_args.args[0])
        self.assertEqual([phase['id'] for phase in result['phases']], [1, 2, 3, 4])
        self.assertEqual(result['phases'][0]['voiceover'], 'An: Em đọc tin này rồi.\nBình: Chị cũng đọc rồi.')

    def test_static_phase_keeps_layers_and_uses_speech_for_duration(self):
        text = 'Phase 1: Đứng yên\nDiễn biến: Nhân vật đứng yên cạnh bàn.\nAudio: Người đứng cạnh bàn.'
        draft = designed_shot()
        draft['input_validated'] = True
        draft['phases'][0].update(name='Đứng yên', duration=.2, actions=[])
        layer = draft['phases'][0]['scene_design']['layers'][0]
        for field in ('id', 'render_mode', 'description'):
            del layer[field]
        with patch.object(planner, 'request_text', return_value=json.dumps(draft)) as ai:
            result = planner.generate_script(text)
        ai.assert_called_once()
        self.assertTrue(result['allow_static_phases'])
        self.assertEqual(result['phases'][0]['actions'], [])
        self.assertGreater(result['total_duration'], .2)
        self.assertEqual(result['phases'][0]['scene_design']['layers'][0],
                         {'id': 'actor', 'asset_ids': ['actor'], 'render_mode': 'png', 'description': ''})
        self.assertEqual({row['source_id'] for row in image_layers(result)}, {'actor', 'support', 'room'})

    def test_worker_attaches_uploaded_background_after_single_call(self):
        with tempfile.TemporaryDirectory() as directory, patch.multiple(
                planner, API_URL='fixture', API_KEY='fixture', MODEL='fixture'):
            root = Path(directory)
            (root / 'input.txt').write_text(SOURCE, encoding='utf-8')
            (root / 'render_config.json').write_text('{"id":"character-cartoon"}', encoding='utf-8')
            (root / 'references.json').write_text('[{"number":1,"kind":"illustration"}]', encoding='utf-8')
            with patch.object(planner, 'request_text', return_value=json.dumps(accepted_draft())) as ai, \
                    contextlib.redirect_stdout(io.StringIO()):
                run_worker(root)
            ai.assert_called_once()
            script = json.loads((root / 'kich_ban.json').read_text(encoding='utf-8'))
            self.assertNotIn('background_image', script['phases'][0])
            self.assertEqual(script['phases'][1]['background_image'], 1)

    def test_structured_text_repair_retains_the_other_fields(self):
        text = 'Phase 1: Diễn xuất\nHoạt ảnh: Nhân vật mỉm cười.\nAudio: Nhân vật mỉm cười.'
        draft = designed_shot()
        draft['input_validated'] = True
        draft['phases'][0]['name'] = 'Diễn xuất'
        del draft['phases'][0]['description']
        repaired = 'Nhân vật nhìn thẳng rồi mỉm cười.'
        patch_reply = {'patches': [{'phase_id': 1, 'field': 'description', 'index': None, 'value': repaired}]}
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(draft), json.dumps(patch_reply)]) as ai:
            result = planner.generate_script(text)
        self.assertEqual(ai.call_count, 2)
        self.assertNotIn('SCHEMA', ai.call_args.args[0])
        self.assertEqual(result['phases'][0]['description'], repaired)
        for key in ('scene_design', 'actions', 'initial_state', 'final_state'):
            self.assertEqual(result['phases'][0][key], draft['phases'][0][key])

    def test_out_of_scope_repair_falls_back_to_full_generation(self):
        draft = accepted_draft()
        draft['phases'][0]['annotations'][0]['text'] = ''
        correct = accepted_draft()
        forbidden = {'patches': [{'phase_id': 2, 'field': 'actions', 'index': 0, 'value': 'other'}]}
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(draft), json.dumps(forbidden), json.dumps(correct)]) as ai:
            result = planner.generate_script(SOURCE)
        self.assertEqual(ai.call_count, 3)
        self.assertIn('ngoài phạm vi', ai.call_args.args[0])
        self.assertEqual(result['phases'][1]['actions'], correct['phases'][1]['actions'])


class BenchmarkTests(unittest.TestCase):
    def test_records_classification_initial_generation_and_retry_usage(self):
        replies = [classification('detailed_script'), 'invalid json', json.dumps(accepted_draft())]
        responses = [io.BytesIO(json.dumps({
            'success': True, 'result': reply, 'usage': {'input_tokens': index * 10, 'output_tokens': index,
                                                       'cached_input_tokens': index},
            'metrics': {'model_steps': index, 'tool_calls': 0, 'image_tool_calls': 0},
        }).encode()) for index, reply in enumerate(replies, 1)]
        with tempfile.TemporaryDirectory() as directory, patch.dict(
                os.environ, {'SCRIPT_DETAILED_SINGLE_CALL': '0'}), patch.multiple(
                planner, API_URL='https://example.test/generate', API_KEY='fixture', MODEL='fixture'), \
                patch.object(planner, 'urlopen', side_effect=responses):
            script_path = Path(directory) / 'script.json'
            row = measure(planner, capture_calls, SOURCE, '', lambda _: [], None, script_path=script_path)
            self.assertEqual(json.loads(script_path.read_text())['phases'][0]['voiceover'], 'Mây trắng đi qua.')

        self.assertEqual(row['status'], 'succeeded')
        self.assertEqual(row['script_file'], 'script.json')
        self.assertEqual(row['output_tokens'], 6)
        self.assertEqual(row['input_tokens'], 60)
        self.assertEqual(row['cached_input_tokens'], 6)
        self.assertEqual(row['fresh_input_tokens'], 54)
        self.assertEqual(row['total_tokens'], 66)
        self.assertEqual(row['model_steps'], 6)
        self.assertEqual(row['tool_calls'], 0)
        self.assertEqual(row['retry_count'], 1)
        self.assertEqual([call['operation'] for call in row['requests']], ['classify', 'script', 'script'])
        for field in ('classify_ms', 'generate_ms', 'retry_ms'):
            self.assertEqual(summary([row])[field],
                             {'count': 1, 'p50': row[field], 'p95': row[field]})

    def test_render_metrics_track_retries_local_tts_and_reused_frames(self):
        usage = {'usage': {'input_tokens': 10, 'output_tokens': 4, 'cached_input_tokens': 2},
                 'metrics': {'tool_calls': 1, 'image_tool_calls': 1, 'model_steps': 2}}

        def render(_script, output, _request, **_kwargs):
            with usage_stage('character_images'), retry_usage(), track_request(operation='image') as record:
                record(usage)
            with track_request(provider='vieneu', aggregate=False):
                pass
            (output / 'index.html').write_text('<html></html>', encoding='utf-8')
            (output / 'phase_1.check.json').write_text('{"passed":true}', encoding='utf-8')
            (output / 'png_assets.json').write_text(json.dumps({'assets': [
                {'id': 'FIN', 'sha256': 'abcd', 'role': 'kit_media_frame'},
                {'id': 'PLANT', 'sha256': 'efgh', 'phase_ids': [1, 2, 3]},
            ]}), encoding='utf-8')
            (output / 'character_media.json').write_text(json.dumps({
                'ACTOR': {'cues': {'motion': {'frames': ['FIN']}, 'hold': {'frames': ['FIN']}}},
            }), encoding='utf-8')

        with tempfile.TemporaryDirectory() as directory, patch('generate_kurzge.build_preview', render):
            root = Path(directory)
            script = root / 'script.json'
            script.write_text('{"phases":[{"id":1}]}', encoding='utf-8')
            row = measure_render(planner, script, 'character-cartoon', root / 'render')
        self.assertEqual(row['status'], 'succeeded')
        self.assertFalse(row['first_pass'])
        self.assertEqual(row['local_tts_calls'], 1)
        self.assertEqual(row['resource_reuse']['character_frames'],
                         {'references': 2, 'unique': 1, 'reuse_rate': .5})
        self.assertEqual(row['resource_reuse']['pngs']['unique'], 1)
        self.assertEqual(row['resource_reuse']['pngs']['references'], 3)
        image = row['stages']['character_images']
        self.assertEqual((image['retry_count'], image['image_request_count'], image['total_tokens']), (1, 1, 14))
        self.assertGreaterEqual(image['api_ms'], 0)
        self.assertEqual(row['stages']['character_review']['request_count'], 0)
        pipeline = measure_pipeline({'total_ms': 30, 'requests': []}, row)
        self.assertEqual(pipeline['total_tokens'], 14)
        self.assertEqual(pipeline['image_request_count'], 1)
        self.assertEqual(pipeline['stages']['script']['request_count'], 0)


class VisualTimingTests(unittest.TestCase):
    def test_estimate_includes_character_motion_and_extends_only_terminal_pose(self):
        phase = {'duration': 1, 'voiceover': 'Một.', 'annotations': [], 'actions': [],
                 'character_media': [{'assetId': 'A', 'kind': 'motion', 'start': 0, 'end': 2}]}
        script = {'phases': [phase]}
        planner.normalize_timing(script)
        self.assertEqual(phase['duration'], 2)
        self.assertEqual(phase['character_media'][0]['end'], 2)
        pose = {'assetId': 'A', 'kind': 'pose', 'start': 2, 'end': 3}
        phase.update(duration=3, voiceover=' '.join(['Thuyết minh'] * 20))
        phase['character_media'].append(pose)
        planner.normalize_timing(script)
        self.assertGreater(phase['duration'], 3)
        self.assertEqual(phase['character_media'][0]['end'], 2)
        self.assertEqual(pose['end'], phase['duration'])
        self.assertEqual(script['total_duration'], phase['duration'])

    def test_strict_kit_layers_require_a_pose_even_without_actions(self):
        from character_media import validate_cues
        script = {'assets': [{'id': 'A', 'animation_mode': 'kit_media'}],
                  'phases': [{'id': 1, 'duration': 2, 'actions': [], 'scene_design': {
                      'layers': [{'asset_ids': ['A']}]}}]}
        with self.assertRaisesRegex(ValueError, 'thiếu mô tả'):
            validate_cues(script, require_layers=True)
        script['phases'][0]['character_media'] = [{'assetId': 'A', 'kind': 'pose',
            'description': 'Đứng quay lưng về máy.', 'view': 'back', 'start': 0, 'end': 2}]
        self.assertIs(validate_cues(script, require_layers=True), script)
