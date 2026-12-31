"""Tests for the microphone, Whisper, the clipboard, the F9 key and the speaker.
Run:  python -m unittest -v test_devices

Uses the same fakes as test_nova.py, so it needs none of those devices.
"""
import contextlib
import ctypes
import io
import itertools
import types
import unittest
from unittest import mock

import numpy as np

import test_nova
from test_settings import load


def setUpModule():
    global brain, clipboard, config, ears, language
    test_nova.setUpModule()
    import brain, clipboard, config, ears, language  # noqa: E401


class DeviceTest(unittest.TestCase):
    def setUp(self):
        self.log = contextlib.redirect_stdout(io.StringIO())
        self.log.__enter__()
        self.addCleanup(self.log.__exit__, None, None, None)

    def patch(self, target, *args, **kwargs):
        patch = mock.patch.object(target, *args, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()


class Microphone(DeviceTest):
    def setUp(self):
        super().setUp()
        self.devices, self.level = [], {}       # name -> how loud the room is, or an error. Normally 0.001
        self.patch(ears, "_cached_device", "unset")
        self.patch(ears, "sd", mock.Mock(query_devices=lambda: self.devices, rec=self.record,
                                         default=mock.Mock(hostapi=0)))

    def record(self, samples, device, **options):
        level = self.level.get(self.devices[device]["name"], 0.001)
        if isinstance(level, Exception):
            raise level
        return np.full((samples, 1), level, dtype=np.float32)

    def connect(self, *names, inputs=1, hostapi=0):
        self.devices += [{"name": n, "max_input_channels": inputs, "hostapi": hostapi} for n in names]

    def chosen(self, wanted="auto", refresh=True):
        with mock.patch.object(config, "INPUT_DEVICE", wanted):
            number = ears._input_device(refresh=refresh)
        return None if number is None else self.devices[number]["name"]

    def test_the_best_one(self):
        self.connect("HyperX SoloCast", inputs=0)                             # a speaker
        self.connect("Stereo Mix (Realtek)", "Steam Streaming Microphone", "CABLE Output", "Headset (Hands-Free)",
                     "Microphone (Realtek Audio)", "Microphone (HyperX SoloCast)", "Microphone (Webcam)")
        self.connect("Microphone (USB, slow driver)", hostapi=1)
        for best in ("Microphone (HyperX SoloCast)", "Microphone (Webcam)", "Microphone (Realtek Audio)",
                     "Headset (Hands-Free)", None):                           # never Stereo Mix: that hears Nova itself
            self.assertEqual(self.chosen(), best)
            self.devices = [d for d in self.devices if d["name"] != best]

    def test_one_that_hears_nothing_is_skipped(self):
        self.connect("Microphone (HyperX SoloCast)", "Microphone (Webcam)", "Microphone (Realtek Audio)")
        self.level = {"Microphone (HyperX SoloCast)": 0.0, "Microphone (Webcam)": OSError("in use")}
        self.assertEqual(self.chosen(), "Microphone (Realtek Audio)")
        self.level["Microphone (Realtek Audio)"] = 0.0                        # all of them are muted
        self.assertEqual(self.chosen(), "Microphone (HyperX SoloCast)")

    def test_the_one_from_the_settings(self):
        self.connect("Yeti", inputs=0)
        self.connect("Microphone (HyperX SoloCast)", "Headset (Yeti)")
        self.assertEqual(self.chosen("yeti"), "Headset (Yeti)")
        self.assertEqual(self.devices.index({"name": "Headset (Yeti)", "max_input_channels": 1, "hostapi": 0}),
                         ears._cached_device)
        self.assertEqual(self.chosen("Shure"), "Microphone (HyperX SoloCast)")     # not connected

    def test_looks_again_only_when_asked(self):
        """Trying the microphones takes time and cuts off the sound of a Bluetooth headset."""
        self.connect("Microphone (Realtek Audio)")
        self.chosen()
        self.connect("Microphone (HyperX SoloCast)")
        self.assertEqual(self.chosen(refresh=False), "Microphone (Realtek Audio)")
        self.assertEqual(self.chosen(refresh=True), "Microphone (HyperX SoloCast)")


class Whisper(DeviceTest):
    def setUp(self):
        super().setUp()
        self.gpu_problem = None             # when it is used, not when it is loaded
        self.probabilities, self.text = [("en", 0.9)], "Open Spotify"
        self.loaded, self.languages = [], []
        self.patch(ears, "_model", None)
        self.patch(ears, "_on_gpu", False)
        self.patch(ears, "last_language", "en")
        self.patch(ears, "WhisperModel", self.whisper)
        self.patch(config, "WHISPER_DEVICE", "auto")
        self.setting = self.patch(language, "setting", return_value="auto")
        self.fits = {}                      # how well the text fits the sound, in each language
        self.stream = mock.Mock(read_available=0)
        self.heard = self.patch(ears._Recording, "until_quiet", return_value=True)
        self.patch(ears._Recording, "command", return_value=np.zeros(16000, np.float32))
        self.patch(ears._Recording, "goes_on", return_value=False)
        self.patch(ears._Recording, "one_breath", False)
        self.patch(ears, "get_speech_timestamps", return_value=["all of it"])
        self.patch(ears, "collect_chunks", side_effect=lambda audio, parts: ([audio], None))

    def whisper(self, size, device, **options):
        self.loaded.append(device)

        def encode(model, features):
            if device == "cuda" and self.gpu_problem:
                raise self.gpu_problem

        def detect_language(model, features):
            model.encode(features)
            return (*self.probabilities[0], self.probabilities)

        def transcribe(model, audio, language, **options):
            model.encode(audio)
            self.languages.append(language)
            return iter([types.SimpleNamespace(text=self.text, avg_logprob=self.fits.get(language, -0.3))]), None

        return type("Model", (), dict(transcribe=transcribe, encode=encode, detect_language=detect_language,
                                      feature_extractor=lambda model, audio: np.zeros((80, 101))))()

    def test_graphics_card_or_processor(self):
        for setting, problem, used in (("auto", None, "cuda"), ("cpu", None, "cpu"),
                                       ("auto", RuntimeError("no cublas"), "cpu"), ("gpu", OSError("no CUDA"), "cpu")):
            with self.subTest(setting=setting, problem=problem):
                config.WHISPER_DEVICE, self.gpu_problem = setting, problem
                self.loaded.clear()
                ears.load_best()
                self.assertEqual((self.loaded[-1], ears._on_gpu), (used, used == "cuda"))
                self.assertEqual("cuda" in self.loaded, setting != "cpu")

    def test_graphics_card_stops_working_later(self):
        """What you said is not lost, and the next command doesn't try the graphics card again."""
        ears.load_best()
        self.gpu_problem = RuntimeError("out of memory")
        self.assertEqual(ears.listen(self.stream), "Open Spotify")
        self.assertEqual(ears.listen(self.stream), "Open Spotify")
        self.assertEqual(self.loaded, ["cuda", "cpu"])

    def test_nobody_talked(self):
        """Whisper would invent something, and Nova would do that."""
        self.heard.return_value = False
        recorded = mock.Mock()
        ears.load_best()
        self.languages.clear()
        self.assertEqual(ears.listen(self.stream, on_recorded=recorded), "")
        self.assertEqual(self.languages, [])
        recorded.assert_called_once()

    def test_language(self):
        ears.load_best()
        self.text = "Spotify"          # "Open Spotify" would show that it was English
        for probabilities, last, lang in (
                ([("ro", 0.8), ("en", 0.1)], "en", "ro"),
                ([("it", 0.4), ("ro", 0.55), ("en", 0.05)], "en", "ro"),       # Nova speaks no Italian
                ([("it", 0.8), ("en", 0.1), ("ro", 0.05)], "fr", "fr"),        # not sure: the same as before
                ([("de", 1.0)], "ro", "ro")):
            with self.subTest(probabilities=probabilities, last=last):
                self.probabilities, ears.last_language = probabilities, last
                ears.listen(self.stream)
                self.assertEqual(ears.last_language, lang)
                self.assertIn(lang, self.languages)
        self.setting.return_value = "fr"                                       # chosen in the tray menu
        self.probabilities = [("en", 1.0)]
        ears.listen(self.stream)
        self.assertEqual((self.languages[-1], ears.last_language), ("fr", "fr"))

    def test_what_was_heard_before_the_beep_is_thrown_away(self):
        """Or the end of "Hey Nova" is part of your command."""
        blocks = itertools.chain([np.full((800, 1), 0.5, np.float32)], itertools.repeat(np.zeros((1600, 1), np.float32)))
        stream = mock.Mock(read_available=800, read=lambda n: (next(blocks), False))
        with ears.EarlyWords(stream) as early:
            pass
        self.assertEqual(np.abs(early.recording.audio).max(initial=0), 0)


class Clipboard(DeviceTest):
    """A fake Windows clipboard that keeps the memory it gets, like the real one."""

    def setUp(self):
        super().setUp()
        self.open, self.busy, self.refuses, self.memory = False, False, False, {}
        self.copied = None
        self.set("what you copied")
        self.patch(clipboard, "_user32", self)
        self.patch(clipboard, "_kernel32", self)
        self.patch(clipboard.time, "sleep")
        self.addCleanup(lambda: self.assertFalse(self.open, "no other program can copy now"))

    def set(self, text):
        self.copied = self.GlobalAlloc(0, 2 * 4 * (len(text) + 1))
        ctypes.memmove(self.memory[self.copied], ctypes.create_unicode_buffer(text),
                       ctypes.sizeof(ctypes.c_wchar) * (len(text) + 1))

    def text(self):
        return self.copied and ctypes.wstring_at(ctypes.addressof(self.memory[self.copied]))

    def GlobalAlloc(self, flags, size):
        if self.refuses:
            return None
        self.memory[len(self.memory) + 1] = ctypes.create_string_buffer(size)
        return len(self.memory)

    def GlobalLock(self, handle):
        return ctypes.addressof(self.memory[handle])

    def GlobalUnlock(self, handle):
        pass

    def OpenClipboard(self, window):
        self.open = not self.busy
        return self.open

    def CloseClipboard(self):
        self.open = False

    def EmptyClipboard(self):
        self.copied = None

    def GetClipboardData(self, kind):
        return self.copied

    def SetClipboardData(self, kind, handle):
        self.assertTrue(self.open)
        self.copied = handle
        return handle

    def test_there_and_back(self):
        for text in ("Notițe: ăîșțâ, déjà vu, 5 €", "one\r\ntwo", "x" * 50000, ""):
            self.assertTrue(clipboard.set_text(text))
            self.assertEqual((self.text(), clipboard.get_text()), (text, text))
        self.copied = None                                     # a picture
        self.assertEqual(clipboard.get_text(), "")

    def test_what_you_copied_stays_if_it_does_not_work(self):
        for problem in ("busy", "refuses"):
            setattr(self, problem, True)
            self.assertFalse(clipboard.set_text("the answer"))
            setattr(self, problem, False)
            self.assertEqual(self.text(), "what you copied")

    def test_answer_can_be_pasted(self):
        with mock.patch.object(brain, "_lang", "en"), mock.patch.object(clipboard.gaming, "ask") as ask:
            ask.side_effect = OSError("no model")
            clipboard.ask("Summarise it.")
            self.assertEqual(self.text(), "what you copied")   # not "I couldn't work on what you copied"
            ask.side_effect, ask.return_value = None, "The answer."
            self.assertEqual(clipboard.ask("Summarise it."), "The answer.")
            self.assertEqual(self.text(), "The answer.")
            self.assertIn("what you copied", ask.call_args.args[0])

    def test_very_long_text_still_fits_in_the_model(self):
        self.set("a" * clipboard.MAX_CHARS + "THE END")
        with mock.patch.object(clipboard.gaming, "ask", return_value="Long.") as ask:
            clipboard.ask("Summarise it.")
        self.assertIn("a" * clipboard.MAX_CHARS, ask.call_args.args[0])
        self.assertNotIn("THE END", ask.call_args.args[0])


class Hotkey(DeviceTest):
    def setUp(self):
        super().setUp()
        self.hotkey = load("hotkey")
        self.user32 = mock.Mock()
        self.user32.RegisterHotKey.return_value = 1
        patch = mock.patch("ctypes.windll.user32", self.user32)
        patch.start()
        self.addCleanup(patch.stop)

    def press(self, *messages):
        """Windows sends these messages, and then that the program ends."""
        messages = list(messages)

        def get(message, *args):
            if not messages:
                return 0
            message._obj.message = messages.pop(0)
            return 1

        self.user32.GetMessageW.side_effect = get
        self.hotkey._listen(0x78, "F9")

    def test_only_the_hotkey_counts(self):
        self.press(0x0113, 0x0100)                             # a timer, and another key
        self.assertFalse(self.hotkey.pressed.is_set())
        self.press(0x0113, 0x0312)
        self.assertTrue(self.hotkey.pressed.is_set())

    def test_used_by_another_program(self):
        self.user32.RegisterHotKey.return_value = 0
        self.press(0x0312)
        self.user32.GetMessageW.assert_not_called()
        self.assertFalse(self.hotkey.pressed.is_set())

    def test_the_key_from_the_settings(self):
        for setting, key in (("F9", 0x78), ("f1", 0x70), ("F12", 0x7B), (None, None), ("", None), ("F13", None),
                             ("Space", None)):
            with self.subTest(setting=setting), mock.patch.object(config, "HOTKEY", setting), \
                    mock.patch.object(self.hotkey, "threading") as threading:
                self.hotkey.start()
                if key is None:
                    threading.Thread.assert_not_called()
                else:
                    self.assertEqual(threading.Thread.call_args.kwargs["args"][0], key)
                    threading.Thread.return_value.start.assert_called_once()


class Speaker(DeviceTest):
    def setUp(self):
        super().setUp()
        self.sounds, self.now, self.ends = load("sounds"), 1000.0, 0.0
        self.sounds.time = mock.Mock(time=lambda: self.now, monotonic=lambda: self.now, sleep=self.sleep)
        self.sounds.sd = mock.Mock(play=self.start, stop=mock.Mock(side_effect=self.stop),
                                   get_stream=lambda: mock.Mock(active=self.now < self.ends))
        self.stop_event, self.stop_at, self.played = mock.Mock(is_set=lambda: self.now >= self.stop_at), 9e9, []

    def start(self, audio, rate):
        self.played.append(audio)
        self.ends = self.now + len(audio) / rate

    def stop(self):
        self.ends = self.now

    def sleep(self, seconds):
        self.now += seconds

    def play(self, seconds):
        return self.sounds.play(np.full(int(seconds * 1000), 0.5, np.float32), 1000, self.stop_event)

    def test_waits_until_it_is_said(self):
        started = self.now
        self.assertTrue(self.play(5))
        self.assertGreaterEqual(self.now - started, 5)
        self.sounds.sd.stop.assert_not_called()

    def test_interrupting_is_fast(self):
        self.stop_at = self.now + 2
        self.assertFalse(self.play(60))
        self.assertLess(self.now - self.stop_at, 0.5)
        self.sounds.sd.stop.assert_called_once()

    def test_sleeping_headphones_miss_nothing(self):
        """They need a moment to wake up, so something that you can't hear is played first."""
        for pause, quiet_first in ((60, True), (0.5, False)):
            self.now += pause
            self.play(1)
            start = np.abs(self.played[-1][:500]).max()
            self.assertEqual(start < 0.01, quiet_first)
            self.assertEqual((self.played[-1] == 0.5).sum(), 1000)       # everything is still in it


if __name__ == "__main__":
    unittest.main()
