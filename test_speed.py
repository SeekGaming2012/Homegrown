"""Tests for how fast Nova answers. Run:  python -m unittest -v test_speed"""
import contextlib
import importlib.util
import io
import os
import threading
import time
import unittest
from json import dumps
from unittest import mock

import numpy as np
import requests

import test_coding
import test_gaming
import test_nova


def setUpModule():
    global actions, brain, coding, ears, gaming, timing, wake
    test_coding.setUpModule()
    import actions, brain, coding, ears, gaming, timing  # noqa: E401
    wake = test_nova.wake


LOUD, QUIET = [np.full((1600, 1), v, dtype=np.float32) for v in (0.5, 0.001)]


class Microphone:
    read_available = 0

    def __init__(self, *blocks):
        self.blocks = iter(blocks)

    def read(self, n):
        return next(self.blocks), False


class Quietly(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        redirect = contextlib.redirect_stdout(self.log)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class Listening(Quietly):
    def setUp(self):
        super().setUp()
        self.heard = []                 # how many seconds Whisper got, every time
        self.addCleanup(setattr, ears, "last_language", ears.last_language)
        for patch in (mock.patch.object(ears, "_transcribe", self.transcribe),
                      mock.patch.object(ears, "_model", object())):
            patch.start()
            self.addCleanup(patch.stop)

    def transcribe(self, audio):
        self.heard.append(round(len(audio) / ears.SAMPLE_RATE, 1))
        ears.last_language = f"language {len(self.heard)}"
        if self.heard[-1] in self.fails:
            raise RuntimeError("no graphics card")
        return f"text {len(self.heard)}"

    def listen(self, *blocks, gpu=True, fails=()):
        self.heard.clear()
        self.fails = fails
        with mock.patch.object(ears, "_on_gpu", gpu), mock.patch.object(ears, "_load"):
            return ears.listen(Microphone(*blocks))

    def test_whisper_starts_during_the_silence(self):
        self.assertEqual(self.listen(*[QUIET] * 3 + [LOUD] * 5 + [QUIET] * 8), "text 1")
        self.assertEqual(self.heard, [1.2])         # 0.4 seconds of the 0.8 seconds of silence
        self.assertEqual(ears.last_language, "language 1")

    def test_you_go_on_talking(self):
        answer = self.listen(*[QUIET] * 3 + [LOUD] * 5 + [QUIET] * 5 + [LOUD] * 5 + [QUIET] * 8)
        self.assertEqual(answer, f"text {len(self.heard)}")
        self.assertIn(self.heard[-1], (2.2, 2.6))       # 2.2: a new head start, 2.6: everything
        self.assertEqual(ears.last_language, f"language {len(self.heard)}")

    def test_soft_last_word(self):
        """Too soft to count as talking, but Whisper has to hear it."""
        soft = LOUD * 0.03
        self.assertEqual(self.listen(*[QUIET] * 3 + [LOUD] * 5 + [QUIET] * 5 + [soft] + [QUIET] * 2), "text 2")
        self.assertEqual(self.heard, [1.2, 1.6])

    def test_not_on_the_processor(self):
        self.listen(*[QUIET] * 3 + [LOUD] * 5 + [QUIET] * 8, gpu=False)
        self.assertEqual(self.heard, [1.6])

    def test_head_start_fails(self):
        self.assertEqual(self.listen(*[QUIET] * 3 + [LOUD] * 5 + [QUIET] * 8, fails=[1.2]), "text 2")
        self.assertEqual(self.heard, [1.2, 1.6])

    def test_nobody_talks(self):
        self.assertEqual(self.listen(*[QUIET] * 60), "")
        self.assertEqual(self.heard, [])


class Whisper(Quietly):
    def test_slowest_part_only_once(self):
        """The language and the text come from the same sound."""
        encode = mock.Mock(side_effect=lambda features: ("encoded", features.sum()))
        model = mock.Mock(encode=encode)
        with mock.patch.object(ears, "WhisperModel", return_value=model):
            self.assertIs(ears._whisper("small"), model)
        sound = np.ones((80, 3000))
        first = model.encode(sound)
        self.assertIs(model.encode(sound.copy()), first)
        self.assertEqual(encode.call_count, 1)
        self.assertNotEqual(model.encode(sound * 2), first)
        self.assertEqual(encode.call_count, 2)

    def test_language_from_the_same_sound(self):
        model, sound = mock.Mock(), np.ones(16000, dtype=np.float32)
        model.feature_extractor.return_value = np.arange(20).reshape(2, 10)
        model.detect_language.return_value = ("it", 0.6, [("it", 0.6), ("ro", 0.35), ("en", 0.05)])
        model.transcribe.return_value = [mock.Mock(text=" Bună.")], None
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

    def test_forgetting_is_rare(self):
        again, before = 0, []
        for _ in range(40):
            self.ollama.chats.clear()
            self.say("Hello")
            now = self.text(self.ollama.chats[0])
            again += now[:len(before)] != before
            before = now
        self.assertLessEqual(again, 6)              # it was 30

    def test_last_sentence_before_the_model_is_done(self):
        said = []

        def lines():
            for piece in ('{"action": "none", "reply": "It is \\"Paris\\"', '."', "}"):
                yield dumps({"message": {"content": piece}})
                threading.Event().wait(0.05)
                seen.append(list(said))
            yield dumps({"message": {"content": ""}, "done": True, "eval_duration": 1.5e9})

        seen, response = [], mock.MagicMock(iter_lines=lines)
        response.__enter__.return_value = response
        with mock.patch.object(requests, "post", lambda *args, **kwargs: response):
            answer = brain.think_stream("What is the capital?", said.append, "en")
        self.assertEqual(answer, ('It is "Paris".', True))
        self.assertEqual(said, ['It is "Paris".'])
        self.assertEqual(seen[1], said)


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


class Reminder(test_nova.NovaTest):
    def test_no_time_after_a_command_without_an_answer(self):
        timing.start(1.0)
        self.nova_hears("Stop")
        timing.answered()
        self.assertNotIn("(answered", self.log.getvalue())


if __name__ == "__main__":
    unittest.main()
