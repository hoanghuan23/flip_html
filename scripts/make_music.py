"""Synthesize the bundled background-music tracks: python3 scripts/make_music.py

Every track is generated from code (no samples, no third-party recordings), so the
repository owns it outright. Each one is a whole number of bars and its reverb and
release tails wrap round to the start, so it loops without a click. Randomness is
seeded: running the script again gives the same files.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import wave

import numpy as np

RATE = 44100
OUT = Path(__file__).resolve().parents[1] / 'assets' / 'music'
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}
QUALITY = {'': [0, 4, 7], 'm': [0, 3, 7], '7': [0, 4, 7, 10], 'm7': [0, 3, 7, 10], 'maj7': [0, 4, 7, 11],
           'sus2': [0, 2, 7], 'add9': [0, 4, 7, 14]}

TRACKS = [
    {'id': 'nhe-nhang', 'name': 'Nhẹ nhàng', 'mood': 'lo-fi thư giãn', 'bpm': 80, 'seed': 11, 'swing': .16,
     'chords': ['Am7', 'Dm7', 'G7', 'Cmaj7'], 'keys': 'piano', 'lead': 'bell', 'drums': 'lofi', 'pad': .5},
    {'id': 'tuoi-sang', 'name': 'Tươi sáng', 'mood': 'pop tích cực', 'bpm': 112, 'seed': 23, 'swing': 0,
     'chords': ['C', 'G', 'Am', 'F'], 'keys': 'pluck', 'lead': 'pluck', 'drums': 'pop', 'pad': .35},
    {'id': 'kham-pha', 'name': 'Khám phá', 'mood': 'tài liệu, điện ảnh nhẹ', 'bpm': 90, 'seed': 37, 'swing': 0,
     'chords': ['Dm', 'A#', 'F', 'C'], 'keys': 'arp', 'lead': 'bell', 'drums': 'soft', 'pad': .9},
    {'id': 'nhip-tin', 'name': 'Nhịp tin', 'mood': 'bản tin, công nghệ', 'bpm': 120, 'seed': 41, 'swing': 0,
     'chords': ['Em', 'C', 'G', 'D'], 'keys': 'pulse', 'lead': None, 'drums': 'news', 'pad': .5},
    {'id': 'vui-nhon', 'name': 'Vui nhộn', 'mood': 'hoạt hình, vui tươi', 'bpm': 104, 'seed': 53, 'swing': .12,
     'chords': ['F', 'A#', 'C7', 'F'], 'keys': 'marimba', 'lead': 'marimba', 'drums': 'bouncy', 'pad': .2},
]
BARS = 24  # six rounds of the four-chord progression: about 48–72 s before the loop repeats


def freq(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def chord_notes(name, octave=4):
    root = name[:2] if len(name) > 1 and name[1] == '#' else name[:1]
    return [12 * (octave + 1) + NOTE[root] + step for step in QUALITY[name[len(root):]]]


def envelope(n, attack, decay, sustain, release_at=None):
    t = np.arange(n) / RATE
    env = np.where(t < attack, t / max(attack, 1e-4), sustain + (1 - sustain) * np.exp(-(t - attack) / decay))
    if release_at is not None:
        env *= np.clip(1 - (t - release_at) / .25, 0, 1)
    return env


def tone(midi, seconds, kind):
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    f = freq(midi)
    if kind == 'piano':
        wave_ = sum(np.sin(2 * np.pi * f * k * t) * a for k, a in ((1, 1), (2, .45), (3, .2), (4, .08)))
        return wave_ * envelope(n, .005, .7, .0) * .55
    if kind == 'bell':
        wave_ = np.sin(2 * np.pi * f * t + 1.8 * np.sin(2 * np.pi * f * 3.5 * t) * np.exp(-t * 6))
        return wave_ * envelope(n, .003, .45, 0) * .4
    if kind == 'pluck':
        wave_ = sum(np.sin(2 * np.pi * f * k * t) / k * np.exp(-t * 5 * k) for k in range(1, 7))
        return wave_ * envelope(n, .002, .3, 0) * .7
    if kind == 'marimba':
        wave_ = np.sin(2 * np.pi * f * t) + .35 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t * 30)
        return wave_ * envelope(n, .002, .18, 0) * .7
    if kind == 'pulse':
        wave_ = np.tanh(2.2 * np.sin(2 * np.pi * f * t)) + .3 * np.sin(2 * np.pi * f * 2.005 * t)
        return wave_ * envelope(n, .004, .09, 0) * .35
    if kind == 'pad':
        detune = [np.sin(2 * np.pi * f * d * t + d * 7) for d in (.996, 1, 1.004)]
        wave_ = sum(detune) / 3 + .25 * np.sin(2 * np.pi * f * 2 * t)
        return wave_ * envelope(n, .8, 1.5, .8, seconds - .3) * .22
    if kind == 'bass':
        wave_ = np.sin(2 * np.pi * f * t) + .25 * np.sin(2 * np.pi * f * 2 * t)
        return wave_ * envelope(n, .01, .5, .5, seconds - .08) * .6
    raise ValueError(kind)


def drum(kind, rng):
    if kind == 'kick':
        n = int(.35 * RATE); t = np.arange(n) / RATE
        return np.sin(2 * np.pi * (45 * t + 90 * (1 - np.exp(-t * 28)) / 28)) * np.exp(-t * 9) * .7
    if kind == 'snare':
        n = int(.22 * RATE); t = np.arange(n) / RATE
        return (rng.standard_normal(n) * .6 + np.sin(2 * np.pi * 190 * t) * .5) * np.exp(-t * 22) * .3
    if kind == 'clap':
        n = int(.2 * RATE); t = np.arange(n) / RATE
        bursts = sum(np.exp(-np.maximum(t - d, 0) * 60) * (t >= d) for d in (0, .011, .022))
        return highpass(rng.standard_normal(n), .7) * bursts * .14
    if kind == 'hat':
        n = int(.05 * RATE); t = np.arange(n) / RATE
        return highpass(rng.standard_normal(n), .92) * np.exp(-t * 70) * .07
    if kind == 'shaker':
        n = int(.09 * RATE); t = np.arange(n) / RATE
        return highpass(rng.standard_normal(n), .85) * np.sin(np.pi * t / .09) * .045
    raise ValueError(kind)


def highpass(x, a):
    y = np.empty_like(x); prev_x = prev_y = 0.0
    for i, v in enumerate(x):
        prev_y = a * (prev_y + v - prev_x); prev_x = v; y[i] = prev_y
    return y


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / RATE)
    y = np.empty_like(x); state = 0.0
    for i, v in enumerate(x):
        state = (1 - a) * v + a * state; y[i] = state
    return y


DRUM_PATTERNS = {  # 16 steps per bar
    'lofi': {'kick': [0, 7, 10], 'snare': [4, 12], 'hat': [0, 2, 4, 6, 8, 10, 12, 14]},
    'pop': {'kick': [0, 4, 8, 12], 'clap': [4, 12], 'hat': [2, 6, 10, 14], 'shaker': list(range(16))},
    'soft': {'kick': [0, 10], 'shaker': [2, 6, 10, 14]},
    'news': {'kick': [0, 4, 8, 12], 'snare': [4, 12], 'hat': list(range(0, 16, 2)), 'shaker': [1, 3, 5, 7, 9, 11, 13, 15]},
    'bouncy': {'kick': [0, 6, 8], 'clap': [4, 12], 'shaker': list(range(0, 16, 2))},
}


def render(track):
    rng = np.random.default_rng(track['seed'])
    beat = 60 / track['bpm']; bar = 4 * beat; step = beat / 4
    length = int(round(BARS * bar * RATE))
    buses = {name: np.zeros(length + 6 * RATE) for name in ('music', 'drums')}

    def add(bus, signal, at, gain=1.0):
        start = int(round(at * RATE))
        buses[bus][start:start + len(signal)] += signal * gain

    def at_step(bar_index, s):  # swing delays every off-beat sixteenth
        return bar_index * bar + s * step + (track['swing'] * step if s % 2 else 0)

    motif = None
    for b in range(BARS):
        chord = track['chords'][b % len(track['chords'])]
        notes = chord_notes(chord)
        root = notes[0] - 24
        # Bass: root on 1, fifth or octave pushes.
        for s, midi in ((0, root), (8, root + (7 if rng.random() < .5 else 12)), (14, root)):
            if s == 14 and rng.random() < .5:
                continue
            add('music', tone(midi, step * (6 if s == 0 else 4), 'bass'), at_step(b, s), .5)
        if track['pad']:
            for midi in notes:
                add('music', tone(midi, bar + .3, 'pad'), b * bar, track['pad'])
        keys = track['keys']
        if keys == 'piano':
            for s in (0, 6, 10):
                for midi in notes:
                    add('music', tone(midi, 1.4, 'piano'), at_step(b, s) + rng.uniform(0, .012), .32)
        elif keys == 'pluck':
            for s in range(0, 16, 2):
                add('music', tone(notes[(s // 2) % len(notes)] + 12, .4, 'pluck'), at_step(b, s), .3)
        elif keys == 'arp':
            seq = notes + [notes[0] + 12, notes[1] + 12]
            for s in range(16):
                add('music', tone(seq[(s * 3) % len(seq)] + 12, .5, 'bell'), at_step(b, s), .16)
        elif keys == 'pulse':
            for s in range(0, 16, 2):
                add('music', tone(notes[0] + (12 if s % 8 == 6 else 0), .2, 'pulse'), at_step(b, s), .55)
                add('music', tone(notes[1], .2, 'pulse'), at_step(b, s), .3)
        elif keys == 'marimba':
            for s in (0, 3, 6, 8, 11, 14):
                add('music', tone(notes[(s // 3) % len(notes)], .5, 'marimba'), at_step(b, s), .4)
        # Lead: a seeded two-bar motif over chord tones, repeated with small variations;
        # silent in the first round so the loop opens gently.
        if track['lead'] and b >= len(track['chords']):
            if motif is None or b % 8 == 0:
                motif = [(s, int(rng.integers(0, 3)), int(rng.integers(0, 2))) for s in range(0, 32, 2)
                         if rng.random() < (.55 if s % 4 == 0 else .25)]
            half = (b % 2) * 16
            for s, degree, octave in motif:
                if half <= s < half + 16 and rng.random() > .12:
                    midi = chord_notes(chord, 5)[degree] + 12 * octave * (track['lead'] != 'bell')
                    add('music', tone(midi, .6, track['lead']), at_step(b, s - half), .32)
        for name, steps in DRUM_PATTERNS[track['drums']].items():
            for s in steps:
                if name in ('hat', 'shaker') and rng.random() < .1:
                    continue
                add('drums', drum(name, rng), at_step(b, s), rng.uniform(.85, 1.0))

    music = lowpass(buses['music'], 5200 if track['keys'] != 'pulse' else 7000)
    # Small room: a few feedback delays; tails past the end wrap to the start below.
    wet = np.zeros_like(music)
    for delay, gain in ((.031, .5), (.047, .42), (.071, .35), (.113, .28)):
        d = int(delay * RATE)
        echo = music.copy()
        for _ in range(6):
            echo = np.concatenate([np.zeros(d), echo[:-d]]) * gain
            wet += echo
    # Drums stay soft and dull: under narration, bright noise competes with the voice's consonants.
    mix = music + .35 * lowpass(wet, 3000) + .45 * lowpass(buses['drums'], 7000)
    loop = mix[:length].copy()
    tail = mix[length:]
    loop[:len(tail)] += tail  # seamless: what rings past the last bar sounds at the first
    stereo = np.stack([loop, np.roll(loop, int(.012 * RATE)) * .97 + loop * .03])  # light width
    return stereo / np.max(np.abs(stereo)) * .89, BARS * bar


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for track in TRACKS:
        audio, seconds = render(track)
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / 'raw.wav'
            with wave.open(str(raw), 'wb') as output:
                output.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
                output.writeframes((audio.T * 32767).astype('<i2').tobytes())
            target = OUT / f"{track['id']}.ogg"
            # Opus in Ogg trims its encoder padding, so the loop stays gapless (MP3 adds silence).
            # Same loudness for every track, so one mix level suits them all.
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(raw), '-af',
                            'loudnorm=I=-16:TP=-1.5:LRA=11', '-ar', '48000',
                            '-c:a', 'libopus', '-b:a', '128k', str(target)], check=True)
        rows.append({'id': track['id'], 'name': track['name'], 'mood': track['mood'], 'bpm': track['bpm'],
                     'file': target.name, 'loopSeconds': round(seconds, 4)})
        print(target, f'{seconds:.1f}s')
    (OUT / 'tracks.json').write_text(json.dumps({
        'note': 'Generated by scripts/make_music.py; synthesized in code, free to use.',
        'tracks': rows}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
