"""Replay Character Kit lookup without generating media. Run on both revisions with --output."""
import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

import character_media
from backend.character_kit.chat import run_chat
from backend.character_kit.pipeline import Service
from token_usage import capture_calls

KIT_ID = 'a' * 32
CASE_TEXT = 'Ngồi cạnh bàn, tay trái cầm sách và mỉm cười.'
POSE_TEXT = 'Ngồi cạnh bàn, cầm sách bằng tay trái và mỉm cười.'
MOTION_TEXT = 'Chạy sang phải.'


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def fixture(root, size, source_config):
    kit = root / 'templates' / 'character_kits' / KIT_ID / 'kit'
    kit.mkdir(parents=True)
    png = Image.new('RGBA', (32, 32))
    png.paste('red', (4, 4, 28, 28))
    png.save(kit / 'source.png')
    write_json(kit / '_internal/experiment.json', {})
    write_json(kit / '_internal/identity.json', {
        'supported': True, 'description': 'Nhân vật áo đỏ.', 'view': 'side_right'})
    config = {'character': {'name': 'Xeko'}, 'presets': {}, 'animations': {}, 'default_preset': 'target'}
    for number in range(size - 3):
        config['presets'][f'other-{number:05d}'] = {
            'kind': 'image', 'image': 'source.png', 'status': 'review_passed', 'view': 'side_right',
            'description': f'Đứng cạnh cửa, mặc áo khoác màu xanh, cầm cốc số {number}.'}
    for key, description in [('frame-0', 'Chân trái đặt xuống.'), ('frame-1', 'Chân phải nâng lên.'),
                             ('target', POSE_TEXT)]:
        config['presets'][key] = {'kind': 'image', 'image': 'source.png', 'view': 'side_right',
                                  'status': 'review_passed', 'description': description}
    config['animations']['run'] = {'view': 'side_right', 'status': 'review_passed',
        'description': MOTION_TEXT, 'frames': [{'image': 'source.png', 'presetId': key}
                                               for key in ('frame-0', 'frame-1')]}
    if source_config:
        # Keep the real catalog metadata while supplying local fixture pixels for its paths.
        actual = json.loads(source_config.read_text(encoding='utf-8'))
        for preset in actual['presets'].values():
            if preset.get('kind') == 'image':
                preset['image'] = 'source.png'
        for animation in actual.get('animations', {}).values():
            for frame in animation['frames']:
                frame['image'] = 'source.png'
        config['presets'].update(actual['presets'])
        config['animations'].update(actual.get('animations', {}))
    write_json(kit / 'character_presets.json', config)
    return kit, len(config['presets'])


def studio_lookup(kit, live):
    from backend.character_kit.models import ChatPlan

    prompts = []
    reply = dict(operation='reply', assistant_message='OK', name='', description='',
                 mode='new_pose', pose_instruction='', loop=False)

    class Planner:
        def __init__(self, path, **options):
            self.delegate = Service(path, **options) if live else None

        def vision(self, label, prompt, references, schema):
            context = json.loads(prompt.split('\nCONTEXT:\n')[1])
            count = len(context.get('available', [])) + bool(context.get('selected_preset'))
            prompts.append((count, len(prompt.encode('utf-8'))))
            if self.delegate:
                self.delegate.vision(label, prompt, references, ChatPlan)
            return reply.copy()

    with capture_calls('benchmark', (calls := []).append):
        run_chat(kit, {'id': uuid4().hex, 'text': 'Cho nhân vật cười hơn.', 'basePresetId': 'target',
                       'history': [], 'createdAt': '2026-01-01T00:00:00+00:00'},
                 service_factory=Planner, reference_only=True, emit=lambda _: None)
    count, size = prompts[0]
    return {'preset_metadata_sent': count, 'prompt_bytes': size, 'input_tokens': tokens(calls)}


def tokens(calls):
    counts = [call.get('input_tokens') for call in calls]
    return sum(counts) if counts and all(count is not None for count in counts) else None


def video_lookup(root, output, *, live):
    from plant_kurzge import request_text

    cues = [('pose', CASE_TEXT, POSE_TEXT, 'target'), ('pose', CASE_TEXT, POSE_TEXT, 'target'),
            ('motion', MOTION_TEXT, MOTION_TEXT, 'run'), ('pose', 'Nằm sấp trên sàn.', None, None)]
    phases = [{'id': index, 'duration': 2, 'actions': [], 'character_media':
               [{'assetId': 'xeko', 'kind': kind, 'description': text, 'view': 'side_right', 'start': 0, 'end': 2}]}
              for index, (kind, text, _, _) in enumerate(cues, 1)]
    script = {'assets': [{'id': 'xeko', 'name': 'Xeko', 'category': 'character', 'kit_id': KIT_ID,
                          'render_mode': 'png', 'animation_mode': 'kit_media'}], 'phases': phases}
    candidate_counts, prompt_sizes, calls = [], [], []
    lookup_ms = model_ms = 0
    measuring = False
    reuse_lookup_ms = []

    def choose(prompt):
        nonlocal model_ms
        request, candidates = prompt.split('\nREQUEST: ')[1].split('\nCANDIDATES: ')
        choices = json.loads(candidates)
        candidate_counts.append(len(choices))
        prompt_sizes.append(len(prompt.encode('utf-8')))
        started = perf_counter()
        try:
            if live:
                return request_text(prompt)
            expected = next((key for _, text, _, key in cues if text == json.loads(request)['description']), None)
            return json.dumps({'id': expected if any(row['id'] == expected for row in choices) else None})
        finally:
            model_ms += (perf_counter() - started) * 1000

    def generated(_style, _kit, cue, *_args, **_kwargs):
        return {**cue, 'description': 'GENERATED', 'status': 'review_passed', 'image': 'source.png'}

    def time_lookup(fn):
        def measured(*args, **kwargs):
            nonlocal lookup_ms, measuring
            if measuring:
                return fn(*args, **kwargs)
            started, previous_model_ms = perf_counter(), model_ms
            measuring = True
            try:
                return fn(*args, **kwargs)
            finally:
                measuring = False
                lookup_ms += (perf_counter() - started) * 1000 - (model_ms - previous_model_ms)
        return measured

    def emit(message):
        nonlocal lookup_ms
        if message.startswith('Phase '):
            reuse_lookup_ms.append(lookup_ms)
            lookup_ms = 0

    started = perf_counter()
    with (capture_calls('benchmark', calls.append), patch.object(character_media, '_generate', side_effect=generated),
          patch.object(character_media, '_choose', side_effect=time_lookup(character_media._choose)),
          patch.object(character_media, '_entries', side_effect=time_lookup(character_media._entries)) as catalogs,
          patch.object(character_media, '_entry_files_available',
                       side_effect=time_lookup(character_media._entry_files_available)) as files):
        _, definitions = character_media.prepare_media(script, {'id': 'character-cartoon'}, output,
                                                       templates=root / 'templates', request=choose, emit=emit)
    actual = [row['description'] for row in definitions['xeko']['cues'].values()]
    expected = [description for _, _, description, _ in cues]
    cold, warm = (reuse_lookup_ms[:2] + [None, None])[:2] if not live else (None, None)
    return {'candidate_counts': candidate_counts, 'prompt_bytes': sum(prompt_sizes),
            'selection_requests': len(candidate_counts),
            'input_tokens': tokens(calls), 'catalog_builds': catalogs.call_count, 'candidate_file_checks': files.call_count,
            'cold_lookup_ms': cold, 'warm_lookup_ms': warm,
            'prepare_ms_excluding_model': round((perf_counter() - started) * 1000 - model_ms, 2),
            'correct_reuses': sum(wanted is not None and found == wanted for found, wanted in zip(actual, expected)),
            'expected_reuses': sum(item is not None for item in expected),
            'wrong_reuses': sum(found != 'GENERATED' and found != wanted for found, wanted in zip(actual, expected))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit-config', type=Path, help='Optional real character_presets.json for a separate replay')
    parser.add_argument('--sizes', nargs='+', type=int, default=[175, 10_000])
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--live', action='store_true', help='Measure actual configured model input tokens on the small replay')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.runs < 1 or any(size < 3 for size in args.sizes):
        parser.error('Use at least one run and at least three presets.')
    report = {}
    fixtures = [(str(size), size, None) for size in args.sizes]
    if args.kit_config:
        fixtures.append(('real_catalog', 3, args.kit_config))
    for label, size, source in fixtures:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            kit, preset_count = fixture(root, size, source)
            live = args.live and preset_count <= 250
            studio = studio_lookup(kit, live)
            trials = [video_lookup(root, root / 'storage' / 'previews' / uuid4().hex, live=live)
                      for _ in range(1 if live else args.runs)]
            video = trials[0]
            for key in ('cold_lookup_ms', 'warm_lookup_ms', 'prepare_ms_excluding_model'):
                samples = [trial[key] for trial in trials if trial[key] is not None]
                video[key] = round(median(samples), 2) if samples else None
            report[label] = {'presets': preset_count, 'studio': studio, 'video': video}
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + '\n', encoding='utf-8')
    print(rendered)


if __name__ == '__main__':
    main()
