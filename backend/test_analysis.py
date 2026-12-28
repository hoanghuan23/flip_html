"""Contract tests for the shared text-only analysis pipeline and web worker."""
import contextlib
import copy
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

import plant_kurzge as planner
from backend.output_paths import resolve_output
from backend.script_worker import run as run_worker
from backend.app import create_app
from backend.scripts import project_script
from backend.test_scripts import screenplay
from script_analysis import parse_detailed, speech_seconds, split_input


DETAIL = '''# Vệ tinh
## **Phase 1: Giới thiệu**
**Hoạt ảnh:** Vệ tinh chuyển động phía trên Trái Đất.
**Audio:** Độ cao 550 km.
Câu lặp lại.

### Cảnh 2 – So sánh
Mô tả: Trái Đất hiện ra và số liệu được gắn bên cạnh vệ tinh.
Lời đọc: Câu lặp lại.
Độ cao 550 km.
'''

DETAIL_ALIASES = (DETAIL.replace('Hoạt ảnh', 'Diễn biến')
                 .replace('**Audio:**', '**Audio - Thuyết minh:**')
                 .replace('Mô tả:', 'Hoạt ảnh / Diễn biến:').replace('Lời đọc:', 'Lời bình:'))

WEATHER = '''Kịch bản: Bản tin dự báo thời tiết ngày 23/12/2026
- Nhân vật: @xeko trong vai MC dự báo thời tiết.
- Bối cảnh: Trường quay truyền hình hiện đại, màn hình đồ họa lớn phía sau.
Cảnh 1 – Mở đầu bản tin (0–6 giây)
@xeko đứng bên phải màn hình lớn. Màn hình xuất hiện bản đồ Việt Nam cùng dòng chữ “DỰ BÁO THỜI TIẾT 23/12/2026”.

Lời thoại: Xin chào quý vị! Hãy cùng cập nhật tình hình thời tiết trên cả nước trong ngày hôm nay, 23 tháng 12.
Cảnh 2 – Thời tiết Hà Nội (6–18 giây)
@xeko đưa tay chỉ về phía màn hình. Bản đồ phóng to khu vực Hà Nội. Bảng thông tin lần lượt hiển thị:
- Nhiệt độ thấp nhất: 14–16°C.
- Nhiệt độ cao nhất: 17–19°C.
- Gió đông bắc cấp 2–3.
Lời thoại: Tại thủ đô Hà Nội, trời nhiều mây, có mưa ở một số nơi.
Cảnh 3 – Thời tiết miền Bắc (18–28 giây)
@xeko giữ tư thế chỉ tay về màn hình. Các mũi tên gió đông bắc chuyển động trên bản đồ.
Lời thoại: Một số khu vực núi cao có nhiệt độ xuống dưới 10 độ C.
Cảnh 4 – Thời tiết miền Trung và miền Nam (28–40 giây)
Bản đồ dịch chuyển từ miền Bắc xuống miền Trung và miền Nam. Biểu tượng mưa và mặt trời xuất hiện.
Lời thoại: Tại miền Trung, một số khu vực vẫn xuất hiện mưa rào.
Cảnh 5 – Cảnh báo không khí lạnh (40–50 giây)
Một khối không khí lạnh màu xanh lam di chuyển từ phía Bắc xuống Việt Nam.
Lời thoại: Khoảng ngày 25 tháng 12, miền Bắc dự kiến đón thêm một đợt không khí lạnh mạnh.
Cảnh 6 – Kết thúc (50–58 giây)
@xeko hạ tay, trở về tư thế đứng ban đầu và hướng mặt về phía khán giả.
Lời thoại: Quý vị hãy chú ý giữ ấm cơ thể. Xin chào và hẹn gặp lại!
'''

GENERAL = '''# Hướng dẫn phòng cháy chữa cháy và thoát hiểm an toàn tại chung cư
Video hướng dẫn kỹ năng phòng ngừa và xử lý khi có cháy tại chung cư.
## 1. Những nguyên nhân phổ biến gây cháy
Trong căn hộ chung cư, gia đình đang sinh hoạt. Video minh họa ổ cắm quá tải,
xuất hiện tia lửa và khói, cùng vật dễ cháy đặt gần bếp.
## 2. Cách xử lý khi phát hiện đám cháy nhỏ
Báo động và gọi 114. Chỉ dùng bình chữa cháy khi đám cháy còn nhỏ,
có lối thoát an toàn và người xử lý đã được hướng dẫn sử dụng thiết bị.
Nếu lửa lan rộng hoặc khói dày đặc, lập tức rời khu vực nguy hiểm.
## 3. Thông điệp kết thúc
Video kết thúc bằng hình ảnh cư dân tập trung an toàn bên ngoài chung cư.
Chủ động phòng cháy, bình tĩnh xử lý, thoát hiểm đúng cách.
'''

VISUAL = 'cảnh nhân vật @xeko chạy trong rừng từ trái sang phải, phía sau là một chú gấu đen đuổi theo'

DATA_STORY = '''Chỉ trong vòng 5 năm, một doanh nghiệp nhỏ đã tăng trưởng doanh thu gấp 8 lần. Hãy cùng nhìn lại hành trình tăng trưởng ấn tượng này.

Năm 2021, doanh thu của doanh nghiệp chỉ đạt 10 tỷ đồng. Năm 2022, con số này tăng lên 18 tỷ đồng. Đến năm 2023, doanh thu tiếp tục tăng mạnh, đạt 32 tỷ đồng.

Bước sang năm 2024, doanh nghiệp ghi nhận doanh thu 50 tỷ đồng. Và đến năm 2025, con số này chính thức chạm mốc 80 tỷ đồng, tương đương mức tăng trưởng 700% so với năm 2021.

Động lực tăng trưởng đến từ ba nguồn doanh thu chính. Kinh doanh trực tuyến chiếm 55%, hệ thống cửa hàng chiếm 30%, và các dịch vụ khác đóng góp 15%.

Không chỉ doanh thu tăng trưởng, tỷ suất lợi nhuận cũng được cải thiện đáng kể, từ 8% năm 2021 lên 24% năm 2025.

Nếu duy trì tốc độ tăng trưởng 30% mỗi năm, doanh thu dự kiến sẽ đạt 104 tỷ đồng vào năm 2026 và hơn 135 tỷ đồng vào năm 2027.

Từ 10 tỷ đến hơn 135 tỷ đồng, hành trình này cho thấy sức mạnh của tăng trưởng tích lũy và chiến lược kinh doanh dài hạn.'''


def classification(kind='topic', **extra):
    return json.dumps({'valid': True, 'reason': '', 'topic': 'Vệ tinh', 'input_type': kind,
                       'image_dependent': False, **extra}, ensure_ascii=False)


def generated(kind='topic', text=DETAIL):
    script = screenplay()
    sources = parse_detailed(text) if kind == 'detailed_script' else []
    base = script['phases'][0]
    script['phases'] = []
    for i, source in enumerate(sources or [{'name': 'Mưa đá', 'voiceover': 'Nước đóng băng trong mây.'}], 1):
        phase = copy.deepcopy(base)
        phase.update(id=i, name=source['name'] or f'Ý {i}', voiceover=source['voiceover'],
                     annotations=[{'text': 'Độ cao', 'target': 'CLOUD', 'action_index': 0,
                                   **({'cue': source['voiceover'].splitlines()[0]} if source['voiceover'] else {})}],
                     duration_status='estimated')
        script['phases'].append(phase)
    script['total_duration'] = sum(p['duration'] for p in script['phases'])
    script['warnings'] = ['Phase 2: kiểm tra lại số liệu.'] if sources else []
    if kind == 'general_script':
        script['title'] = 'Phòng cháy chữa cháy tại chung cư'
        script['assets'][0].update(name='Ổ cắm', description='Ổ cắm điện quá tải.')
        script['phases'][0].update(
            name='Nhận diện nguy cơ cháy', narration='Các nguy cơ cháy trong căn hộ.',
            description='Ổ cắm quá tải xuất hiện tia lửa và khói.',
            voiceover='Ổ cắm quá tải hoặc vật dễ cháy đặt gần bếp có thể gây hỏa hoạn. '
                      'Hãy chủ động phòng cháy, bình tĩnh xử lý và thoát hiểm đúng cách.',
            annotations=[],
        )
    return script


def research(status='sources_reported', **extra):
    return json.dumps({'sufficient': True, 'reason': '', 'summary': 'Nước đóng băng trong mây.',
                       'status': status, 'sources': ([{'title': 'Nguồn gốc', 'url': 'https://example.org/hail',
                                                     'claims': ['Nước đóng băng trong mây.']}] if status == 'sources_reported' else []),
                       **extra}, ensure_ascii=False)


class DetailedTests(unittest.TestCase):
    def test_production_footer_never_becomes_scene_speech(self):
        notes = 'Giữ nguyên trang phục mùa đông của @xeko. Camera cố định.'
        for heading in ('Yêu cầu dựng animation', '## Yêu cầu dựng animation',
                        '**Yêu cầu dựng hoạt ảnh:**', 'Yêu cầu âm thanh:'):
            with self.subTest(heading=heading):
                text = WEATHER + heading + '\n' + notes
                sources = parse_detailed(text)
                self.assertEqual(sources[-1]['voiceover'],
                                 'Quý vị hãy chú ý giữ ấm cơ thể. Xin chào và hẹn gặp lại!')
                self.assertNotIn(notes, sources[-1]['block'])
                raw = generated('detailed_script', text)
                raw['phases'][-1]['voiceover'] += '\n' + heading + '\n' + notes
                with patch.object(planner, 'request_text', side_effect=[
                        classification('detailed_script'), json.dumps(raw)]) as call:
                    result = planner.generate_script(text)
                self.assertEqual(result['phases'][-1]['voiceover'], sources[-1]['voiceover'])
                self.assertIn(notes, result['production_notes'])
                self.assertIn(notes, call.call_args.args[0])
                self.assertLess(result['phases'][-1]['duration'], 12)
        visual, speech = split_input('Mô tả: Xeko vẫy tay.\nLời thoại: Xin chào!\n'
                                     'Yêu cầu dựng animation\n' + notes)
        self.assertEqual(speech, 'Xin chào!')
        self.assertIn(notes, visual)

    def test_scene_local_production_heading_ends_speech_without_losing_visuals(self):
        source, = parse_detailed('## Cảnh 1 – Mở đầu\nXeko đứng.\nLời thoại: Xin chào!\n'
                                 '### Yêu cầu dựng animation\nCamera cố định.')
        self.assertEqual(source['voiceover'], 'Xin chào!')
        self.assertIn('Camera cố định.', source['animation'])

    def test_weather_script_accepts_unlabeled_visuals_and_preserves_dialogue(self):
        sources = parse_detailed(WEATHER)
        self.assertEqual(len(sources), 6)
        self.assertEqual(sources[0]['name'], 'Mở đầu bản tin (0–6 giây)')
        self.assertIn('@xeko đứng bên phải màn hình lớn.', sources[0]['animation'])
        self.assertIn('- Nhiệt độ thấp nhất: 14–16°C.', sources[1]['animation'])
        self.assertIn('- Gió đông bắc cấp 2–3.', sources[1]['animation'])
        speech = [line.removeprefix('Lời thoại: ') for line in WEATHER.splitlines()
                  if line.startswith('Lời thoại: ')]
        self.assertEqual([source['voiceover'] for source in sources], speech)
        self.assertTrue(all('Lời thoại:' not in source['animation'] for source in sources))
        raw = generated('detailed_script', WEATHER)
        for phase in raw['phases']:
            phase['voiceover'] = 'Lời đọc do AI viết lại.'
        with patch.object(planner, 'request_text', side_effect=[
                classification('general_script'), json.dumps(raw)]) as call:
            result = planner.generate_script(WEATHER)
        self.assertEqual(result['input_type'], 'detailed_script')
        self.assertEqual([phase['voiceover'] for phase in result['phases']], speech)
        self.assertEqual([phase['source'] for phase in result['phases']], sources)
        self.assertEqual(call.call_count, 2)
        self.assertIn('Không bắt buộc có tên mục riêng', call.call_args_list[0].args[0])

    def test_weather_worker_repairs_shot_metadata_and_missing_layers_without_retry(self):
        kit = {'id': 'a' * 32, 'name': 'xeko', 'description': 'MC thời tiết.'}
        draft = generated('detailed_script', WEATHER)
        draft['assets'][0]['render_mode'] = 'code'
        draft['assets'].append({'id': 'HOST', 'name': 'xeko', 'category': 'character',
                                'description': 'MC thời tiết.', 'render_mode': 'png',
                                'kit_id': kit['id'], 'animation_mode': 'kit_media'})
        draft['assets'].append({'id': 'CREDITS', 'name': 'Lời cảm ơn', 'category': 'ui',
                                'description': 'Dòng chữ cảm ơn khán giả.'})
        interaction = {'assetId': 'CLOUD', 'relation': 'independent', 'owner': 'scene', 'start': 0, 'end': 1}
        instruction = 'MC đứng bên cạnh màn hình.'
        for phase in draft['phases']:
            phase['scene_design'] = {
                'shot_id': 'studio',
                'camera': {'framing': 'medium', 'focal_length_mm': 35},
                'lighting': {'key': 'ánh sáng mềm'},
                'layout': {'HOST': 'bên phải màn hình'},
                'contacts': [{'actor': 'HOST', 'detail': 'hai chân chạm sàn'}],
                'layers': [{'asset_ids': ['CLOUD']}, {'asset_ids': ['HOST'], 'image_variant': 'presenter'}],
            }
            phase['character_media'] = [{
                'assetId': 'HOST', 'kind': 'pose', 'view': 'front', 'description': instruction,
                'start': 0, 'end': 7, 'continuity': {'start': 0, 'end': 1, 'instruction': instruction},
                'interactions': [interaction],
            }]
        closing = draft['phases'][-1]
        closing['character_media'][0]['continuity'].update(start='standing', end='standing')
        closing['scene_design']['layers'].pop()
        closing['actions'].append({'target': 'CREDITS', 'type': 'fade', 'from': {'opacity': 0},
                                   'to': {'opacity': 1}, 'start': 1, 'end': 2, 'easing': 'linear'})
        errors = planner.validate_generated(draft)
        self.assertTrue(any('character_media[0].continuity.start' in error for error in errors))
        self.assertTrue(all('errors.pydantic.dev' not in error for error in errors))

        with tempfile.TemporaryDirectory() as directory, patch.multiple(
                planner, API_URL='fixture', API_KEY='fixture', MODEL='fixture'):
            root = Path(directory)
            (root / 'input.txt').write_text(WEATHER, encoding='utf-8')
            (root / 'render_config.json').write_text('{"id":"character-cartoon"}', encoding='utf-8')
            with patch('character_media.mentions', return_value={'xeko': kit}), patch.object(
                    planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(draft)]) as call, \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                run_worker(root)
            self.assertEqual(json.loads(stdout.getvalue().splitlines()[-1]), {'status': 'succeeded'})
            result = json.loads((root / 'kich_ban.json').read_text(encoding='utf-8'))

        self.assertEqual(call.call_count, 2)
        self.assertIn('continuity.start and continuity.end are posture strings', call.call_args.args[0])
        self.assertEqual([phase['voiceover'] for phase in result['phases']],
                         [source['voiceover'] for source in parse_detailed(WEATHER)])
        first, *_, last = result['phases']
        cue, = first['character_media']
        self.assertEqual(cue['continuity'], {'start': 'unspecified', 'end': 'unspecified', 'instruction': instruction})
        self.assertEqual((cue['start'], cue['end'], cue['interactions']), (0, 7, [interaction]))
        self.assertEqual(last['character_media'][0]['continuity']['start'], 'standing')
        design = first['scene_design']
        self.assertEqual(design['camera'], {'framing': 'medium', 'focal_length_mm': '35'})
        self.assertEqual(json.loads(design['lighting']), {'key': 'ánh sáng mềm'})
        self.assertEqual(json.loads(design['layout']), {'HOST': 'bên phải màn hình'})
        self.assertEqual(json.loads(design['contacts'][0]), {'actor': 'HOST', 'detail': 'hai chân chạm sàn'})
        self.assertEqual(last['scene_design']['layers'], [*design['layers'], {
            'id': 'CREDITS', 'asset_ids': ['CREDITS'], 'render_mode': 'code', 'description': '',
        }])
        self.assertEqual(last['actions'][-1], closing['actions'][-1])

    def test_unlabeled_visual_only_and_natural_speech_headings(self):
        visual = 'Xeko chạy trong rừng, phía sau là một chú gấu đen.'
        source = parse_detailed(f'Cảnh 1 – Chạy trong rừng\n{visual}')[0]
        self.assertEqual(source['animation'], visual)
        self.assertEqual(source['voiceover'], '')
        for label in ('Lời thoại', 'Lời dẫn', 'Lời kể', 'Thoại', 'Narration', 'Dialogue', 'Voice-over'):
            with self.subTest(label=label):
                source = parse_detailed(f'Cảnh 1 – Chạy trong rừng\n{visual}\n**{label}:** Chạy thôi!')[0]
                self.assertEqual(source['animation'], visual)
                self.assertEqual(source['voiceover'], 'Chạy thôi!')

    def test_chart_percentages_in_visuals_do_not_split_scenes(self):
        for percentage in ('10%', '10 %', '10,5%', '10.5%'):
            with self.subTest(percentage=percentage):
                highlight = f'Phần {percentage} màu đỏ phát sáng nhẹ.'
                text = ('## Cảnh 2 – Tham số (10–23s)\n'
                        '**Hình ảnh:**\nBiểu đồ vành khuyên xuất hiện.\n'
                        f'**Dữ liệu biểu đồ:**\n- Tham số kích hoạt: {percentage}.\n'
                        f'{highlight}\n'
                        '**Lời thoại:** Mô hình chỉ kích hoạt một phần tham số.\n'
                        '## Phần 3. Quy mô dữ liệu (23–33s)\n'
                        '**Hình ảnh:** Bộ đếm token tăng dần.\n'
                        '**Lời thoại:** Mô hình được huấn luyện bằng dữ liệu tiếng Việt.')
                chart, data = parse_detailed(text, include_visual_evidence=True)
                self.assertIn(highlight, chart['explicit_visual'])
                self.assertIn(f'- Tham số kích hoạt: {percentage}.', chart['animation'])
                self.assertEqual(chart['voiceover'], 'Mô hình chỉ kích hoạt một phần tham số.')
                self.assertEqual(data['name'], 'Quy mô dữ liệu (23–33s)')
                self.assertEqual(data['animation'], 'Bộ đếm token tăng dần.')

    def test_structured_section_aliases_preserve_visuals_and_exact_speech(self):
        visual_text = 'Camera tiến gần vệ tinh.\nSau đó lùi ra để thấy Trái Đất.'
        speech = '“Bạn có biết Internet có thể truyền từ không gian?\nVệ tinh ở độ cao 550 km.”'
        for visual in ('Hoạt ảnh', 'Diễn biến', 'Mô tả', 'Hoạt ảnh / Diễn biến', 'Hình ảnh',
                       'Hình ảnh và chuyển động'):
            for voice in ('Audio', 'Thuyết minh', 'Lời thuyết minh', 'Lời đọc', 'Lời bình', 'Voiceover',
                          'Audio - Thuyết minh', 'Lời bình / Audio', 'Audio – Thuyết minh',
                          'Audio — Thuyết minh', 'Audio-Thuyết minh'):
                for pattern in ('{}:', '**{}:**', '### **{}**:', '- **{}:**'):
                    with self.subTest(visual=visual, voice=voice, pattern=pattern):
                        text = ('# Internet vệ tinh hoạt động thế nào?\n'
                                '## Phase 1 — Vệ tinh trong không gian\n'
                                + pattern.format(visual) + '\n' + visual_text + '\n\n'
                                + pattern.format(voice) + '\n' + speech)
                        sources = parse_detailed(text)
                        self.assertEqual(len(sources), 1)
                        self.assertEqual(sources[0]['name'], 'Vệ tinh trong không gian')
                        self.assertEqual(sources[0]['animation'], visual_text)
                        self.assertEqual(sources[0]['voiceover'], speech)

    def test_section_aliases_accept_case_spacing_and_fullwidth_colon(self):
        sources = parse_detailed('Phase 1: Vệ tinh\nDIỄN\t BIẾN： Camera tiến gần.\n'
                                 '**aUdIo  -  THUYẾT\tMINH:** Độ cao 550 km.')
        self.assertEqual(sources[0]['animation'], 'Camera tiến gần.')
        self.assertEqual(sources[0]['voiceover'], 'Độ cao 550 km.')

    def test_documentary_headings_keep_exact_speech_and_global_audio_notes(self):
        text = ('# Internet\n## Định hướng đồ họa tổng thể\nGiữ màu cyan.\n'
                '## PHASE 1 – Hành trình của dữ liệu\n**Thời gian: 00:00 – 00:15**\n\n'
                '**Lời thuyết minh:**\n\nDữ liệu vượt qua đại dương.\n\n'
                '**Hình ảnh và chuyển động:**\n\nCamera bám theo xung ánh sáng.\n\n'
                '## PHASE 2 – Kết nối\n'
                '**Hình ảnh và chuyển động:**\n\nToàn cảnh Trái Đất.\n\n'
                '**Lời thuyết minh:**\n\nMạng lưới bao quanh hành tinh.\n\n'
                '## Yêu cầu âm thanh\nNhạc nền điện ảnh.\n')
        raw = generated('detailed_script', text)
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]) as call:
            script = planner.generate_script(text)
        first, last = script['phases']
        self.assertIn('Camera bám theo xung ánh sáng.', first['source']['animation'])
        self.assertEqual(first['voiceover'], 'Dữ liệu vượt qua đại dương.')
        self.assertEqual(last['voiceover'], 'Mạng lưới bao quanh hành tinh.')
        self.assertEqual(last['source']['animation'], 'Toàn cảnh Trái Đất.')
        self.assertNotIn('Yêu cầu âm thanh', last['source']['block'])
        self.assertIn('Nhạc nền điện ảnh.', call.call_args.args[0])

    def test_aliases_keep_phase_boundaries_and_source_audio_during_generation(self):
        text = DETAIL_ALIASES
        sources = parse_detailed(text)
        raw = generated('detailed_script', text)
        for phase in raw['phases']:
            phase.pop('voiceover')  # Source text, rather than the model, supplies speech.
        with patch.object(planner, 'request_text', side_effect=[
                classification('general_script'), json.dumps(raw)]) as call:
            script = planner.generate_script(text)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(script['input_type'], 'detailed_script')
        self.assertEqual([p['name'] for p in script['phases']], [s['name'] for s in sources])
        for phase, source in zip(script['phases'], sources):
            self.assertEqual(phase['voiceover'], source['voiceover'])
            self.assertEqual(phase['source'], source)
        prompt = call.call_args.args[0]
        self.assertIn('BÁM SÁT KỊCH BẢN CHI TIẾT', prompt)
        self.assertNotIn('KỊCH BẢN TỔNG QUÁT (CASE 1)', prompt)

    def test_section_words_in_prose_do_not_define_detailed_phases(self):
        self.assertEqual(parse_detailed('Video có hoạt ảnh, diễn biến và lời bình về vệ tinh.'), [])
        self.assertEqual(parse_detailed('## 1. Vệ tinh\nDiễn biến: Vệ tinh chuyển động.\n'
                                        'Audio - Thuyết minh: Độ cao 550 km.'), [])

    def test_markdown_aliases_and_source_audio_keep_internal_whitespace(self):
        source = parse_detailed(DETAIL)
        self.assertEqual([s['name'] for s in source], ['Giới thiệu', 'So sánh'])
        self.assertEqual(source[0]['voiceover'], 'Độ cao 550 km.\nCâu lặp lại.')
        self.assertEqual(source[1]['voiceover'], 'Câu lặp lại.\nĐộ cao 550 km.')
        for heading, visual, voice in [('Phần 7: Tên', 'Mô tả', 'Thuyết minh'),
                                       ('**Cảnh 2 – Tên**', 'Hoạt ảnh', 'Audio'),
                                       ('### **Phase 1**: Tên', '- **Hoạt ảnh**', '- **Audio**')]:
            phase = parse_detailed(f'{heading}\n{visual}: A\n{voice}: B')[0]
            self.assertEqual(phase['voiceover'], 'B')
            self.assertEqual(phase['name'], 'Tên')

    def test_hybrid_empty_and_ambiguous_sections_rejected_before_generation(self):
        for text in ['Cảnh 1: A\nAudio: X',
                     'Cảnh 1: A\n**Hình ảnh:**\n**Lời thoại:** X',
                     'Phase 1: A\nMô tả: X\nAudio: Y\nThuyết minh: Z',
                     'Phase 1: A\nDiễn biến: X\nAudio - Thuyết minh: Y\nLời bình: Z',
                     'Phase 1: A\nHoạt ảnh: X\nDiễn biến: Y\nLời bình: Z']:
            with self.subTest(text=text), patch.object(planner, 'request_text') as call:
                with self.assertRaises(planner.InputRejectedError):
                    planner.generate_script(text)
                call.assert_not_called()

    def test_freeform_scene_content_is_checked_by_ai(self):
        text = 'Phase 1: A\nHoạt ảnh - Audio: X'
        rejected = json.dumps({'valid': False, 'reason': 'Chưa rõ nội dung cảnh.', 'topic': ''})
        with patch.object(planner, 'request_text', return_value=rejected) as call:
            with self.assertRaisesRegex(planner.InputRejectedError, 'Chưa rõ nội dung cảnh'):
                planner.generate_script(text)
            call.assert_called_once()

    def test_missing_and_empty_audio_generate_voice_and_keep_scene_boundaries(self):
        for ending in ('', '\nAudio:', '\nLời bình:'):
            text = f'Cảnh 1: Chạy trong rừng\nHoạt ảnh: {VISUAL}{ending}'
            with self.subTest(ending=ending):
                source = parse_detailed(text)[0]
                self.assertEqual(source['voiceover'], '')
                raw = generated('detailed_script', text)
                correct = copy.deepcopy(raw)
                correct['phases'][0]['voiceover'] = 'Xeko chạy trong rừng khi một chú gấu đen đuổi theo.'
                with patch.object(planner, 'request_text', side_effect=[
                        classification('detailed_script'), json.dumps(raw), json.dumps(correct)]) as call:
                    result = planner.generate_script(text)
                self.assertEqual(result['phases'][0]['voiceover'], correct['phases'][0]['voiceover'])
                self.assertEqual(result['phases'][0]['source']['voiceover'], correct['phases'][0]['voiceover'])
                self.assertEqual(result['phases'][0]['source']['animation'], VISUAL)
                self.assertEqual(planner.validate_generated(result), [])
                self.assertIn('cần voiceover có nội dung', call.call_args.args[0])

    def test_mixed_scenes_generate_missing_voice_and_preserve_source_speech(self):
        text = (f'Cảnh 1: Chạy trong rừng\nHoạt ảnh: {VISUAL}\n'
                'Cảnh 2: Thoát khỏi gấu\nHoạt ảnh: Xeko nấp sau cây.\nAudio: Xeko đã an toàn.')
        raw = generated('detailed_script', text)
        raw['phases'][0]['voiceover'] = 'Xeko đang chạy trong rừng.'
        raw['phases'][0]['audio'] = {'src': 'unrequested.wav'}
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]):
            result = planner.generate_script(text)
        self.assertEqual([p['voiceover'] for p in result['phases']], ['Xeko đang chạy trong rừng.', 'Xeko đã an toàn.'])
        self.assertNotIn('audio', result['phases'][0])
        self.assertEqual(planner.validate_generated(result), [])

    def test_phase_count_title_audio_and_repeated_sentences_survive_repairs(self):
        correct = generated('detailed_script')
        variants = []
        changed = copy.deepcopy(correct); changed['phases'].reverse(); variants.append(('order', changed, 3))
        changed = copy.deepcopy(correct); changed['phases'].pop(); variants.append(('count', changed, 3))
        changed = copy.deepcopy(correct); changed['phases'][0]['name'] = 'Đổi tên'; variants.append(('name', changed, 2))
        for defect, broken, calls in variants:
            with self.subTest(defect=defect), patch.object(planner, 'request_text', side_effect=[
                    classification('legacy'), json.dumps(broken), json.dumps(correct)]) as call:
                result = planner.generate_script(DETAIL)
                self.assertEqual(result['input_type'], 'detailed_script')
                for phase, source in zip(result['phases'], parse_detailed(DETAIL)):
                    self.assertEqual(phase['voiceover'], source['voiceover'])
                    self.assertEqual(phase['source'], source)
                # Exact source names are already restored by Python when order/IDs agree.
                self.assertEqual(call.call_count, calls)

    def test_source_audio_is_restored_without_requiring_an_exact_model_copy(self):
        for speech in ['Độ cao 550 km! Câu lặp lại…', 'Độ cao 600 km.', '', None]:
            raw = generated('detailed_script')
            if speech is None:
                del raw['phases'][0]['voiceover']
            else:
                raw['phases'][0]['voiceover'] = speech
            with self.subTest(speech=speech), patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(raw)]) as call:
                result = planner.generate_script(DETAIL)
                self.assertEqual(call.call_count, 2)
                for phase, source in zip(result['phases'], parse_detailed(DETAIL)):
                    self.assertEqual(phase['voiceover'], source['voiceover'])
                    self.assertEqual(phase['source'], source)
                self.assertEqual(planner.validate_generated(result), [])

    def test_long_phase_is_rejected_without_splitting(self):
        text = 'Phase 1: Dài\nHoạt ảnh: A\nAudio: ' + 'chữ ' * 500
        with patch.object(planner, 'request_text') as call, self.assertRaisesRegex(planner.InputRejectedError, 'Phase 1'):
            planner.generate_script(text)
        call.assert_not_called()

    def test_audio_over_1000_characters_can_stay_in_one_phase(self):
        text = 'Phase 1: A\nHoạt ảnh: Mây chuyển động.\nAudio: ' + 'abcdefghij ' * 100
        with patch.object(planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(generated('detailed_script', text))]):
            script = planner.generate_script(text)
        self.assertEqual(len(script['phases']), 1)
        self.assertGreater(len(script['phases'][0]['voiceover']), 1000)


class VisualScriptTests(unittest.TestCase):
    def test_action_description_generates_voiceover_and_invokes_tts(self):
        from backend.narration import prepare_narration, probe_audio
        from unittest.mock import Mock
        import wave
        raw = generated('visual_script')
        raw['phases'][0]['voiceover'] = 'Xeko đang chạy trong rừng, phía sau là chú gấu đen.'
        raw['phases'][0]['audio'] = {'src': 'unrequested.wav'}
        raw['phases'][0]['sound'] = 'Tiếng bước chân'
        raw['phases'][0]['actions'][0]['cue'] = raw['phases'][0]['voiceover']
        broken = copy.deepcopy(raw)
        broken['phases'][0]['voiceover'] = '  '
        with patch.object(planner, 'request_text', side_effect=[
                classification('visual_script'), json.dumps(broken), json.dumps(raw)]) as call, \
                patch.object(planner, 'research_topic') as research:
            result = planner.generate_script(VISUAL)
        prompt = call.call_args.args[0]
        self.assertIn('AI tự sáng tạo lời đọc', prompt)
        self.assertIn('Video có giọng thuyết minh voiceover.', prompt)
        self.assertIn('cần voiceover có nội dung', prompt)
        research.assert_not_called()
        self.assertEqual(result['input_type'], 'visual_script')
        phase = result['phases'][0]
        self.assertEqual(phase['voiceover'], raw['phases'][0]['voiceover'])
        self.assertEqual(phase['sound'], '')
        self.assertNotIn('audio', phase)
        self.assertEqual(phase['actions'][0]['cue'], phase['voiceover'])
        self.assertEqual(phase['duration'], raw['phases'][0]['duration'])
        self.assertEqual(planner.validate_generated(result), [])
        self.assertEqual(project_script(result)['scenes'][0]['voiceover'], phase['voiceover'])
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'output'
            tts = Mock()
            def save(_audio, path):
                with wave.open(path, 'wb') as wav:
                    wav.setparams((1, 2, 1000, 0, 'NONE', 'not compressed'))
                    wav.writeframes(b'\x01\x00' * 2000)
            tts.save.side_effect = save
            with patch('backend.narration.version', return_value='3.8.5'), \
                    patch('backend.narration.get_tts', return_value=tts):
                prepare_narration(result, output, Path(temporary) / 'cache')
            self.assertEqual(tts.infer.call_args.kwargs['text'], phase['voiceover'])
            self.assertEqual(probe_audio(output / phase['audio']['src']), 2)
        self.assertEqual(result['total_duration'], phase['duration'])


class GeneralScriptTests(unittest.TestCase):
    def test_anonymous_revenue_story_preserves_data_without_requiring_research(self):
        from render_style import script_planning_rules
        raw = screenplay()
        raw['title'] = 'Hành trình tăng trưởng doanh thu'
        raw['assets'] = [{'id': 'CHART', 'category': 'ui', 'name': 'Biểu đồ doanh thu',
                          'description': 'Biểu đồ dựng bằng code từ dữ liệu người dùng.'}]
        base = raw['phases'][0]
        raw['phases'] = []
        for index, paragraph in enumerate(DATA_STORY.split('\n\n'), 1):
            phase = copy.deepcopy(base)
            phase.update(id=index, name=f'Dữ liệu {index}', voiceover=paragraph,
                         narration='Trình bày số liệu của doanh nghiệp không nêu tên.',
                         description='Biểu đồ thể hiện số liệu và đơn vị trong lời đọc.',
                         annotations=[], duration_status='estimated')
            phase['actions'][0]['target'] = 'CHART'
            raw['phases'].append(phase)
        raw['total_duration'] = sum(phase['duration'] for phase in raw['phases'])
        with patch.object(planner, 'request_text', side_effect=[
                classification('general_script', topic='Tăng trưởng doanh thu'), json.dumps(raw)]), \
                patch.object(planner, 'research_topic', side_effect=AssertionError('Use supplied data')):
            result = planner.generate_script(DATA_STORY, prompt_suffix=script_planning_rules('data-visualization'))
        self.assertEqual(result['input_type'], 'general_script')
        self.assertEqual(result['research'], {'status': 'not_required', 'sources': []})
        self.assertEqual('\n\n'.join(phase['voiceover'] for phase in result['phases']), DATA_STORY)
        self.assertEqual(planner.validate_generated(result), [])

    def test_general_script_writes_speech_without_research_or_locked_phases(self):
        self.assertEqual(parse_detailed(GENERAL), [])
        stages = []
        raw = generated('general_script')
        with patch.object(planner, 'request_text', side_effect=[
                classification('general_script'), json.dumps(raw)]) as call:
            script = planner.generate_script(GENERAL, on_stage=stages.append)
        self.assertEqual(call.call_count, 2)
        prompt = call.call_args.args[0]
        self.assertIn('KỊCH BẢN TỔNG QUÁT (CASE 1)', prompt)
        self.assertIn('Video có giọng thuyết minh voiceover.', prompt)
        self.assertIn('"voiceover": "Lời đọc tiếng Việt của cảnh"', prompt)
        self.assertNotIn('Video không có giọng đọc hoặc âm thanh.', prompt)
        self.assertIn(GENERAL, prompt)
        self.assertNotIn('researching', stages)
        self.assertIn('normalizing', stages)
        self.assertEqual(script['input_type'], 'general_script')
        self.assertEqual(script['research'], {'status': 'not_required', 'sources': []})
        phase = script['phases'][0]
        self.assertEqual(phase['voiceover'], raw['phases'][0]['voiceover'])
        self.assertNotEqual(phase['voiceover'], phase['narration'])
        self.assertGreaterEqual(phase['duration'], speech_seconds(phase['voiceover']))
        self.assertGreater(phase['duration'], raw['phases'][0]['duration'])
        self.assertEqual(script['total_duration'], phase['duration'])
        self.assertEqual(planner.validate_generated(script), [])

    def test_old_prose_classification_still_generates_voice(self):
        with patch.object(planner, 'request_text', side_effect=[
                classification('legacy'), json.dumps(generated('general_script'))]) as call:
            script = planner.generate_script(GENERAL)
        self.assertEqual(script['input_type'], 'general_script')
        self.assertTrue(script['phases'][0]['voiceover'])
        self.assertIn('KỊCH BẢN TỔNG QUÁT (CASE 1)', call.call_args.args[0])

    def test_missing_empty_or_invalid_voice_is_repaired_before_saving(self):
        correct = generated('general_script')
        for voice in (None, '', '   ', 42):
            broken = copy.deepcopy(correct)
            if voice is None:
                broken['phases'][0].pop('voiceover')
            else:
                broken['phases'][0]['voiceover'] = voice
            with self.subTest(voice=voice), patch.object(planner, 'request_text', side_effect=[
                    classification('general_script'), json.dumps(broken), json.dumps(correct)]) as call:
                script = planner.generate_script(GENERAL)
            self.assertEqual(call.call_count, 3)
            self.assertIn('cần voiceover có nội dung', call.call_args.args[0])
            self.assertEqual(script['phases'][0]['voiceover'], correct['phases'][0]['voiceover'])

    def test_worker_never_publishes_general_script_without_voice(self):
        broken = generated('general_script')
        del broken['phases'][0]['voiceover']
        with tempfile.TemporaryDirectory() as temporary, patch.multiple(
                planner, API_URL='test', API_KEY='test', MODEL='test'):
            directory = Path(temporary)
            (directory / 'input.txt').write_text(GENERAL, encoding='utf-8')
            with patch.object(planner, 'request_text', side_effect=[
                    classification('general_script'), *([json.dumps(broken)] * 3)]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                run_worker(directory)
            self.assertFalse((directory / 'kich_ban.json').exists())
            event = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(event['status'], 'failed')
            self.assertIn('voiceover', event['error'])

    def test_explicit_source_voice_is_preserved_even_if_classified_general(self):
        raw = generated('general_script')
        raw['phases'][0]['voiceover'] = 'Lời đọc gốc.'
        for label in ('Thuyết minh', 'Audio', 'Lời đọc'):
            with self.subTest(label=label), patch.object(planner, 'request_text', side_effect=[
                    classification('general_script'), json.dumps(raw)]) as call:
                script = planner.generate_script(f'Mô tả: Cảnh căn hộ.\n{label}: Lời đọc gốc.')
            self.assertEqual(script['input_type'], 'legacy')
            self.assertEqual(script['voiceoverText'], 'Lời đọc gốc.')
            self.assertEqual(script['phases'][0]['voiceover'], 'Lời đọc gốc.')
            self.assertNotIn('KỊCH BẢN TỔNG QUÁT (CASE 1)', call.call_args.args[0])

    def test_empty_audio_section_gets_ai_written_speech(self):
        raw = generated('general_script')
        with patch.object(planner, 'request_text', side_effect=[
                classification('legacy'), json.dumps(raw)]):
            script = planner.generate_script('Mô tả: Cảnh căn hộ.\nAudio:')
        self.assertEqual(script['phases'][0]['voiceover'], raw['phases'][0]['voiceover'])


class TopicTests(unittest.TestCase):
    def test_source_backed_topic_retries_gis_rejection_as_illustrative_draft(self):
        brief = ("Tạo video bản đồ về vùng phát thải thấp tại Hà Nội, dùng nguồn chính thức và giữ các mốc "
                 "chính sách, phương tiện, khu vực Hoàn Kiếm và Cửa Nam. Không tự suy diễn dữ liệu. "
                 "Nguồn: https://vnexpress.net/ha-noi-han-che-xe-xang-trong-vung-phat-thai-thap-ra-sao-5159506.html")
        rejected = json.dumps({'rejection_reason': 'Chưa có hình học GIS chính thức để dựng ranh giới.'}, ensure_ascii=False)
        with patch.object(planner, 'request_text', side_effect=[
                classification('topic'), research(), rejected, json.dumps(generated())]) as call:
            script = planner.generate_script(brief)
        self.assertEqual(script['input_type'], 'topic')
        self.assertEqual(call.call_count, 4)
        self.assertIn('Không từ chối chỉ vì thiếu hình học GIS', call.call_args_list[3].args[0])

    def test_source_backed_brief_builds_unverified_draft_when_facts_are_incomplete(self):
        brief = ("Tạo video đồ họa bản đồ 2D về Hà Nội hạn chế xe xăng trong vùng phát thải thấp. "
                 "Minh họa các giai đoạn tại Hoàn Kiếm và Cửa Nam, mốc thời gian, phương tiện bị hạn chế "
                 "và lộ trình Vành đai 1. Dùng dữ liệu chính thức, không tự suy diễn ranh giới hoặc số liệu. "
                 "Nguồn nội dung tham khảo: https://vnexpress.net/ha-noi-han-che-xe-xang-trong-vung-phat-thai-thap-ra-sao-5159506.html")
        rejected = json.dumps({'valid': False,
                               'reason': 'Thiếu dữ liệu chính thức cụ thể cho từng giai đoạn.',
                               'topic': 'Hà Nội hạn chế xe xăng',
                               'image_dependent': False}, ensure_ascii=False)
        with patch.object(planner, 'request_text', side_effect=[
                rejected, research(sufficient=False, reason='Chưa xác nhận được ranh giới chính thức.'),
                json.dumps(generated())]) as call:
            script = planner.generate_script(brief)
        self.assertEqual(script['input_type'], 'topic')
        self.assertEqual(script['research']['status'], 'unverified')
        self.assertTrue(any('chưa được kiểm chứng' in warning for warning in script['warnings']))
        self.assertEqual(call.call_count, 3)
        self.assertIn('vẫn tạo bản nháp', call.call_args_list[2].args[0])

    def test_research_is_separate_and_sources_are_not_independent_verification(self):
        stages = []
        with patch.object(planner, 'request_text', side_effect=[classification(), research(), json.dumps(generated())]) as call:
            script = planner.generate_script('Mưa đá hình thành như thế nào?', on_stage=stages.append)
        self.assertEqual(script['research']['status'], 'sources_reported')
        self.assertEqual(script['input_type'], 'topic')
        self.assertIn('researching', stages)
        self.assertIn('normalizing', stages)
        self.assertIn('Nghiên cứu chủ đề', call.call_args_list[1].args[0])
        self.assertIn('https://example.org/hail', call.call_args_list[2].args[0])
        self.assertEqual(project_script(script)['research'], script['research'])

    def test_unavailable_search_produces_explicit_unverified_draft(self):
        for unavailable in [research('unverified'), URLError('offline')]:
            with self.subTest(unavailable=unavailable), patch.object(planner, 'request_text', side_effect=[classification(), unavailable, json.dumps(generated())]):
                script = planner.generate_script('Mưa đá hình thành như thế nào?')
            self.assertEqual(script['research']['sources'], [])
            self.assertEqual(script['research']['status'], 'unverified')
            self.assertTrue(any('chưa được kiểm chứng' in w for w in script['warnings']))

    def test_insufficient_research_or_image_dependent_input_rejected(self):
        with patch.object(planner, 'request_text', side_effect=[classification(), research(sufficient=False, reason='Thiếu sự kiện cụ thể.')]) as call:
            with self.assertRaisesRegex(planner.InputRejectedError, 'sự kiện'):
                planner.generate_script('Chủ đề chưa rõ')
            self.assertEqual(call.call_count, 2)
        with patch.object(planner, 'request_text', return_value=classification(image_dependent=True)) as call:
            with self.assertRaisesRegex(planner.InputRejectedError, 'mô tả bằng văn bản'):
                planner.generate_script('Làm theo ảnh này')
            call.assert_called_once()

    def test_unsafe_or_inconsistent_research_sources_are_rejected(self):
        for sources in [[{'title': 'X', 'url': 'javascript:alert(1)', 'claims': ['X']}], []]:
            with patch.object(planner, 'request_text', side_effect=[classification(), research(sources=sources)]):
                with self.assertRaises(ValueError):
                    planner.generate_script('Mưa đá')


class NormalizationTests(unittest.TestCase):
    def test_map_layers_resolve_asset_references_before_completing_actions(self):
        draft = generated('visual_script')
        phase = draft['phases'][0]
        targets = ['MAP_ZONE_1', 'MAP_ZONE_2', 'DATE_2026', 'CAR_FOSSIL', 'MOTORBIKE_RIDEHAIL']
        draft['assets'][0]['render_mode'] = 'code'
        for aid in targets:
            draft['assets'].append({'id': aid, 'category': 'object', 'name': aid,
                                    'description': 'Biểu tượng trên bản đồ.', 'render_mode': 'code'})
            phase['actions'].append({**phase['actions'][0], 'target': aid})
        phase['scene_design'] = {'layers': [
            'CLOUD', {'asset_id': 'CLOUD'},
            {'id': 'zone', 'asset_id': 'MAP_ZONE_1', 'description': 'Vùng đầu tiên'},
            {'id': 'zone', 'asset_ids': 'MAP_ZONE_2'}, {'id': 'DATE_2026'},
            {'asset_ids': ['CAR_FOSSIL', 'MOTORBIKE_RIDEHAIL'], 'description': 'Đi dọc tuyến đường'},
        ]}
        with patch.object(planner, 'request_text', side_effect=[
                classification('visual_script'), json.dumps(draft)]) as ask:
            script = planner.generate_script(VISUAL)
        self.assertEqual(ask.call_count, 2)
        layers = script['phases'][0]['scene_design']['layers']
        self.assertEqual([layer['asset_ids'] for layer in layers], [[aid] for aid in ['CLOUD', *targets]])
        self.assertEqual(len({layer['id'] for layer in layers}), len(layers))
        self.assertTrue(all(layer['render_mode'] == 'code' for layer in layers))
        self.assertEqual(layers[1]['description'], 'Vùng đầu tiên')
        self.assertEqual(layers[-1]['description'], 'Đi dọc tuyến đường')

    def test_unknown_layer_asset_still_requires_repair(self):
        draft = generated('visual_script')
        draft['phases'][0]['scene_design'] = {'layers': [{'asset_id': 'UNDECLARED'}]}
        with patch.object(planner, 'request_text', side_effect=[
                classification('visual_script'), json.dumps(draft), json.dumps(generated('visual_script'))]) as ask:
            planner.generate_script(VISUAL)
        self.assertEqual(ask.call_count, 3)
        self.assertIn('UNDECLARED', ask.call_args.args[0])

    def test_conflicting_layer_descriptions_still_require_repair(self):
        draft = generated('visual_script')
        draft['phases'][0]['scene_design'] = {'layers': [
            {'asset_id': 'CLOUD', 'description': 'Ở trái'}, {'asset_id': 'CLOUD', 'description': 'Ở phải'}]}
        with patch.object(planner, 'request_text', side_effect=[
                classification('visual_script'), json.dumps(draft), json.dumps(generated('visual_script'))]) as ask:
            planner.generate_script(VISUAL)
        self.assertIn('mỗi asset chỉ được xuất hiện một lần', ask.call_args.args[0])

    def test_detailed_labels_are_restored_in_their_source_phase_without_retries(self):
        text = '''Phase 1: Giới thiệu
Hoạt ảnh: Mây chuyển động.
Audio: Quan sát những đám mây.

Phase 2: Kết quả
Hoạt ảnh: Mây tiếp tục chuyển động.

Dòng chữ “Thích nghi với môi trường” xuất hiện phía trên khung hình,
phóng to nhẹ rồi giữ yên.

Nhãn "Giữ nước" xuất hiện bên cạnh giọt nước.
Audio: Nước được giữ lại.
'''
        raw = generated('detailed_script', text)
        # Finding a label elsewhere must not satisfy the source phase's requirement.
        raw['phases'][0]['description'] += ' Dòng chữ “Thích nghi với môi trường”.'
        raw['phases'][1]['annotations'][0]['text'] = 'Giữ nước'
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]) as call:
            result = planner.generate_script(text)
        self.assertEqual(call.call_count, 2)
        first, second = result['phases']
        self.assertEqual(first['description'], raw['phases'][0]['description'])
        self.assertTrue(second['description'].startswith(raw['phases'][1]['description']))
        self.assertIn('Dòng chữ “Thích nghi với môi trường” xuất hiện phía trên khung hình,\n'
                      'phóng to nhẹ rồi giữ yên.', second['description'])
        self.assertIn('Nhãn "Giữ nước" xuất hiện bên cạnh giọt nước.', second['description'])
        self.assertNotIn('Giữ nước', first['description'])
        for phase, original, source in zip(result['phases'], raw['phases'], parse_detailed(text)):
            self.assertEqual(phase['voiceover'], source['voiceover'])
            self.assertEqual(phase['actions'], original['actions'])
            self.assertEqual(phase['annotations'], original['annotations'])
        self.assertEqual(planner.validate_generated(result), [])

    def test_existing_source_label_description_is_not_duplicated(self):
        text = 'Phase 1: Kết quả\nHoạt ảnh: Dòng chữ “Giữ nước” xuất hiện.\nAudio: Nước được giữ lại.'
        raw = generated('detailed_script', text)
        raw['phases'][0]['description'] = 'Dòng chữ “Giữ nước” xuất hiện phía trên mây.'
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]) as call:
            result = planner.generate_script(text)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result['phases'][0]['description'], raw['phases'][0]['description'])

    def test_quoted_labels_in_source_audio_are_not_display_instructions(self):
        text = ('Phase 1: Lời giải thích\nHoạt ảnh: Mây chuyển động.\n'
                'Audio: Đừng nhầm nhãn “Giữ nước” với một cơ chế khác.')
        raw = generated('detailed_script', text)
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]) as call:
            result = planner.generate_script(text)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result['phases'][0]['description'], raw['phases'][0]['description'])
        self.assertEqual(result['phases'][0]['voiceover'], parse_detailed(text)[0]['voiceover'])

    def test_source_labels_do_not_mask_an_invalid_description(self):
        text = 'Phase 1: Kết quả\nHoạt ảnh: Dòng chữ “Giữ nước” xuất hiện.\nAudio: Nước được giữ lại.'
        correct = generated('detailed_script', text)
        for value in (None, '', '   ', 42):
            broken = copy.deepcopy(correct)
            broken['phases'][0]['description'] = value
            with self.subTest(value=value), patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(broken), json.dumps(correct)]) as call:
                result = planner.generate_script(text)
            self.assertEqual(call.call_count, 3)
            self.assertIn('thiếu description', call.call_args.args[0])
            self.assertIn('Giữ nước', result['phases'][0]['description'])

    def test_duration_status_is_set_before_validation_without_ai_repairs(self):
        detailed = '\n\n'.join(
            f'Phase {i}: Ý {i}\nHoạt ảnh: Mây chuyển động.\nAudio: Lời đọc cho cảnh {i}.'
            for i in range(1, 6))
        for kind in ('topic', 'detailed_script'):
            for status in (None, 'final', 'Estimated', '', 42):
                raw = generated(kind, detailed)
                for phase in raw['phases']:
                    if status is None:
                        phase.pop('duration_status')
                    else:
                        phase['duration_status'] = status
                replies = [classification(kind)]
                if kind == 'topic':
                    replies.append(research())
                replies.append(json.dumps(raw))
                content = detailed if kind == 'detailed_script' else 'Mưa đá hình thành như thế nào?'
                with self.subTest(kind=kind, status=status), patch.object(
                        planner, 'request_text', side_effect=replies) as call:
                    result = planner.generate_script(content)
                    self.assertEqual(call.call_count, len(replies))
                    self.assertEqual(len(result['phases']), len(raw['phases']))
                    self.assertTrue(all(p['duration_status'] == 'estimated' for p in result['phases']))
                    self.assertTrue(all(p['duration_status'] == 'estimated'
                                        for p in project_script(result)['scenes']))
                    self.assertEqual(planner.validate_generated(result), [])

    def test_invalid_annotation_mapping_is_repaired(self):
        for delta in [{'target': 'missing'}, {'text': ''}]:
            correct = generated('detailed_script')
            broken = copy.deepcopy(correct)
            broken['phases'][0]['annotations'][0].update(delta)
            reply = (correct if 'target' in delta else {
                'patches': [{'phase_id': 1, 'field': 'annotations', 'index': 0,
                             'value': correct['phases'][0]['annotations'][0]['text']}],
            })
            with patch.object(planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(broken), json.dumps(reply)]) as call:
                result = planner.generate_script(DETAIL)
                self.assertEqual(call.call_count, 3)
                self.assertEqual(planner.validate_generated(result), [])

    def test_invalid_optional_action_links_do_not_block_generation(self):
        for index in [1, 8, 99, -1, True, False, '0', 0.0, {}, []]:
            raw = generated('detailed_script')
            phase = raw['phases'][0]
            phase['annotations'][0]['action_index'] = index
            actions = copy.deepcopy(phase['actions'])
            note = {k: v for k, v in phase['annotations'][0].items() if k != 'action_index'}
            with self.subTest(index=index):
                self.assertTrue(any('action_index' in e for e in planner.validate_generated(raw)))
                with patch.object(planner, 'request_text', side_effect=[
                        classification('detailed_script'), json.dumps(raw)]) as call:
                    result = planner.generate_script(DETAIL, extra_validate=planner.validate_generated)
                self.assertEqual(call.call_count, 2)
                self.assertEqual(result['phases'][0]['annotations'], [note])
                self.assertEqual(result['phases'][0]['actions'], actions)
                self.assertEqual(result['phases'][0]['voiceover'], parse_detailed(DETAIL)[0]['voiceover'])
                self.assertEqual(result['phases'][1]['annotations'], raw['phases'][1]['annotations'])
                self.assertEqual(project_script(result)['scenes'][0]['annotations'], [note])
                self.assertEqual(planner.validate_generated(result), [])

    def test_valid_and_absent_optional_action_links_are_preserved(self):
        raw = generated('detailed_script')
        phase = raw['phases'][0]
        phase['actions'].append(copy.deepcopy(phase['actions'][0]))
        for index in [0, len(phase['actions']) - 1, None, 'absent']:
            if index == 'absent':
                phase['annotations'][0].pop('action_index')
            else:
                phase['annotations'][0]['action_index'] = index
            with self.subTest(index=index), patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(raw)]) as call:
                result = planner.generate_script(DETAIL)
                self.assertEqual(call.call_count, 2)
                self.assertEqual(result['phases'][0]['annotations'], phase['annotations'])
                self.assertEqual(result['phases'][0]['actions'], phase['actions'])

    def test_unmatched_optional_cues_do_not_block_generation(self):
        for cue in ['không có', 'Độ cao 550 km!', '', None, 42]:
            raw = generated('detailed_script')
            phase = raw['phases'][0]
            phase['annotations'][0]['cue'] = cue
            phase['actions'][0]['cue'] = cue
            action = copy.deepcopy(phase['actions'][0])
            with self.subTest(cue=cue), patch.object(planner, 'request_text', side_effect=[
                    classification('detailed_script'), json.dumps(raw)]) as call:
                result = planner.generate_script(DETAIL)
                self.assertEqual(call.call_count, 2)
                phase = result['phases'][0]
                self.assertNotIn('cue', phase['annotations'][0])
                self.assertNotIn('cue', phase['actions'][0])
                self.assertEqual(phase['actions'][0], {k: v for k, v in action.items() if k != 'cue'})
                self.assertEqual(phase['voiceover'], parse_detailed(DETAIL)[0]['voiceover'])
                self.assertEqual(result['phases'][1]['annotations'][0]['cue'], 'Câu lặp lại.')
                self.assertEqual(planner.validate_generated(result), [])
                self.assertTrue(project_script(result)['scenes'][0]['annotations'])

    def test_optional_cues_restore_source_case_and_whitespace(self):
        raw = generated('detailed_script')
        raw['phases'][0]['annotations'][0]['cue'] = 'độ   cao 550 km. câu lặp lại.'
        with patch.object(planner, 'request_text', side_effect=[
                classification('detailed_script'), json.dumps(raw)]) as call:
            result = planner.generate_script(DETAIL)
        self.assertEqual(call.call_count, 2)
        phase = result['phases'][0]
        self.assertEqual(phase['annotations'][0]['cue'], phase['voiceover'])
        self.assertEqual(planner.validate_generated(result), [])

    def test_timing_takes_maximum_and_keeps_actions_valid(self):
        raw = generated('detailed_script')
        raw['phases'][0]['duration'] = 1
        raw['phases'][0]['actions'][0]['end'] = 1
        raw['total_duration'] = sum(p['duration'] for p in raw['phases'])
        with patch.object(planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(raw)]):
            result = planner.generate_script(DETAIL)
        p = result['phases'][0]
        self.assertGreaterEqual(p['duration'], speech_seconds(p['voiceover']))
        self.assertEqual(result['phases'][1]['duration'], 7.25)
        self.assertAlmostEqual(sum(p['duration'] for p in result['phases']), result['total_duration'])
        with patch.dict('os.environ', {'SCRIPT_SPEECH_UNITS_PER_MINUTE': '120'}):
            self.assertEqual(speech_seconds('một hai'), 1)

    def test_two_repairs_limit_and_empty_annotations(self):
        raw = generated('detailed_script')
        broken = copy.deepcopy(raw); broken['phases'] = []
        with patch.object(planner, 'request_text', side_effect=[classification('detailed_script')] + [json.dumps(broken)] * 3) as call:
            with self.assertRaisesRegex(ValueError, 'không đạt kiểm tra'):
                planner.generate_script(DETAIL, retries=10)
            self.assertEqual(call.call_count, 4)
        for p in raw['phases']:
            p['annotations'] = []
        with patch.object(planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(raw)]):
            self.assertEqual(planner.generate_script(DETAIL)['phases'][0]['annotations'], [])

    def test_no_image_mapping_and_audio_mentions_preserved(self):
        text = DETAIL.replace('Độ cao 550 km.', 'Hình 9 ở độ cao 550 km.')
        raw = generated('detailed_script', text)
        with patch.object(planner, 'request_text', side_effect=[classification('detailed_script'), json.dumps(raw)]):
            result = planner.generate_script(text)
        self.assertTrue(any('Chỉ dẫn ảnh' in w for w in result['warnings']))
        self.assertIn('Hình 9', result['phases'][0]['voiceover'])
        self.assertNotIn('image_refs', result['phases'][0])

    def test_planner_and_web_share_text_and_scene_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text = DETAIL.replace('Vệ tinh chuyển động phía trên Trái Đất.',
                                  'Vệ tinh chuyển động phía trên Trái Đất.\n\n'
                                  'Dòng chữ “Độ cao quỹ đạo” xuất hiện phía trên vệ tinh.')
            content = root / 'input.txt'; content.write_text(text)
            replies = [classification('detailed_script'), json.dumps(generated('detailed_script', text))]
            with patch.multiple(planner, API_URL='test', API_KEY='test', MODEL='test'), \
                    patch.object(planner, 'request_text', side_effect=replies) as api, \
                    contextlib.redirect_stdout(io.StringIO()):
                run_worker(root)
            web = json.loads((root / 'kich_ban.json').read_text())
            self.assertNotIn('REFERENCE IMAGES', api.call_args.args[0])
            with patch.object(planner, 'request_text', side_effect=replies):
                script = planner.generate_script(text)
            # The web worker attaches illustration metadata to the screenplay.
            normalized = copy.deepcopy(web)
            for phase in normalized['phases']:
                self.assertEqual(phase.pop('illustration_events', []), [])
            self.assertEqual(script, normalized)
            self.assertIn('Dòng chữ “Độ cao quỹ đạo” xuất hiện phía trên vệ tinh.',
                          web['phases'][0]['description'])
            self.assertNotIn('Độ cao quỹ đạo', web['phases'][1]['description'])
            projection = project_script(web)
            self.assertEqual(projection['scenes'][0]['description'], web['phases'][0]['description'])
            self.assertEqual(projection['warnings'], web['warnings'])
            self.assertEqual(projection['scenes'][0]['annotations'], web['phases'][0]['annotations'])


class AnalysisApiTests(unittest.TestCase):
    def test_real_job_process_publishes_metadata_and_voice_for_all_branches(self):
        requests = []
        current = {'kind': 'topic', 'text': ''}

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append(payload)
                prompt = payload['prompt']
                if prompt.startswith('Đánh giá nội dung'):
                    result = classification(current['kind'])
                elif prompt.startswith(planner.RESEARCH_PROMPT):
                    result = research()
                else:
                    result = json.dumps(generated(current['kind'], current['text']), ensure_ascii=False)
                response = json.dumps({'success': True, 'result': result}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as temporary, patch.dict('os.environ', {
                    'CODEX_API_URL': f'http://127.0.0.1:{server.server_port}/generate',
                    'CODEX_API_TOKEN': 'test-only', 'CODEX_MODEL': 'fixture'}):
                root = Path(temporary)
                with TestClient(create_app(root)) as client:
                    for kind, text in [('topic', 'Mưa đá hình thành như thế nào?'),
                                       ('visual_script', VISUAL),
                                       ('general_script', GENERAL), ('detailed_script', DETAIL),
                                       ('detailed_script', DETAIL_ALIASES), ('detailed_script', WEATHER)]:
                        current.update(kind=kind, text=text)
                        response = client.post('/api/scripts', json={'projectId': kind, 'content': text})
                        self.assertEqual(response.status_code, 202)
                        job = response.json()
                        deadline = time.monotonic() + 10
                        while job['status'] in ('queued', 'running') and time.monotonic() < deadline:
                            time.sleep(.02)
                            job = client.get('/api/scripts/' + job['id']).json()
                        self.assertEqual(job['status'], 'succeeded', job)
                        result = job['result']
                        self.assertEqual(result['input_type'], kind)
                        self.assertEqual(result['scenes'][0]['duration_status'], 'estimated')
                        self.assertIsInstance(result['scenes'][0]['annotations'], list)
                        directory = resolve_output(root / 'scripts', job['id'])
                        self.assertFalse((directory / 'references.json').exists())
                        canonical = json.loads((directory / 'kich_ban.json').read_text())
                        self.assertEqual(result, project_script(canonical))
                        self.assertTrue(all(p['voiceover'].strip() for p in canonical['phases']))
                        self.assertEqual([s['voiceover'] for s in result['scenes']],
                                         [p['voiceover'] for p in canonical['phases']])
                        if kind == 'topic':
                            self.assertEqual(result['research']['status'], 'sources_reported')
                        elif kind == 'detailed_script':
                            self.assertEqual([s['voiceover'] for s in result['scenes']],
                                             [s['voiceover'] for s in parse_detailed(text)])
                        else:
                            self.assertEqual(result['research']['status'], 'not_required')
                for payload in requests:
                    self.assertEqual(set(payload), {'prompt', 'model'})
                    self.assertNotIn('data:image/', payload['prompt'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
