"""Mouth-open states sampled from narration audio, for lip-synced character layers."""
from array import array
import math
from sys import byteorder
import wave

MOUTH_FPS = 30
_TYPECODES = {1: 'b', 2: 'h', 4: 'i'}


def mouth_states(levels):
    """'0' closed, '1' half open, '2' open; relative noise floor and two opening levels."""
    peak = max(levels, default=0)
    if not peak:
        return '0' * len(levels)
    sorted_levels = sorted(levels)
    floor = min(sorted_levels[len(levels) // 8] * 2, peak * .08)
    voiced = max(floor, peak * .035, .002)
    audible = [level for level in sorted_levels if level >= voiced]
    wide = max(voiced * 1.5, audible[len(audible) * 2 // 3]) if audible else voiced
    return ''.join('0' if level < voiced else '1' if level < wide else '2' for level in levels)


def audio_mouth_states(path, fps=MOUTH_FPS):
    """One state per 1/fps second of a PCM WAV file."""
    with wave.open(str(path), 'rb') as source:
        channels, width, rate = source.getnchannels(), source.getsampwidth(), source.getframerate()
        raw = source.readframes(source.getnframes())
    if width == 1:  # 8-bit WAV is unsigned
        raw = bytes((byte - 128) & 0xFF for byte in raw)
    typecode = _TYPECODES.get(width)
    if typecode is None:
        raise ValueError(f'Không hỗ trợ WAV {width * 8}-bit để tạo khẩu hình.')
    samples = array(typecode, raw)
    if width > 1 and byteorder != 'little':
        samples.byteswap()
    scale = float(2 ** (width * 8 - 1))
    step = max(1, round(rate / fps)) * channels
    levels = []
    for start in range(0, len(samples), step):
        window = samples[start:start + step]
        levels.append(math.sqrt(sum(value * value for value in window) / len(window)) / scale)
    return mouth_states(levels)
