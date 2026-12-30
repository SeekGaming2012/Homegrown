"""Tests for the wake word training scripts. No microphone, downloads or torch needed."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "training"))
import audio  # noqa: E402
import record  # noqa: E402
import train  # noqa: E402


def take(start, seconds, loudness=3000):
    """3 seconds of quiet with a sound in it."""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 10, 3 * audio.RATE)
    a, b = int(start * audio.RATE), int((start + seconds) * audio.RATE)
    x[a:b] += rng.normal(0, loudness, b - a)
    return np.clip(x, -32768, 32767).astype(np.int16)


class TrainingTest(unittest.TestCase):
    def test_find_speech(self):
        start, end = audio.find_speech(take(1, 0.7))
        self.assertAlmostEqual(start / audio.RATE, 1, delta=0.03)
        self.assertAlmostEqual(end / audio.RATE, 1.7, delta=0.03)
        self.assertIsNone(audio.find_speech(np.zeros(audio.RATE, dtype=np.int16)))

    def test_bad_takes_are_recorded_again(self):
        self.assertIsNone(record.problem(take(1, 0.7)))
        self.assertIsNone(record.problem(take(1, 0.7, loudness=200)))
        for bad in (take(1, 0.1), take(0.2, 2.5), take(2.6, 0.4), take(1, 0.7, loudness=0),
                    take(1, 0.7, loudness=30000), np.zeros(3 * audio.RATE, dtype=np.int16)):
            self.assertIsNotNone(record.problem(bad))

    def test_varied_clips_keep_the_end_of_the_wake_word(self):
        rng = np.random.default_rng(1)
        for seconds in (0.5, 1.0, 3.0):
            for _ in range(20):
                out = train.vary(take(0, 3)[:int(seconds * audio.RATE)], rng, [])
                self.assertEqual((len(out), out.dtype), (train.CLIP, np.int16))
                self.assertGreater(np.abs(out[-audio.RATE // 2:].astype(int)).max(), 0)


if __name__ == "__main__":
    unittest.main()
