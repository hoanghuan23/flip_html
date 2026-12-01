import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.local_preview_edits import phase_edits
from generate_kurzge import write_phase
from backend.still_previews import load_stills


class PreviewEditTests(unittest.TestCase):
    def test_including_exact_pose_ids_keeps_variants_of_the_same_asset_in_one_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / 'kich_ban.json').write_text('{}')
            (output / 'assets.meta.json').write_text(json.dumps({'fingerprint': 'a' * 64}))
            (output / 'preview_edits.json').write_text(json.dumps({
                'version': 1, 'revision': 'a' * 64,
                'phases': {'2': {'includedImageIds': ['medical--pose-8', 'medical--pose-11']}},
            }))
            assets = [{'id': aid, 'assetId': 'medical', 'pose': aid} for aid in
                      ('medical', 'medical--pose-8', 'medical--pose-11', 'medical--pose-12')]
            phases = [{'id': str(i), 'assets': assets} for i in (1, 2)]
            images = {asset['id']: (None, {'size': [32, 32], 'sha256': 'b' * 64}) for asset in assets}
            with patch('image_motion_ai.image_specs', return_value=[]), \
                    patch('backend.still_previews.phase_images', return_value=phases), \
                    patch('backend.still_previews.load_review_images', return_value=images):
                rows = load_stills(output, complete=True)
            self.assertEqual([a['id'] for a in rows[0]['assets']], [a['id'] for a in assets])
            self.assertEqual([a['id'] for a in rows[1]['assets']], ['medical--pose-8', 'medical--pose-11'])
            self.assertTrue(rows[1]['complete'])

    def test_gallery_excludes_one_pose_without_removing_other_poses_or_phases(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / 'kich_ban.json').write_text('{}')
            (output / 'assets.meta.json').write_text(json.dumps({'fingerprint': 'a' * 64}))
            (output / 'preview_edits.json').write_text(json.dumps({
                'version': 1, 'revision': 'a' * 64,
                'phases': {'1': {'excludedAssets': ['xeko--pose-5', 'ui_overlay']}},
            }))
            assets = [{'id': aid, 'assetId': base, 'pose': aid} for aid, base in [
                ('xeko--pose-5', 'xeko'), ('xeko--pose-9', 'xeko'), ('ui_overlay', 'ui_overlay'),
            ]]
            phases = [{'id': str(i), 'assets': assets} for i in (1, 2)]
            images = {asset['id']: (None, {'size': [32, 32], 'sha256': 'b' * 64}) for asset in assets}
            with patch('image_motion_ai.image_specs', return_value=[]), \
                    patch('backend.still_previews.phase_images', return_value=phases), \
                    patch('backend.still_previews.load_review_images', return_value=images):
                for _ in range(2):
                    rows = load_stills(output, complete=True)
                    self.assertEqual([a['id'] for a in rows[0]['assets']], ['xeko--pose-9'])
                    self.assertEqual([a['id'] for a in rows[1]['assets']], [a['id'] for a in assets])
                    self.assertTrue(all(row['complete'] for row in rows))

    def test_republishing_cached_svg_keeps_local_photo_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            revision = 'a' * 64
            (output / 'preview_edits.json').write_text(json.dumps({
                'version': 1, 'revision': revision, 'phases': {
                    '1': {'excludedAssets': ['ui_overlay']},
                    '2': {'illustrations': [{'number': 2, 'start': 1.8, 'end': 8.35,
                                              'bounds': [875, 175, 850, 750]}]},
                },
            }))
            svg = f'<svg data-fingerprint="{revision}"></svg>'
            phase = {'name': 'Dog', 'duration': 23.1667}
            for _ in range(2):
                write_phase(output, 2, phase, svg, {}, references={2: 'data:image/jpeg;base64,eA=='})
                page = (output / 'phase_2.html').read_text()
                self.assertEqual(page.count('id="preview-edit-illustrations"'), 1)
                self.assertIn('data:image/jpeg;base64,eA==', page)
                self.assertIn('dispatchEvent(new CustomEvent("preview-seek"', page)
                self.assertIn(svg, page)
                self.assertNotIn('<image', (output / 'phase_2.svg').read_text())
            self.assertEqual(phase_edits(output, 1, revision)['excludedAssets'], ['ui_overlay'])
            self.assertEqual(phase_edits(output, 2, 'b' * 64), {})

    def test_invalid_photo_time_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            revision = 'a' * 64
            (output / 'preview_edits.json').write_text(json.dumps({
                'version': 1, 'revision': revision, 'phases': {
                    '1': {'illustrations': [{'number': 2, 'start': 1, 'end': 50,
                                              'bounds': [875, 175, 850, 750]}]},
                },
            }))
            with self.assertRaises(ValueError):
                write_phase(output, 1, {'name': 'Dog', 'duration': 23},
                            f'<svg data-fingerprint="{revision}"></svg>', {}, references={2: 'data:image/png;base64,eA=='})
