"""Tests for the extra help for the small AI model of gaming mode.
Run:  python -m unittest -v test_smallmodel

The real model isn't used: these are answers that it really gave.
"""
import datetime
import json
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

    def test_wrong_twice_does_nothing(self):
        for you, answer in (("Text Ana that I'm late", '{"action": "add_note", "text": "Text Ana that I am late"}'),
                            ("I just closed Steam", '{"action": "add_note", "text": "closed Steam"}'),
                            ("What is Steam exactly?", '{"action": "open_app", "app": "Steam"}'),
                            ("Ieri am jucat FC 27 toată ziua", '{"action": "open_game_fc_27"}')):
            with self.subTest(you=you), mock.patch.object(actions, "run") as run:
                self.assertEqual(self.ask(you, answer, answer), "Hmm, I'm not sure.")
                run.assert_not_called()
        for you in ("Hai să jucăm FC 27", "I want to play FC 27 tonight with friends", "FC 27, please", "On joue à FC 27 ce soir ?"):
            self.assertIsNone(smallmodel.wrong("open_game_fc_27", {}, you), you)

    def test_does_it_the_second_time(self):
        for you, action, data in (("Keep in mind that the door code is 1234", "add_note", {"text": "door code 1234"}),
                                  ("Nu uita că am parcat la nivelul doi", "add_note", {"text": "nivelul doi"}),
                                  ("Record that I took my pill", "add_note", {"text": "took my pill"}),
                                  ("Garde en tête que le code est 1234", "add_note", {"text": "code 1234"}),
                                  ("The door code is 1234, okay", "add_note", {"text": "door code 1234"}),
                                  ("Play Call of Duty", "open_app", {"app": "Call of Duty"}),
                                  ("Call of Duty, please", "open_app", {"app": "Call of Duty"}),
                                  ("How about Discord", "open_app", {"app": "Discord"})):
            with self.subTest(you=you), mock.patch.object(actions, "run", return_value="Okay.") as run:
                answer = json.dumps({"action": action, **data})
                self.sent = []
                answers = iter([answer] * 2)
                with mock.patch.object(brain, "_ask_model", lambda extra=None: (part for part in [next(answers)])):
                    brain.think_stream(you, lambda sentence: None)
                self.assertEqual(run.call_args.args[0], action)

    def test_fills_in(self):
        for action, you, data, after in (
                ("cancel_alarm", "Laisse tomber le minuteur, annule-le", {}, {"kind": "timer"}),
                ("cancel_alarm", "Cancel the timer and the reminder", {}, {}),
                ("list_alarms", "Do I have any reminders?", {"kind": "reminder"}, {"kind": "reminder"}),
                ("set_reminder", "Remind me to pay the bill", {"at": "14:05"}, {}),
                ("set_reminder", "Remind me to call Andrei", {"minutes": 30}, {}),
                ("set_reminder", "Remind me to call Andrei", {"at": "18:00", "date": "2027-01-14"}, {}),
                ("set_reminder", "In ten minutes remind me to call", {"at": "14:20", "date": "2027-01-12"}, {"minutes": 10}),
                ("set_reminder", "Give me a shout in twenty five minutes", {"minutes": 150}, {"minutes": 25}),
                ("set_reminder", "Dans une heure et demie, rappelle-moi de sortir", {"at": "15:30"}, {"minutes": 90}),
                ("set_reminder", "Peste două ore și zece minute, sună-mă", {"minutes": 20}, {"minutes": 130}),
                ("set_reminder", "At five remind me that it starts in two hours", {"at": "17:00"}, {"at": "17:00"}),
                ("set_reminder", "Remind me tomorrow", {"minutes": 1440}, {"minutes": 1440}),
                ("set_reminder", "Remind me tonight to call", {"at": "20:00"}, {"at": "20:00"}),
                ("set_reminder", "Remind me this time tomorrow", {"at": "14:05", "date": "2027-01-13"},
                 {"at": "14:05", "date": "2027-01-13"}),
                ("set_reminder", "Remind me this time tomorrow", {"at": "14:05"}, {"at": "14:05"}),
                ("set_reminder", "Remind me to pay", {"at": "14:05", "date": "2027-01-12"}, {}),
                # the length belongs to something else
                *[("set_reminder", you, {"at": "20:00"}, {"at": "20:00"}) for you in (
                    "Remind me tonight to do the quiz in 10 minutes", "Diseară amintește-mi să fac testul în 10 minute",
                    "Rappelle-moi ce soir de faire le quiz dans 10 minutes", "Remind me next week to run it in 50 minutes",
                    "Remind me that the movie starts in 40 minutes")],
                ("set_reminder", "Remind me 5 minutes before the meeting in 1 hour", {"minutes": 55}, {"minutes": 55}),
                ("set_reminder", "Remind me 10 minutes before the movie that starts in 40 minutes", {"minutes": 30}, {"minutes": 30}),
                # there is a time, even if it isn't on the clock
                *[("set_reminder", you, {"at": "19:00"}, {"at": "19:00"}) for you in (
                    "Remind me to call mom at dinner", "Remind me after lunch to call", "Remind me before bed to charge it",
                    "Remind me on Christmas to call Ana", "Remind me on New Year's Eve", "Remind me in March to renew it",
                    "Amintește-mi după cină să sun", "Amintește-mi de Crăciun să sun", "Rappelle-moi à Noël d'appeler",
                    "Rappelle-moi après le dîner", "Amintește-mi la cină să sun")],
                ("set_reminder", "Amintește-mi să dau de mâncare la pisică", {"minutes": 60}, {}),
                ("set_reminder", "Remind me at three", {"at": "15:00"}, {"at": "15:00"})):
            with self.subTest(you=you):
                smallmodel.fill_in(action, data, you, datetime.datetime(2027, 1, 12, 14, 5))
                self.assertEqual(data, after)

    def test_cancels_the_kind_that_you_said(self):
        with mock.patch.object(brain, "_delete", return_value="Okay.") as delete:
            self.ask("Laisse tomber le minuteur, annule-le", '{"action": "cancel_alarm", "all": true}', lang="fr")
        self.assertEqual(delete.call_args.args[1], {"action": "cancel_alarm", "kind": "timer"})

    def test_length_said(self):
        for you, minutes in (("In an hour and a half", 90), ("in two and a half hours", 150), ("in half an hour", 30),
                             ("in forty minutes", 40), ("in 45 minutes", 45), ("peste douăzeci și cinci de minute", 25),
                             ("peste o jumătate de oră", 30), ("într-o oră", 60), ("dans vingt-cinq minutes", 25),
                             ("dans un quart d'heure", 15), ("in an hour and three quarters", None), ("in the morning", None),
                             ("in 10 minutes that it ends in 2 hours", None), ("tomorrow, in two hours", None)):
            with self.subTest(you=you):
                self.assertEqual(brain.commands.length_said(you), minutes)

    def test_asks_again_if_it_only_talks(self):
        for you, lang, action, what in (("Nu se aude aproape nimic", "ro", "volume_up", "volume_up"),
                                        ("The music is drowning out my friends", "en", "volume_down", "volume_down"),
                                        ("Altă piesă, te rog, asta e plictisitoare", "ro", "next_song", "next_song"),
                                        ("Să-mi aduci aminte de lapte", "ro", "set_reminder", "set_reminder")):
            with self.subTest(you=you), mock.patch.object(actions, "run", return_value="Okay.") as run:
                self.ask(you, '{"action": "none", "reply": "What do you mean? Tell me."}', '{"action": "%s"}' % action, lang=lang)
                self.assertIn(f'"{what}"', self.sent[1])
                self.assertEqual(run.call_args.args[0], action)
        self.assertEqual(self.ask("I can barely hear my neighbours", *['{"action": "none", "reply": "Lucky you."}'] * 2), "Lucky you.")
        for you in ("How are you?", "What is music theory?", "Tell me about the last war"):
            self.assertIsNone(smallmodel.missed(you), you)

    def test_past_is_no_command(self):
        for you, action, data in (("I opened Steam but there was nothing to play", "open_steam", {}),
                                  ("Am deschis Discord ieri", "open_app", {"app": "Discord"}),
                                  ("Hier j'ai lancé Phasmophobia", "open_game_phasmophobia", {}),
                                  ("Repornește calculatorul", "open_app", {"app": "Calculator"}),
                                  ("Send Paul a message", "open_app", {"app": "Discord"}),
                                  ("Mai e mult până sună cronometrul?", "tell_time", {})):
            with self.subTest(you=you):
                self.assertIsNotNone(smallmodel.wrong(action, data, you))
        for you, action, data in (("Hai să intrăm în Phasmophobia, mă plictisesc", "open_game_phasmophobia", {}),
                                  ("Get Steam open for me", "open_steam", {}), ("Lance Steam", "open_steam", {}),
                                  ("Open Discord so I can send a message", "open_app", {"app": "Discord"})):
            with self.subTest(you=you):
                self.assertIsNone(smallmodel.wrong(action, data, you))

    def test_says_what_is_wrong(self):
        for you, action, data, why in (("Repornește calculatorul", "open_app", {"app": "Calculator"}, "can't close, restart"),
                                       ("Close Word", "open_app", {"app": "Word"}, "can't close, restart"),
                                       ("Discord keeps crashing", "open_app", {"app": "Discord"}, "only talks about an app"),
                                       ("Mai e mult până sună cronometrul?", "tell_time", {}, '"list_alarms"')):
            with self.subTest(you=you):
                self.assertIn(why, smallmodel.wrong(action, data, you))

    def test_another_voice(self):
        for you, other in (("Tu peux prendre une autre voix ?", True), ("Schimbă-ți vocea, te rog", True),
                           ("I don't like how you sound, take another voice", True),
                           ("Change your voice", True), ("Which other voices do you have?", False), ("Ce voci ai?", False),
                           ("Quelles autres voix tu as ?", False), ("How do I change the voice?", False),
                           ("Tell me about the other voice you have", False), ("What voices are there?", False)):
            with self.subTest(you=you), mock.patch.object(actions, "run", return_value="Okay.") as run:
                self.ask(you, '{"action": "list_voices"}')
                if run.called:                   # some are instant commands
                    self.assertEqual(run.call_args.args[0], "change_voice" if other else "list_voices")
                self.assertEqual(brain.commands.wants_other_voice(you), other)

    def test_note_becomes_a_reminder(self):
        note = '{"action": "add_note", "text": "charge the headset"}'
        with mock.patch.object(actions, "run", return_value="When?") as run:
            self.ask("Don't let me forget to charge my headset", note, note)
        self.assertEqual((run.call_args.args[0], run.call_args.args[3]["text"]), ("set_reminder", "charge the headset"))
        self.assertFalse(smallmodel.is_reminder("add_note", "Write down that I must not forget the keys"))
        self.assertFalse(smallmodel.is_reminder("add_note", "Make a note, don't let me forget the keys"))

    def test_starts_a_game_that_it_chose_twice(self):
        for you, starts in (("On se fait un FC 27 ?", True), ("Ieri am jucat FC 27 toată ziua", False)):
            with self.subTest(you=you), mock.patch.object(actions, "run", return_value="Okay.") as run:
                self.ask(you, *['{"action": "open_game_fc_27"}'] * 2)
                self.assertEqual(run.called, starts)
