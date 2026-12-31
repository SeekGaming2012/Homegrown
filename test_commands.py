"""Tests for instant commands, and for listing and cancelling timers. Run:  python -m unittest -v test_commands

Uses the same fakes as test_nova.py.
"""
import os
import threading
from unittest import mock

import requests

import test_nova


def setUpModule():
    global wake, actions, brain, commands, gaming, phrases
    test_nova.setUpModule()
    wake = test_nova.wake
    import actions, brain, commands, gaming, phrases  # noqa: E401


APPS = {"discord": ("Discord", "d"), "claude": ("Claude", "c"), "obsidian": ("Obsidian", "o"),
        "notepad": ("Notepad", "n"), "notepad++": ("Notepad++", "n2"), "door kickers": ("Door Kickers", "k"),
        "visual studio code": ("Visual Studio Code", "v")}


class CommandTest(test_nova.NovaTest):
    def setUp(self):
        super().setUp()
        self.now, self.keys = 1e9, []
        actions._alarms.clear()
        self.addCleanup(actions._alarms.clear)
        self.addCleanup(lambda: os.path.exists("alarms.json") and os.remove("alarms.json"))
        for patch in (mock.patch.dict(actions._installed_apps, APPS, clear=True),
                      mock.patch.object(actions, "_media_key", self.keys.append),
                      mock.patch.object(gaming, "on", False)):
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, minutes=None, text=None, left=None):
        """A timer (minutes) or a reminder (text) that goes off in `left` minutes."""
        alarm = {"id": str(len(actions._alarms)), "due": actions.time.time() + (left or minutes) * 60,
                 **({"kind": "timer", "minutes": minutes} if minutes else
                    {"kind": "reminder", "text": text, "lang": "en"})}
        actions._schedule(alarm)
        return alarm

    def say(self, text, lang="en"):
        """What Nova answers, without the model: asking it fails the test."""
        with mock.patch.object(requests, "post", side_effect=AssertionError(f"asked the model: {text}")):
            return brain.think_stream(text, None, lang)[0]


class Matching(CommandTest):
    def check(self, action, *sentences):
        for text in sentences:
            with self.subTest(text=text):
                self.assertEqual((commands.match(text) or {}).get("action"), action)

    def test_music(self):
        self.check("play_pause", "Pause", "Play.", "Pause the music.", "Can you pause the song, please?",
                   "Stop the music!", "Resume", "Pauză", "Pune pauză", "Pune muzica pe pauză", "Oprește muzica, te rog",
                   "Mets en pause", "Mets la musique en pause", "Arrête la musique, s'il te plaît")
        self.check("resume_spotify", "Play my music", "Pornește muzica", "Relance la musique")
        self.check("next_song", "Next", "Next song", "Skip this song", "Hey Nova, play the next song",
                   "Următoarea", "Melodia următoare", "Treci la următoarea melodie",
                   "Suivante", "Chanson suivante", "Passe à la chanson suivante")
        self.check("previous_song", "Previous", "Previous song", "Go back one song", "Melodia precedentă",
                   "Pune melodia de dinainte", "Chanson précédente", "Reviens à la chanson précédente")

    def test_volume_and_time(self):
        self.check("volume_up", "Volume up", "Turn it up a bit", "Turn the volume up, please", "Louder",
                   "Mai tare", "Dă mai tare", "Dă puțin mai tare", "Mărește volumul",
                   "Plus fort", "Monte le son", "Monte un peu le son", "Augmente le volume")
        self.check("volume_down", "Volume down", "Turn it down", "Lower the volume", "Mai încet",
                   "Dă muzica mai încet", "Scade volumul", "Moins fort", "Baisse le son")
        self.check("mute", "Mute", "Unmute", "Mute the sound", "Fără sunet", "Oprește sunetul", "Coupe le son")
        self.check("tell_time", "What time is it?", "What's the time?", "What is the time today?",
                   "What time is it right now?", "Cât e ceasul?", "Cât este ora?", "Ce oră este?",
                   "Quelle heure est-il ?", "Il est quelle heure ?", "Dis-moi l'heure")

    def test_open(self):
        for text, app in {"Open Discord": "Discord", "Can you open Claude?": "Claude", "Open Cloud": "Claude",
                          "Launch the Obsidian app": "Obsidian", "Open VS Code": "Visual Studio Code",
                          "Deschide Discord, te rog": "Discord", "Pornește aplicația Obsidian": "Obsidian",
                          "Ouvre Discord": "Discord", "Lance l'application Claude": "Claude"}.items():
            with self.subTest(text=text):
                self.assertEqual(commands.match(text), {"action": "open_app", "app": app})
        self.check("open_spotify", "Open Spotify", "Deschide Spotify.", "Ouvre Spotify", "Deschide Spotify-ul")
        self.check("open_browser", "Open my browser", "Deschide browserul", "Ouvre le navigateur")
        self.check("open_game_fc_27", "Open FC 27", "Open FC27.", "Deschide FC 27", "Lance FC 27")

    def test_set_a_timer(self):
        for text, minutes in {
                "Set a timer for 10 minutes": 10, "Hey Nova, set a 5-minute timer, please.": 5,
                "Set the timer for an hour": 60, "Start a timer for thirty seconds": 0.5, "Timer 20 minutes": 20,
                "Set a timer for 1 hour and 30 minutes": 90, "Set an hour timer": 60,
                "Setează un cronometru de cinci minute": 5, "Pune un timer de 20 de minute": 20,
                "Pune-mi un cronometru de o oră și 5 minute": 65,
                "Règle un minuteur de cinq minutes": 5, "Mets un minuteur d'une heure": 60,
                "Lance un minuteur de 2 heures": 120,
                "Pune un cronometru de 10 minute": 10, "Mets un minuteur de 10 minutes": 10}.items():
            with self.subTest(text=text):
                self.assertEqual(commands.match(text),
                                 minutes and {"action": "set_timer", "minutes": minutes})

    def test_timer_length_is_said_back(self):
        for minutes, en, ro in ((10, "Timer set for 10 minutes.", "Am pus un cronometru de 10 minute."),
                                (0.5, "Timer set for 30 seconds.", "Am pus un cronometru de 30 de secunde.")):
            self.assertEqual(actions.set_timer(minutes), en)
            self.assertEqual(phrases.lookup(en, "ro"), ro)

    def test_everything_else_goes_to_the_model(self):
        self.add(minutes=10)
        self.add(text="take the pills", left=5)
        self.check(None, "", "Hello", "What's next?", "Play Queen", "Play Next to Me", "Don't pause",
                   "Pause the music in ten minutes", "Pause the game", "Continue", "Next question", "Skip to the end",
                   "Turn up", "Turn up the heat", "Mute my microphone", "How do I turn the volume up in Discord?",
                   "What time is it in Tokyo?", "What time is the match?", "Time", "Close FC 27", "Go back",
                   "Open the door", "Open Discord and play Queen", "Open AC27", "Open Notepad++ or Notepad",
                   "Don't open Discord", "Should I open Discord?", "Open", "Play my music on YouTube",
                   "Set a timer", "Set a timer for 5 minutes and 10 minutes", "Set a timer for 1.5 minutes",
                   "Remind me in 10 minutes to call", "Set a timer for 10 minutes and open Discord",
                   "What is a timer?", "Don't cancel the timer",
                   "Cancel", "Cancel my subscription", "Cancel everything", "Cancel the timer and set a new one",
                   "Cancel the reminder about pills and open Discord", "Cancel the reminder about milk",
                   "How much time is left in the match?", "How long is the movie?", "Remind me about pills",
                   "Delete all my notes",
                   # Romanian
                   "Ce urmează?", "Nu pune pauză", "Pune o melodie de la Queen", "Vorbește mai încet",
                   "Cât e ceasul în Tokyo?", "Cât costă un ceas?", "Deschide ușa", "Deschide Discord și pune muzică",
                   "Nu anula cronometrul", "Cât timp a mai rămas din meci?",
                   # French
                   "La suite", "Ne mets pas en pause", "Mets une chanson de Queen", "Parle moins fort",
                   "Quelle heure est-il à Tokyo ?", "À quelle heure est le match ?", "Ouvre la porte",
                   "Ouvre Discord et mets de la musique", "N'annule pas le minuteur",
                   "Combien de temps reste-t-il dans le match ?")

    def test_notepad_in_french(self):
        with mock.patch.dict(actions._installed_apps, {"notepad": ("Notepad", "n")}, clear=True):
            self.check("open_app", "Ouvre le bloc-notes")
            self.assertEqual(actions._find_app("Bloc-notes"), ("Notepad", "n"))
            self.assertEqual(actions.apps_named("Il me faudrait le bloc-notes, tu peux l'ouvrir ?"), ["Notepad"])
        with mock.patch.dict(actions._installed_apps, {"bloc-notes": ("Bloc-notes", "b")}, clear=True):      # a French Windows
            self.assertEqual(actions._find_app("Bloc-notes"), ("Bloc-notes", "b"))

    def test_two_apps_with_almost_the_same_name(self):
        self.check(None, "Open Notepad")          # Notepad or Notepad++? The model decides

    def test_timer_sentences(self):
        self.add(minutes=10)
        self.add(text="take the pills", left=5)
        timer, reminder = {"kind": "timer"}, {"kind": "reminder"}
        for text, wanted in {
                "What timers do I have?": timer, "Do I have any timers?": timer, "List my reminders": reminder,
                "Which alarms are set?": {}, "How much time is left?": {}, "How long is left on my timer?": timer,
                "How much time is left on the 10-minute timer?": {**timer, "minutes": 10},
                "How long until the reminder about the pills?": {**reminder, "text": "the pills"},
                "When does my timer go off?": timer,
                "Ce cronometre am?": timer, "Ce mementouri am setate?": reminder, "Cât mai e la cronometru?": timer,
                "Cât timp a mai rămas?": {}, "Cât mai are cronometrul de 10 minute?": {**timer, "minutes": 10},
                "Quels minuteurs j'ai ?": timer, "Quels sont mes rappels ?": reminder,
                "Combien de temps reste-t-il ?": {}, "Combien de temps reste-t-il sur le minuteur ?": timer,
        }.items():
            with self.subTest(text=text):
                self.assertEqual(commands.match(text), {"action": "list_alarms", **wanted})
        every = {"all": True}
        for text, wanted in {
                "Cancel the timer": timer, "Stop my timer, please": timer, "Cancel all timers": {**timer, **every},
                "Cancel my timers": {**timer, **every}, "Delete all of my reminders": {**reminder, **every},
                "Cancel all timers and reminders": every, "Cancel all alarms": every,
                "Cancel the 10 minute timer": {**timer, "minutes": 10},
                "Cancel the timer for ten minutes": {**timer, "minutes": 10},
                "Cancel the half": None, "Cancel the 1 hour timer": {**timer, "minutes": 60},
                "Cancel the 30 second timer": {**timer, "minutes": 0.5},
                "Cancel the reminder about pills": {**reminder, "text": "pills"},
                "Anulează cronometrul": timer, "Oprește toate cronometrele": {**timer, **every},
                "Anulează cronometrul de 10 minute": {**timer, "minutes": 10},
                "Șterge toate mementourile": {**reminder, **every},
                "Annule le minuteur": timer, "Supprime tous les minuteurs": {**timer, **every},
                "Annule le minuteur de 10 minutes": {**timer, "minutes": 10},
                "Annule tous mes rappels": {**reminder, **every}}.items():
            with self.subTest(text=text):
                self.assertEqual(commands.match(text),
                                 None if wanted is None else {"action": "cancel_alarm", **wanted})


class Running(CommandTest):
    def test_no_model_needed_in_any_language(self):
        self.assertEqual(self.say("Next song"), "Skipping.")
        self.assertEqual(self.say("Mai tare", "ro"), "Dau mai tare.")
        self.assertEqual(self.say("Coupe le son", "fr"), "C'est fait, j'ai coupé ou remis le son.")
        self.assertEqual(self.say("Deschide Discord", "ro"), "Deschid Discord.")
        self.assertRegex(self.say("Quelle heure est-il ?", "fr"), r"^Il est \d\d:\d\d\.$")
        self.assertEqual(self.keys, [0xB0] + [0xAF] * 5 + [0xAD])

    def test_pause_never_starts_the_music(self):
        for text, lang, out, answer, keys in (
                ("Stop the music", "en", "idle", "Nothing is playing.", []),
                ("Pause", "en", "paused", "Done.", []),
                ("Oprește muzica", "ro", "paused", "Gata.", []),
                ("Arrête la musique", "fr", "", "C'est fait.", [0xB2]),    # not in Windows' media controls
                ("Play", "en", "idle", "Done.", [0xB3]),
                ("Unpause the music", "en", "idle", "Done.", [0xB3]),
                ("Pune play", "ro", "idle", "Gata.", [0xB3])):
            with self.subTest(text=text, out=out), \
                    mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)):
                self.keys.clear()
                self.assertEqual(self.say(text, lang), answer)
                self.assertEqual(self.keys, keys)

    def test_history_has_the_command_and_its_result(self):
        self.say("Next song")
        user, answer = brain.history[1:]
        self.assertEqual(user["role"], "user")
        self.assertTrue(user["content"].startswith("[English, ") and user["content"].endswith("] Next song"))
        self.assertEqual(answer, {"role": "assistant",
                                  "content": '{"action": "next_song", "result": "Skipping."}'})

    def test_follow_up_question_sends_it_to_the_model(self):
        self.add(minutes=10)
        self.say("Cancel the timer")
        sent = []

        def ollama(url, json=None, **kwargs):
            sent.extend(m["content"] for m in json["messages"])
            return self.ollama(url, json)

        self.model = {"Which one was that?": '{"action": "none", "reply": "The 10 minute one."}'}
        with mock.patch.object(requests, "post", ollama):
            self.assertEqual(brain.think_stream("Which one was that?", lambda s: None)[0], "The 10 minute one.")
        self.assertTrue(sent[1].endswith("Cancel the timer"))
        self.assertIn('"action": "cancel_alarm"', sent[2])
        self.assertIn("Cancelled 1 timer: 10 minutes.", sent[2])

    def test_model_actions_get_their_real_result_too(self):
        self.model = {"Any timers at all?": '{"action": "list_alarms", "kind": "timer", "result": "You have 9."}'}
        self.assertEqual(brain.think_stream("Any timers at all?", None)[0], "You have no timers.")
        self.assertEqual(brain.history[-1]["content"],
                         '{"action": "list_alarms", "kind": "timer", "result": "You have no timers."}')

    def test_long_results_are_cut_off(self):
        self.model = {"Translate what I copied": '{"action": "use_clipboard", "query": "translate"}'}
        with mock.patch.object(brain.clipboard, "ask", return_value="x" * 8000):
            self.assertEqual(len(brain.think_stream("Translate what I copied", None)[0]), 8000)
        self.assertLess(len(brain.history[-1]["content"]), 400)

    def test_failed_command_is_not_in_the_history(self):
        with mock.patch("os.startfile", side_effect=OSError("no spotify"), create=True), self.assertRaises(OSError):
            self.say("Open Spotify")
        self.assertEqual(len(brain.history), 1)

    def test_history_stays_short(self):
        for _ in range(brain.MAX_MESSAGES):
            self.say("Next")
            self.assertLessEqual(len(brain.history), brain.MAX_MESSAGES + brain.FORGET_AT_ONCE + 1)
        self.assertGreater(len(brain.history), brain.MAX_MESSAGES)

    def test_log_shows_the_time(self):
        self.model = {"Tell me the date and open Steam": '{"action": "open_steam"}'}
        with mock.patch.object(wake.ears, "speech_ended", wake.time.time() - 1.5):
            self.nova_hears("Next song", "Tell me the date and open Steam")
        self.assertRegex(self.log.getvalue(), r"\(end of speech to action: 1\.[5-9]s, instant\)")
        self.assertIn("s, model)", self.log.getvalue())


class LoadingTheModel(CommandTest):
    def loads(self, game=None, gaming_mode=False):
        with mock.patch.object(brain, "warm_up") as warm_up, mock.patch.object(gaming, "on", gaming_mode), \
                mock.patch.object(actions, "running_game", return_value=game):
            before = set(threading.enumerate())
            self.nova_hears("Next song")
            for t in set(threading.enumerate()) - before:
                t.join(5)
            return warm_up.call_count

    def test_at_the_beep_unless_you_are_playing(self):
        self.assertEqual(self.loads(), 1)
        self.assertEqual(self.loads(game="fc_27"), 0)
        self.assertEqual(self.loads(gaming_mode=True), 0)

    def test_slow_game_check_delays_nothing(self):
        checking, done, before = threading.Event(), threading.Event(), set(threading.enumerate())
        self.addCleanup(lambda: [t.join(5) for t in set(threading.enumerate()) - before])
        self.addCleanup(done.set)

        def slow():
            checking.set()
            done.wait(10)

        with mock.patch.object(actions, "running_game", slow):
            self.nova_hears("Next song")            # finishes although the check is still going
            self.assertTrue(checking.wait(5))
            self.assertFalse(done.is_set())
            self.assertEqual(self.said, ["Skipping."])


class Timers(CommandTest):
    def setUp(self):
        """The clock stands still: on a slow PC, "one minute left" became "59 seconds left" during a test."""
        super().setUp()
        patch = mock.patch.object(actions.time, "time", return_value=actions.time.time())
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self):
        return [a["id"] for a in actions._load_list("alarms.json")]

    def test_list(self):
        self.assertEqual(self.say("What timers do I have?"), "You have no timers.")
        self.add(text="take the pills", left=65)
        self.assertEqual(self.say("What timers do I have?"), "You have no timers.")
        self.add(minutes=25, left=12)
        self.add(minutes=10, left=1.5)
        self.assertEqual(self.say("What timers do I have?"),
                         "Timer for 10 minutes: 1 minute 30 seconds left. Timer for 25 minutes: 12 minutes left.")
        self.assertEqual(self.say("List my reminders"), "Reminder, take the pills: 1 hour 5 minutes left.")
        self.assertEqual(self.say("How long is left on the 25 minute timer?"),
                         "Timer for 25 minutes: 12 minutes left.")
        self.assertEqual(self.say("How long is left on the 7 minute timer?"), "I couldn't find that timer.")

    def test_cancel_one(self):
        self.add(minutes=10)
        self.assertEqual(self.say("Cancel the timer"), "Cancelled 1 timer: 10 minutes.")
        self.assertEqual((actions._alarms, self.saved()), ([], []))
        self.assertEqual(self.say("Cancel the timer"), "You have no timers.")

    def test_cancel_the_right_one(self):
        for minutes in (10, 25):
            self.add(minutes=minutes)
        self.add(text="take the pills", left=5)
        self.add(text="call grandma", left=6)
        self.assertEqual(self.say("Cancel the 25 minute timer"), "Cancelled 1 timer: 25 minutes.")
        self.assertEqual(self.say("Cancel the reminder about pills"), "Cancelled 1 reminder: take the pills.")
        self.assertEqual(self.saved(), ["0", "3"])
        self.assertEqual([a["id"] for a in actions._alarms], ["0", "3"])

    def test_not_clear_which_one(self):
        self.add(minutes=10)
        self.add(minutes=25)
        self.assertEqual(self.say("Cancel the timer"),
                         "There is more than one, so I didn't cancel anything. "
                         "Timer for 10 minutes: 10 minutes left. Timer for 25 minutes: 25 minutes left.")
        self.assertEqual(self.saved(), ["0", "1"])

    def test_cancel_all_of_one_kind(self):
        self.add(minutes=10)
        self.add(minutes=25)
        self.add(text="pills", left=5)
        self.add(text="call grandma", left=6)
        self.assertEqual(self.say("Cancel all timers"), "Cancelled 2 timers: 10 minutes and 25 minutes.")
        self.assertEqual(self.saved(), ["2", "3"])
        self.assertEqual(self.say("Cancel all reminders"), "Cancelled 2 reminders: pills, call grandma.")
        self.assertEqual(self.saved(), [])

    def test_what_the_model_may_write(self):
        self.add(minutes=10)
        self.add(text="take the pills", left=5)
        run = lambda **data: actions.run("cancel_alarm", data=data)  # noqa: E731
        self.assertEqual(run(kind="reminder", text="milk"), ["I couldn't find that reminder."])
        self.assertEqual(run(kind="timer", minutes="soon"), ["I couldn't find that timer."])
        self.assertIn("more than one", run(all="false")[0])
        self.assertEqual(run(kind="Timers", all=True), ["Cancelled 1 timer: 10 minutes."])   # not the reminder
        self.assertEqual(self.saved(), ["1"])

    def test_model_says_all_but_you_did_not(self):
        answer = '{"action": "cancel_alarm", "kind": "timer", "all": true}'
        self.model = {"I don't need that timer, drop it": answer, "I don't need any of my timers": answer}
        self.add(minutes=10)
        self.add(minutes=25)
        self.assertIn("more than one", brain.think_stream("I don't need that timer, drop it", None)[0])
        self.assertEqual(self.saved(), ["0", "1"])
        self.assertEqual(brain.think_stream("I don't need any of my timers", None)[0],
                         "Cancelled 2 timers: 10 minutes and 25 minutes.")

    def test_stop_the_alarm_asks_first(self):
        """A timer just rang and is gone: "stop the alarm" must not cancel the reminder that is left."""
        self.addCleanup(setattr, brain, "pending_action", None)
        self.model = {"Could you stop the alarm": '{"action": "cancel_alarm", "kind": "reminder", "text": "pills"}'}
        self.add(text="take the pills", left=60)
        question = "Should I cancel the reminder: take the pills? Say yes or no."
        self.assertEqual(self.say("Stop the alarm"), question)
        self.assertEqual(self.saved(), ["0"])
        self.assertEqual(self.saved(), ["0"])
        self.assertEqual(brain.think_stream("Could you stop the alarm", None)[0], question)
        self.assertEqual(self.saved(), ["0"])
        self.say("Stop the alarm")
        self.assertEqual(brain.confirmed(brain.pending_action, "en"), "Cancelled 1 reminder: take the pills.")
        self.assertEqual(self.saved(), [])

    def test_stop_the_alarm_asks_before_another_timer(self):
        self.addCleanup(setattr, brain, "pending_action", None)
        self.add(minutes=25)
        self.assertEqual(self.say("Stop the alarm"), "Should I cancel the timer for 25 minutes? Say yes or no.")
        self.assertEqual(self.saved(), ["0"])
        self.assertEqual(self.say("Cancel all alarms"), "Cancelled 1 timer: 25 minutes.")

    def test_not_saved_means_not_cancelled(self):
        self.add(minutes=10)
        with mock.patch.object(actions, "_save_list", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.say("Cancel the timer")
        self.assertEqual(len(actions._alarms), 1)

    def test_cancelled_while_it_rings(self):
        first, second = self.add(minutes=600), self.add(text="pills", left=600)
        with mock.patch.object(actions, "_timer_done", lambda minutes: self.say("Cancel all alarms")):
            actions._ring(first)
        with mock.patch.object(actions, "_say_reminder") as remind:
            actions._ring(second)
        remind.assert_not_called()
        self.assertEqual((actions._alarms, self.saved()), ([], []))

    def test_cancelled_stays_cancelled_after_a_restart(self):
        self.add(minutes=10)
        self.add(minutes=25)
        self.say("Cancel the 10 minute timer")
        actions._alarms.clear()
        actions.load_saved_alarms()
        self.assertEqual([a["minutes"] for a in actions._alarms], [25])

    def test_romanian_and_french(self):
        def fill():
            actions._alarms.clear()
            self.add(minutes=1, left=1)
            self.add(minutes=80, left=62)
            self.add(text="ia pastilele", left=20)

        fill()
        self.assertEqual(self.say("Ce cronometre am?", "ro"),
                         "Cronometrul de un minut mai are un minut. "
                         "Cronometrul de o oră 20 de minute mai are o oră 2 minute.")
        self.assertEqual(self.say("Ce mementouri am?", "ro"), "Memento, ia pastilele: peste 20 de minute.")
        self.assertEqual(self.say("Anulează toate cronometrele", "ro"),
                         "Am anulat 2 cronometre: un minut și o oră 20 de minute.")
        fill()
        self.assertEqual(self.say("Quels minuteurs j'ai ?", "fr"),
                         "Minuteur d'une minute : il reste une minute. "
                         "Minuteur d'une heure 20 minutes : il reste une heure 2 minutes.")
        self.assertEqual(self.say("Annule tous les minuteurs", "fr"),
                         "J'ai annulé 2 minuteurs : une minute et une heure 20 minutes.")
        for text in ("You have no timers.", "You have no reminders.", "You have no timers or reminders.",
                     "I couldn't find that timer.", "I couldn't find that reminder.",
                     "I couldn't find that timer or reminder.",
                     "There is more than one, so I didn't cancel anything.",
                     "Cancelled 1 reminder: pills.", "Reminder, pills: 5 minutes left."):
            for lang in ("ro", "fr"):
                self.assertTrue(phrases.lookup(text, lang), text)


if __name__ == "__main__":
    test_nova.unittest.main()
