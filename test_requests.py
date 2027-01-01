"""Tests for understanding what you want, above all: nothing gets deleted by mistake.
Run:  python -m unittest -v test_requests

Uses the same fakes as test_nova.py. The real model isn't used: these are answers that it really gave, or could give.
"""
import os
from unittest import mock

import test_commands


def setUpModule():
    global wake, actions, brain, commands, phrases
    test_commands.setUpModule()
    wake = test_commands.wake
    import actions, brain, commands, phrases  # noqa: E401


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
