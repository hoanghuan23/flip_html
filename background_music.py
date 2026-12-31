"""Background music: one of the bundled tracks per project, mixed under the narration.

The tracks in assets/music/ are synthesized by scripts/make_music.py. A project keeps
its track across edits and re-exports: the choice is a hash of the project ID, so it is
spread at random over the tracks but never changes for one video.
"""
import hashlib
import json
import os
from pathlib import Path

MUSIC_DIR = Path(__file__).resolve().parent / 'assets' / 'music'
# Tracks are normalized to -16 LUFS. At 0.2 (-14 dB) a test export measured the voice at
# -16.4 LUFS and the music alone at about -31.6 LUFS: roughly 15 dB under the narration.
DEFAULT_VOLUME = 0.2


def volume():
    try:
        value = float(os.environ.get('BACKGROUND_MUSIC_VOLUME', DEFAULT_VOLUME))
    except ValueError:
        return DEFAULT_VOLUME
    return min(max(value, 0.0), 1.0)


def tracks():
    try:
        rows = json.loads((MUSIC_DIR / 'tracks.json').read_text(encoding='utf-8'))['tracks']
    except (OSError, ValueError, KeyError):
        return []
    return [row for row in rows if (MUSIC_DIR / row['file']).is_file()]


def track_path(filename):
    """Path of a bundled track file, or None for anything else."""
    if any(row['file'] == filename for row in tracks()):
        return MUSIC_DIR / filename
    return None


def choose(key):
    rows = tracks()
    if not rows or volume() == 0:
        return None
    row = rows[int(hashlib.sha256(str(key).encode('utf-8')).hexdigest(), 16) % len(rows)]
    return {'id': row['id'], 'name': row['name'], 'url': f"/api/music/{row['file']}", 'file': row['file'],
            'volume': volume()}


def for_snapshot(snapshot):
    """The snapshot's track; snapshots made before music existed get the project's choice."""
    if not isinstance(snapshot, dict):
        return None
    music = snapshot.get('music')
    if isinstance(music, dict) and track_path(music.get('file', '')):
        return {**music, 'volume': volume()}
    if 'music' in snapshot and music is None:
        return None  # music switched off for this video
    return choose(snapshot.get('projectId') or snapshot.get('id'))


def with_music(snapshot):
    if not isinstance(snapshot, dict):
        return snapshot
    return {**snapshot, 'music': for_snapshot(snapshot)}
