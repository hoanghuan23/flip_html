"""Six-shot acceptance example; no text/image API needed.

python3 diesel_demo.py --output storage/previews/diesel-demo --no-narration
Omit --no-narration to synthesize Vietnamese speech with the configured VieNeu voice.
"""
import argparse
import json
from pathlib import Path


def demo_script(narrated=True):
    open_body = {'ROOF': 1, 'SHELL_LEFT': 1, 'SHELL_RIGHT': 1}
    def action(kind, target, start, end, a=0, b=1, **extra):
        return {'type': kind, 'target': target, 'start': start, 'end': end,
                'from': a, 'to': b, 'easing': 'smooth', **extra}
    def highlight(target, cue, label, start=1, end=5):
        return action('highlight', target, start, end, .7, 1, cue=cue, label=label)
    rows = [
        ('Đầu máy đang chạy',
         'Đầu máy diesel-điện sử dụng động cơ diesel để tạo điện cho các động cơ kéo. Hãy cùng khám phá những cụm máy bên trong.',
         {'mode': 'follow', 'target': 'TRAIN', 'position': [27, 5.5, 25], 'end_position': [27, 5, 18]}, {},
         [action('drive', 'TRAIN', 0, 8, 0, 16, easing='linear')]),
        ('Mở vỏ để khám phá',
         'Khi nâng mái và mở lớp vỏ, chúng ta nhìn thấy các cụm máy được bố trí trên khung gầm. Đây là mô hình giải thích đã giản lược.',
         {'mode': 'orbit', 'target': 'TRAIN', 'position': [25, 12, 15], 'orbit_degrees': 25}, {},
         [action('explode', 'ROOF', .3, 2.8), action('explode', 'SHELL_LEFT', 1, 3.5),
          action('explode', 'SHELL_RIGHT', 1, 3.5), highlight('ROOF', 'mái', 'Mái khoang máy', 1, 4)]),
        ('Từ động cơ diesel tới máy phát',
         'Trước tiên, động cơ diesel biến năng lượng nhiên liệu thành chuyển động quay. Trục động cơ dẫn động máy phát điện để tạo nguồn điện cho hệ thống lực kéo.',
         {'mode': 'dolly', 'target': 'DIESEL_ENGINE', 'position': [9, 5, 9], 'end_position': [7, 3.5, 6]}, open_body,
         [action('rotate', 'CRANKSHAFT', 0, 8, 0, 24, easing='linear'),
          highlight('DIESEL_ENGINE', 'động cơ diesel', 'Động cơ diesel', .5, 3.3),
          highlight('GENERATOR', 'máy phát điện', 'Máy phát điện', 4, 7.5)]),
        ('Điện trở thành lực kéo',
         'Điện cấp cho động cơ kéo đặt gần các trục bánh. Qua hộp số, chuyển động quay truyền tới trục và bánh xe, tạo lực kéo trên đường ray.',
         {'mode': 'orbit', 'target': 'TRACTION_MOTORS', 'position': [7, 3, 6], 'orbit_degrees': -20}, open_body,
         [action('drive', 'TRAIN', 0, 8, 0, 3, easing='linear'),
          highlight('TRACTION_MOTORS', 'động cơ kéo', 'Động cơ kéo', 1, 3.3),
          highlight('GEARBOX', 'hộp số', 'Hộp số', 3.5, 6)]),
        ('Cơ cấu phanh giảm tốc',
         'Khi cần giảm tốc, cơ cấu phanh đưa phần ma sát vào tiếp xúc với bánh xe. Lực hãm làm tốc độ quay giảm dần, giúp đầu máy dừng lại.',
         {'mode': 'dolly', 'target': 'BRAKES', 'position': [4, 1.8, 3], 'end_position': [3.5, 1.5, 2.5]}, open_body,
         [action('drive', 'TRAIN', 0, 7, 0, 2, easing='ease-out'),
          action('brake', 'BRAKES', 1, 3, 0, .16),
          highlight('BRAKES', 'cơ cấu phanh', 'Cơ cấu phanh', 1, 6)]),
        ('Lắp lại và nhìn toàn cảnh',
         'Như vậy, năng lượng đi từ động cơ diesel qua máy phát điện đến động cơ kéo và các bánh xe. Các cụm máy phối hợp để đầu máy chuyển động và dừng lại.',
         {'mode': 'dolly', 'target': 'TRAIN', 'position': [17, 9, 12], 'end_position': [32, 11, 24]}, open_body,
         [action('explode', 'SHELL_LEFT', .3, 3, 1, 0), action('explode', 'SHELL_RIGHT', .3, 3, 1, 0),
          action('explode', 'ROOF', 2, 5, 1, 0)])]
    phases = []
    for index, (name, speech, camera, initial, actions) in enumerate(rows, 1):
        if not narrated:
            for a in actions:
                a.pop('cue', None)
        phases.append({'id': index, 'name': name, 'narration': name, 'description': name,
                       'duration': 8, 'voiceover': speech if narrated else '', 'annotations': [],
                       'camera': camera, 'initial': initial, 'actions': actions,
                       'initial_state': 'Trạng thái lắp theo initial.', 'final_state': 'Kết thúc chuyển động đã khai báo.'})
    return {'schema_version': 'three-motion-v1', 'title': 'Khám phá đầu máy diesel-điện', 'total_duration': 48,
            'assets': [{'id': 'TRAIN', 'render_mode': 'model', 'model_id': 'diesel-electric'}], 'phases': phases,
            'warnings': ['Nội thất là mô hình giải thích giản lược, không phải bản sao kỹ thuật của một đầu máy cụ thể.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--no-narration', action='store_true')
    args = parser.parse_args()
    from render_style import load_render_context
    from generate_kurzge import build_preview
    script = demo_script(not args.no_narration)
    context = load_render_context('3d-technical-animation')
    from three_schema import catalog_snapshot
    context.pop('schema_version', None)
    context['model_catalog'] = catalog_snapshot()
    fingerprint = build_preview(script, args.output, None, style_context=context,
                                on_progress=lambda stage, done, total: print(stage, done, total, flush=True))
    print(json.dumps({'preview': str(args.output / 'index.html'), 'revision': fingerprint}, ensure_ascii=False))


if __name__ == '__main__':
    main()
