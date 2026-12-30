import math
from pathlib import Path
import struct
import tempfile
import unittest
import wave

from backend.mouth import MOUTH_FPS, audio_mouth_states, mouth_states


def write_wav(path, segments, *, rate=12000, channels=1, width=2):
    """segments: list of (seconds, amplitude 0..1) of a 220 Hz tone (0 = silence)."""
    frames = bytearray()
    index = 0
    full = 2 ** (width * 8 - 1) - 1
    for seconds, amplitude in segments:
        for _ in range(int(seconds * rate)):
            value = int(full * amplitude * math.sin(2 * math.pi * 220 * index / rate))
            index += 1
            for _ in range(channels):
                if width == 1:
                    frames.append((value + 128) & 0xFF)
                else:
                    frames += struct.pack('<h', value)
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(channels)
        output.setsampwidth(width)
        output.setframerate(rate)
        output.writeframes(bytes(frames))


class MouthStatesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_silence_keeps_the_mouth_closed(self):
        self.assertEqual(mouth_states([0, 0, 0]), '000')
        self.assertEqual(mouth_states([]), '')

    def test_speech_opens_the_mouth_and_pauses_close_it(self):
        path = self.root / 'speech.wav'
        write_wav(path, [(.5, 0), (.5, .2), (.5, .8), (.5, 0)])
        states = audio_mouth_states(path)
        self.assertEqual(len(states), 2 * MOUTH_FPS)
        quarter = MOUTH_FPS // 2
        self.assertEqual(set(states[:quarter - 1]), {'0'})
        self.assertEqual(set(states[-quarter + 1:]), {'0'})
        quiet, loud = states[quarter + 1:2 * quarter - 1], states[2 * quarter + 1:3 * quarter - 1]
        self.assertEqual(set(quiet), {'1'})
        self.assertNotIn('0', loud)
        self.assertGreater(loud.count('2'), len(loud) // 2)

    def test_stereo_and_8_bit_audio_have_the_same_timing(self):
        mono, stereo, low = (self.root / name for name in ('mono.wav', 'stereo.wav', 'low.wav'))
        segments = [(.4, 0), (.4, .6), (.4, 0)]
        write_wav(mono, segments)
        write_wav(stereo, segments, channels=2)
        write_wav(low, segments, width=1)
        expected = audio_mouth_states(mono)
        self.assertEqual(audio_mouth_states(stereo), expected)
        self.assertEqual(len(audio_mouth_states(low)), len(expected))
        self.assertEqual(audio_mouth_states(low)[:10], '0' * 10)


if __name__ == '__main__':
    unittest.main()
