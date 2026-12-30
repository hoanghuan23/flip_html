"""Offline complete-image fixtures and API cache tests.

These do not assert that a real image model preserves a character's identity.
"""
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from . import prompts
from .models import Identity
from .pipeline import CANVAS, Service, png_bytes, run

IDENTITY = {'supported': True, 'reason': 'One complete humanoid cartoon.',
            'description': 'Round-headed cartoon with blue shirt.',
            'identity_traits': ['round head', 'blue shirt'], 'outfit': 'Blue shirt, black trousers.',
            'occluded_regions': []}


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
    for key, (box, color) in shapes.items():
        draw.rectangle(tuple(round(n * (CANVAS[i % 2]-1)) for i, n in enumerate(box)), fill=color)
    if label != 'master':
        draw.point((384, 500), fill=(hashlib.sha256(label.encode()).digest()[0], 10, 20, 255))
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
        else:
            value = self.review
        return schema.model_validate(value).model_dump()

    def image(self, label, prompt, references, canvas):
        self.calls.append((label, len(references)))
        if label == self.fail_at:
            raise ValueError('Fixture service failure')
        return fixture_image(label)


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

    def test_initial_creation_is_two_calls(self):
        report = self.build(stage='all', pack='basic')
        self.assertEqual(report['status'], 'master_ready')
        self.assertTrue(report['technical_passed'])
        self.assertEqual(self.service.calls, [('identity', 1), ('master', 1)])
        self.assertTrue((self.output / 'master.png').exists())

    def test_rejects_unknown_regeneration_before_any_ai_calls(self):
        with self.assertRaisesRegex(ValueError, 'Chỉ hỗ trợ'):
            self.build(resume=True, regenerate=['unknown'])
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
    def test_vision_bundles_overflow_without_losing_references_and_resumes(self):
        from .models import Review
        review = {'passed': True, 'summary': 'Fixture review.', 'issues': []}
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            references = []
            for index in range(6):
                path = output / f'ref_{index}.png'
                path.write_bytes(png_bytes(Image.new('RGB', (40, 50), (index * 30, 10, 20))))
                references.append(path)
            with patch('backend.agent.text_request.request_text', return_value=json.dumps(review)) as api:
                service = Service(output, resume=True)
                service.vision('chat_set_review', 'Image 6 is continuity.', references, Review)
                sent = api.call_args.kwargs['reference_images']
                self.assertEqual(len(sent), 5)
                self.assertEqual(sent[:4], ['data:image/png;base64,' + base64.b64encode(p.read_bytes()).decode()
                                           for p in references[:4]])
                with Image.open(io.BytesIO(base64.b64decode(sent[4].split(',', 1)[1]))) as board:
                    self.assertEqual(board.getpixel((20, 57)), (120, 10, 20))
                    self.assertEqual(board.getpixel((60, 57)), (150, 10, 20))
                self.assertIn('Image 6 is continuity.', api.call_args.args[0])
                self.assertIn('containing References 5, 6', api.call_args.args[0])
                service.vision('chat_set_review', 'Image 6 is continuity.', references, Review)
                self.assertEqual(api.call_count, 1)
                references[-1].write_bytes(png_bytes(Image.new('RGB', (40, 50), 'red')))
                service.vision('chat_set_review', 'Image 6 is continuity.', references, Review)
                self.assertEqual(api.call_count, 2)

    def test_vision_and_image_resume_hashes_and_selective_regeneration(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            reference = output / 'source.png'
            reference.write_bytes(fixture_image('master'))
            with patch('backend.agent.text_request.request_text', return_value=json.dumps(IDENTITY)) as vision, \
                    patch('image_asset_generator.config.codex_cli.request', return_value=fixture_image('head_happy')) as images:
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
                body = images.call_args.kwargs
                self.assertTrue(body['image'])
                self.assertEqual(body['references'], [reference.read_bytes()])
                self.assertTrue(body['transparent'])

                # Chat edits must override the generator's default outfit lock.
                resumed.image('chat_pose', 'Change the shirt to a white coat and add a book.', [reference], CANVAS)
                edit_prompt = images.call_args.args[0]
                self.assertNotIn('default outfit', edit_prompt)
                self.assertIn('Apply explicit USER REQUEST clothing, accessory and prop changes', edit_prompt)
                self.assertIn('Apply the requested expression, including mouth, eyelids and eyebrows', edit_prompt)
                self.assertIn('the reference facial state is not a fixed identity trait', edit_prompt)

                # Alternate views and the expression guide retain their roles
                # inside the image API's five-attachment limit.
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
                body = images.call_args.kwargs
                self.assertTrue(body['image'])
                self.assertEqual(len(body['references']), 5)
                self.assertEqual(body['references'][:4], [path.read_bytes() for path in [pose, reference, *extra[:2]]])
                self.assertIn('Reference 3: back view', images.call_args.args[0])
                self.assertIn('Reference 5: right side view', images.call_args.args[0])
                self.assertIn('containing References 5, 6', images.call_args.args[0])
                self.assertTrue((service.output / 'prompts/multi_head_references.png').is_file())

    def test_static_composite_payload_uses_source_image_and_landscape_canvas(self):
        from backend.character_kit.composition import STATIC_CANVAS
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            reference = output / 'source.png'
            reference.write_bytes(fixture_image('master'))
            # A nonempty transparent group with generous margins.
            group = Image.new('RGBA', STATIC_CANVAS)
            group.paste('white', (100, 100, 1400, 900))
            raw = png_bytes(group)
            with patch('image_asset_generator.config.codex_cli.request', return_value=raw) as api:
                prompt = prompts.composition_prompt({'static_composite': {'description': 'Nằm võng.'},
                                                       'included_assets': [{'id': 'HAMMOCK'}]})
                service = Service(output, resume=True)
                service.image('chat_pose', prompt, [reference], STATIC_CANVAS)
                body = api.call_args.kwargs
                self.assertTrue(body['image'])
                self.assertEqual(body['size'], list(STATIC_CANVAS))
                self.assertTrue(body['transparent'])
                self.assertEqual(body['references'], [reference.read_bytes()])
                self.assertIn('ORIGINAL CHARACTER AUTHORITY', api.call_args.args[0].split('ATTACHED REFERENCES:')[1])
                service.image('chat_pose', prompt, [reference], STATIC_CANVAS)
                self.assertEqual(api.call_count, 1)
                reference.write_bytes(fixture_image('suit'))
                service.image('chat_pose', prompt, [reference], STATIC_CANVAS)
                self.assertEqual(api.call_count, 2)


if __name__ == '__main__':
    unittest.main()
