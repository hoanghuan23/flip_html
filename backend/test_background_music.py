import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import background_music
from background_music import choose, for_snapshot, tracks, with_music
from render_hyperframes import prepare_music


class BackgroundMusicTests(unittest.TestCase):
    def test_five_bundled_tracks_are_looping_ogg_files(self):
        rows = tracks()
        self.assertEqual(len(rows), 5)
        for row in rows:
            self.assertTrue(row['file'].endswith('.ogg'))
            self.assertGreater(row['loopSeconds'], 40)

    def test_choice_is_stable_per_project_and_spread_over_tracks(self):
        self.assertEqual(choose('project-a'), choose('project-a'))
        picked = {choose(f'project-{n}')['id'] for n in range(60)}
        self.assertEqual(picked, {row['id'] for row in tracks()})

    def test_old_snapshots_get_the_project_track_and_null_keeps_music_off(self):
        old = {'id': 'a' * 32, 'projectId': 'p1', 'phases': []}
        self.assertEqual(for_snapshot(old)['id'], choose('p1')['id'])
        self.assertEqual(with_music(old)['music'], for_snapshot(old))
        self.assertIsNone(for_snapshot({**old, 'music': None}))
        self.assertIsNone(with_music(None))
        stored = {**old, 'music': choose('other')}
        self.assertEqual(for_snapshot(stored)['id'], choose('other')['id'])

    def test_volume_comes_from_the_environment_and_zero_turns_music_off(self):
        with patch.dict(os.environ, {'BACKGROUND_MUSIC_VOLUME': '0.3'}):
            self.assertEqual(choose('p')['volume'], .3)
        with patch.dict(os.environ, {'BACKGROUND_MUSIC_VOLUME': '0'}):
            self.assertIsNone(choose('p'))
        self.assertEqual(background_music.volume(), background_music.DEFAULT_VOLUME)

    def test_only_bundled_files_are_served(self):
        from fastapi.testclient import TestClient
        from backend.app import create_app
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'AGENT_DATABASE_URL': ''}):
                client = TestClient(create_app(Path(directory)))
            name = tracks()[0]['file']
            response = client.get('/api/music/' + name)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'audio/ogg')
            self.assertEqual(client.get('/api/music/tracks.json').status_code, 404)
            self.assertEqual(client.get('/api/music/..%2F..%2Fbackground_music.py').status_code, 404)

    def test_export_track_loops_to_the_video_length_at_background_level(self):
        source = background_music.MUSIC_DIR / tracks()[0]['file']
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'music.wav'
            loop = tracks()[0]['loopSeconds']
            prepare_music(source, target, 100, .2)
            self.assertLess(loop, 100)  # longer than one pass of the track
            probe = json.loads(subprocess.run(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(target)],
                capture_output=True, text=True, check=True).stdout)
            self.assertAlmostEqual(float(probe['format']['duration']), 100, delta=.001)
            stats = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(target), '-af', 'ebur128',
                                    '-f', 'null', '-'], capture_output=True, text=True).stderr
            loudness = float(stats.rsplit('I:', 1)[1].split('LUFS')[0])
            self.assertLess(loudness, -28)  # tracks are -16 LUFS; 0.2 puts them about 14 dB lower


if __name__ == '__main__':
    unittest.main()
