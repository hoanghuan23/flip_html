import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.local_preview_edits import phase_edits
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
            with patch('png_assets.image_specs', return_value=[]), \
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
            with patch('png_assets.image_specs', return_value=[]), \
                    patch('backend.still_previews.phase_images', return_value=phases), \
                    patch('backend.still_previews.load_review_images', return_value=images):
                for _ in range(2):
                    rows = load_stills(output, complete=True)
                    self.assertEqual([a['id'] for a in rows[0]['assets']], ['xeko--pose-9'])
                    self.assertEqual([a['id'] for a in rows[1]['assets']], [a['id'] for a in assets])
                    self.assertTrue(all(row['complete'] for row in rows))
