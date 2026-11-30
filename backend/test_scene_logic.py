"""Regression coverage for scene failures reported back to the animation model."""

import base64
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from PIL import Image

from scene_logic import (align_background_relation_spaces, align_overlapping_causality, check_scene,
                         clamp_rounded_relation_times, cover_visible_background_support, align_morph_relation_handoffs,
                         validate_contract)


class SceneLogicFeedbackTests(unittest.TestCase):
    def morphing_container(self, droplet_end=0.5):
        image = BytesIO()
        Image.new('RGBA', (10, 10), (255, 0, 0, 255)).save(image, format='PNG')
        png = base64.b64encode(image.getvalue()).decode('ascii')
        contract = {'version': 1, 'instances': [
            {'id': 'old', 'asset': 'CACTUS--pose-1', 'space': 'world', 'mode': 'free', 'reason': 'diagram'},
            {'id': 'new', 'asset': 'CACTUS--pose-2', 'space': 'world', 'mode': 'free', 'reason': 'diagram'},
            {'id': 'drop', 'asset': 'DROP', 'space': 'world', 'mode': 'contained', 'reason': 'water in cactus'},
        ], 'relations': [
            {'type': 'contained_in', 'a': 'drop', 'b': 'old', 'start': 0, 'end': 0.4,
             'region': [0, 0, 1, 1], 'tolerance': 0},
            {'type': 'contained_in', 'a': 'drop', 'b': 'new', 'start': 0.4, 'end': droplet_end,
             'region': [0, 0, 1, 1], 'tolerance': 0},
        ], 'causality': []}
        groups = ''.join(f'<g id="{asset}"><image href="data:image/png;base64,{png}" '
                         'width="10" height="10"/></g>'
                         for asset in ('CACTUS--pose-1', 'CACTUS--pose-2', 'DROP'))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
               f'<desc id="scene-logic">{json.dumps(contract)}</desc><defs>{groups}</defs>'
               '<style>@keyframes outgoing{0%,40%{opacity:1}80%,100%{opacity:0}}'
               '@keyframes incoming{0%,40%{opacity:0}80%,100%{opacity:1}}'
               f'@keyframes drop{{0%,{(droplet_end-0.1)*100}%{{opacity:1}}'
               f'{droplet_end*100}%,100%{{opacity:0}}}}'
               '.old{animation:outgoing 1s linear both}.new{animation:incoming 1s linear both}'
               '.drop{animation:drop 1s linear both}</style>'
               '<g id="artwork"><g class="old"><use id="old" href="#CACTUS--pose-1"/></g>'
               '<g class="new"><use id="new" href="#CACTUS--pose-2"/></g>'
               '<g class="drop"><use id="drop" href="#DROP"/></g></g></svg>')
        phase = {'duration': 1, 'actions': [
            {'target': 'CACTUS', 'type': 'morph', 'start': 0.4, 'end': 0.8},
        ]}
        geometry = {asset: {'bounds': [0, 0, 10, 10]} for asset in ('CACTUS--pose-1', 'CACTUS--pose-2', 'DROP')}
        return ET.fromstring(svg), phase, geometry

    def test_containment_uses_outgoing_pose_until_dependent_object_disappears(self):
        root, phase, geometry = self.morphing_container()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            parsed, _ = validate_contract(root, phase, set(geometry))
            with self.assertRaisesRegex(ValueError, 'target/support invisible'):
                check_scene(ET.tostring(root, encoding='unicode'), parsed, geometry, phase, output, 1)
            align_morph_relation_handoffs(root, phase)
            parsed, _ = validate_contract(root, phase, set(geometry))
            self.assertEqual([(r['b'], r['start'], r['end']) for r in parsed['relations']], [('old', 0, 0.5)])
            check_scene(ET.tostring(root, encoding='unicode'), parsed, geometry, phase, output, 2)

    def test_long_containment_hands_over_at_morph_midpoint(self):
        root, phase, geometry = self.morphing_container(0.9)
        align_morph_relation_handoffs(root, phase)
        parsed, _ = validate_contract(root, phase, set(geometry))
        self.assertAlmostEqual(parsed['relations'][0]['end'], 0.6)
        self.assertEqual(parsed['relations'][0]['end'], parsed['relations'][1]['start'])
        with tempfile.TemporaryDirectory() as directory:
            check_scene(ET.tostring(root, encoding='unicode'), parsed, geometry, phase, Path(directory), 1)

    def test_handoff_repair_still_rejects_invisible_or_misaligned_containers(self):
        for mutation, expected in [('hidden', 'target/support invisible'), ('moved', 'outside receiving region')]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                root, phase, geometry = self.morphing_container()
                old = root.find('.//{http://www.w3.org/2000/svg}use[@id="old"]')
                old.set('opacity' if mutation == 'hidden' else 'transform',
                        '0' if mutation == 'hidden' else 'translate(100 0)')
                align_morph_relation_handoffs(root, phase)
                parsed, _ = validate_contract(root, phase, set(geometry))
                with self.assertRaisesRegex(ValueError, expected):
                    check_scene(ET.tostring(root, encoding='unicode'), parsed, geometry, phase, Path(directory), 1)

    def test_handoff_repair_does_not_bridge_gaps_or_other_objects(self):
        for mutation in ('gap', 'other-object'):
            with self.subTest(mutation=mutation):
                root, phase, _ = self.morphing_container()
                node = root.find('{http://www.w3.org/2000/svg}desc')
                contract = json.loads(node.text)
                if mutation == 'gap':
                    contract['relations'][0]['end'] = 0.39
                else:
                    contract['instances'][1]['asset'] = 'OTHER--pose-2'
                node.text = json.dumps(contract)
                before = ET.tostring(root)
                align_morph_relation_handoffs(root, phase)
                self.assertEqual(ET.tostring(root), before)

    def test_single_background_support_covers_entire_visible_lifetime(self):
        contract = {'version': 1, 'instances': [
            {'id': 'background', 'asset': 'BG', 'space': 'room', 'mode': 'environment', 'reason': 'floor'},
            {'id': 'pose', 'asset': 'HERO', 'space': 'room', 'mode': 'supported', 'reason': 'standing'},
        ], 'relations': [
            {'type': 'supported_by', 'a': 'pose', 'b': 'background', 'start': 0.5, 'end': 0.9,
             'point': [0.5, 1], 'surface': [[0, 1], [1, 1]]},
        ], 'causality': []}
        root = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg">'
            f'<desc id="scene-logic">{json.dumps(contract)}</desc><g id="artwork">'
            '<use id="background" href="#BG"/><use id="pose" href="#HERO"/></g></svg>')
        cover_visible_background_support(root, {'BG'}, 1)
        repaired, _ = validate_contract(root, {'duration': 1, 'actions': []}, {'BG', 'HERO'})
        self.assertEqual((repaired['relations'][0]['start'], repaired['relations'][0]['end']), (0, 1))

    def test_size_ratio_checks_only_when_both_objects_are_visible(self):
        image = BytesIO()
        Image.new('RGBA', (10, 10), (255, 0, 0, 255)).save(image, format='PNG')
        png = base64.b64encode(image.getvalue()).decode('ascii')
        contract = {'version': 1, 'instances': [
            {'id': 'base', 'asset': 'BASE', 'space': 'room', 'mode': 'free', 'reason': 'visible'},
            {'id': 'late', 'asset': 'LATE', 'space': 'room', 'mode': 'free', 'reason': 'appears later'},
        ], 'relations': [
            {'type': 'size_ratio', 'a': 'base', 'b': 'late', 'start': 0, 'end': 1,
             'a_axis': 'height', 'b_axis': 'height', 'min': 0.5, 'max': 2},
        ], 'causality': []}
        groups = ''.join(f'<g id="{asset}"><image href="data:image/png;base64,{png}" '
                         'width="10" height="10"/></g>' for asset in ('BASE', 'LATE'))
        prefix = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
                  f'<desc id="scene-logic">{json.dumps(contract)}</desc><defs>{groups}</defs>')
        artwork = ('<g id="artwork"><use id="base" href="#BASE"/>'
                   '<g class="late"><use id="late" href="#LATE"/></g></g></svg>')
        style = ('<style>@keyframes appear{0%,49%{opacity:0}51%,100%{opacity:1}}'
                 '.late{animation:appear 1s linear both}</style>')
        phase = {'duration': 1, 'actions': []}
        geometry = {asset: {'bounds': [0, 0, 10, 10]} for asset in ('BASE', 'LATE')}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            root = ET.fromstring(prefix + style + artwork)
            parsed, _ = validate_contract(root, phase, {'BASE', 'LATE'})
            check_scene(ET.tostring(root, encoding='unicode'), parsed, geometry, phase, output, 1)
            never_visible = ET.fromstring(prefix + '<style>.late{opacity:0}</style>' + artwork)
            parsed, _ = validate_contract(never_visible, phase, {'BASE', 'LATE'})
            with self.assertRaisesRegex(ValueError, 'never visible together'):
                check_scene(ET.tostring(never_visible, encoding='unicode'), parsed, geometry, phase, output, 2)

    def test_overlapping_cause_uses_onset_and_unknown_relation_names_are_reported(self):
        phase = {'duration': 3, 'actions': [
            {'start': 2, 'end': 2.6}, {'start': 2.56, 'end': 2.9},
        ]}
        contract = {'version': 1, 'instances': [
            {'id': 'background', 'asset': 'BG', 'space': 'room', 'mode': 'environment', 'reason': 'scene'},
            {'id': 'circle', 'asset': 'CIRCLE', 'space': 'room', 'mode': 'free', 'reason': 'appearing'},
        ], 'relations': [], 'causality': [{'cause': 0, 'effect': 1, 'trigger': 'end'}]}
        svg = ('<svg xmlns="http://www.w3.org/2000/svg"><desc id="scene-logic">'
               + json.dumps(contract) + '</desc><g id="artwork">'
               '<use id="background" href="#BG"/><use id="circle" href="#CIRCLE"/></g></svg>')
        root = ET.fromstring(svg)
        align_overlapping_causality(root, phase)
        parsed, _ = validate_contract(root, phase, {'BG', 'CIRCLE'})
        self.assertEqual(parsed['causality'][0]['trigger'], 'start')

        earlier = {'duration': 3, 'actions': [
            {'start': 2, 'end': 2.6}, {'start': 2.4, 'end': 2.9},
        ]}
        still_invalid = ET.fromstring(svg)
        align_overlapping_causality(still_invalid, earlier)
        with self.assertRaisesRegex(ValueError, 'kết quả xảy ra trước nguyên nhân'):
            validate_contract(still_invalid, earlier, {'BG', 'CIRCLE'})

        contract['relations'] = [{'type': 'touching', 'a': 'circle', 'b': 'background', 'start': 0, 'end': 3}]
        invalid = ET.fromstring(svg.replace('"relations": []', '"relations": ' + json.dumps(contract['relations'])))
        with self.assertRaisesRegex(ValueError, "loại quan hệ 'touching' không hỗ trợ"):
            validate_contract(invalid, phase, {'BG', 'CIRCLE'})

    def test_relation_end_rounding_is_clamped_but_large_overrun_is_rejected(self):
        duration = 7.466666666666667

        def scene(end):
            contract = {'version': 1, 'instances': [
                {'id': 'background', 'asset': 'BG', 'space': 'room', 'mode': 'environment', 'reason': 'scene'},
                {'id': 'circle', 'asset': 'CIRCLE', 'space': 'room', 'mode': 'free', 'reason': 'appearing'},
            ], 'relations': [
                {'type': 'in_front', 'a': 'circle', 'b': 'background', 'start': 0, 'end': end},
            ], 'causality': []}
            return ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg">'
                f'<desc id="scene-logic">{json.dumps(contract)}</desc><g id="artwork">'
                '<use id="background" href="#BG"/><use id="circle" href="#CIRCLE"/>'
                '</g></svg>')

        rounded = scene(7.5)
        clamp_rounded_relation_times(rounded, duration)
        parsed, _ = validate_contract(rounded, {'duration': duration, 'actions': []}, {'BG', 'CIRCLE'})
        self.assertEqual(parsed['relations'][0]['end'], duration)

        excessive = scene(8)
        clamp_rounded_relation_times(excessive, duration)
        with self.assertRaisesRegex(ValueError, r'end=8, duration=7\.466'):
            validate_contract(excessive, {'duration': duration, 'actions': []}, {'BG', 'CIRCLE'})

    def test_background_relation_space_is_repaired_without_reclassifying_objects(self):
        contract = {'version': 1, 'instances': [
            {'id': 'background', 'asset': 'BG', 'space': 'room', 'mode': 'environment', 'reason': 'scene'},
            {'id': 'circle', 'asset': 'CIRCLE', 'space': 'shape-layer', 'mode': 'overlay', 'reason': 'diagram'},
        ], 'relations': [
            {'type': 'in_front', 'a': 'circle', 'b': 'background', 'start': 0, 'end': 1},
        ], 'causality': []}
        svg = ('<svg xmlns="http://www.w3.org/2000/svg"><desc id="scene-logic">'
               + json.dumps(contract) + '</desc><g id="artwork">'
               '<use id="background" href="#BG"/><use id="circle" href="#CIRCLE"/></g></svg>')
        root = ET.fromstring(svg)
        align_background_relation_spaces(root, {'BG'})
        repaired, _ = validate_contract(root, {'duration': 1, 'actions': []}, {'BG', 'CIRCLE'})
        self.assertEqual(repaired['instances'][1]['space'], 'room')
        self.assertEqual(repaired['instances'][1]['mode'], 'overlay')

        other = ET.fromstring(svg)
        align_background_relation_spaces(other, {'UNRELATED_BG'})
        with self.assertRaisesRegex(ValueError, 'tương tác giữa hai không gian khác nhau'):
            validate_contract(other, {'duration': 1, 'actions': []}, {'BG', 'CIRCLE'})

    def test_repeated_support_failure_does_not_hide_other_scene_errors(self):
        image = BytesIO()
        Image.new('RGBA', (10, 10), (255, 0, 0, 255)).save(image, format='PNG')
        png = base64.b64encode(image.getvalue()).decode('ascii')
        contract = {
            'version': 1,
            'instances': [
                {'id': 'ground', 'asset': 'BG', 'space': 'room', 'mode': 'environment', 'reason': 'floor'},
                {'id': 'pose-1', 'asset': 'HERO--pose-1', 'space': 'foreground', 'mode': 'supported', 'reason': 'standing'},
                {'id': 'pose-2', 'asset': 'HERO--pose-2', 'space': 'room', 'mode': 'supported', 'reason': 'standing'},
            ],
            'relations': [
                {'type': 'supported_by', 'a': 'pose-1', 'b': 'ground', 'start': 0, 'end': 1,
                 'point': [0.5, 1], 'surface': [[0, 0], [1, 0]], 'tolerance': 8},
                {'type': 'supported_by', 'a': 'pose-2', 'b': 'ground', 'start': 0.5, 'end': 1,
                 'point': [0.5, 1], 'surface': [[0, 0], [1, 0]], 'tolerance': 8},
            ],
            'causality': [],
        }
        groups = ''.join(f'<g id="{asset}"><image href="data:image/png;base64,{png}" '
                         'width="10" height="10"/></g>' for asset in ('BG', 'HERO--pose-1', 'HERO--pose-2'))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
               f'<desc id="scene-logic">{json.dumps(contract)}</desc><defs>{groups}</defs>'
               '<g id="artwork"><use id="ground" href="#BG"/>'
               '<g transform="translate(100 100)"><use id="pose-1" href="#HERO--pose-1"/>'
               '<use id="pose-2" href="#HERO--pose-2"/></g></g></svg>')
        phase = {'duration': 1, 'actions': []}
        root = ET.fromstring(svg)
        align_background_relation_spaces(root, {'BG'})
        parsed, _ = validate_contract(root, phase, {'BG', 'HERO--pose-1', 'HERO--pose-2'})
        self.assertEqual(parsed['instances'][1]['space'], 'room')
        svg = ET.tostring(root, encoding='unicode')
        geometry = {asset: {'bounds': [0, 0, 10, 10]} for asset in ('BG', 'HERO--pose-1', 'HERO--pose-2')}

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'no contact with support surface') as error:
                check_scene(svg, parsed, geometry, phase, Path(directory), 1)
            report = json.loads((Path(directory) / 'phase_1.logic.json').read_text(encoding='utf-8'))

        self.assertEqual(len([item for item in report['errors'] if 'no contact with support surface' in item]), 2)
        self.assertTrue(any('pose-2: visible without supported_by' in item for item in report['errors']))
        self.assertTrue(any('HERO: duplicate visible copies' in item for item in report['errors']))
        self.assertIn('gap ', str(error.exception))
        self.assertIn('visible without supported_by', str(error.exception))


if __name__ == '__main__':
    unittest.main()
