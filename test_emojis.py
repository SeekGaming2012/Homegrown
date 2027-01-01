"""Tests for keeping emojis out of Nova's answers. Run:  python -m unittest -v test_emojis

Uses the same fakes as test_nova.py. The emojis are written as codes.
"""
import unittest
from json import dumps
from unittest import mock

import requests

import emojis
import test_nova

SMILE, ROCKET, HEART = "\U0001F600", "\U0001F680", "\u2764\uFE0F"
FAMILY = "\U0001F468\u200D\U0001F469\u200D\U0001F467"                # three people joined into one
WAVE = "\U0001F44B\U0001F3FD"                                        # with a skin colour
FLAG = "\U0001F1F7\U0001F1F4"
ENGLAND = "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"
SHRUG = "\U0001F937\u200D\u2642\uFE0F"
NOD = "\U0001F642\u200D\u2195"


def setUpModule():
    global wake, actions, brain, gaming
    test_nova.setUpModule()
    wake = test_nova.wake
    import actions, brain, gaming  # noqa: E401


class Strip(unittest.TestCase):
    def test_every_kind_of_emoji(self):
        for emoji in (SMILE, HEART, "\u2764", FAMILY, WAVE, FLAG, ENGLAND, SHRUG, NOD, "\u2705", "\u2B50",
                      "\u26A0\uFE0F", "\u25B6\uFE0F", "\u27A1\uFE0F", "\U0001FAE0", "\u23F0", SMILE + ROCKET,
                      f"{SMILE} {ROCKET}", "\uD83D"):
            with self.subTest(emoji=ascii(emoji)):
                self.assertEqual(emojis.strip(emoji), "")
                self.assertEqual(emojis.strip(f"Hi {emoji} there"), "Hi there")
                self.assertEqual(emojis.strip(f"Hi{emoji}there"), "Hi there")
                self.assertEqual(emojis.strip(f"{emoji} Hi there {emoji}"), "Hi there")

    def test_spaces_and_punctuation_around_it(self):
        for text, clean in ((f"Great {SMILE}! Next", "Great! Next"),
                            (f"Great! {SMILE} Next", "Great! Next"),
                            (f"Great!{SMILE} Next", "Great! Next"),
                            (f"Great {SMILE} . Next", "Great. Next"),
                            (f"Super {SMILE} ! Oui", "Super ! Oui"),               # French has a space there
                            (f"Use {SMILE} .NET", "Use .NET"),
                            (f"({SMILE} nice {SMILE})", "(nice)"),
                            (f'"Hi {SMILE}" (yes)', '"Hi" (yes)'),
                            (f"One {SMILE}\n\n{ROCKET} Two", "One\n\nTwo"),
                            (f"{SMILE}!", ""),
                            ("Press 1\uFE0F\u20E3 or 2\uFE0F\u20E3.", "Press 1 or 2."),
                            ("I\u2764\uFE0F2 code", "I 2 code")):
            with self.subTest(text=ascii(text)):
                self.assertEqual(emojis.strip(text), clean)

    def test_normal_text_stays_exactly_the_same(self):
        for text in ("Bună ziua! Îți amintesc mâine, știi? Ța-ța.", "Ça va ? « Très bien », dit l'élève… où ?",
                     "S\u0326i a\u0306 e\u0301", "It's 21 \u00B0C \u2013 that's 5 \u20AC, or \u00A34 (50%).",
                     "Windows\u00AE, Nova\u2122 \u00A9 2026", "Settings \u2192 Display \u2194 Sound", "F\u266F minor \u266A",
                     "2 \u00D7 3 \u2260 7, \u221A9 = 3, x\u00B2", "\u2022 one\n\u2022 two\n\n  \u2713 three", "#1 * 2 = 2",
                     "C:\\Nova  two  spaces ", "...", "", "\u041F\u0440\u0438\u0432\u0435\u0442, \u4F60\u597D",
                     "\u0645\u06CC\u200C\u062E\u0648\u0627\u0647\u0645", "\u0915\u094D\u200D\u0937", ":-) ;)"):
            with self.subTest(text=ascii(text)):
                self.assertEqual(emojis.strip(text), text)


class Answers(test_nova.NovaTest):
    def stream(self, raw, size, lang="en"):
        lines = [dumps({"message": {"content": raw[i:i + size]}}) for i in range(0, len(raw), size)]
        response = mock.MagicMock(iter_lines=lambda: lines)
        response.__enter__.return_value = response
        said = []
        with mock.patch.object(requests, "post", return_value=response):
            return said, brain.think_stream("Hello", said.append, lang)

    def test_the_model_is_told(self):
        self.assertIn("Never use emojis", brain.history[0]["content"])
        brain.apply_personality()
        self.assertIn("Never use emojis", brain.history[0]["content"])

    def test_streamed_answer(self):
        reply = f"{WAVE} Bună!{SMILE} Ești gata {FAMILY}? {ROCKET} Să mergem {SHRUG}. {HEART}"
        sentences = ["Bună!", "Ești gata?", "Să mergem."]
        for escaped in (True, False):
            raw = dumps({"action": "none", "reply": reply}, ensure_ascii=escaped)
            for size in (1, 2, 7, len(raw)):
                with self.subTest(escaped=escaped, size=size):
                    said, answer = self.stream(raw, size, "ro")
                    self.assertEqual(said, sentences)
                    self.assertEqual(answer, (" ".join(sentences), True))
                    # and the model doesn't see its own emojis in the next question
                    self.assertEqual(brain.history[-1]["content"],
                                     dumps({"action": "none", "reply": " ".join(sentences)}, ensure_ascii=False))

    def test_answer_that_is_only_an_emoji(self):
        for reply in (SMILE, f"{SMILE}! {ROCKET}"):
            with self.subTest(reply=ascii(reply)):
                self.assertEqual(self.stream(dumps({"action": "none", "reply": reply}), 1),
                                 ([], ("Hmm, I'm not sure.", False)))

    def test_answer_that_is_not_streamed(self):
        for raw, answer in ((f"Hi {SMILE}!", "Hi!"),
                            (dumps({"action": {"none": f"It's Tuesday {SMILE}."}}), "It's Tuesday."),
                            (dumps({"reply": SMILE}), "Hmm, I'm not sure.")):
            with self.subTest(raw=ascii(raw)):
                self.assertEqual(self.stream(raw, 3), ([], (answer, False)))

    def test_result_of_an_action(self):
        with mock.patch.object(actions, "run", return_value=f"Your note: party {ROCKET}."):
            self.assertEqual(self.stream('{"action": "read_notes"}', 5)[1], ("Your note: party.", False))
        self.assertNotIn(ROCKET, brain.history[-1]["content"])

    def test_other_questions_to_the_model(self):
        """Translations, the screen and the clipboard all use gaming.ask."""
        with mock.patch.object(gaming, "_ollama", return_value={"message": {"content": f" O zi bună {SMILE}! \n"}}):
            self.assertEqual(gaming.ask("Hi"), "O zi bună!")
            with mock.patch.object(brain.clipboard, "get_text", return_value="copied"), \
                    mock.patch.object(brain.clipboard, "set_text", return_value=True) as copy:
                self.assertEqual(brain.clipboard.ask("translate it"), "O zi bună!")
                copy.assert_called_once_with("O zi bună!")

    def test_reminder(self):
        wake.mouth.speak.reset_mock()
        with mock.patch.object(actions.sounds, "beep"):
            actions._say_reminder(f"party {ROCKET}")
        wake.mouth.speak.assert_called_once_with("Reminder: party", "en")
        self.assertNotIn(ROCKET, self.log.getvalue())


if __name__ == "__main__":
    unittest.main()
