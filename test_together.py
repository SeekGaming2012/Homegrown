"""Tests for whole conversations with everything on: modes, reminders and interrupting. Run:  python -m unittest -v test_together

Uses the fakes from test_nova.py and test_gaming.py.
"""
import threading
import unittest
from unittest import mock

import numpy as np
import requests

import test_gaming
import test_nova
from test_settings import load


def setUpModule():
    global wake, gaming, ears
    test_gaming.setUpModule()
    wake = test_nova.wake
    import ears
    import gaming


class FromCodingToGaming(test_gaming.GamingTest):
    def test_normal_whisper_comes_back_if_the_small_model_does_not_load(self):
        """Coding mode has the small Whisper too, and turns off first."""
        self.addCleanup(setattr, gaming, "coding", False)
        with mock.patch("coding.busy", return_value=False), mock.patch("coding._is_open", return_value=False):
            ears.switch(True)
            gaming.coding = True
            self.ollama.down = True
            self.assertEqual(self.say("Gaming mode"), "Gaming mode is off. I couldn't load the small model.")
        self.assertFalse(gaming.coding)
        self.assertEqual((ears._model.size, ears._gaming), (test_gaming.config.WHISPER_SIZE, False))


class SaidByItself(test_nova.NovaTest):
    """What Nova says without a question, like a reminder, while something else happens."""

    def test_nothing_else_talks_during_the_error_message(self):
        self.model = {"Hello": requests.ConnectionError("ollama is off")}
        free, speak = [], self.speak

        def look(text, lang="en"):
            t = threading.Thread(target=lambda: free.append(gaming.lock.acquire(blocking=False)))
            t.start()
            t.join()
            return speak(text, lang)

        with mock.patch.object(wake, "speak", look):
            self.nova_hears("Hello")
        self.assertEqual((self.said, free), (["Sorry, something went wrong."], [False]))

    def test_f9_stops_a_reminder(self):
        self.addCleanup(wake.hotkey.pressed.clear)
        self.model = {"What time is it?": test_nova.TIME}
        for key, hushed in ((True, 1), (False, 0)):        # "Hey Nova" may be the echo of the reminder
            with self.subTest(f9=key), mock.patch.object(wake.mouth, "hush", side_effect=wake.mouth.STOP.set) as hush:
                self.said.clear()
                if key:
                    wake.hotkey.pressed.set()
                self.nova_hears("What time is it?")
                self.assertEqual(hush.call_count, hushed)
                self.assertRegex(self.said[0], "^It's ")   # and your answer isn't silenced


class Hush(unittest.TestCase):
    def setUp(self):
        self.now, self.ends, self.started = 1000.0, 0.0, []
        self.sounds = load("sounds")
        self.sounds.time = mock.Mock(time=lambda: self.now, monotonic=lambda: self.now, sleep=self.sleep)
        self.sounds.sd = mock.Mock(play=self.play, stop=self.stop,
                                   get_stream=lambda: mock.Mock(active=self.now < self.ends))
        self.mouth = load("mouth", piper=mock.Mock(), sounds=self.sounds)

    def play(self, audio, rate):
        self.ends = self.now + len(audio) / rate

    def stop(self):
        self.ends = self.now

    def sleep(self, seconds):
        self.now += seconds
        self.mouth.hush()                # you press F9 while this sound plays

    def test_only_a_voice_that_you_can_hear(self):
        self.mouth.hush()                                                    # nothing is playing
        self.assertFalse(self.mouth.STOP.is_set())
        self.sounds.beep((1000, 200))                                        # the beep before a reminder
        self.assertFalse(self.mouth.STOP.is_set())
        self.assertFalse(self.sounds.play(np.zeros(60000), 1000, self.mouth.STOP))
        self.assertTrue(self.mouth.STOP.is_set())
        self.assertFalse(self.sounds.speaking)


if __name__ == "__main__":
    unittest.main()
