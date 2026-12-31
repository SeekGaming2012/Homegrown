"""Tests for the wake word training scripts. No microphone or downloads needed."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import scipy.signal  # noqa: F401  (loaded before a test replaces sys.modules for a moment)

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

    def test_the_message_says_what_was_wrong(self):
        self.assertIn("too short", record.problem(take(1, 0.1)))
        self.assertIn("heard nothing", record.problem(np.zeros(3 * audio.RATE, dtype=np.int16)))

    def test_saved_recordings_are_found_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(audio, "RECORDINGS", folder):
            sound = take(1, 0.7)
            for name in ("hey_far_01", "hey_far_00", "talk_free"):
                audio.save(os.path.join(folder, "train", name + ".wav"), sound)
            found = audio.recordings("train", "hey")
            self.assertEqual([os.path.basename(p) for p in found], ["hey_far_00.wav", "hey_far_01.wav"])
            np.testing.assert_array_equal(audio.load(found[0]), sound)
            self.assertEqual(audio.recordings("test", "hey"), [])

    def test_short_recordings_of_other_sounds_are_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            short, long = os.path.join(folder, "short.wav"), os.path.join(folder, "long.wav")
            audio.save(short, np.ones(train.CLIP, dtype=np.int16))
            audio.save(long, np.ones(train.CLIP + 1, dtype=np.int16))
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual([len(a) for a in train.long_enough([short, long])], [train.CLIP + 1])
            self.assertIn("skipped short.wav", said.getvalue())

    def test_a_cut_off_file_of_computer_voices_is_not_used(self):
        voice = mock.Mock()
        voice.config.num_speakers = 2
        voice.synthesize.return_value = [mock.Mock(audio_int16_array=np.ones(1600, dtype=np.int16),
                                                   sample_rate=audio.RATE)]
        piper = mock.Mock()
        piper.PiperVoice.load.return_value = voice
        rng = np.random.default_rng(0)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(train, "DATA", folder), \
                mock.patch.dict(sys.modules, piper=piper), contextlib.redirect_stdout(io.StringIO()):
            with mock.patch.object(train.np, "savez", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                train.speak_all("wake", ["hey nova"], 3, rng)
            self.assertEqual(len(train.speak_all("wake", ["hey nova"], 3, rng)), 3)       # made again
            voice.synthesize.reset_mock()
            self.assertEqual(len(train.speak_all("wake", ["hey nova"], 3, rng)), 3)       # from the file
            voice.synthesize.assert_not_called()

    def test_training_starts_from_the_model_nova_uses(self):
        try:
            import onnx  # noqa: F401
            import onnxruntime
            import torch
        except ImportError:
            self.skipTest("needs torch, onnx and onnxruntime")
        x = np.random.default_rng(0).normal(size=(8, 16, 96)).astype(np.float32)
        session = onnxruntime.InferenceSession(train.CURRENT, providers=["CPUExecutionProvider"])
        expected = session.run(None, {session.get_inputs()[0].name: x})[0]
        with torch.no_grad():
            found = torch.sigmoid(train.start_from(train.CURRENT)(torch.from_numpy(x))).numpy()
        np.testing.assert_allclose(found, expected, atol=1e-4)

    def test_varied_clips_keep_the_end_of_the_wake_word(self):
        rng = np.random.default_rng(1)
        for seconds in (0.5, 1.0, 3.0):
            for _ in range(20):
                out = train.vary(take(0, 3)[:int(seconds * audio.RATE)], rng, [])
                self.assertEqual((len(out), out.dtype), (train.CLIP, np.int16))
                self.assertGreater(np.abs(out[-audio.RATE // 2:].astype(int)).max(), 0)


if __name__ == "__main__":
    unittest.main()
