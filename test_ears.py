"""Tests for how Nova records what you say: when it starts and stops, and what it does with words during the beep.
No microphone and no Whisper needed. Run:  python -m unittest test_ears
"""
import contextlib
import io
import time
import unittest
from unittest import mock

import numpy as np

import test_nova

ears = wake = None


def setUpModule():
    global ears, wake
    test_nova.setUpModule()
    unittest.addModuleCleanup(test_nova.unittest.doModuleCleanups)
    wake = test_nova.wake
    ears = wake.ears


class Mic:
    """Gives these sounds, one after the other: (seconds, how loud). Then silence."""
    read_available = 0

    def __init__(self, *sounds):
        self.audio = np.concatenate([np.full(int(round(s * 16000)), loud, dtype=np.float32) for s, loud in sounds])
        self.at = 0
        self.beep_until = None      # it can't be read faster than that

    def read(self, n):
        while self.beep_until is not None and self.seconds >= self.beep_until:
            time.sleep(0.001)
        piece = self.audio[self.at:self.at + n]
        self.at += n
        return np.concatenate([piece, np.zeros(n - len(piece), dtype=np.float32)])[:, None], False

    @property
    def seconds(self):
        return self.at / 16000


class HearingTest(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        out = contextlib.redirect_stdout(self.log)
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        self.given = []            # every recording that Whisper got
        self.whisper = lambda audio: f"{len(audio) / 16000:.1f}"
        for patch in (mock.patch.object(ears, "_transcribe", self.transcribe), mock.patch.object(ears, "_model", 1)):
            patch.start()
            self.addCleanup(patch.stop)

    def transcribe(self, audio):
        self.given.append(audio)
        return self.whisper(audio)

    def record(self, mic, wait=None):
        recording = ears._Recording(mic)
        return recording, recording.until_quiet(wait)


class StartAndStop(HearingTest):
    def test_talking_before_the_recording_starts(self):
        """Nova took your voice for the background noise then, and heard nothing."""
        recording, heard = self.record(Mic((1.2, 0.5)))
        self.assertTrue(heard)
        self.assertAlmostEqual(recording.started, 0, delta=0.1)

    def test_quiet_microphone(self):
        self.assertTrue(self.record(Mic((0.5, 0), (1.2, 0.002)))[1])

    def test_a_click_is_not_talking(self):
        mic = Mic((0.5, 0), (0.03, 0.5), (1.5, 0), (1, 0.5))
        recording, heard = self.record(mic)
        self.assertTrue(heard)
        self.assertGreater(mic.seconds, 3)               # it still waited for you
        self.assertFalse(self.record(Mic((0.5, 0), (0.03, 0.5)))[1])

    def test_end_of_speech_is_before_the_silence(self):
        with mock.patch.object(ears.time, "time", return_value=100.0):
            self.record(Mic((0.3, 0), (0.5, 0.5)))
        self.assertAlmostEqual(ears.speech_ended, 100 - ears.SILENCE_TO_STOP, delta=0.11)

    def test_soft_voices_in_the_background_do_not_keep_it_going(self):
        mic = Mic((1, 0.5), (10, 0.05))
        with mock.patch.object(ears, "_is_speech", lambda audio: np.ones(min(len(audio) // 512, 48), dtype=bool)):
            self.record(mic)
        self.assertLess(mic.seconds, 2)

    def test_limits(self):
        for silence, seconds, talked in ((3, 23, True), (4.5, 24.5, True), (60, 5, False)):
            recording, heard = self.record(Mic((silence, 0), (30, 0.5)))
            self.assertEqual(heard, talked)
            self.assertAlmostEqual(recording.seconds, seconds, delta=0.2)
        self.assertAlmostEqual(self.record(Mic((1, 0)), wait=2)[0].seconds, 2, delta=0.01)


class GoingOn(HearingTest):
    def listen(self, mic, busy, **options):
        """busy: how many seconds of sound Whisper needs."""
        def is_alive(thread):
            return mic.seconds - self.stopped < busy

        def recorded():
            self.stopped = mic.seconds
            self.times += 1
        self.times = 0
        with mock.patch.object(ears._InBackground, "is_alive", is_alive):
            return ears.listen(mic, on_recorded=recorded, **options)

    def test_a_pause_while_whisper_is_busy(self):
        ears.last_language = "ro"
        text = self.listen(Mic((1, 0.5), (0.9, 0), (1, 0.5)), busy=0.5)
        self.assertEqual(len(self.given), 2)
        self.assertGreater(float(text), 2.9)                 # all of it
        self.assertEqual(self.times, 2)
        self.assertEqual(ears.last_language, "ro")

    def test_microphone_is_read_until_whisper_is_done(self):
        """A slow Whisper can need seconds. The microphone only remembers a moment."""
        mic = Mic((1, 0.5), (0.9, 0), (4, 0.5))
        read_until = []

        def wait(thread, result=ears._InBackground.result):
            read_until.append(mic.seconds)
            return result(thread)
        with mock.patch.object(ears._InBackground, "result", wait):
            self.listen(mic, busy=3)
        self.assertGreater(read_until[0], 1.7 + 2.9)

    def test_no_pause_costs_nothing(self):
        mic = Mic((1, 0.5))
        self.listen(mic, busy=0)
        self.assertLess(mic.seconds, 1.9)
        self.assertEqual(len(self.given), 1)

    def test_talking_to_someone_else_later(self):
        """On a slow PC Whisper needs seconds. What you say then has nothing to do with your command."""
        self.listen(Mic((1, 0.5), (2.2, 0), (2, 0.5)), busy=4)
        self.assertEqual(len(self.given), 1)

    def test_nothing_said(self):
        self.assertEqual(self.listen(Mic((1, 0)), busy=1), "")
        self.assertEqual(self.given, [])

    def test_error_in_whisper(self):
        self.whisper = mock.Mock(side_effect=ValueError("broken"))
        with self.assertRaises(ValueError):
            self.listen(Mic((1, 0.5)), busy=0)

    def test_graphics_card_stops_working(self):
        self.whisper = mock.Mock(side_effect=[RuntimeError("cublas64_12.dll"), "open Steam"])
        with mock.patch.object(ears, "_on_gpu", True), mock.patch.object(ears, "_load") as load:
            self.assertEqual(self.listen(Mic((1, 0.5)), busy=0), "open Steam")
        load.assert_called_once_with(gpu=False)


class DuringTheBeep(HearingTest):
    NOVA = np.full(19200, 0.4, dtype=np.float32)      # 1.2 seconds with "Hey Nova" in it

    def hear(self, mic, just_heard=None, beep=1.0, busy=0.4):
        """Beep for a second, then listen. busy: how many seconds of sound Whisper needs."""
        def recorded():
            self.stopped = mic.seconds
        mic.beep_until = beep
        with ears.EarlyWords(mic, just_heard) as early:
            while mic.seconds < beep:
                time.sleep(0.001)
            mic.beep_until = None
        with mock.patch.object(ears._InBackground, "is_alive", lambda thread: mic.seconds - self.stopped < busy):
            return ears.listen(mic, on_recorded=recorded, early=early)

    def test_in_one_breath(self):
        """"Hey Nova, open Steam", without waiting for the beep."""
        self.whisper = lambda audio: "Hei Nova, open Steam."
        self.assertEqual(self.hear(Mic((0.8, 0.5)), self.NOVA), "open Steam.")
        self.assertGreaterEqual(len(self.given[0]), 16000 * 2)         # with the "Hey Nova", so nothing is cut in half

    def test_a_moment_after_the_wake_word(self):
        self.hear(Mic((0.6, 0), (0.8, 0.5)), self.NOVA)
        self.assertLess(len(self.given[0]), 16000 * 2)                 # without the "Hey Nova"
        self.assertGreaterEqual(np.count_nonzero(self.given[0]), 0.8 * 16000 - 10)

    def test_the_end_of_nova_is_no_command(self):
        for voice_goes_on in (0, 0.1, 0.2):
            self.assertEqual(self.hear(Mic((voice_goes_on, 0.5)), self.NOVA), "")
        self.assertEqual(self.given, [])

    def test_nova_wakes_up_at_the_hey(self):
        """The rest of "Hey Nova" is no command, and what you say after the beep still is."""
        for before, pause in ((0, 1.0), (0, 3), (0.6, 3)):      # sometimes even before the "Hey"
            self.given.clear()
            self.whisper = lambda audio: "Hey Nova." if len(self.given) == 1 else "open Steam"
            with self.subTest(before=before, pause=pause):
                self.assertEqual(self.hear(Mic((before, 0), (0.8, 0.5), (pause, 0), (1, 0.3)), self.NOVA), "open Steam")
                self.assertEqual(len(self.given), 2)
                self.assertGreaterEqual(np.count_nonzero(self.given[1] == np.float32(0.3)), 16000)

    def test_command_while_whisper_is_busy_with_the_wake_word(self):
        """A slow Whisper needs seconds for the "Hey Nova". A command you said in that time counts too, all of it."""
        for pause, seconds in ((2.5, 0.8), (2, 3.5)):
            self.given.clear()
            self.whisper = lambda audio: "Hey Nova." if len(self.given) == 1 else "open Steam"
            with self.subTest(pause=pause, seconds=seconds):
                mic = Mic((0.8, 0.5), (pause, 0), (seconds, 0.3))
                self.assertEqual(self.hear(mic, self.NOVA, busy=6), "open Steam")
                self.assertGreaterEqual(np.count_nonzero(self.given[1] == np.float32(0.3)), seconds * 16000 - 10)

    def test_only_the_wake_word(self):
        self.whisper = lambda audio: "Hey Nova."
        mic = Mic((0.8, 0.5))
        self.assertEqual(self.hear(mic, self.NOVA), "")
        self.assertEqual(len(self.given), 1)
        self.assertLess(mic.seconds, 9)

    def test_waiting_for_the_beep_still_works(self):
        mic = Mic((3, 0), (1, 0.5))
        self.hear(mic, self.NOVA)
        self.assertEqual(np.count_nonzero(self.given[0]), 16000)
        self.assertLess(len(self.given[0]), 16000 * 2.3)

    def test_five_seconds_from_the_beep(self):
        mic = Mic((1, 0))
        self.hear(mic, self.NOVA)
        self.assertGreaterEqual(mic.seconds, 6)

    def test_interrupting_at_the_hey(self):
        """While Nova talks it doesn't keep the sound of the wake word, but the rest of it is still no command."""
        nothing = np.zeros(0, dtype=np.float32)
        self.whisper = lambda audio: "Nova." if len(self.given) == 1 else "open Steam"
        self.assertEqual(self.hear(Mic((0.9, 0.5), (1.5, 0), (1, 0.3)), nothing), "open Steam")
        self.assertEqual(len(self.given), 2)
        self.given.clear()
        self.whisper = lambda audio: "Nova."
        mic = Mic((0.9, 0.5))
        self.assertEqual(self.hear(mic, nothing), "")          # nothing after it: it gives up, once
        self.assertEqual(len(self.given), 1)
        self.assertLess(mic.seconds, 9)

    def test_microphone_fails_during_the_beep(self):
        mic = mock.Mock(read_available=0)
        mic.read.side_effect = test_nova.PortAudioError("headset off")
        with self.assertRaises(test_nova.PortAudioError):              # run_forever reconnects then
            with ears.EarlyWords(mic):
                pass

    def answer(self, mic, says, beep=1.0):
        """Nova asks "are you sure?", beeps for a second, and gets this answer. What does it do?"""
        def listening_sound(ms):
            mic.beep_until = beep
            while mic.seconds < beep and time.time() < give_up:       # nobody reads it: the sound piles up
                mic.at += 0 if ears_open else 1600
                time.sleep(0.001)
            mic.read_available = 0 if ears_open else mic.at
            mic.at, mic.beep_until = mic.at if ears_open else 0, None
        give_up = time.time() + 5
        ears_open = []
        real = ears.EarlyWords.__enter__

        def enter(early):
            ears_open.append(early)
            return real(early)
        self.whisper = lambda audio: says
        wake.brain.pending_action = "close_game_fc_27"
        with mock.patch.object(ears.EarlyWords, "__enter__", enter), \
                mock.patch.object(wake, "_listening_sound", listening_sound), \
                mock.patch.object(wake, "_thinking_sound"), mock.patch.object(wake, "speak") as speak, \
                mock.patch.object(wake.tray, "set_state"), \
                mock.patch.object(wake.brain, "confirmed", return_value="Game closed.") as confirmed:
            wake.confirm_pending(mic)
        self.assertEqual(speak.call_args[0][0], "Game closed." if confirmed.called else "Okay, I'll leave it open.")
        return confirmed.called

    def test_a_quick_yes_during_the_beep(self):
        self.assertTrue(self.answer(Mic((0.2, 0), (0.5, 0.5)), "Yes."))
        self.assertEqual(np.count_nonzero(self.given[0]), 8000)        # all of it, and nothing cut in half

    def test_a_yes_after_the_beep(self):
        self.assertTrue(self.answer(Mic((2, 0), (0.5, 0.5)), "Yes."))

    def test_a_quick_no_leaves_the_game_open(self):
        self.assertFalse(self.answer(Mic((0.2, 0), (0.5, 0.5)), "No."))

    def test_no_answer_leaves_the_game_open(self):
        mic = Mic((1, 0))
        self.assertFalse(self.answer(mic, "Yes."))
        self.assertEqual(self.given, [])
        self.assertGreaterEqual(mic.seconds, 6)                        # five seconds from the beep

    def woken_up(self, reminder=0.0):
        """What Nova already heard when it starts to record. reminder: seconds until Nova is done saying it."""
        seen = []

        class Early:
            def __init__(self, stream, just_heard=None):
                seen.append(just_heard)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

        class Lock:
            def __enter__(self):
                time.sleep(reminder)

            def __exit__(self, *exc):
                pass
        with mock.patch.object(ears, "EarlyWords", Early), mock.patch.object(wake, "listen", return_value=""), \
                mock.patch.object(wake, "speak"), mock.patch.object(wake, "_warm_up"), \
                mock.patch.object(wake, "_input_device", lambda refresh=False: 1), \
                mock.patch.object(wake.sd, "InputStream", test_nova.FakeStream), \
                mock.patch.object(wake.detector, "predict",
                                  side_effect=[{"hey_nova": 0.0}] * 30 + [{"hey_nova": 1.0}, KeyboardInterrupt]), \
                mock.patch.object(wake.gaming, "lock", Lock()):
            with contextlib.suppress(KeyboardInterrupt):
                wake.run_forever()
        return seen

    def test_nova_records_from_the_wake_word_on(self):
        self.assertEqual([len(audio) for audio in self.woken_up()], [15 * 1280])

    def test_a_reminder_is_no_command(self):
        """"Hey Nova" during a reminder waits for its end, and then the microphone still has the reminder."""
        self.assertEqual(self.woken_up(reminder=0.3), [None])


class ChoosingTheLanguage(unittest.TestCase):
    def understand(self, probs, written, last="en"):
        """probs: what Whisper thinks of the sound. written: {language: (text, how well it fits)}."""
        def transcribe(audio, language, **options):
            self.tried.append(language)
            text, fit = written[language]
            return iter([mock.Mock(text=" " + text, avg_logprob=fit)] if text else []), None
        self.tried = []
        model = mock.Mock(transcribe=transcribe)
        model.feature_extractor.return_value = np.zeros((2, 10))
        model.detect_language.return_value = ("en", 0.5, list(probs.items()))
        with mock.patch.multiple(ears, _model=model, last_language=last, get_speech_timestamps=lambda audio: ["part"],
                                 collect_chunks=lambda audio, parts: ([audio], None)), \
                mock.patch.object(ears.language, "setting", return_value="auto"), \
                contextlib.redirect_stdout(io.StringIO()):
            return ears._transcribe(np.zeros(16000, dtype=np.float32)), ears.last_language

    def test_sure(self):
        self.assertEqual(self.understand({"ro": 0.6, "it": 0.3}, {"ro": ("Mai tare.", -0.5)}), ("Mai tare.", "ro"))
        self.assertEqual(self.tried, ["ro"])

    def test_long_command_fits_in_whisper(self):
        """The hints and the first part of the text can be 227 word pieces, and Whisper takes 448 in all."""
        for seconds, limit in ((2, 40), (20.5, 200), (30, 200)):
            model = mock.Mock()
            model.transcribe.return_value = [], None
            with mock.patch.object(ears, "_model", model):
                ears._write_down(np.zeros(int(seconds * 16000), dtype=np.float32), "ro")
            self.assertEqual(model.transcribe.call_args.kwargs["max_new_tokens"], limit)

    def test_not_sure(self):
        written = {"en": ("The skin is Spotify", -0.79), "ro": ("Deschide Spotify.", -0.41),
                   "fr": ("Lesquina Spotify.", -0.83)}
        self.assertEqual(self.understand({"es": 0.19, "en": 0.15, "ro": 0.14}, written), ("Deschide Spotify.", "ro"))

    def test_a_tie_stays_in_your_language(self):
        written = {"en": ("Da.", -0.5), "ro": ("Da.", -0.55), "fr": ("Da.", -0.56)}
        for last in ("en", "ro", "fr"):
            self.assertEqual(self.understand({"ru": 0.9}, written, last)[1], last)

    def test_english_with_an_accent(self):
        """From the log on a real PC: both became Romanian, because that fitted the sound a little better."""
        written = {"en": ("Timer.", -0.72), "ro": ("Timer.", -0.60), "fr": ("Timer.", -0.80)}
        self.assertEqual(self.understand({"en": 0.19, "ro": 0.11, "fr": 0.05}, written), ("Timer.", "en"))
        written = {"en": ("Set a timer.", -0.57), "ro": ("Set a timer.", -0.51), "fr": ("Set a timer.", -0.59)}
        for last in ("en", "ro"):
            self.assertEqual(self.understand({"en": 0.02, "ro": 0.01, "fr": 0.0}, written, last)[1], "en")

    def test_another_language_after_english(self):
        """What Whisper really wrote for a Romanian and a French voice."""
        for probs, written, lang in (
                ({"en": 0.03, "ro": 0.042, "fr": 0.016}, {"en": ("What are you doing?", -0.67),
                 "ro": ("Ce mai faci?", -0.38), "fr": ("Que mai faç ?", -0.76)}, "ro"),
                ({"en": 0.154, "ro": 0.006, "fr": 0.338}, {"en": ("Love.", -0.79), "ro": ("Da.", -0.52),
                 "fr": ("Deux.", -0.86)}, "ro"),
                ({"en": 0.053, "ro": 0.001, "fr": 0.024}, {"en": ("Alright.", -0.9), "ro": ("Arrête.", -0.62),
                 "fr": ("Arrête.", -0.38)}, "fr")):
            self.assertEqual(self.understand(probs, written), (written[lang][0], lang))

    def test_invented_commands(self):
        for text, fit, command in (("Coding mode on.", -0.97, ""), ("Coding mode on.", -0.3, "Coding mode on."),
                                   ("Open WhatsApp.", -0.8, "Open WhatsApp."), ("Cough. Cough.", -1.02, ""),
                                   ("Turn it up. Open Spotify. Open Spotify.", -0.7, ""),
                                   ("What time is it? " * 4, -0.2, ""), ("Yes, yes, yes.", -0.2, "Yes, yes, yes.")):
            self.assertEqual(self.understand({"en": 0.9}, {"en": (text, fit)}), (command, "en"))

    def test_only_noise(self):
        nothing = {"en": ("", 0), "ro": ("", 0), "fr": ("", 0)}
        self.assertEqual(self.understand({"cy": 0.4}, nothing, "ro"), ("", "ro"))


class WithoutTheWakeWord(unittest.TestCase):
    def test_wake_word_goes(self):
        for said, command in {"Hey Nova, open Steam.": "open Steam.", "Hei, Nova. Cât e ceasul?": "Cât e ceasul?",
                              "Et Nova active le mode jeu": "active le mode jeu", "Nova open Steam": "open Steam",
                              "Hey Jarvis, stop": "stop", "Hey Nova.": "",
                              "Hé Nova, stop": "stop", "Hi Nova. Stop, Nova.": "Stop, Nova.",
                              # your command, with the name after it
                              "Stop, Nova.": "Stop, Nova.", "Taci, Nova": "Taci, Nova", "Oui, Nova": "Oui, Nova",
                              "Da, Nova.": "Da, Nova.", "Open Nova settings": "Open Nova settings",
                              "Stop, Jarvis": "Stop, Jarvis",
                              # not the wake word
                              "Open Novak's page": "Open Novak's page", "Open the Nova app": "Open the Nova app",
                              "Is Nova's voice new?": "Is Nova's voice new?"}.items():
            self.assertEqual(ears._without_wake_word(said), command)


if __name__ == "__main__":
    unittest.main()
