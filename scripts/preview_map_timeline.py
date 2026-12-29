"""Render an offline editorial/timeline fixture; no AI, web, TTS or real transport claims.

Run: VIDEO_AI_BACKEND=http AGENT_DATABASE_URL='' python3 -m scripts.preview_map_timeline --output /tmp/map-review
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch
from PIL import Image

from backend.test_map_routes import mock_network, route_plan
from map_scene import map_payload, prepare_map_dataset
from motion_canvas_motion import check_page, compile_scene, scene_page


CODE = '''import {makeScene2D, Node, Rect} from '@motion-canvas/2d';
import {createSignal, linear} from '@motion-canvas/core';
import {MapStory,mapData,routePoint} from '@flip/map';
export default makeScene2D(function* (view) {
  const progress=createSignal(0), ride=createSignal(0);
  view.add(<MapStory data={mapData} progress={progress}>
    <Node key="vehicle" position={() => routePoint(mapData,"line1",ride(),progress())}>
      <Rect width={40} height={24} radius={5} fill="#ffffff" stroke="#092843" lineWidth={3}/>
      <Rect width={25} height={8} y={-3} fill="#092843"/>
    </Node>
  </MapStory>);
  yield* progress(1, .9, linear);
  yield* ride(1, .9, linear);
});'''


def render_fixture(output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    plan = route_plan()
    plan['map']['header'] = 'BẢN ĐỒ KIỂM THỬ'
    for phase in plan['phases']:
        phase['map_card']['footnote'] = 'Dữ liệu giả lập · kiểm tra bố cục và timeline'
    # A deterministic fixture is deliberate: it exercises the same trusted map
    # preparation/compiler/browser renderer without sending requests or using AI.
    with patch('map_scene._json_request', side_effect=mock_network):
        prepare_map_dataset(plan, output / 'maps')
    reports = []
    for phase in plan['phases']:
        index = phase['id']
        data = map_payload(plan, phase, output / 'maps')
        built = compile_scene(CODE, phase['duration'], output, map_data=data)
        page = scene_page(phase, built['bundle'], 'offline-map-timeline-fixture')
        (output / f'phase-{index}.html').write_text(page, encoding='utf-8')
        result = check_page(page, phase, output, screenshot=output / f'stage-{index}.png',
                            screenshot_time=1.9, review_dir=output / f'checks-{index}',
                            sample_times=(0, .45, .9, 1.8))
        with Image.open(output / f'stage-{index}.png') as frame:
            pixels = Counter(frame.convert('RGB').crop((690, 170, 1920, 970)).getdata())
        reports.append({'stage': phase['map_stage'], 'retained': data['retained'],
                        'revealed': data['revealed'], 'passed': result['passed'],
                        'route_pixels': {'operating': pixels[(21, 155, 137)], 'planned': pixels[(118, 80, 168)]}})
    assert all(row['route_pixels']['operating'] > 100 for row in reports), 'An existing route disappeared.'
    assert reports[0]['route_pixels']['planned'] == 0, 'A future segment appeared early.'
    assert reports[2]['route_pixels']['planned'] > reports[1]['route_pixels']['planned'] > 100, 'A new segment was not drawn.'
    (output / 'report.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'index.html').write_text('''<!doctype html><html lang="vi"><meta charset="utf-8">
<title>Kiểm thử bố cục bản đồ theo thời gian</title>
<style>body{margin:24px;background:#e9eef2;color:#092843;font:16px sans-serif}img{width:100%;margin-bottom:24px}</style>
<h1>Bản xem kiểm thử offline</h1><p>Dữ liệu giả lập để kiểm tra bố cục và việc giữ tuyến qua các giai đoạn.</p>
<h2>Hiện trạng</h2><img src="stage-1.png"><h2>2030</h2><img src="stage-2.png"><h2>2035</h2><img src="stage-3.png"></html>''', encoding='utf-8')
    return reports


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('/tmp/flip-map-editorial-review'))
    print(json.dumps(render_fixture(parser.parse_args().output), ensure_ascii=False))
