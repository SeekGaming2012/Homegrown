"""Tests for the extra help for the small AI model of gaming mode.
Run:  python -m unittest -v test_smallmodel

The real model isn't used: these are answers that it really gave.
"""
from unittest import mock

import test_requests


def setUpModule():
    global actions, brain, gaming, smallmodel
    test_requests.setUpModule()
    actions, brain = test_requests.actions, test_requests.brain
    import gaming
    import smallmodel


class SmallModelTest(test_requests.RequestTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(gaming, "on", True)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, you, *answers, lang="en"):
        """What Nova says while the model gives these answers. self.sent: the extra information it got each time."""
        said, answers, self.sent = [], list(answers), []

        def model(extra=None):
            self.sent.append(extra or "")
            yield answers.pop(0)
        with mock.patch.object(brain, "_ask_model", model):
            answer, spoken = brain.think_stream(you, said.append, lang)
        self.assertEqual(answers, [])
        return " ".join(said) if spoken else answer

    def test_asks_again_if_you_did_not_ask_for_that(self):
        none = '{"action": "none", "reply": "All right."}'
        for you, answer in (("What is Spotify exactly?", '{"action": "open_app"}'),
                            ("Discord keeps crashing on my laptop", '{"action": "open_app", "app": "Discord"}'),
                            ("Ferme Discord maintenant", '{"action": "open_app", "app": "Discord"}'),
                            ("Yesterday I played FC 27 all day", '{"action": "add_note", "text": "played FC 27"}'),
                            ("What day is it today, Nova?", '{"action": "tell_time"}'),
                            ("What time is it in Tokyo?", '{"action": "tell_time"}')):
            with self.subTest(you=you):
                self.assertEqual(self.ask(you, answer, none), "All right.")
                self.assertIn(answer, self.sent[1])
                self.assertNotIn(answer, str(brain.history))

    def test_does_what_you_asked(self):
        for you, action, data in (("I need to talk to my friends, open Discord", "open_app", {"app": "Discord"}),
                                  ("Îmi trebuie Notepad", "open_app", {"app": "Notepad"}),
                                  ("J'ai besoin de Word", "open_app", {"app": "Word"}),
                                  ("Close this and open Steam", "open_app", {"app": "Steam"}),
                                  ("Put milk on my shopping list", "add_note", {"text": "milk"}),
                                  ("Ține minte că am parcat la nivelul doi", "add_note", {"text": "nivelul doi"}),
                                  ("Tell me the time in a funny way", "tell_time", {}),
                                  ("Can you tell me how late it is", "tell_time", {})):
            with self.subTest(you=you):
                self.assertIsNone(smallmodel.wrong(action, data, you))

    def test_asks_only_once_and_only_in_gaming_mode(self):
        opens = '{"action": "open_app", "app": "Discord"}'
        self.assertEqual(self.ask("Discord, please", opens, opens), "Opening Discord.")
        gaming.on = False
        self.assertEqual(self.ask("Discord, please", opens), "Opening Discord.")
        self.assertNotIn("The next message is in", self.sent[0])

    def test_language_and_examples(self):
        self.ask("Ce mai faci?", '{"action": "none", "reply": "Bine."}', lang="ro")
        self.assertIn("The next message is in Romanian", self.sent[0])
        self.assertIn(smallmodel.HELP, brain._messages()[0]["content"])
        gaming.on = False
        self.assertNotIn(smallmodel.HELP, brain._messages()[0]["content"])

    def test_style_without_a_name(self):
        with mock.patch.object(brain.personality, "set_style") as style:
            self.ask("Fii majordomul meu", '{"action": "change_personality"}', lang="ro")
        style.assert_called_once_with("Butler")
