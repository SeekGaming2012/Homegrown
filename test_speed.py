"""Tests for how fast Nova answers. Run:  python -m unittest -v test_speed"""
import contextlib
import gc
import importlib.util
import io
import os
import threading
import time
import unittest
import weakref
from unittest import mock

import numpy as np

import test_coding
import test_gaming
import test_nova


def setUpModule():
    global actions, brain, coding, ears, gaming, timing, wake
    test_coding.setUpModule()
    import actions, brain, coding, ears, gaming, timing  # noqa: E401
    wake = test_nova.wake


class Quietly(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        redirect = contextlib.redirect_stdout(self.log)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class Whisper(Quietly):
    class Model:
        """Like the real one: transcribe() and detect_language() use encode()."""

        def __init__(self, *args, **options):
            self.encoded = 0

        def feature_extractor(self, audio):
            return np.append(audio, 0)[None]

        def encode(self, features):
            self.encoded += 1
            return features.sum()

        def detect_language(self, features):
            self.encode(features)
            return "ro", 0.9, [("ro", 0.9)]

        def transcribe(self, audio, language, **options):
            return [mock.Mock(text=f"{language} {self.encode(audio[None]):.0f}", avg_logprob=-0.2)], None

    def hear(self, *sounds):
        with mock.patch.multiple(ears, last_language="en", get_speech_timestamps=lambda audio: ["all of it"],
                                 collect_chunks=lambda audio, parts: ([audio], None)), \
                mock.patch.object(ears.language, "setting", return_value="auto"):
            return [ears._transcribe(np.full(10, sound)) for sound in sounds]

    def test_slowest_part_only_once(self):
        """The language and the text come from the same sound."""
        with mock.patch.object(ears, "_model", self.Model()):
            self.assertEqual(self.hear(1, 2, 2), ["ro 10", "ro 20", "ro 20"])
            self.assertEqual(ears._model.encoded, 3)            # without it: 6

    def test_old_model_makes_room_right_away(self):
        """Gaming mode and coding mode need its place on the graphics card."""
        with mock.patch.object(ears, "WhisperModel", self.Model), \
                mock.patch.multiple(ears, _model=None, _on_gpu=False, _gaming=False):
            gc.disable()                # Python would find it some time later
            self.addCleanup(gc.enable)
            ears._load(gpu=True)
            for gaming_mode in (True, False, True):
                self.hear(1)
                old = weakref.ref(ears._model)
                with mock.patch.object(ears, "load_best", lambda: ears._load(gpu=True)):
                    ears.switch(gaming_mode)
                self.assertIsNone(old())

    def test_language_from_the_same_sound(self):
        model, sound = mock.Mock(), np.ones(16000, dtype=np.float32)
        model.feature_extractor.return_value = np.arange(20).reshape(2, 10)
        model.detect_language.return_value = ("ro", 0.55, [("ro", 0.55), ("it", 0.4), ("en", 0.05)])
        model.transcribe.return_value = [mock.Mock(text=" Bună.", avg_logprob=-0.2)], None
        with mock.patch.multiple(ears, _model=model, last_language="en", get_speech_timestamps=lambda audio: ["part"],
                                 collect_chunks=lambda audio, parts: ([audio[:8000]], None)), \
                mock.patch.object(ears.language, "setting", return_value="auto"):
            self.assertEqual(ears._transcribe(sound), "Bună.")
            self.assertEqual(ears.last_language, "ro")
        self.assertEqual(model.detect_language.call_args.kwargs["features"].shape, (2, 9))
        self.assertEqual(len(model.transcribe.call_args.args[0]), 8000)       # the silent parts are gone

    def test_no_speech(self):
        with mock.patch.multiple(ears, _model=None, get_speech_timestamps=lambda audio: []):
            self.assertEqual(ears._transcribe(np.zeros(16000, dtype=np.float32)), "")


class Sounds(Quietly):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("real_sounds", os.path.join(test_nova.HERE, "sounds.py"))
        self.sounds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.sounds)
        self.now, self.played = 100.0, []
        self.stream = mock.Mock(active=True)
        self.sounds.time = mock.Mock(time=lambda: self.now, monotonic=lambda: self.now, sleep=self.sleep)
        self.sounds.sd = mock.Mock(play=self.play, get_stream=lambda: self.stream, PortAudioError=OSError)
        timing.forget()

    def play(self, audio, rate):
        self.played.append(round(len(audio) / rate, 2))
        self.until = self.now + len(audio) / rate
        self.stream.active = True

    def sleep(self, seconds):
        self.now += seconds
        self.stream.active = self.now < self.until

    def test_answer_does_not_wait_for_the_headphones(self):
        self.sounds.beep((880, 100), tail=0.1, awake=True)
        self.assertEqual(self.played, [0.8 + 0.2 + 30])
        self.assertAlmostEqual(self.now, 101.0, delta=0.1)          # but it returned after the beep
        self.now += 10                                              # you talk
        started = self.now
        self.sounds.beep((500, 90), tail=0.2, awake=True)
        self.assertAlmostEqual(self.now - started, 0.29, delta=0.05)
        self.stream.abort.assert_called_once()
        self.now += 5                                               # the model thinks
        self.sounds.play(np.ones(22050, dtype=np.float32), 22050)
        self.assertEqual(self.played[1:], [0.29 + 30, 1.5])         # nothing had to wake up again
        self.now += 5
        self.sounds.beep((880, 100), tail=0)
        self.assertEqual(self.played[-1], 0.9)                      # now they are asleep

    def test_silence_that_plays_is_cut_off_first(self):
        """Otherwise the sound library first waits for its last bit."""
        self.sounds.beep((880, 100), awake=True)
        self.stream.abort.assert_not_called()
        self.stream.abort.side_effect = lambda: self.played.append("cut off")
        self.sounds.beep((880, 100), tail=0)
        self.assertEqual(self.played[1:], ["cut off", 0.1])
        self.sounds.beep((880, 100), tail=0)
        self.assertEqual(self.played[1:], ["cut off", 0.1, 0.1])    # this time there was nothing to cut off

    def test_headphones_that_were_disconnected(self):
        """The silence that kept them awake stopped, so the new ones have to wake up first."""
        self.sounds.beep((880, 100), awake=True)
        self.stream.active = False
        self.sounds.beep((880, 100), tail=0)
        self.assertEqual(self.played[-1], 0.9)

    def test_line_in_the_log(self):
        with mock.patch.object(timing, "time", self.sounds.time):
            timing.start(self.now - 0.8)
            timing.done("silence")
            self.now += 0.5
            timing.done("thinking")
            self.sounds.beep((500, 90), tail=0, awake=True)         # a beep is not the answer
            self.sounds.play(np.ones(100, dtype=np.float32), 22050, threading.Event())
            self.sounds.play(np.ones(100, dtype=np.float32), 22050, threading.Event())    # the second sentence
        lines = self.log.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"^\(answered 2\.\ds after you stopped talking: "
                                   r"silence 0\.8, thinking 0\.5, sound 0\.\d\)$")


class Thinking(test_gaming.GamingTest):
    def text(self, chat):
        return [m["content"] for m in chat["messages"]]

    def test_reads_the_conversation_while_you_talk(self):
        """Ollama only reads what is different from the last time, so the start must be exactly the same."""
        for _ in range(brain.MAX_MESSAGES + brain.FORGET_AT_ONCE):
            self.ollama.chats.clear()
            brain.warm_up()
            self.say("Hello")
            early, question = self.ollama.chats
            self.assertEqual(self.text(question)[:-1], self.text(early))
            self.assertEqual(early["options"], {**question["options"], "num_predict": 1})
            self.assertEqual((early["model"], early["think"]), (question["model"], question["think"]))

    def test_code_from_coding_mode_is_left_out_both_times(self):
        self.say("Hello")
        brain.history[-1]["code"] = "print()"
        self.test_reads_the_conversation_while_you_talk()

    def test_starts_with_something_you_said(self):
        brain.history += [{"role": role, "content": f"{role} {n}"} for n in range(16) for role in ("user", "assistant")]
        brain.history.append({"role": "user", "content": "Hello"})
        brain._trim_history()
        self.assertEqual(brain.history[1]["role"], "user")
        self.assertLessEqual(len(brain.history), brain.MAX_MESSAGES + 1)

    def test_model_that_is_not_ready(self):
        self.ollama.installed.clear()
        with contextlib.redirect_stdout(io.StringIO()) as log:
            brain.warm_up()
        self.assertNotIn("model ready", log.getvalue())

    def test_forgetting_is_rare(self):
        again, before = 0, []
        for _ in range(40):
            self.ollama.chats.clear()
            self.say("Hello")
            now = self.text(self.ollama.chats[0])
            again += now[:len(before)] != before
            before = now
        self.assertLessEqual(again, 6)              # it was 30


PARIS = "Paris. It is in France."       # what the fake Qwen always answers


class CodingMode(test_coding.CodingTest):
    def checks(self):
        return sum(call.startswith("ps") for call in self.lm.calls)

    def test_check_while_you_talk(self):
        self.turn_on()
        self.lm.calls.clear()
        wake._warm_up()
        self.assertEqual(self.checks(), 1)
        self.assertEqual((self.say("Hello"), self.checks()), (PARIS, 1))
        self.assertEqual((self.say("Hello"), self.checks()), (PARIS, 2))       # only good for one question

    def test_old_check_is_not_used(self):
        self.turn_on()
        wake._warm_up()
        coding._checked = time.monotonic() - 31, coding._checked[1]
        self.lm.loaded.clear()
        self.assertEqual(self.say("Hello"), coding.NOT_THERE)

    def test_model_that_is_gone_is_noticed(self):
        self.turn_on()
        self.lm.loaded.clear()
        wake._warm_up()
        self.assertEqual(self.say("Hello"), coding.NOT_THERE)


class WholeCommand(test_nova.NovaTest):
    def setUp(self):
        super().setUp()
        self.prepared = []
        patch = mock.patch.object(wake.mouth, "prepare", self.prepared.append)
        patch.start()
        self.addCleanup(patch.stop)

    def test_everything_starts_while_you_talk(self):
        ready, at_that_moment = threading.Event(), []

        def listen(*args, **kwargs):
            at_that_moment.append((ready.wait(5), wait_for(lambda: self.prepared == ["en"])))
            ears.last_language = "ro"
            return self.listen(*args, **kwargs)

        with mock.patch.object(wake, "listen", listen), mock.patch.object(wake, "_warm_up", ready.set):
            self.nova_hears("Next song")
        self.assertEqual(at_that_moment, [(True, True)])
        self.assertTrue(wait_for(lambda: self.prepared == ["en", "ro"]), self.prepared)

    def test_no_time_after_an_answer_that_failed(self):
        """A reminder later on would get the time of that answer."""
        for problem in (test_nova.PortAudioError("speaker gone"), OSError("no voice")):
            with self.subTest(problem=problem), \
                    mock.patch.object(wake, "speak", side_effect=problem), \
                    mock.patch.object(wake, "listen", self.listen_and_start_the_clock):
                self.nova_hears("Next song")
                timing.answered()
                self.assertNotIn("(answered", self.log.getvalue())

    def listen_and_start_the_clock(self, *args, **kwargs):
        timing.start(1.0)
        return self.listen(*args, **kwargs)

    def test_no_time_after_a_command_without_an_answer(self):
        timing.start(1.0)
        self.nova_hears("Stop")
        timing.answered()
        self.assertNotIn("(answered", self.log.getvalue())


def wait_for(condition):
    for _ in range(500):
        if condition():
            return True
        threading.Event().wait(0.01)
    return False


class EveryStep(Quietly):
    def test_line_from_your_last_word_to_the_first_one(self):
        """The real listen() and the real mouth.py, one after the other."""
        spec = importlib.util.spec_from_file_location("real_mouth", os.path.join(test_nova.HERE, "mouth.py"))
        mouth = importlib.util.module_from_spec(spec)
        with mock.patch.dict("sys.modules", piper=mock.Mock()):
            spec.loader.exec_module(mouth)

        def synthesize(text, wav):
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)

        mouth._voice_for = lambda lang: mock.Mock(synthesize_wav=synthesize)
        mouth.sounds = mock.Mock(play=lambda audio, rate, stop: timing.answered())
        with mock.patch.multiple(ears, _model=object(), speech_ended=time.time() - 0.8, _transcribe=lambda audio: "Hi",
                                 _Recording=mock.Mock(return_value=mock.Mock(audio=[], woke_up=0, goes_on=lambda busy: False))):
            ears.listen(mock.Mock(read_available=0))
        mouth.speak("Hello.")
        self.assertRegex(self.log.getvalue(), r"\(answered 0\.8s after you stopped talking: silence 0\.8, "
                                              r"Whisper 0\.0, thinking 0\.0, voice 0\.0, sound 0\.0\)")


if __name__ == "__main__":
    unittest.main()
