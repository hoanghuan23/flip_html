"""Offline geometric fixtures exercise actual cropping/compositing and API caches.

These do not assert that a real image model preserves a character's identity.
"""
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pydantic import ValidationError

from . import prompts
from .models import ArmFit, PartFit, Identity, Landmarks
from .pipeline import CANVAS, Service, extract_layer, png_bytes, run

IDENTITY = {'supported': True, 'reason': 'One complete humanoid cartoon.',
            'description': 'Round-headed cartoon with blue shirt.',
            'identity_traits': ['round head', 'blue shirt'], 'outfit': 'Blue shirt, black trousers.',
            'occluded_regions': []}
LANDMARKS = {'neck': [.5, .3], 'shoulder_L': [.64, .4], 'shoulder_R': [.36, .4], 'hip': [.5, .65]}


def fixture_arm_fit(label):
    left = label.endswith('_L')
    x = .64 if left else .36
    geometry = {'shoulder': [x, .4], 'elbow': [x, .5],
                'wrist': [x, .6], 'palm_width': .05}
    return {'reference': geometry, 'generated': geometry, 'comparable': True,
            'reason': 'Identical synthetic arm geometry.'}


def fixture_part_fit(label):
    role = label.removeprefix('part_fit_').removeprefix('chat_')
    if role.startswith('head'):
        anchor, end, span = [.5, .3], [.5, .12], [[.4, .2], [.6, .2]]
    elif role == 'suit':
        anchor, end, span = [.5, .3], [.5, .66], [[.36, .4], [.64, .4]]
    else:
        anchor, end, span = [.5, .9], [.5, .65], [[.4, .85], [.6, .85]]
    geometry = {'anchor': anchor, 'axis_end': end, 'span_start': span[0], 'span_end': span[1]}
    return {'reference': geometry, 'generated': geometry, 'comparable': True,
            'reason': 'Identical synthetic body geometry.'}


def fixture_image(label):
    image = Image.new('RGBA', CANVAS)
    draw = ImageDraw.Draw(image)
    shapes = {
        'head': ((.4, .12, .6, .31), '#ffd6ab'),
        'suit': ((.36, .29, .64, .66), '#2563eb'),
        'arm_L': ((.63, .39, .71, .64), '#ee3333'),
        'arm_R': ((.29, .39, .37, .64), '#33bb33'),
        'legs_pair': ((.4, .64, .6, .9), '#222222'),
    }
    role = prompts.PARTS[label][0] if label in prompts.PARTS else None
    for key, (box, color) in shapes.items():
        if role is None or key == role:
            draw.rectangle(tuple(round(n * (CANVAS[i % 2]-1)) for i, n in enumerate(box)), fill=color)
    return png_bytes(image)


class FixtureService:
    def __init__(self, output, **kwargs):
        self.calls = []
        self.review = {'passed': True, 'summary': 'Fixture only.', 'issues': []}
        self.supported = True
        self.fail_at = None

    def vision(self, label, prompt, references, schema):
        self.calls.append((label, len(references)))
        if label == 'identity':
            value = {**IDENTITY, 'supported': self.supported}
        elif label == 'landmarks':
            value = LANDMARKS
        elif schema is ArmFit:
            value = fixture_arm_fit(label)
        elif schema is PartFit:
            value = fixture_part_fit(label)
        else:
            value = self.review
        return schema.model_validate(value).model_dump()

    def image(self, label, prompt, references, canvas):
        self.calls.append((label, len(references)))
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        return fixture_image(label)


def legacy_fixture(source, output, pack='smoke'):
    """Construct legacy layered data locally for migration/read compatibility tests only."""
    from .part_storage import layer_path
    from .pipeline import build_config, needed_parts, selected_presets, sha, write_bytes, write_json
    output = Path(output)
    if not (output / '_internal/experiment.json').exists():
        run(source, output, pack=pack, service_factory=FixtureService, emit=lambda message: None)
    layout = {'version': 1, 'canvas': list(CANVAS), 'parts': {}, 'landmarks_normalized': LANDMARKS}
    for key in needed_parts(selected_presets(pack)):
        role, relative, _ = prompts.PARTS[key]
        raw = fixture_image(key)
        cropped, meta = extract_layer(raw, role, LANDMARKS, CANVAS)
        meta.update(sha256=sha(cropped), full_sha256=sha(raw), source_layer=layer_path(relative), part_key=key, view='front')
        write_bytes(output / relative, cropped)
        write_bytes(output / layer_path(relative), raw)
        layout['parts'][relative] = meta
    write_json(output / 'layout.json', layout)
    write_json(output / 'character_presets.json', build_config('demo', 'Nhân vật thử nghiệm', IDENTITY, selected_presets(pack)))
    return layout


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'input.png'
        self.source.write_bytes(fixture_image('master'))
        self.output = self.root / 'kit'
        self.service = FixtureService(self.output)

    def build(self, **kwargs):
        return run(self.source, self.output, service_factory=lambda *a, **kw: self.service,
                   emit=lambda message: None, **kwargs)

    def test_initial_creation_is_two_calls_and_never_splits_parts(self):
        report = self.build(stage='all', pack='basic')
        self.assertEqual(report['status'], 'master_ready')
        self.assertTrue(report['technical_passed'])
        self.assertEqual(self.service.calls, [('identity', 1), ('master', 1)])
        self.assertFalse((self.output / 'parts').exists())
        self.assertFalse((self.output / '_internal/layers').exists())
        self.assertTrue((self.output / 'master.png').exists())

    def test_rejects_part_regeneration_before_any_ai_calls(self):
        with self.assertRaisesRegex(ValueError, 'không tách bộ phận'):
            self.build(resume=True, regenerate=['arm_down_R'])
        self.assertEqual(self.service.calls, [])

    def test_unsupported_image_never_generates_a_master(self):
        self.service.supported = False
        self.assertEqual(self.build()['status'], 'unsupported')
        self.assertEqual(self.service.calls, [('identity', 1)])

    def test_refuses_foreign_output_and_changed_resume_parameters(self):
        self.output.mkdir()
        (self.output / 'foreign.txt').write_text('keep')
        with self.assertRaises(ValueError): self.build()
        self.assertEqual((self.output / 'foreign.txt').read_text(), 'keep')
        (self.output / 'foreign.txt').unlink()
        self.build()
        with self.assertRaisesRegex(ValueError, 'đã có kết quả'): self.build()
        self.source.write_bytes(png_bytes(Image.new('RGBA', (100, 100), 'red')))
        with self.assertRaisesRegex(ValueError, 'khác lần chạy trước'): self.build(resume=True)

    def test_auxiliary_views_are_saved_and_sent_with_both_calls(self):
        back = self.root / 'back.png'
        back.write_bytes(fixture_image('master'))
        self.build(reference_views={'back': back})
        self.assertEqual(self.service.calls, [('identity', 2), ('master', 2)])
        self.assertTrue((self.output / '_internal/references/back.png').exists())

    def test_failure_is_reported_without_a_success_status(self):
        self.service.fail_at = 'master'
        with self.assertRaisesRegex(ValueError, 'Fixture service failure'): self.build()
        self.assertEqual(json.loads((self.output / 'report.json').read_text())['status'], 'failed')


class ServiceCacheTests(unittest.TestCase):
    def test_vision_and_image_resume_hashes_and_selective_regeneration(self):
        import plant_kurzge as planner
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            reference = output / 'source.png'
            reference.write_bytes(fixture_image('master'))
            image_payload = json.dumps({'success': True, 'data': [{'b64_json':
                base64.b64encode(fixture_image('head_happy')).decode()}]}).encode()
            configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture', 'key': 'test', 'quality': 'medium'}
            with patch.object(planner, 'API_URL', 'http://fixture/generate'), \
                    patch.object(planner, 'API_KEY', 'test'), patch.object(planner, 'MODEL', 'fixture'), \
                    patch.object(planner, 'request_text', return_value=json.dumps(IDENTITY)) as vision, \
                    patch('image_asset_generator.image_config', return_value=configuration), \
                    patch('image_asset_generator.urlopen', side_effect=lambda *a, **kw: io.BytesIO(image_payload)) as images:
                service = Service(output)
                service.vision('identity', prompts.IDENTITY, [reference], Identity)
                service.image('head_happy', 'isolate head', [reference], CANVAS)
                resumed = Service(output, resume=True)
                resumed.vision('identity', prompts.IDENTITY, [reference], Identity)
                resumed.image('head_happy', 'isolate head', [reference], CANVAS)
                self.assertEqual((vision.call_count, images.call_count), (1, 1))
                forced = Service(output, resume=True, regenerate=['head_happy'])
                forced.image('head_happy', 'isolate head', [reference], CANVAS)
                self.assertEqual(images.call_count, 2)
                # A changed reference invalidates both recipes, even in resume mode.
                reference.write_bytes(fixture_image('suit'))
                resumed.vision('identity', prompts.IDENTITY, [reference], Identity)
                resumed.image('head_happy', 'isolate head', [reference], CANVAS)
                self.assertEqual((vision.call_count, images.call_count), (2, 3))
                body = json.loads(images.call_args.args[0].data)
                self.assertEqual(len(body['reference_images']), 1)
                self.assertTrue(body['transparent'])

                # Chat edits must override the generator's default outfit lock.
                resumed.image('chat_pose', 'Change the shirt to a white coat and add a book.', [reference], CANVAS)
                edit_body = json.loads(images.call_args.args[0].data)
                self.assertNotIn('default outfit', edit_body['prompt'])
                self.assertIn('Apply explicit USER REQUEST clothing, accessory and prop changes', edit_body['prompt'])

                # Alternate views keep their explicit roles, and a previous pose
                # and expression guide must fit the image API's five-image cap.
                alternate = output / '_internal/references'
                alternate.mkdir(parents=True)
                extra = []
                for angle in ('back', 'left', 'right'):
                    path = alternate / (angle + '.png')
                    path.write_bytes(fixture_image('master'))
                    extra.append(path)
                pose = output / 'master.png'
                head = output / 'happy.png'
                pose.write_bytes(fixture_image('master'))
                head.write_bytes(fixture_image('head_happy'))
                resumed.vision('multi_identity', prompts.IDENTITY, [reference, *extra], Identity)
                self.assertEqual(len(vision.call_args.kwargs['reference_images']), 4)
                self.assertIn('Reference 4: right side view', vision.call_args.args[0])
                resumed.image('multi_head', 'isolate head', [pose, reference, *extra, head], CANVAS)
                body = json.loads(images.call_args.args[0].data)
                self.assertEqual(len(body['reference_images']), 5)
                self.assertEqual(body['reference_images'][2], 'data:image/png;base64,'
                                 + base64.b64encode(head.read_bytes()).decode())
                self.assertIn('Reference 4: back view', body['prompt'])
                self.assertNotIn('right side view', body['prompt'])


if __name__ == '__main__':
    unittest.main()
