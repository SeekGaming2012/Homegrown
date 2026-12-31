"""Tests for understanding what you want, above all: nothing gets deleted by mistake.
Run:  python -m unittest -v test_requests

Uses the same fakes as test_nova.py. The real model isn't used: these are answers that it really gave, or could give.
"""
import datetime
import json
import os
from unittest import mock

import personality
import test_commands


def setUpModule():
    global wake, actions, brain, commands, honest, phrases
    test_commands.setUpModule()
    wake = test_commands.wake
    import actions, brain, commands, honest, phrases  # noqa: E401


NOTE, ALARM = '{"action": "delete_notes", "query": "all"}', '{"action": "cancel_alarm", "kind": "timer"}'
ASK_NOTE = "Should I delete the note: buy milk? Say yes or no."
ASK_TIMER = "Should I cancel the timer for 10 minutes? Say yes or no."
LEFT = "Okay, I won't delete anything."


class RequestTest(test_commands.CommandTest):
    """You have one note and one timer, so every mistaken delete really deletes something."""

    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: os.path.exists("notes.json") and os.remove("notes.json"))
        actions._save_list("notes.json", ["buy milk"])
        self.add(minutes=10)

    def saved(self):
        return actions._load_notes(), len(actions._alarms)


class DeleteOnlyIfYouSaySo(RequestTest):
    def test_wish(self):
        for wish, sentences in {
                "yes": ("Delete the note about milk", "I bought milk, take it off my notes", "Can you remove my last note?",
                        "I don't need the pizza reminder anymore", "Forget about reminding me of the pizza",
                        "The eggs are done, stop the timer", "Șterge notița cu laptele", "Scoate laptele din notițe",
                        "Nu mai am nevoie de cronometru", "Nu mai trebuie să-mi amintești de pizza",
                        "Supprime la note sur le lait", "Enlève-le de mes notes", "Plus besoin du rappel pour la pizza",
                        "Laisse tomber le minuteur, annule-le", "Don't remind me about the pizza"),
                "no": ("Don't delete my notes", "Please do not cancel my timer", "Nu șterge notițele",
                       "Nu-mi șterge notița", "Nu anula cronometrul", "Ne supprime pas mes notes",
                       "N'annule pas le minuteur"),
                "ask": ("Forget it", "Never mind", "Delete it", "Cancel", "Clear the screen", "My meeting got cancelled",
                        "Remind me to delete the note about milk", "Don't forget to delete the note about milk",
                        "Amintește-mi să șterg notița", "Nu uita să ștergi notița", "Rappelle-moi de supprimer la note",
                        "N'oublie pas de supprimer la note", "How do I delete a note in OneNote?", "Should I delete my notes?", "Las-o baltă", "Șterge",
                        "Mi-au anulat zborul", "Cum șterg o notiță?", "Laisse tomber", "Oublie",
                        "Mon rendez-vous a été annulé", "Comment supprimer une note ?", "I deleted that note already",
                        "Thanks for watching!")}.items():
            for text in sentences:
                with self.subTest(text=text):
                    self.assertEqual(commands.delete_wish(text), wish)

    def test_asks_first_if_you_did_not_say_it(self):
        for you, model, question in (("Forget it", NOTE, ASK_NOTE), ("Forget it", ALARM, ASK_TIMER),
                                     ("Delete it", NOTE, ASK_NOTE), ("My meeting got cancelled", ALARM, ASK_TIMER)):
            for reply in ("No", "", "Cancel", "Close", "Yes, but wait", "Don't delete it", "Delete it?"):
                with self.subTest(you=you, model=model, reply=reply):
                    self.said.clear()
                    self.model[you] = model
                    self.nova_hears(you, reply)
                    self.assertEqual(self.said, [question, LEFT])
                    self.assertEqual(self.saved(), (["buy milk"], 1))

    def test_yes_deletes(self):
        for lang, yes, deleted, cancelled in (
                ("en", "Yes, delete it.", "Deleted the note: buy milk.", "Cancelled 1 timer: 10 minutes."),
                ("ro", "Da", "Am șters notița: buy milk.", "Am anulat un cronometru: 10 minute."),
                ("fr", "Oui, supprime.", "J'ai supprimé la note : buy milk.", "J'ai annulé 1 minuteur : 10 minutes.")):
            with self.subTest(lang=lang):
                self.said.clear()
                wake.ears.last_language = lang
                self.model["Hmm"] = NOTE
                self.nova_hears("Hmm", yes)
                self.model["Hmm"] = ALARM
                self.nova_hears("Hmm", yes)
                self.assertEqual(self.said[1::2], [deleted, cancelled])
                self.assertEqual(self.saved(), ([], 0))
                actions._save_list("notes.json", ["buy milk"])
                self.add(minutes=10)

    def test_yes_in_your_own_words(self):
        for yes in ("Yes, cancel it", "Yes, remove it.", "Yes, cancel the timer", "Da, anulează-l", "Oui, annule-le", "Delete it"):
            with self.subTest(yes=yes):
                actions._alarms.clear()
                self.add(minutes=10)
                self.model["Forget it"] = ALARM
                self.nova_hears("Forget it", yes)
                self.assertEqual(self.saved()[1], 0)

    def test_interrupted_question_deletes_nothing(self):
        self.interrupt_on = "Should I delete"
        self.model.update({"Forget it": NOTE, "Yes": '{"action": "none", "reply": "Okay."}'})
        self.nova_hears("Forget it", "Yes")
        self.assertEqual(self.saved(), (["buy milk"], 1))

    def test_dont(self):
        self.model.update({"Don't delete my notes": NOTE, "Nu anula cronometrul": ALARM})
        self.nova_hears("Don't delete my notes", "Nu anula cronometrul")
        self.assertEqual(self.said, [LEFT, LEFT])
        self.assertEqual(self.saved(), (["buy milk"], 1))

    def test_clear_wish_is_not_asked_again(self):
        self.model.update({"I bought the milk, take it off my notes": '{"action": "delete_notes", "query": "milk"}',
                           "The eggs are done, stop the timer": ALARM})
        self.nova_hears("I bought the milk, take it off my notes", "The eggs are done, stop the timer")
        self.assertEqual(self.said, ["Deleted the note: buy milk.", "Cancelled 1 timer: 10 minutes."])

    def test_answer_to_which_one(self):
        """ "The milk one" is clear right after "there is more than one", but not later."""
        milk = '{"action": "delete_notes", "query": "milk"}'
        self.model.update({"Delete the note": NOTE, "The milk one": milk, "Hello": '{"action": "none", "reply": "Hi."}'})
        actions._save_list("notes.json", ["buy milk", "call mom"])
        self.nova_hears("Delete the note", "Hello", "The milk one", "No")
        self.assertEqual(self.saved()[0], ["buy milk", "call mom"])
        self.nova_hears("Delete the note", "The milk one")
        self.assertEqual(self.saved()[0], ["call mom"])

    def test_part_of_a_word(self):
        """ "Tea" is in "buy steak" too. Nova deleted that without asking."""
        for you, word, notes, answer in (
                ("Delete the note about tea", "tea", ["buy steak", "call mom"], "Should I delete the note: buy steak? Say yes or no."),
                ("Delete the note about ham", "ham", ["buy shampoo"], "Should I delete the note: buy shampoo? Say yes or no."),
                ("Delete the note about tea", "tea", ["buy steak", "buy tea"], "Deleted the note: buy tea."),
                ("Delete the note about tea", "tea", ["call mom"], "I couldn't find a note about tea.")):
            with self.subTest(you=you, notes=notes):
                actions._save_list("notes.json", notes)
                self.model[you] = json.dumps({"action": "delete_notes", "query": word})
                self.assertEqual(brain.think_stream(you, None)[0], answer)
                self.assertEqual(actions._load_notes(), [n for n in notes if n != "buy tea"])
        actions._save_list("notes.json", ["buy steak", "call mom"])
        self.nova_hears("Delete the note about tea", "No")
        self.assertEqual(actions._load_notes(), ["buy steak", "call mom"])
        self.nova_hears("Delete the note about tea", "Yes")
        self.assertEqual(actions._load_notes(), ["call mom"])

    def test_asks_if_the_model_took_another_one(self):
        """The model sees your notes, so for "the note about eggs" it could take the only one there is."""
        self.add(minutes=None, text="take the pizza out", left=15)
        milk = '{"action": "delete_notes", "query": "buy milk"}'
        pizza = '{"action": "cancel_alarm", "kind": "reminder", "text": "take the pizza out"}'
        for you, model, asks in (("Delete the note about eggs", milk, True), ("Șterge notița cu laptele", milk, True),
                                 ("Cancel my dentist reminder, please", pizza, True),
                                 ("I don't need the 5 minute timer anymore", ALARM, True),
                                 ("Hey, delete that note for me please", milk, False),
                                 ("No, delete the milk note", milk, False),
                                 ("Plus besoin du rappel pour la pizza", pizza, False),
                                 ("I don't need the 10 minute timer anymore", ALARM, False)):
            with self.subTest(you=you):
                before = self.saved()
                self.model[you] = model
                answer = brain.think_stream(you, None)[0]
                self.assertEqual(answer.startswith("Should I"), asks, answer)
                self.assertEqual(self.saved() == before, asks)
                actions._save_list("notes.json", ["buy milk"])
                if self.saved() != before:
                    self.add(**({"minutes": 10} if model == ALARM else
                                {"minutes": None, "text": "take the pizza out", "left": 15}))

    def test_all_of_them(self):
        self.add(minutes=20)
        self.model["Forget it"] = '{"action": "cancel_alarm", "all": true}'
        self.nova_hears("Forget it")
        self.assertIn("There is more than one", self.said[0])       # you didn't say "all"
        self.assertEqual(self.saved()[1], 2)

    def test_all_notes_the_same_in_every_language(self):
        for you in ("Delete all my notes", "Delete every note", "Șterge toate notițele", "Supprime toutes mes notes"):
            with self.subTest(you=you):
                actions._save_list("notes.json", ["buy milk", "call mom"])
                self.model[you] = NOTE
                self.assertEqual(brain.think_stream(you, None)[0], "All notes deleted.")

    def test_asks_before_all_if_you_said_more(self):
        for you, every in (("Delete all of my notes, I don't need any of them", True),
                           ("Șterge toate notițele, nu mai am nevoie de ele", True),
                           ("Supprime toutes mes notes, elles sont vieilles", True),
                           ("Delete all my notes, except the milk one", False),
                           ("Șterge toate notițele, în afară de lapte", False),
                           ("I read all my notes, delete the milk one", False)):
            with self.subTest(you=you):
                actions._save_list("notes.json", ["buy milk", "call mom"])
                self.model[you] = NOTE
                answer = brain.think_stream(you, None)[0]
                self.assertEqual(answer.startswith("Should I delete all"), every, answer)
                self.assertEqual(self.saved()[0], ["buy milk", "call mom"])

    def test_asks_before_all(self):
        self.add(minutes=20)
        actions._save_list("notes.json", ["buy milk", "call mom"])
        for you, model, question in (("How do I delete all my notes?", NOTE, "Should I delete all your notes? Say yes or no."),
                                     ("Should I cancel all my timers?", '{"action": "cancel_alarm", "kind": "timer", "all": true}',
                                      "Should I cancel all 2? Say yes or no.")):
            with self.subTest(you=you):
                self.model[you] = model
                self.assertEqual(brain.think_stream(you, None)[0], question)
                self.assertEqual(self.saved(), (["buy milk", "call mom"], 2))

    def test_questions_in_your_language(self):
        for text in (ASK_NOTE, ASK_TIMER, LEFT, "Should I delete all your notes? Say yes or no.",
                     "Should I cancel the timer for 1 hour 5 minutes? Say yes or no.",
                     "Should I cancel the reminder: pizza? Say yes or no.", "Should I cancel all 3? Say yes or no."):
            for lang in ("ro", "fr"):
                self.assertTrue(phrases.lookup(text, lang), text)
        for length, said in (("1 hour", "d'une heure"), ("10 minutes", "de 10 minutes")):
            self.assertEqual(phrases.lookup(f"Should I cancel the timer for {length}? Say yes or no.", "fr"),
                             f"J'annule le minuteur {said} ? Dis oui ou non.")



class WhatTheModelGets(RequestTest):
    def asked(self, text):
        """The messages that the model gets for this question."""
        with mock.patch.object(brain.requests, "post", side_effect=brain.requests.RequestException) as post, \
                self.assertRaises(brain.requests.RequestException):
            brain.think_stream(text, None)
        return [m["content"] for m in post.call_args.kwargs["json"]["messages"]]

    def test_saved_things(self):
        """So it knows what "the pizza" is, and finds "laptele" in "buy milk"."""
        self.add(text="take the pizza out", minutes=None, left=15)
        *_, saved, question = self.asked("How long until the pizza?")
        self.assertIn("timer: 10 minutes; reminder: take the pizza out; note: buy milk.", saved)
        self.assertTrue(question.endswith("How long until the pizza?"))
        self.assertNotIn("Saved now", str(brain.history))              # tomorrow it would be wrong

    def test_nothing_or_very_much_saved(self):
        actions._save_list("notes.json", [f"{n} " + "x" * 5000 for n in range(50)])
        self.assertLess(len(self.asked("Hello")[-2]), 1500)
        actions._save_list("notes.json", [])
        actions._alarms.clear()
        brain.history[1:] = []
        self.assertEqual(len(self.asked("Hello")), 2)

    def test_notes_that_cannot_be_read(self):
        with mock.patch.object(actions, "_load_notes", side_effect=PermissionError):
            self.assertNotIn("note:", self.asked("Hello")[-2])

    def test_time_in_other_cities(self):
        self.assertRegex(self.asked("What time is it in Tokyo?")[0], r"The user's clock is UTC[+-]\d\d:\d\d\.")


class NoEmptyPromises(RequestTest):
    """The model says that it does something, but chooses no action."""

    def ask(self, *answers, you="Get Discord going, I need it", lang="en"):
        """What Nova says while the model gives these answers, and the questions that the model got."""
        said, answers, self.sent = [], list(answers), []

        def model(extra=None):
            self.sent.append(extra or "")
            yield from answers.pop(0)            # letter by letter, like the real one
        with mock.patch.object(brain, "_ask_model", model):
            answer, spoken = brain.think_stream(you, said.append, lang)
        self.assertEqual(answers, [])
        return said + ([] if spoken else [answer])

    def none(self, reply):
        return '{"action": "none", "reply": "%s"}' % reply

    def test_asks_again_and_does_it(self):
        opens = '{"action": "open_app", "app": "Discord"}'
        for promise in ("I'll open Discord for you now.", "Opening Discord for you now.", "I can't open Discord."):
            with self.subTest(promise=promise):
                self.assertEqual(self.ask(self.none(promise), opens), ["Opening Discord."])
                self.assertIn(promise, self.sent[1])
                self.assertEqual("opens every program" in self.sent[1], "can't" in promise)
                self.assertNotIn(promise, str(brain.history))
        self.assertEqual(self.ask(self.none("Of course. I'll open Discord."), opens), ["Of course.", "Opening Discord."])
        self.assertIn('already said "Of course."', self.sent[1])

    def test_asks_again_and_changes_style(self):
        for promise, lang in (("I'll keep it short from now on.", "en"), ("De acum înainte voi răspunde mai scurt.", "ro"),
                              ("Je vais être plus bref à partir de maintenant.", "fr")):
            with self.subTest(promise=promise), mock.patch.object(personality, "set_style") as style:
                self.ask(self.none(promise), '{"action": "change_personality", "query": "Short and direct"}',
                         you="Your answers are too long for me", lang=lang)
                style.assert_called_once_with("Short and direct")
                self.assertIn("change_personality", self.sent[1])

    def test_asks_again_and_is_honest(self):
        cant = "I can't close apps."
        self.assertEqual(self.ask(self.none("I have closed Spotify for you."), self.none(cant), you="Close Spotify, please do"),
                         [cant])
        self.assertEqual([m["role"] for m in brain.history], ["system", "user", "assistant"])

    def test_asks_only_once(self):
        """Then it's better to say something than nothing."""
        self.assertEqual(self.ask(self.none("I'll open it."), self.none("I'll open it now.")), ["I'll open it now."])

    def test_true_or_no_promise(self):
        for reply in ("The timer is on.", "Would you like me to open it?", "I'll set a timer if you tell me how long.",
                      "I won't delete anything.", "I can't close apps, but I can open Discord."):
            with self.subTest(reply=reply):
                self.assertEqual(" ".join(self.ask(self.none(reply))), reply)
        brain.history.append({"role": "assistant", "content": '{"action": "set_timer", "result": "Timer set."}'})
        self.assertEqual(self.ask(self.none("Yes, I have set the timer."), you="Did you do it?"), ["Yes, I have set the timer."])
        self.assertEqual(self.ask(self.none("I'll remind you."), you="Thanks, that's great"), ["I'll remind you."])     # there is a timer

    def test_what_is_a_promise(self):
        for promise, sentences in {
                True: ("I'll open Obsidian for you now.", "I have closed Spotify for you.", "Sure! Turning it down now.",
                       "From this moment on, I'll talk like a pirate!", "I'm back to my normal self.",
                       "Sigur, închid Chrome acum.", "Am închis aplicația pentru tine.", "Îți deschid Obsidian imediat.",
                       "O să-ți deschid Discord.", "De acum încolo vorbesc ca un pirat.", "D'accord, je ferme Discord.",
                       "Je t'ouvre Paint tout de suite.", "Je vais lancer Chrome.", "J'ai fermé Chrome."),
                False: ("I'm sorry, but I do not have the ability to close Discord.", "Nu pot să deschid jocul.",
                        "Nu voi șterge nimic.", "Sigur că nu le voi șterge.", "Vrei să deschid Spotify?",
                        "Pot să-ți deschid Steam.", "Je ne supprime rien.", "Tu veux que je lance Steam ?",
                        "Once upon a time a boy opened a mysterious door.", "To close a window, click the X.",
                        "You can set a timer by voice.")}.items():
            for text in sentences:
                with self.subTest(text=text):
                    self.assertEqual(honest.only_says_it(text), promise)

    def test_installed_apps_are_named(self):
        for you, names in (("My discord is acting up", "Discord"), ("I need VS Code for homework", "Visual Studio Code"),
                           ("Hello there", None), ("What is a door?", "Door Kickers")):
            with self.subTest(you=you):
                self.ask(self.none("Okay."), you=you)
                self.assertEqual(f"Installed on this PC: {names}." in self.sent[0], bool(names), self.sent[0])


class ChangeOfStyle(RequestTest):
    def test_what_you_ask_for(self):
        for style, texts in {
                "Pirate": ("Can you talk like a pirate?", "Vorbește ca un pirat", "Tu peux parler comme un pirate ?"),
                "Butler": ("Be a butler for me", "Fii majordomul meu", "Parle comme un majordome"),
                "Football commentator": ("Talk to me like a football commentator", "Poți să vorbești ca un comentator de fotbal?"),
                "Short and direct": ("Keep your answers really short from now on", "Réponds plus court à partir de maintenant",
                                     "Dă-mi răspunsuri mai scurte, te rog", "Vorbești prea mult, răspunde scurt", "Be brief"),
                "Normal": ("Stop talking like that, just be yourself again", "Revino la felul tău normal de a vorbi",
                           "That's enough of the pirate stuff, talk normally", "Redeviens normal, s'il te plaît",
                           "Okay, stop with the butler thing and be yourself again", "Don't talk like a pirate", "Gata cu piratul, vorbește ca înainte"),
                None: ("Tell me a short story about a pirate", "Vorbește mai tare", "Is it normal that my cat talks to birds?",
                       "Colegul meu vorbește ca un pirat", "Mon frère parle comme un commentateur de foot", "Stop the timer",
                       "What does a butler do?", "Be brief: what is a black hole?", "Give me a short summary of the book",
                       "Spune-mi o glumă scurtă cu un majordom", "Is it okay to be short with my boss?", "",
                       # something else to answer: a new style would swallow it
                       "Why is the sky blue? Give me a short answer", "Tell me about Rome, please answer briefly",
                       "Care e capitala Franței? Răspunde scurt", "Can you answer a short question?",
                       "Talk like a pirate and tell me a joke", "Talk like a pirate, what is the capital of France?",
                       "Give me short answers to these questions", "Can you talk about pirates?", "Parle-moi d'un pirate",
                       "I want you to answer normal questions", "Don't talk to my butler", "Stop talking about pirates",
                       "Don't talk so normally", "Why are your answers so short?", "Can you act as a translator?")}.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(personality.asked_for(text), style)

    def answer(self, you, reply):
        with mock.patch.object(brain, "_ask_model", lambda extra=None: (part for part in [reply])), \
             mock.patch.object(personality, "set_style") as style:
            said = []
            answer, spoken = brain.think_stream(you, said.append)
        return said if spoken else said + [answer], [call.args[0] for call in style.call_args_list]

    def test_changes_it_if_the_model_only_plays_along(self):
        arr = '{"action": "none", "reply": "Arr, matey! I am ready."}'
        self.assertEqual(self.answer("I want you to speak like a pirate please", arr), (["Okay, Pirate mode is on."], ["Pirate"]))
        self.assertEqual([m["role"] for m in brain.history], ["system", "user", "assistant"])
        self.assertIn("change_personality", brain.history[-1]["content"])
        self.assertEqual(self.answer("My brother talks like a pirate", arr), (["Arr, matey!", "I am ready."], []))


class TheRightDay(RequestTest):
    TUESDAY = datetime.datetime(2027, 1, 12, 14, 5)

    def test_day_that_you_said(self):
        for text, day in (("Joi la trei trebuie să duc mașina la service, amintește-mi", 14), ("Remind me tomorrow", 13),
                          ("The day after tomorrow at nine", 14), ("Poimâine la 10", 14), ("Après-demain à 14h30", 14),
                          ("Demain à 8 heures", 13), ("Duminică dimineața", 17), ("Lundi à midi", 18), ("Tuesday at 6 PM", 12),
                          ("At 7 PM, to buy tickets for Friday", None), ("Peste două luni", None), ("At five", None),
                          ("Remind me tomorrow about the test on Friday", None), ("Diseară, bilete pentru vineri", None),
                          ("Ce soir, mon sac pour vendredi", None), ("My exam is on Saturday at 9", 16), ("La trei joi", None),
                          ("At 6:30 on Friday", 15), ("Sunday morning, call dad", 17),
                          # the day belongs to what you want to be reminded of
                          ("Remind me in 10 minutes that tomorrow is mom's birthday", None),
                          ("Remind me at 23:58 that tomorrow is a holiday", None),
                          ("Remind me tonight at nine to buy milk tomorrow", None),
                          ("Remind me at 6 to pack, my flight is tomorrow", None),
                          ("At six my bag, my flight is tomorrow at nine", None),
                          ("Remind me today at 5 to check if Friday works", None),
                          ("Amintește-mi diseară la nouă că mâine e ziua mamei", None),
                          ("Peste o oră amintește-mi, joi la trei e meciul", None),
                          ("Rappelle-moi à 18 heures que demain à 9 heures c'est férié", None),
                          ("Tomorrow morning I have a test, remind me at eight", None),
                          ("Tomorrow is mom's birthday, remind me at 8", None), ("Joi la service", None)):
            with self.subTest(text=text):
                found = commands.day_said(text, self.TUESDAY)
                self.assertEqual(found and found.day, day)

    def test_model_left_the_day_out(self):
        class Clock(datetime.datetime):
            @classmethod
            def now(cls):
                return cls(2027, 1, 12, 14, 5)

        joi, today = "Joi la trei am ședință, amintește-mi", "2027-01-12"
        for you, model, after in ((joi, {"at": "15:00"}, {"at": "15:00", "date": "2027-01-14"}),
                                  (joi, {"at": "15:00", "date": today}, {"at": "15:00", "date": "2027-01-14"}),
                                  (joi, {"at": "15:00", "date": "2027-01-21"}, {"at": "15:00", "date": "2027-01-21"}),
                                  # Friday isn't "joi", but the 15th is
                                  (joi, {"at": "15:00", "date": "2027-01-15"}, {"at": "15:00", "date": "2027-01-14"}),
                                  ("Joi, pe 15, la trei", {"at": "15:00", "date": "2027-01-15"},
                                   {"at": "15:00", "date": "2027-01-15"}),
                                  (joi, {"at": "15:00", "date": "joi"}, {"at": "15:00", "date": "joi"}),
                                  (joi, {"minutes": 105}, {}),                       # then Nova asks when
                                  (joi, {"minutes": 2935}, {"minutes": 2935}),
                                  ("At 7 PM: tickets for Friday", {"at": "19:00"}, {"at": "19:00"}),
                                  ("In ten minutes", {"minutes": 10}, {"minutes": 10})):
            with self.subTest(you=you, model=model), mock.patch.object(brain.datetime, "datetime", Clock):
                brain._right_day(model, you)
                self.assertEqual(model, after)

    def test_the_reminder_is_set_for_that_day(self):
        """From what you say to what is set, so _handle really uses it."""
        class Clock(datetime.datetime):
            @classmethod
            def now(cls):
                return cls(2027, 1, 12, 14, 5)

        def model(extra=None):
            yield json.dumps({"action": "set_reminder", "at": "15:00", "text": "x"})
        for you, date in (("Joi la trei am ședință, amintește-mi", "2027-01-14"),
                          ("Remind me at three that tomorrow is a holiday", None)):
            with self.subTest(you=you), mock.patch.object(brain.datetime, "datetime", Clock), \
                 mock.patch.object(brain, "_ask_model", model), mock.patch.object(actions, "run", return_value="Okay.") as run:
                brain.think_stream(you, lambda sentence: None)
                self.assertEqual(run.call_args.args[3].get("date"), date)
