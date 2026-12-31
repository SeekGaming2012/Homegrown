"""Tests for the wake word scoring and wake_tune.py. They need no Windows and no microphone.
Run:  python -m unittest -v test_wake
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

import wake_tune
from wakescore import FRAME, Scorer, has_wake_word


class FakeDetector:
    """Hears "Hey Nova" in every loud chunk."""

    def __init__(self, scores=None):
        self.scores, self.heard = scores, []

    def reset(self):
        pass

    def predict(self, pcm):
        self.heard.append(pcm)
        return self.scores or {"hey_nova": 0.9 if np.abs(pcm).max() > 8000 else 0.0, "hey_jarvis": 0.01}


def chunk(peak):
    return np.full((FRAME, 1), peak, dtype=np.float32)


class Boost(unittest.TestCase):
    def setUp(self):
        self.detector = FakeDetector()
        self.scorer = Scorer(self.detector)

    def hear(self, peak, seconds=0.08):
        for _ in range(round(seconds / 0.08)):
            self.scorer.score(chunk(peak))
        return self.scorer.gain

    def test_loud_noise_is_forgotten_after_two_seconds(self):
        """The boost used to need more than 30 seconds to come back."""
        self.assertEqual(self.hear(0.05), 8.0)
        self.assertEqual(self.hear(1.0), 1.0)
        self.assertEqual(self.hear(0.05, seconds=1.0), 1.0)
        self.assertEqual(self.hear(0.05, seconds=1.04), 8.0)

    def test_boost_stays_steady_during_the_phrase(self):
        """Between "Hey" and "Nova" it is quiet for a moment."""
        self.hear(0.2)
        self.assertAlmostEqual(self.hear(0.01, seconds=1.0), 2.5, places=5)

    def test_never_turns_down_and_never_boosts_silence(self):
        self.assertEqual(self.hear(0.9), 1.0)
        self.assertEqual(Scorer(self.detector).gain, 1.0)
        self.assertEqual(self.hear(0.001, seconds=3), 1.0)

    def test_what_the_detector_gets(self):
        self.scorer.score(chunk(0.1))
        pcm = self.detector.heard[-1]
        self.assertEqual((pcm.dtype, pcm.shape), (np.int16, (FRAME,)))
        self.assertAlmostEqual(pcm.max() / 32767, 0.5, places=3)

    def test_says_which_phrase_it_was(self):
        scorer = Scorer(FakeDetector({"hey_nova": 0.2, "hey_jarvis": 0.7}))
        self.assertEqual(scorer.score(chunk(0.1)), ("Hey Jarvis", 0.7))


class OwnVoice(unittest.TestCase):
    """Nova's own "Hey Nova" from the speakers must not interrupt Nova."""

    def setUp(self):
        fakes = {"piper": types.SimpleNamespace(PiperVoice=mock.Mock()), "sounds": mock.Mock()}
        spec = importlib.util.spec_from_file_location("real_mouth", os.path.join(wake_tune.HERE, "mouth.py"))
        self.mouth = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, fakes):
            spec.loader.exec_module(self.mouth)
        self.said, self.now = [], 100.0
        self.interrupt = None

        def synthesize(text, wav):
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            self.text = text

        def play(audio, rate, stop):
            self.said.append((self.text, self.mouth.saying_wake_word()))
            return self.text != self.interrupt

        self.mouth._voice_for = lambda lang: mock.Mock(synthesize_wav=synthesize)
        self.mouth.sounds.play = play
        self.mouth.time = mock.Mock(monotonic=lambda: self.now)

    def test_which_texts_have_it(self):
        for text in ("Say hey Nova.", "HEY, NOVA!", "Hey! Nova here.", "Zi \"Hey Nova\" oricând", "Hey Jarvis works too"):
            self.assertTrue(has_wake_word(text), text)
        for text in ("I'm Nova.", "Hey there.", "They Nova", "Hey Novak", "Hey, now", ""):
            self.assertFalse(has_wake_word(text), text)

    def test_only_that_sentence_is_ignored(self):
        self.assertTrue(self.mouth.speak("I'm here. Say hey Nova to stop me."))
        self.assertEqual(self.said, [("I'm here.", False), ("Say hey Nova to stop me.", True)])
        self.assertTrue(self.mouth.saying_wake_word())       # the echo
        self.now += 1.1
        self.assertFalse(self.mouth.saying_wake_word())

    def test_normal_answers_are_not_cut_up(self):
        self.mouth.speak("One. Two.")
        self.assertEqual(self.said, [("One. Two.", False)])

    def test_interrupting_stops_the_rest(self):
        self.interrupt = "I'm here."
        self.assertFalse(self.mouth.speak("I'm here. Say hey Nova."))
        self.assertEqual(len(self.said), 1)

    def test_the_icon_knows_when_nova_talks(self):
        states = []

        @contextlib.contextmanager
        def talking():
            states.append(True)
            yield
            states.append(False)

        self.mouth.talking = talking
        self.mouth.sounds.play = lambda *args: self.assertEqual(states, [True])
        self.mouth.speak("Reminder: call mum.")
        self.assertEqual(states, [True, False])

    def test_a_voice_that_fails_does_not_keep_ignoring_you(self):
        self.mouth.sounds.play = mock.Mock(side_effect=OSError("no speaker"))
        with self.assertRaises(OSError):
            self.mouth.speak("Say hey Nova.")
        self.now += 1.1
        self.assertFalse(self.mouth.saying_wake_word())


class Tuning(unittest.TestCase):
    def test_one_phrase_is_one_wake_up(self):
        phrase = [0.0, 0.4, 0.9, 0.8, 0.0]
        self.assertEqual(wake_tune.wake_ups(phrase, 0.3), 1)
        self.assertEqual(wake_tune.wake_ups(phrase, 0.9), 0)        # wake.py needs MORE than the threshold
        self.assertEqual(wake_tune.wake_ups(phrase + [0.0] * 30 + phrase, 0.3), 2)

    def test_suggestion(self):
        said = [[0.0, 0.95], [0.0, 0.62], [0.0, 0.05]]
        rows = wake_tune.table(said, other=[[0.0, 0.42, 0.0]])
        self.assertEqual(rows[4], (0.3, 2, 1))
        self.assertEqual(wake_tune.suggest(rows), (0.6, 2, 0))       # still catches both, no accidents

    def test_no_suggestion_when_nothing_works(self):
        self.assertIsNone(wake_tune.suggest(wake_tune.table([[0.05]], [[0.8]])))

    def run_report(self, said, other):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(wake_tune, "SAID", os.path.join(folder, "said")), \
                mock.patch.object(wake_tune, "OTHER", os.path.join(folder, "other")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            for where, audio in ((wake_tune.SAID, said), (wake_tune.OTHER, other)):
                if audio is not None:
                    wake_tune._save(where, audio)
            if said is not None:
                with open(os.path.join(wake_tune.SAID, "broken.wav"), "wb") as f:
                    f.write(b"not a sound")
            wake_tune.report(FakeDetector())
        return out.getvalue()

    def test_report_from_real_files(self):
        said = np.concatenate([chunk(0.01)] * 10 + [chunk(0.5)] * 5)
        other = np.full((FRAME * 20, 1), 0.01, dtype=np.float32)
        text = self.run_report(said, other)
        self.assertIn("best 0.90 (Hey Nova)", text)
        self.assertIn("broken.wav: skipped", text)
        self.assertIn("Suggestion: WAKE_THRESHOLD = 0.85", text)
        self.assertIn("It catches 1 of 1, with 0 accidental wake-ups.", text)

    def test_report_without_recordings(self):
        self.assertIn("python wake_tune.py record", self.run_report(None, None))


if __name__ == "__main__":
    unittest.main()
