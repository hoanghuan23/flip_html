"""Animation context stays scoped without losing timing, poses or continuity."""
import copy
import json
import unittest

from backend.test_graphics import graphics_script
from image_motion_ai import image_specs, phase_prompt, prompt_library
from render_style import load_render_style


class AnimationInputTests(unittest.TestCase):
    def test_phase_keeps_required_geometry_and_original_pose_ids(self):
        script = graphics_script()
        script['assets'].extend([
            {'id': 'ROOM', 'name': 'Room', 'category': 'background', 'description': 'Room floor.'},
            {'id': 'UNUSED', 'name': 'Other subject', 'category': 'object', 'description': 'UNRELATED_DESIGN'},
        ])
        script['phases'][0]['initial_state'] = 'CLOUD is visible in ROOM.'
        first = script['phases'][0]['actions'][0]
        first.update(type='morph', **{'from': {'pose': 'small'}, 'to': {'pose': 'large'}})
        script['phases'][1]['actions'][0].update(
            type='morph', **{'from': {'pose': 'large'}, 'to': {'pose': 'UNRELATED_POSE'}})
        specs = image_specs(script)
        geometry = [{'id': aid, 'bounds': [0, 0, 10, 10]} for asset in specs
                    for aid in [asset['id'], *(p['id'] for p in asset['poses'])]]
        before = copy.deepcopy(script)
        library = json.loads(prompt_library(script, geometry, index=1))
        assets = {a['id']: a for a in library['assets']}
        self.assertEqual(set(assets), {'CLOUD', 'ROOM'})
        self.assertEqual([p['id'] for p in assets['CLOUD']['poses']], ['CLOUD--pose-1', 'CLOUD--pose-2'])
        self.assertEqual({r['id'] for r in library['measured_geometry']},
                         {'CLOUD', 'CLOUD--pose-1', 'CLOUD--pose-2', 'ROOM'})
        self.assertNotIn('UNRELATED_', json.dumps(library))
        self.assertEqual(before, script)

    def test_metadata_is_removed_but_original_visual_instructions_remain(self):
        script = graphics_script()
        phase = script['phases'][0]
        phase['voiceover'] = 'UNIQUE_SPOKEN_WORDS'
        phase['source'] = {'animation': 'KEEP_ORIGINAL_STAGING', 'block': 'DROP_SOURCE_BLOCK',
                           'voiceover': 'UNIQUE_SPOKEN_WORDS'}
        phase['audio'] = {'src': 'DROP_AUDIO_PATH', 'sha256': 'DROP_AUDIO_HASH'}
        library = prompt_library(script, index=1)
        prompt = phase_prompt(script, 1, library, style_context=load_render_style('character-cartoon'))
        for expected in ('KEEP_ORIGINAL_STAGING', 'UNIQUE_SPOKEN_WORDS', 'scene-logic',
                         'MEASURED VISIBLE BOUNDS', '"duration":1.5', '"end":1.5'):
            self.assertIn(expected, prompt)
        self.assertEqual(prompt.count('UNIQUE_SPOKEN_WORDS'), 1)
        for removed in ('DROP_', 'ASSET/POSE IDS:', 'STYLE PRESET:', '"tags":'):
            self.assertNotIn(removed, prompt)

    def test_reference_retains_css_and_wrappers_without_old_contract_or_images(self):
        script = graphics_script()
        script['phases'][1]['branch_from'] = 1
        script['phases'][0]['final_state'] = 'KEEP_BRANCH_END'
        previous = ('<svg xmlns="http://www.w3.org/2000/svg" data-fingerprint="DROP_HASH">'
                    '<defs id="program-assets"><g id="CLOUD"><image href="DROP_BASE64"/></g></defs>'
                    '<desc id="scene-logic">DROP_OLD_CONTRACT</desc>'
                    '<style>KEEP_CSS</style><g id="artwork" transform="translate(2 3)">'
                    '<use id="prior" href="#CLOUD"/></g></svg>')
        library = prompt_library(script, index=2, previous=previous)
        prompt = phase_prompt(script, 2, library, previous)
        for expected in ('KEEP_CSS', 'translate(2 3)', 'KEEP_BRANCH_END'):
            self.assertIn(expected, prompt)
        self.assertNotIn('DROP_', prompt)


if __name__ == '__main__':
    unittest.main()
