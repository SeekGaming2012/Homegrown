"""Tests for Nova. Run:  python -m unittest -v test_nova

Everything real is faked: mic, Whisper, Piper, Ollama, tray icon and Windows. No program is
opened or closed, and the tests work in a temporary folder, away from your notes and timers.
"""
import contextlib
import ctypes
import importlib.util
import io
import os
import re
import socket
import sys
import tempfile
import threading
import types
import unittest
from json import dumps
from unittest import mock

import numpy as np
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


class PortAudioError(Exception):
    pass


class FakeStream:
    read_available = 0

    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        return np.full((n, 1), 0.5, dtype=np.float32), False


def hears_speech(audio):
    """Instead of the real speech detector: everything loud is speech."""
    return (np.abs(audio).reshape(-1, 512).max(axis=1) > 0.1).astype(np.float32)[:, None]


def _fake(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


def _load_wake():
    """Import wake.py with fakes. It starts listening straight away, so the fake
    microphone "presses Ctrl+C" to hand control back to the tests."""
    _fake("sounddevice", PortAudioError=PortAudioError,
          InputStream=mock.Mock(side_effect=KeyboardInterrupt),
          query_devices=lambda *args: {"name": "Fake mic"} if args else [],
          default=mock.Mock(hostapi=0),
          _terminate=lambda: None, _initialize=lambda: None)
    _fake("openwakeword", utils=mock.Mock())
    _fake("openwakeword.model", Model=mock.Mock())
    _fake("onnxruntime", disable_telemetry_events=mock.Mock())
    _fake("faster_whisper", WhisperModel=mock.MagicMock())
    _fake("faster_whisper.vad", get_speech_timestamps=mock.Mock(return_value=[]), collect_chunks=mock.Mock(),
          get_vad_model=lambda: hears_speech)
    _fake("mouth", STOP=threading.Event(), speak=mock.Mock(), prepare=mock.Mock(), hush=mock.Mock(),
          saying_wake_word=lambda: False)
    _fake("sounds", beep=mock.Mock())
    _fake("tray", set_state=mock.Mock(), start=mock.Mock(), refresh_menu=mock.Mock())
    _fake("hotkey", pressed=threading.Event(), start=mock.Mock())
    sys.modules["sounddevice"].stop = lambda: None
    sys.modules["sounddevice"]._initialize = mock.Mock()
    sys.modules["faster_whisper"].download_model = mock.Mock(side_effect=OSError)      # nothing downloaded yet
    sys.modules.pop("ears", None)        # or it keeps the fakes from an earlier test file

    spec = importlib.util.spec_from_file_location("wake", os.path.join(HERE, "wake.py"))
    module = importlib.util.module_from_spec(spec)
    with mock.patch("os.chdir"):
        try:
            spec.loader.exec_module(module)
        except KeyboardInterrupt:
            pass
    module.looked_for_devices = sys.modules["sounddevice"]._initialize.call_count
    return module


def setUpModule():
    global wake, actions, brain, language
    old_folder, folder = os.getcwd(), tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    unittest.addModuleCleanup(os.chdir, old_folder)
    os.chdir(folder.name)
    for patch in (mock.patch("ctypes.windll", mock.MagicMock()),
                  mock.patch("winreg.OpenKey", side_effect=OSError),
                  mock.patch("subprocess.run", return_value=mock.Mock(stdout="")),
                  mock.patch("subprocess.Popen"),
                  mock.patch("os.startfile", create=True)):
        patch.start()
        unittest.addModuleCleanup(patch.stop)
    with contextlib.redirect_stdout(io.StringIO()):
        wake = _load_wake()
    import actions
    import brain
    import language


CLOSE = '{"action": "close_game_fc_27"}'
TIME = '{"action": "tell_time"}'


class NovaTest(unittest.TestCase):
    """Drives the real run_forever loop with a script of what you say and what the model answers."""

    def setUp(self):
        self.states, self.said, self.closed = [], [], []
        self.interrupt_on = None     # say the wake word while Nova speaks this text
        self.speak_error = None      # (text, error): fail when saying this text
        self.model = {}              # what you say -> raw model answer, or an error to raise
        self.real_watcher = wake._InterruptWatcher
        brain.pending_action = None
        del brain.history[1:]
        wake.mouth.STOP.clear()
        wake.ears.last_language = "en"

        self.log = io.StringIO()
        for patch in (contextlib.redirect_stdout(self.log),
                      contextlib.redirect_stderr(self.log)):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)

        def close_game():
            self.closed.append("fc_27")
            return "Game closed."

        for patch in (mock.patch.dict(actions.ACTIONS, close_game_fc_27=close_game),
                      mock.patch.object(wake, "speak", self.speak),
                      mock.patch.object(wake, "listen", self.listen),
                      mock.patch.object(wake, "_InterruptWatcher", self.watcher),
                      mock.patch.object(wake, "_input_device", lambda refresh=False: 1),
                      mock.patch.object(wake.tray, "set_state", self.states.append),
                      mock.patch.object(wake.detector, "predict", self.predict),
                      mock.patch.object(wake.sd, "InputStream", FakeStream),
                      mock.patch.object(wake.time, "sleep", lambda s: None),
                      mock.patch.object(requests, "post", self.ollama)):
            patch.start()
            self.addCleanup(patch.stop)

    # ---- the fakes ----
    def predict(self, pcm):
        """Hear the wake word as long as there is something left to say, then press Ctrl+C."""
        if not self.replies:
            raise KeyboardInterrupt
        return {"hey_nova": 1.0}

    def listen(self, stream, wait_for_speech=None, on_recorded=None, early=None):
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def speak(self, text, lang="en"):
        if self.speak_error and self.speak_error[0] in text:
            raise self.speak_error[1]
        if wake.mouth.STOP.is_set():
            return False
        self.said.append(text)
        if self.interrupt_on and self.interrupt_on in text:
            self.interrupt_on = None
            wake.mouth.STOP.set()

    @contextlib.contextmanager
    def watcher(self, stream):
        wake.mouth.STOP.clear()
        yield

    def ollama(self, url, json=None, **kwargs):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        if not json["stream"]:                   # warm_up
            response.json.return_value = {}
            return response
        question = json["messages"][-1]["content"].split("] ", 1)[1]
        answer = self.model[question]
        if isinstance(answer, Exception):
            raise answer
        line = answer if isinstance(answer, dict) else {"message": {"content": answer}, "done": True}
        response.iter_lines.return_value = [dumps(line)]
        return response

    def nova_hears(self, *replies):
        self.replies = list(replies)
        try:
            wake.run_forever()
        except KeyboardInterrupt:
            pass
        except Exception as e:
            self.fail(f"Nova shut down: {e!r}")
        self.assertEqual(self.replies, [], "Nova stopped before hearing everything")


class Bug1InterruptedQuestion(NovaTest):
    def setUp(self):
        super().setUp()
        self.model = {"Close FC 27": CLOSE, "What time is it?": TIME,
                      # once the question is cancelled, this is just a normal command
                      "Yeah, sure": '{"action": "none", "reply": "Okay."}'}

    def test_interrupted_question_is_cancelled(self):
        self.interrupt_on = "Are you sure"
        self.nova_hears("Close FC 27", "Stop", "What time is it?", "Yeah, sure")
        self.assertEqual(self.closed, [])

    def test_interrupted_question_then_command_without_stop(self):
        self.interrupt_on = "Are you sure"
        self.nova_hears("Close FC 27", "What time is it?", "Yeah, sure")
        self.assertEqual(self.closed, [])

    def test_question_that_could_not_be_spoken_is_cancelled(self):
        self.speak_error = ("Are you sure", OSError("no voice"))
        self.nova_hears("Close FC 27", "What time is it?", "Yeah, sure")
        self.assertEqual(self.closed, [])

    def test_normal_yes_still_closes(self):
        self.nova_hears("Close FC 27", "Yes")
        self.assertEqual(self.closed, ["fc_27"])
        self.assertIn("Game closed.", self.said)

    def test_normal_no_leaves_it_open(self):
        self.nova_hears("Close FC 27", "No")
        self.assertEqual(self.closed, [])


class Bug2OneErrorStopsNova(NovaTest):
    def setUp(self):
        super().setUp()
        self.model = {"What time is it?": TIME}

    def check_next_command_works(self, *replies, error):
        self.nova_hears(*replies, "What time is it?")
        self.assertRegex(self.said[-1], r"^It's \d\d:\d\d\.$")
        self.assertEqual(self.states[-1], "waiting")
        if error:
            self.assertIn("Traceback", self.log.getvalue())
            self.assertIn(error, self.log.getvalue())

    def test_ollama_not_running(self):
        self.model["Hello"] = requests.ConnectionError("ollama is off")
        self.check_next_command_works("Hello", error="ollama is off")
        self.assertIn("Sorry, something went wrong.", self.said)
        self.assertNotIn("Hello", str(brain.history))    # or the model could still act on it later

    def test_says_that_ollama_is_not_running(self):
        """With the real error of a port where nothing listens."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{s.getsockname()[1]}/api/chat"
        with self.assertRaises(requests.ConnectionError) as off:
            requests.request("post", url, json={}, timeout=5, proxies=brain.offline.DIRECT)
        self.model["Hello"] = off.exception
        for lang, said in (("en", "Ollama isn't running. Open it"), ("ro", "Ollama nu este pornit."),
                           ("fr", "Ollama n'est pas lancé.")):
            with self.subTest(lang=lang), mock.patch.object(brain.config, "OLLAMA_URL", url):
                self.said.clear()
                wake.ears.last_language = lang
                self.nova_hears("Hello")
                self.assertEqual(len(self.said), 1)
                self.assertTrue(self.said[0].startswith(said), self.said)
        self.said.clear()                            # the same error, but from another address
        wake.ears.last_language = "en"
        self.nova_hears("Hello")
        self.assertEqual(self.said, ["Sorry, something went wrong."])

    def test_tray_is_waiting_right_after_an_error(self):
        self.model["Hello"] = requests.ConnectionError("ollama is off")
        self.nova_hears("Hello")
        self.assertEqual(self.states[-1], "waiting")

    def test_error_message_in_romanian(self):
        wake.ears.last_language = "ro"
        self.model["Salut"] = requests.ConnectionError("ollama is off")
        self.nova_hears("Salut")
        self.assertEqual(self.said, ["Scuze, ceva nu a mers bine."])

    def test_startfile_fails(self):
        self.model["Open Spotify"] = '{"action": "open_spotify"}'
        with mock.patch("os.startfile", side_effect=OSError("no spotify"), create=True):
            self.check_next_command_works("Open Spotify", error="no spotify")
        self.assertIn("Sorry, something went wrong.", self.said)

    def test_failed_action_is_forgotten(self):
        """Otherwise the model thinks it worked."""
        self.model["Note that I need milk"] = '{"action": "add_note", "text": "milk"}'
        with mock.patch.object(actions, "_save_list", side_effect=PermissionError("no access")):
            self.check_next_command_works("Note that I need milk", error="no access")
        self.assertIn("Sorry, something went wrong.", self.said)
        self.assertNotIn("milk", str(brain.history))

    def test_ollama_stops_halfway(self):
        self.model["Hello"] = {"error": "out of memory"}
        self.check_next_command_works("Hello", error="out of memory")
        self.assertEqual(self.said[0], "Sorry, something went wrong.")

    def test_never_silent_after_an_odd_answer(self):
        for raw in ("[]", "5", "null", '"hi"', "", '{"action": "set_reminder", "minutes": 20, "te',
                    '{"action": "none", "reply": ""}', '{"action": "none", "reply": null}'):
            for lang, said in (("en", "Hmm, I'm not sure."), ("ro", "Hmm, nu știu sigur.")):
                with self.subTest(raw=raw, lang=lang):
                    self.said.clear()
                    wake.ears.last_language = lang
                    self.model["Hello"] = raw
                    self.nova_hears("Hello")
                    self.assertEqual(self.said, [said])

    def test_answer_in_the_wrong_place(self):
        """What the real model often wrote when it was asked for the date."""
        self.model["What's the date today?"] = '{"action": {"none": "It\'s Tuesday."}}'
        self.check_next_command_works("What's the date today?", error=None)
        self.assertEqual(self.said[0], "It's Tuesday.")

    def test_error_message_fails_too(self):
        self.model["Hello"] = requests.ConnectionError("ollama is off")
        self.speak_error = ("went wrong", OSError("no voice"))
        self.check_next_command_works("Hello", error="no voice")

    def test_microphone_reconnects(self):
        self.check_next_command_works(PortAudioError("headset off"), error=None)
        self.assertIn("mic problem: headset off", self.log.getvalue())
        self.assertNotIn("Sorry, something went wrong.", self.said)

    def test_a_night_without_a_microphone_does_not_fill_the_log(self):
        """Nova tries again every 2 seconds. But the same problem later on is a new one."""
        problems = [PortAudioError("headset off")] * 500 + [None] + [PortAudioError("headset off")] * 500
        frames = []

        def microphone(**kwargs):
            if not problems:
                raise KeyboardInterrupt
            if problem := problems.pop(0):
                raise problem
            return FakeStream()

        def predict(pcm):
            frames.append(1)
            if len(frames) > 100:                     # 8 seconds: it really worked again
                raise PortAudioError("headset off")
            return {"hey_nova": 0.0}

        with mock.patch.object(wake.sd, "InputStream", microphone), \
                mock.patch.object(wake.detector, "predict", predict), self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        self.assertEqual(self.log.getvalue().count("mic problem: headset off"), 2)

    def test_tray_is_waiting_while_microphone_reconnects(self):
        self.nova_hears(PortAudioError("headset off"))
        self.assertEqual(self.states[-1], "waiting")

    def test_a_click_without_a_microphone_does_nothing_later(self):
        """F9 or a click on the dot while the headset is off: that can be hours before it's back."""
        self.addCleanup(wake.hotkey.pressed.clear)
        tries, listened = [], []

        def microphone(**kwargs):
            tries.append(1)
            if len(tries) < 3:
                wake.hotkey.pressed.set()
                raise PortAudioError("headset off")
            return FakeStream()

        def predict(pcm):                             # nobody says "Hey Nova"
            if len(tries) == 3 and listened.append(wake.hotkey.pressed.is_set()) is None and len(listened) > 2:
                raise KeyboardInterrupt
            return {"hey_nova": 0.0}

        with mock.patch.object(wake.sd, "InputStream", microphone), \
                mock.patch.object(wake.detector, "predict", predict), \
                mock.patch.object(wake, "handle_command") as command:
            self.nova_hears()
        command.assert_not_called()

    def test_ctrl_c_during_a_command_still_quits(self):
        self.replies = [KeyboardInterrupt(), "What time is it?"]
        with self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        self.assertEqual(self.replies, ["What time is it?"])


class Bug3LanguageFile(unittest.TestCase):
    """The bug is the uploaded file, not the code: this shows what it does to a new download."""

    def test_language_with_and_without_the_file(self):
        self.addCleanup(lambda: os.path.exists("language.txt") and os.remove("language.txt"))
        language.set_setting("ro")
        self.assertEqual(language.setting(), "ro")       # what new downloads get now
        os.remove("language.txt")
        self.assertEqual(language.setting(), "auto")     # what they get without the file


class SavedFiles(NovaTest):
    """Notes and alarms must never get lost."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean_up)
        self.clean_up()

    def clean_up(self):
        actions._alarms.clear()
        for f in os.listdir():
            if f.startswith(("notes.", "alarms.")):
                os.remove(f)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_damaged_file_is_kept(self):
        for path in ("notes.json", "alarms.json"):
            with self.subTest(path=path):
                with open(path, "w", encoding="utf-8") as f:
                    f.write('["milk", "eg')
                self.assertEqual(actions._load_list(path), [])
                self.assertEqual(self.read(path + ".bad"), '["milk", "eg')
        self.assertEqual(actions.add_note("new"), "Noted: new.")
        self.assertEqual(actions._load_notes(), ["new"])

    def test_saved_lists_changed_in_another_editor(self):
        """Some editors put an invisible mark (BOM) at the start of the file. That isn't damage."""
        for path, saved in (("notes.json", ["milk"]), ("alarms.json", [{"id": "1", "kind": "timer", "minutes": 1, "due": 9e9}])):
            with self.subTest(path):
                with open(path, "w", encoding="utf-8-sig") as f:
                    f.write(dumps(saved))
                self.assertEqual(actions._load_list(path), saved)
                self.assertFalse(os.path.exists(path + ".bad"))

    def test_damaged_choices_and_alarms(self):
        """Nova didn't even start with these."""
        import personality
        for path, read, normal, choice in (("language.txt", language.setting, "auto", "ro"),
                                           ("personality.txt", personality.current, "Normal", "Pirate")):
            self.addCleanup(lambda path=path: os.path.exists(path) and os.remove(path))
            for saved, expected in ((b"\xff\xfe\x00", normal), (choice.encode("utf-8-sig"), choice)):
                with self.subTest(path=path, saved=saved):
                    with open(path, "wb") as f:
                        f.write(saved)
                    self.assertEqual(read(), expected)
        good = {"id": "3", "kind": "timer", "minutes": 5, "due": actions.time.time() + 3600}
        damaged = [{"id": "1"}, 5, {"id": "2", "kind": "timer", "due": 9e9}, good]
        actions._save_list("alarms.json", damaged)
        actions.load_saved_alarms()
        self.assertEqual((actions._alarms, actions._load_list("alarms.json")), ([good], [good]))
        self.assertEqual(actions._load_list("alarms.json.bad"), damaged)

    def test_every_damaged_copy_is_kept(self):
        for text in ("[1", "[2", "[3"):
            with open("notes.json", "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual(actions._load_list("notes.json"), [])
        self.assertEqual([self.read("notes.json" + end) for end in (".bad", ".bad2", ".bad3")], ["[1", "[2", "[3"])
        actions._save_list("alarms.json.bad", ["older"])
        actions._save_list("alarms.json", [{"id": "1"}])
        actions.load_saved_alarms()
        self.assertEqual(actions._load_list("alarms.json.bad"), ["older"])
        self.assertEqual(actions._load_list("alarms.json.bad2"), [{"id": "1"}])

    def test_file_without_access_is_not_overwritten(self):
        actions.add_note("milk")
        with mock.patch("builtins.open", side_effect=PermissionError), self.assertRaises(PermissionError):
            actions.add_note("new")
        self.assertEqual(actions._load_notes(), ["milk"])

    def test_crash_while_saving_keeps_the_old_notes(self):
        actions.add_note("milk")
        with mock.patch("json.dump", side_effect=OSError("disk full")), self.assertRaises(OSError):
            actions.add_note("new")
        self.assertEqual(actions._load_notes(), ["milk"])

    def test_delete_all_keeps_a_copy(self):
        actions.add_note("milk")
        self.assertEqual(actions.delete_notes("all"), "All notes deleted.")
        self.assertEqual(actions._load_notes(), [])
        self.assertIn("milk", self.read("notes.old.json"))

    def test_delete_one_note(self):
        milk, allergy, mom = "buy milk", "milk allergy test on Friday", "call mom"
        several = "There is more than one, so I didn't delete anything: buy milk, milk allergy test on Friday."
        for notes, query, answer, left in (
                ([milk, mom], "milk", "Deleted the note: buy milk.", [mom]),
                ([milk, mom], "Call mom.", "Deleted the note: call mom.", [milk]),
                ([milk, mom], "last", "Deleted the note: call mom.", [milk]),
                ([milk, mom], None, "Deleted the note: call mom.", [milk]),
                ([milk], "buy eggs", "I couldn't find a note about buy eggs.", [milk]),     # only looks like it
                ([mom], "call bob", "I couldn't find a note about call bob.", [mom]),
                ([milk, allergy], "milk", several, [milk, allergy]),
                ([milk, "milk"], "milk", "Deleted the note: milk.", [milk]),                # exactly this one
                ([milk, milk], "milk", "Deleted the note: buy milk.", [milk]),              # the same one twice
                ([], "milk", "You have no notes.", [])):
            with self.subTest(notes=notes, query=query):
                actions._save_list("notes.json", notes)
                self.assertEqual(actions.delete_notes(query), answer)
                self.assertEqual(actions._load_notes(), left)
                for lang in ("ro", "fr"):
                    self.assertTrue(brain.phrases.lookup(answer, lang))

    def test_deletes_only_the_notes_you_said(self):
        """The real models write "all" for "delete the note", and the small one often doesn't write which note."""
        every, nothing = '{"action": "delete_notes", "query": "all"}', '{"action": "delete_notes"}'
        both, ask = ["milk", "call mom"], "There is more than one, so I didn't delete anything: milk, call mom."
        for notes, you, model, nova, left in (
                (both, "Delete the note", every, ask, both),
                (both, "Delete the note", nothing, ask, both),
                (["milk"], "Delete the note", every, "Deleted the note: milk.", []),
                (both, "Delete the last note", nothing, "Deleted the note: call mom.", ["milk"]),
                (both, "Delete all my notes about milk", every, ask, both),
                (both, "Delete all my notes", every, "All notes deleted.", []),
                (both, "Delete all my notes", nothing, "All notes deleted.", [])):
            with self.subTest(notes=notes, you=you, model=model):
                self.model[you] = model
                actions._save_list("notes.json", notes)
                self.assertEqual(brain.think_stream(you, None)[0], nova)
                self.assertEqual(actions._load_notes(), left)
        for you in ("Please delete all of my notes.", "Delete them all", "Șterge toate notițele mele, te rog",
                    "Șterge-le pe toate", "Supprime toutes mes notes, s'il te plaît."):
            self.assertTrue(brain.commands.says_all_notes(you), you)
        for you in ("Delete my notes", "Delete all milk notes", "Delete everything about milk from my notes",
                    "Șterge toate notițele despre lapte", "Supprime toutes les notes sur le lait"):
            self.assertFalse(brain.commands.says_all_notes(you), you)

    def test_reminder_on_the_right_day(self):
        """The next morning the clocks change in Europe, which made it ring an hour late."""
        class Clock(actions.datetime.datetime):
            @classmethod
            def now(cls):
                return cls(2027, 3, 27, 22, 0)          # a Saturday

        ask, too_far = "When should I remind you?", "I can only set reminders up to a year ahead."
        for data, answer, due in (
                ({"at": "22:30"}, "at 22:30", (3, 27, 22, 30)),
                ({"at": "22:30", "date": "2027-03-27"}, "at 22:30", (3, 27, 22, 30)),
                ({"at": "8:00"}, "tomorrow at 08:00", (3, 28, 8, 0)),
                ({"at": "08:00", "date": "2027-03-27"}, "tomorrow at 08:00", (3, 28, 8, 0)),     # too late for today
                ({"at": "08:00", "date": "2027-03-28"}, "tomorrow at 08:00", (3, 28, 8, 0)),
                ({"at": "09:00", "date": "2027-04-01"}, "on Thursday 1 April at 09:00", (4, 1, 9, 0)),
                ({"at": "2027-04-01T09:00"}, "on Thursday 1 April at 09:00", (4, 1, 9, 0)),
                ({"at": "soon, Thursday"}, ask, None),
                ({"minutes": 90}, "in 1 hour 30 minutes", (3, 27, 23, 30)),
                ({"at": "soon", "minutes": 20}, "in 20 minutes", (3, 27, 22, 20)),
                ({"minutes": 0}, ask, None),
                ({"date": "2027-04-01"}, ask, None),
                ({"at": "09:00", "date": "friday"}, ask, None),
                ({"at": "09:00", "date": "2027-03-26"}, ask, None),
                ({"at": "09:00", "date": "2028-06-01"}, too_far, None),
                ({"minutes": 1e6}, too_far, None)):
            saved = []
            with self.subTest(data=data), mock.patch.object(actions.datetime, "datetime", Clock), \
                    mock.patch.object(actions, "_schedule", saved.append):
                answer = f"Okay, I'll remind you {answer}." if due else answer
                self.assertEqual(actions.set_reminder({"text": "pay the rent", **data}), answer)
                self.assertEqual([Clock.fromtimestamp(a["due"]) for a in saved], [Clock(2027, *due)] if due else [])
                for lang in ("ro", "fr"):
                    self.assertTrue(brain.phrases.lookup(answer, lang))
        friday = "Okay, I'll remind you on Friday 1 January at 09:00."
        self.assertEqual(brain.phrases.lookup(friday, "ro"), "Bine, îți amintesc vineri, 1 ianuarie, la ora 09:00.")
        self.assertEqual(brain.phrases.lookup(friday, "fr"),
                         "D'accord, je te le rappelle vendredi 1er janvier à 09:00.")
        left = f"Reminder, rent: {actions._span(3 * 86400 + 3600)} left."
        self.assertEqual(left, "Reminder, rent: 3 days 1 hour left.")
        self.assertEqual(brain.phrases.lookup(left, "ro"), "Memento, rent: peste 3 zile o oră.")

    def test_model_can_look_up_the_date(self):
        day = mock.Mock(wraps=actions.datetime.date, today=lambda: actions.datetime.datetime(2026, 12, 29).date())
        with mock.patch.object(brain.datetime, "date", day), mock.patch.object(brain.requests, "post") as post:
            brain.history.append({"role": "user", "content": "[English] Remind me on Friday"})
            list(brain._ask_model(extra="Game notes"))
        first, extra, question = post.call_args.kwargs["json"]["messages"]
        for part in ("today/azi/aujourd'hui = Tuesday 2026-12-29", "poimâine/après-demain = Thursday 2026-12-31",
                     ", Friday 2027-01-01", ", Tuesday 2027-01-05."):
            self.assertIn(part, first["content"])
        self.assertEqual((extra["content"], question["content"]), ("Game notes", "[English] Remind me on Friday"))
        self.assertNotIn("Calendar:", brain.history[0]["content"])           # or tomorrow it would still say today

    def test_alarm_waits_until_you_are_done_talking(self):
        import gaming
        rang = threading.Event()
        with mock.patch.object(actions, "_ring", lambda alarm: (actions._alarms.clear(), rang.set())):
            with gaming.lock:                     # held during a whole voice command
                actions._schedule({"id": "1", "kind": "timer", "minutes": 1, "due": 0})
                self.assertFalse(rang.wait(1.5))  # Nova looks every second
            self.assertTrue(rang.wait(5))

    def test_reminder_that_fails_is_tried_again(self):
        alarm = {"id": "1", "kind": "reminder", "text": "pills", "due": 9e9}     # far away: the loop leaves it alone
        actions._schedule(alarm)
        with mock.patch.object(wake.mouth, "speak", side_effect=OSError("no speaker")):
            actions._ring(alarm)
        self.assertEqual(actions._load_list("alarms.json")[0]["text"], "pills")
        self.assertLess(alarm["due"], 9e9)
        self.assertEqual(actions._alarms, [alarm])
        with mock.patch.object(wake.mouth, "speak") as speak:
            actions._ring(alarm)
        speak.assert_called_once_with("Reminder: pills", "en")
        self.assertEqual((actions._load_list("alarms.json"), actions._alarms), ([], []))

    def test_reminder_rings_by_itself_in_the_right_language(self):
        rang = threading.Event()
        with mock.patch.object(brain, "_lang", "ro"), \
                mock.patch.object(wake.mouth, "speak", side_effect=lambda *a: rang.set()) as speak:
            self.assertEqual(actions.set_reminder({"minutes": 0.001, "text": "gunoiul"}),
                             "Okay, I'll remind you in 1 second.")
            self.assertTrue(rang.wait(5))
        speak.assert_called_once_with("Memento: gunoiul", "ro")
        for _ in range(100):                      # the loop still has to take it out of the file
            if not actions._alarms:
                break
            threading.Event().wait(0.02)
        with actions._alarms_lock:
            self.assertEqual(actions._load_list("alarms.json"), [])

    def test_restart_says_every_missed_reminder_and_forgets_old_timers(self):
        now = actions.time.time()
        actions._save_list("alarms.json", [
            {"id": "1", "kind": "reminder", "text": "old", "due": now - 13 * 3600},
            {"id": "2", "kind": "reminder", "text": "missed", "due": now - 3600},
            {"id": "3", "kind": "timer", "minutes": 5, "due": now + 3600},
            {"id": "4", "kind": "timer", "minutes": 5, "due": now - 13 * 3600}])
        actions.load_saved_alarms()
        self.assertEqual([(a["id"], a.get("missed", False)) for a in actions._alarms],
                         [("1", True), ("2", True), ("3", False)])


class AuditFixes(NovaTest):
    def test_other_game_is_not_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("Phasmophobia.exe", "UnityCrashHandler64.exe"):
                open(os.path.join(folder, name), "w").close()
            self.assertEqual(actions._game_exe_names(folder), {"phasmophobia.exe"})
            with mock.patch.object(actions, "_running_programs", return_value=[("unitycrashhandler64.exe", 1)]):
                self.assertEqual(actions._close_programs_in(folder), "That game isn't running.")
            with mock.patch.object(actions, "_running_programs", return_value=[("phasmophobia.exe", 1)]):
                self.assertEqual(actions._close_programs_in(folder), "I couldn't close the game.")
            with mock.patch.object(actions, "_running_programs", side_effect=[[("phasmophobia.exe", 1)], [], []]):
                self.assertEqual(actions._close_programs_in(folder), "Game closed.")

    def test_screen_and_clipboard_problems_in_your_language(self):
        """The model may be the problem, so these must be written out in phrases.py."""
        import screen
        clipboard, off = brain.clipboard, requests.ConnectionError("ollama is off")
        for lang in ("en", "ro", "fr"):
            said = []
            with mock.patch.object(brain, "_lang", lang), mock.patch.object(brain.gaming, "ask") as ask:
                with mock.patch.object(clipboard, "get_text", return_value=""):
                    said.append(clipboard.ask("summarise"))
                with mock.patch.object(screen, "_screenshot_jpeg", side_effect=OSError):
                    said.append(screen.look("what is this"))
                ask.assert_not_called()
                with mock.patch.object(clipboard, "get_text", return_value="copied"), \
                        mock.patch.object(screen, "_screenshot_jpeg", return_value=""):
                    for ask.side_effect, ask.return_value in ((off, None), (None, "")):
                        said += [clipboard.ask("summarise"), screen.look("what is this")]
            with self.subTest(lang=lang):
                if lang == "en":
                    english = said
                    self.assertEqual(said[1], "I couldn't take a screenshot.")
                else:
                    self.assertEqual(said, [brain.phrases.lookup(text, lang) for text in english])

    def test_installed_while_nova_was_running(self):
        new = mock.Mock(stdout='[{"Name": "Blender", "AppID": "b"}, {"Name": "Photoshop", "AppID": "p"}]')
        with mock.patch.dict(actions._installed_apps, {"claude": ("Claude", "c"), "photos": ("Photos", "f")}, clear=True), \
                mock.patch("subprocess.run", return_value=new) as look:
            self.assertEqual(actions.open_app("Claude"), "Opening Claude.")
            look.assert_not_called()                  # looking takes a moment, so only when it's needed
            self.assertEqual(actions.open_app("Photoshop"), "Opening Photoshop.")       # not Photos
            self.assertEqual(actions.open_app("Blender"), "Opening Blender.")
            self.assertEqual(actions.open_app("Blander"), "Opening Blender.")           # misheard
            self.assertEqual(actions.open_app("Krita"), "I couldn't find an app called Krita.")

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(actions._folder_cache, clear=True), mock.patch.dict(actions._exe_cache, clear=True), \
                mock.patch.object(actions, "_running_programs", return_value=[("fc27.exe", 1)]), \
                mock.patch.object(actions, "_steam_game_folder", return_value=None) as find:
            self.assertIsNone(actions.running_game(["fc_27"]))      # not installed
            find.return_value = folder
            self.assertIsNone(actions.running_game(["fc_27"]))      # still downloading
            open(os.path.join(folder, "FC27.exe"), "w").close()
            self.assertEqual(actions.running_game(["fc_27"]), "fc_27")

    def test_two_voices_at_once(self):
        """The real mouth.py with a fake Piper: both threads must play their own sentence."""
        played = {}

        class Voice:
            def synthesize_wav(self, text, wav):
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(22050)
                for _ in range(20):
                    wav.writeframes(np.full(100, int(text), dtype=np.int16).tobytes())
                    threading.Event().wait(0.001)

        _fake("piper", PiperVoice=mock.Mock())
        spec = importlib.util.spec_from_file_location("real_mouth", os.path.join(HERE, "mouth.py"))
        mouth = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mouth)
        mouth._voice_for = lambda lang: Voice()
        mouth.sounds = mock.Mock(play=lambda audio, rate, stop: played.update(
            {threading.current_thread().name: set((audio * 32768).round())}))
        threads = [threading.Thread(target=mouth.speak, args=(n,), name=n) for n in ("1", "2")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(played, {"1": {1}, "2": {2}})

    def test_whisper_repeating_its_hints(self):
        hints = "Hey Nova, open Claude, Spotify, Steam, Discord, Obsidian, Chrome, FC 27, Phasmophobia, gaming mode off"
        echo = wake.ears._is_echo
        self.assertTrue(echo("open Claude, Spotify, Steam, Discord, Obsidian, Chrome, FC 27, Phasmophobia", hints))
        self.assertTrue(echo(language.HINTS["fr"], language.HINTS["fr"]))
        for command in ("Open Claude", "Hey Nova, open Claude.", "Gaming mode off", ""):
            self.assertFalse(echo(command, hints))
        for lang in ("ro", "fr"):                 # each example command must still work when you say it
            for command in re.split(r"[.?!]", language.HINTS[lang]):
                self.assertFalse(echo(command, language.HINTS[lang]), command)

    def test_whisper_only_goes_online_to_download(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(wake.ears, "WhisperModel") as model, \
                mock.patch.object(wake.ears, "download_model", return_value=folder) as find:
            for name in ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin"):
                wake.ears._whisper("small", device="cpu")
                model.assert_called_with("small", device="cpu")      # not complete: this downloads the rest
                open(os.path.join(folder, name), "w").close()
            wake.ears._whisper("small", device="cpu")
            model.assert_called_with(folder, device="cpu")
            find.side_effect = FileNotFoundError                     # never downloaded
            wake.ears._whisper("small", device="cpu")
            model.assert_called_with("small", device="cpu")
            for call in find.call_args_list:
                self.assertTrue(call.kwargs["local_files_only"])

    def test_nothing_heard(self):
        for setting, sorry in (("auto", "Sorry, I didn't catch that."), ("ro", "Scuze, nu am înțeles.")):
            with self.subTest(setting=setting), mock.patch.object(language, "setting", return_value=setting):
                self.said.clear()
                self.nova_hears("")
                self.assertEqual(self.said, [sorry])

    def test_no_microphone_at_all(self):
        self.model = {"What time is it?": TIME}
        found = [PortAudioError("Error querying device -1"), {"name": "Fake mic"}]
        with mock.patch.object(wake.sd, "query_devices", side_effect=found):
            self.nova_hears("What time is it?")
        self.assertIn("Error querying device -1", self.log.getvalue())

    def test_closing_in_romanian(self):
        wake.ears.last_language = "ro"
        self.model = {"Inchide FC 27": CLOSE}
        self.nova_hears("Inchide FC 27", "da")
        self.assertEqual(self.said[1:], ["Închid.", "Am închis jocul."])

    def test_interrupted_answer_is_finished_for_the_model(self):
        self.model = {"Tell a story": '{"action": "none", "reply": "One. Two."}'}

        def say_then_interrupt(heard, say, lang):
            brain.history.append({"role": "user", "content": heard})
            wake.mouth.STOP.set()
            say("Two.")

        with mock.patch.object(brain, "think_stream", say_then_interrupt):
            self.nova_hears("Tell a story", "stop")
        self.assertEqual([m["role"] for m in brain.history[1:]], ["user", "assistant"])

    def test_interrupted_before_the_action(self):
        """You say "Hey Nova, stop" while the model is still thinking: then it must not do it anyway."""
        self.model = {"Get rid of my notes": '{"action": "delete_notes", "query": "all"}'}
        ollama, before = self.ollama, list(brain.history)

        def slow(url, **kwargs):
            wake.mouth.STOP.set()
            return ollama(url, **kwargs)

        with mock.patch.object(requests, "post", slow), mock.patch.object(wake, "_warm_up"), \
                mock.patch.dict(actions.ACTIONS, delete_notes=mock.Mock(return_value="All notes deleted.")):
            self.nova_hears("Get rid of my notes", "stop")
            actions.ACTIONS["delete_notes"].assert_not_called()
        self.assertEqual((self.said, brain.history), ([], before))

    def test_interrupt_a_model_that_hangs(self):
        """Nova only reacted when the model answered, or after 2 minutes."""
        hangs = threading.Event()
        self.addCleanup(hangs.set)
        half = [dumps({"message": {"content": '{"action": "none", "reply": "One. Tw'}})]

        def lines():
            yield from half
            hangs.wait(10)

        response = mock.MagicMock(iter_lines=lines)
        response.__enter__.return_value = response
        for name, post, said, kept in (("halfway", lambda url, **kwargs: response, ["One."], 2),
                                       ("before the answer", lambda url, **kwargs: hangs.wait(10), [], 0)):
            with self.subTest(name), mock.patch.object(requests, "post", post), mock.patch.object(wake, "_warm_up"):
                self.said.clear()
                before = list(brain.history)
                interrupt = threading.Timer(0.3, wake.mouth.STOP.set)
                interrupt.start()
                started = actions.time.monotonic()
                self.nova_hears("Tell a story", "stop")
                self.assertLess(actions.time.monotonic() - started, 3)
                self.assertEqual((self.said, brain.history[:len(before)]), (said, before))
                self.assertEqual(len(brain.history) - len(before), kept)     # "explain that again" must make sense

    def test_interrupted_question_does_not_load_the_big_model_later(self):
        """You interrupt while the 12B loads, and turn gaming mode on: it must be gone after that."""
        import gaming
        asked, loaded, order = threading.Event(), threading.Event(), []

        def post(url, json=None, stream=False, **kwargs):
            if stream:
                asked.set()
                loaded.wait(5)
            order.append((json["model"], json.get("keep_alive") != 0))
            return mock.MagicMock()

        def interrupt():
            asked.wait(5)
            wake.mouth.STOP.set()

        self.addCleanup(setattr, gaming, "on", False)
        big, small = wake.config.MODEL_NAME, wake.config.GAMING_MODEL
        with mock.patch.object(requests, "post", post), mock.patch.object(gaming, "_switch_whisper"), \
                mock.patch.object(gaming, "_open_app"):
            threading.Thread(target=interrupt).start()
            self.assertEqual(wake._think_and_talk("Tell a story"), ("(interrupted)", True))
            threading.Timer(0.3, loaded.set).start()
            gaming.switch_on()
        self.assertEqual(order, [(big, True), (small, True), (big, False)])

    def test_game_notes_only_for_that_game(self):
        import gamehelp
        clock = mock.Mock(return_value=1e9)
        with mock.patch.object(gamehelp, "FOLDER", os.path.join(HERE, "gamehelp")), \
                mock.patch.object(gamehelp, "_running_game", return_value=None), \
                mock.patch.object(gamehelp.time, "time", clock), \
                mock.patch.multiple(gamehelp, _last_game=None, _last_time=0.0):
            self.assertIsNone(gamehelp.notes_for("What will the future bring?"))
            self.assertIn("phasmophobia", gamehelp.notes_for("Which ghost has orbs?"))
            clock.return_value += 9 * 60
            self.assertIn("phasmophobia", gamehelp.notes_for("And the Demon?"))
            clock.return_value += 9 * 60           # 18 minutes after the game was named
            self.assertIsNone(gamehelp.notes_for("What is the capital of France?"))

    def test_game_notes_saved_by_another_editor(self):
        """One file that wasn't UTF-8 made every question fail, also those that have nothing to do with games."""
        import gamehelp
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(gamehelp, "FOLDER", folder):
            for name, encoding in (("bad", "utf-16"), ("good", "utf-8-sig")):
                with open(os.path.join(folder, name + ".md"), "w", encoding=encoding) as f:
                    f.write(f"names: {name} game\nJump.")
            self.assertEqual(gamehelp._games(), {"good": (["good game", "good"], "Jump.")})
        self.assertIn("bad.md", self.log.getvalue())

    def test_only_a_clear_yes(self):
        for reply in ("Yes.", "Yeah, sure", "Yes, please close it", "Do it", "Yes, close FC 27",
                      "Da.", "Da, închide-l", "Sigur, închide jocul",
                      "Da, sunt sigură", "Sigur că da", "Da, mulțumesc", "Yes, thank you",
                      "Oui, je suis sûr", "Bien sûr !", "Oui, merci", "Oui !", "Oui, vas-y", "Ferme le jeu, s'il te plaît"):
            self.assertTrue(wake.is_yes(reply, "fc 27"), reply)
        for reply in ("", "No", "Okay", "Please", "Yes?", "Are you sure?", "Yes, but wait", "Yes, no", "I'm not sure",
                      "Don't close it", "Sure, after I save", "Close Discord", "Yes, close Phasmophobia",
                      "Nu", "Nu închide", "Nu sunt sigur", "Da, dar stai puțin",
                      "Non", "Ne ferme pas", "Je ne suis pas sûr", "Pas sûr", "Merci", "Oui, mais attends", "Nu sunt sigură", "Mulțumesc"):
            self.assertFalse(wake.is_yes(reply, "fc 27"), reply)

    def test_stop_without_accents(self):
        for stop in ("Stop.", "That’s enough!", "Arrête.", "Arrete", "Arrête-toi !", "Ca suffit.", "Tais toi",
                     "Las-o balta.", "Lasa", "Oprește-te."):
            with self.subTest(stop=stop):
                self.nova_hears(stop)                 # asking the model would say something
                self.assertEqual(self.said, [])

    def test_only_the_wake_word_is_cut_off(self):
        for heard, command in {
                "Nova, what time is it?": "what time is it?", "Hey Nova, open Spotify.": "open Spotify.",
                "Hey, Nova. Pause": "Pause", "Hey Jarvis, stop": "stop", "Hey Nova!": "",
                "Novak Djokovic, how old is he?": "Novak Djokovic, how old is he?",
                "Nova's voice is too quiet": "Nova's voice is too quiet", "Open Nova Launcher": "Open Nova Launcher",
                "Thank you.": "", "Thank you, stop": "Thank you, stop"}.items():     # Whisper hears that in silence
            self.assertEqual(wake.ears._clean(heard), command)

    def test_f9_while_you_talk(self):
        """Nova is listening already, so it means nothing. Just after that, it stops the answer."""
        self.addCleanup(wake.hotkey.pressed.clear)

        def speak(text, lang="en"):
            wake.mouth.STOP.wait(0.5)             # time to be interrupted
            self.speak(text, lang)

        for too_early, replies in ((True, ["What time is it?"]), (False, ["What time is it?", "stop"])):
            def listen(stream, wait_for_speech=None, on_recorded=None, early=None):
                if too_early:
                    wake.hotkey.pressed.set()
                on_recorded()
                if not too_early:
                    wake.hotkey.pressed.set()
                return self.listen(stream)

            self.replies = list(replies)
            self.said.clear()
            with self.subTest(too_early=too_early), mock.patch.object(wake, "listen", listen), \
                    mock.patch.object(wake, "speak", speak), \
                    mock.patch.object(wake, "_InterruptWatcher", self.real_watcher), \
                    mock.patch.object(wake.detector, "predict", lambda pcm: {"hey_nova": 0.0}):
                wake.handle_command(FakeStream())
                self.assertEqual(len(self.said), 1 if too_early else 0)
                self.assertEqual(self.replies, [])

    def test_log_says_what_woke_nova(self):
        scores = [{"hey_nova": 0.25, "hey_jarvis": 0.0}, {"hey_nova": 0.0, "hey_jarvis": 0.0},
                  {"hey_nova": 0.1, "hey_jarvis": 0.8}]
        self.replies = ["What time is it?"]
        with mock.patch.object(wake.detector, "predict", side_effect=scores + [KeyboardInterrupt]), \
                self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        self.assertIn("(almost: Hey Nova score 0.25, needs 0.3", self.log.getvalue())
        self.assertIn("(woke up: Hey Jarvis score 0.80, needs 0.3", self.log.getvalue())

    def test_log_when_f9_wakes_nova(self):
        self.addCleanup(wake.hotkey.pressed.clear)
        wake.hotkey.pressed.set()
        self.replies = ["What time is it?"]
        with mock.patch.object(wake.detector, "predict", side_effect=[{"hey_nova": 0.0}, KeyboardInterrupt]), \
                self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        self.assertEqual(self.replies, [])
        self.assertIn("(hotkey pressed)", self.log.getvalue())
        self.assertNotIn("woke up", self.log.getvalue())

    def test_log_says_what_interrupted_nova(self):
        with mock.patch.object(wake.detector, "predict", return_value={"hey_nova": 0.7}):
            watcher = self.real_watcher(FakeStream())
            with watcher:
                watcher.thread.join(5)
        self.assertTrue(wake.mouth.STOP.is_set())
        self.assertIn("(interrupted by Hey Nova, score 0.70", self.log.getvalue())

    def test_own_wake_word_is_ignored(self):
        """Nova says "Hey Nova" itself: no interruption and no wake-up. You say it later: it counts."""
        own = iter([True, True, False])
        with mock.patch.object(wake.mouth, "saying_wake_word", lambda: next(own)), \
                mock.patch.object(wake.detector, "predict", return_value={"hey_nova": 0.9}) as predict:
            watcher = self.real_watcher(FakeStream())
            with watcher:
                watcher.thread.join(5)
            self.assertTrue(wake.mouth.STOP.is_set())
            self.assertEqual(predict.call_count, 3)

            wake.mouth.STOP.clear()
            own = iter([True, False])
            predict.side_effect = [{"hey_nova": 0.9}] * 2 + [KeyboardInterrupt]
            self.replies = ["What time is it?"]
            with self.assertRaises(KeyboardInterrupt):
                wake.run_forever()
        self.assertEqual(self.replies, [])
        self.assertEqual(self.log.getvalue().count("ignored Hey Nova"), 3)
        self.assertEqual(self.log.getvalue().count("woke up"), 1)

    def test_listens_soon_after_every_beep(self):
        """Nova hears nothing until the beep returns, and that includes the silence after it."""
        silences = []

        def listen(*args, **kwargs):
            silences.append(wake.sounds.beep.call_args.kwargs.get("tail", 0.5))
            return self.listen(*args, **kwargs)

        self.model = {"Close FC 27": CLOSE}
        self.interrupt_on = "Skipping"
        with mock.patch.object(wake, "listen", listen), mock.patch.object(wake, "FOLLOW_UP_SECONDS", 5):
            self.nova_hears("Next song", "Close FC 27", "No", "")
        # after the wake word, an interruption, "are you sure?" and an answer
        self.assertEqual(silences, [0.1] * 4)

    def test_silence_after_a_sound(self):
        spec = importlib.util.spec_from_file_location("real_sounds", os.path.join(HERE, "sounds.py"))
        sounds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sounds)
        played = []
        sounds.sd = mock.Mock(play=lambda audio, rate: played.append(round(len(audio) / rate, 2)),
                              get_stream=lambda: mock.Mock(active=False))
        sounds._last_end = sounds.time.time()     # the headphones are awake
        sounds.beep((880, 100))
        sounds.beep((880, 100), tail=0.1)
        self.assertEqual(played, [0.6, 0.2])

    def test_speaker_that_never_finishes(self):
        """Nova waited forever then, and no longer reacted to anything."""
        spec = importlib.util.spec_from_file_location("real_sounds", os.path.join(HERE, "sounds.py"))
        sounds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sounds)
        sounds.STUCK_AFTER = 0.1
        end = sounds.time.monotonic() + 3            # so this test ends without the fix too
        stuck = mock.Mock()
        type(stuck).active = property(lambda self: sounds.time.monotonic() < end)
        sounds.sd = mock.Mock(get_stream=lambda: stuck, PortAudioError=PortAudioError)
        with self.assertRaises(PortAudioError):      # so Nova looks for the speaker again
            sounds.beep((880, 100), tail=0)
        sounds.sd.stop.assert_called_once()

    def test_thinking_sound_holds_nothing_up(self):
        order, go, before = [], threading.Event(), set(threading.enumerate())
        with mock.patch.object(wake.sounds, "beep", lambda *tones, **options: (go.wait(5), order.append("beep"))):
            wake._thinking_sound()
            order.append("Whisper starts")
            go.set()
            for t in set(threading.enumerate()) - before:
                t.join(5)
        self.assertEqual(order, ["Whisper starts", "beep"])

    def test_streamed_answer_with_codes_for_letters(self):
        """JSON may write "ă" as \\u0103 and a smiley as two of those, and they can arrive in pieces."""
        raw = dumps({"action": "none", "reply": 'Bună ziua! Zi "Nova"?\nE în C:\\Nova \U0001F600. Gata'})
        self.assertIn(r"\u0103", raw)
        for size in (1, 5, len(raw)):
            pieces, said = [], []

            def lines():
                for i in range(0, len(raw), size):
                    pieces.append(raw[i:i + size])
                    yield dumps({"message": {"content": pieces[-1]}})

            response = mock.MagicMock(iter_lines=lines)
            response.__enter__.return_value = response
            with self.subTest(size=size), mock.patch.object(requests, "post", return_value=response):
                answer = brain.think_stream("Salut", lambda sentence: said.append((sentence, len(pieces))), "ro")
                self.assertEqual([s for s, _ in said], ["Bună ziua!", 'Zi "Nova"?', "E în C:\\Nova.", "Gata"])
                self.assertEqual(answer, ('Bună ziua! Zi "Nova"? E în C:\\Nova. Gata', True))
                if size == 1:
                    self.assertLess(said[0][1], len(pieces) / 2)      # it talks while the model still writes

    def test_windows_default_mic_is_opened_only_once(self):
        """With INPUT_DEVICE = None, all sound was restarted every 5 seconds."""
        seconds_16 = [{"hey_nova": 0.0}] * 200
        with mock.patch.object(wake.config, "INPUT_DEVICE", None), \
                mock.patch.object(wake.ears, "_cached_device", "unset"), \
                mock.patch.object(wake, "_input_device", wake.ears._input_device), \
                mock.patch.object(wake.sd, "query_devices", lambda *a, **k: {"name": "Default mic", "index": 3}), \
                mock.patch.object(wake.sd, "_terminate") as restart, \
                mock.patch.object(wake.sd, "InputStream", side_effect=FakeStream) as opened, \
                mock.patch.object(wake.detector, "predict", side_effect=seconds_16 + [KeyboardInterrupt]), \
                self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        restart.assert_not_called()
        self.assertEqual([call.kwargs["device"] for call in opened.call_args_list], [3])

    def test_mic_or_speaker_plugged_in(self):
        """Nova stayed on the fallback mic and the old speaker until it was restarted."""
        used, connected = [], [1, 1, "Speakers"]

        def predict(pcm):
            used.append(opened.call_args.kwargs["device"])
            if len(used) == 100:
                connected[0] = 2                     # you plug your mic back in
            if len(used) == 300:
                raise KeyboardInterrupt
            return {"hey_nova": 0.0}

        with mock.patch.object(wake.ears, "_look_at_devices", lambda: tuple(connected)), \
                mock.patch.object(wake.ears, "_known_devices", tuple(connected)), \
                mock.patch.object(wake, "_input_device", lambda refresh=False: connected[0]), \
                mock.patch.object(wake.sd, "_terminate") as restart, \
                mock.patch.object(wake.sd, "InputStream", side_effect=FakeStream) as opened, \
                mock.patch.object(wake.detector, "predict", predict), self.assertRaises(KeyboardInterrupt):
            wake.run_forever()
        restart.assert_called_once()                 # it interrupts the sound, so only when something changed
        self.assertEqual((used[0], used[99], used[-1]), (1, 1, 2))
        self.assertLess(used.count(1), 100 + 70)     # within about 5 seconds

    def test_another_speaker_chosen_in_windows(self):
        speakers, chosen = ["Speakers (Realtek)", "Headphones (HyperX)"], [0]

        def which(device, message, number, flags):
            number._obj.value = chosen[0]

        def about(number, speaker, size):
            speaker._obj.name = speakers[number.value or 0]

        winmm = mock.Mock(waveOutMessage=which, waveOutGetDevCapsW=about,
                          waveInGetNumDevs=lambda: 1, waveOutGetNumDevs=lambda: 2)
        ears = wake.ears
        with mock.patch.object(ears.ctypes, "windll", mock.Mock(winmm=winmm)), \
                mock.patch.object(ears, "_known_devices", ears._look_at_devices()):
            self.assertFalse(ears.devices_changed())
            chosen[0] = 1
            self.assertTrue(ears.devices_changed())
            ears.restart_audio()
            self.assertFalse(ears.devices_changed())
            speakers.reverse()                        # Windows can also give the chosen one the old number
            self.assertTrue(ears.devices_changed())

    @unittest.skipUnless(sys.platform == "win32", "asks Windows itself")
    def test_looking_at_the_real_devices(self):
        """Without fakes. It only looks, so it needs no speaker and changes nothing."""
        with mock.patch.object(wake.ears.ctypes, "windll", ctypes.LibraryLoader(ctypes.WinDLL)):
            mics, speakers, name = wake.ears._look_at_devices()
        self.assertEqual(bool(name), speakers > 0, (mics, speakers, name))
        self.assertEqual(ctypes.sizeof(wake.ears._WAVEOUTCAPS), 84)      # what Windows expects

    def test_looks_for_devices_after_loading(self):
        """A headset can connect while Nova starts, and loading Whisper takes a while."""
        self.assertEqual(wake.looked_for_devices, 1)

    def test_restarting_the_sound(self):
        steps = mock.Mock()                      # stop first: that closes the last sound while it still exists
        with mock.patch.multiple(wake.sd, stop=steps.stop, _terminate=steps.terminate, _initialize=steps.initialize), \
                mock.patch.object(wake.ears, "_known_devices", None):
            wake.ears.restart_audio()
            self.assertFalse(wake.ears.devices_changed())
        self.assertEqual([call[0] for call in steps.mock_calls], ["stop", "terminate", "initialize"])

    def test_mic_problem_does_not_cut_off_a_reminder(self):
        import gaming
        restarted, speaking = threading.Event(), threading.Event()
        with mock.patch.object(wake.sd, "_terminate", restarted.set), \
                mock.patch.object(wake.sd, "InputStream", side_effect=[PortAudioError("unplugged"), KeyboardInterrupt]):
            def reminder():
                with gaming.lock:                    # like _alarm_loop
                    speaking.set()
                    cut_off.append(restarted.wait(0.3))

            cut_off, t = [], threading.Thread(target=reminder)
            t.start()
            speaking.wait(5)
            with self.assertRaises(KeyboardInterrupt):
                wake.run_forever()
            t.join(5)
        self.assertEqual((cut_off, restarted.is_set()), ([False], True))

    def test_clipboard_that_another_program_has_open(self):
        clipboard, copied = brain.clipboard, ctypes.create_unicode_buffer("copied")
        with mock.patch.object(clipboard, "_user32") as windows, mock.patch.object(clipboard, "_kernel32") as memory:
            windows.GetClipboardData.return_value = memory.GlobalLock.return_value = ctypes.addressof(copied)
            windows.OpenClipboard.side_effect = [0, 0, 1]
            self.assertEqual(clipboard.get_text(), "copied")
            windows.OpenClipboard.side_effect = lambda window: 0
            with self.assertRaises(OSError):            # not "your clipboard is empty"
                clipboard.get_text()
        with mock.patch.object(clipboard, "get_text", return_value="copied"), \
                mock.patch.object(brain.gaming, "ask", return_value="Un rezumat."), \
                mock.patch.object(brain, "_lang", "ro"):
            for worked, answer in ((True, "Un rezumat."),
                                   (False, "Un rezumat. Nu am putut pune răspunsul în clipboard.")):
                with mock.patch.object(clipboard, "set_text", return_value=worked):
                    self.assertEqual(clipboard.ask("rezumă", "Romanian"), answer)

    def test_tray_shows_what_you_chose_by_voice(self):
        self.addCleanup(brain.apply_personality)
        self.addCleanup(lambda: os.path.exists("personality.txt") and os.remove("personality.txt"))
        voices = {"Amy (American)": "amy.onnx", "Ryan (American)": "ryan.onnx"}
        with mock.patch.multiple(wake.mouth, create=True, available_voices=lambda: voices, set_voice=mock.Mock()), \
                mock.patch.object(wake.tray, "refresh_menu") as refresh:
            actions.change_personality("pirate")
            self.assertEqual(refresh.call_count, 1)
            actions.change_voice("Ryan")
            self.assertEqual(refresh.call_count, 2)
            actions.change_voice("Nobody")            # nothing changed
            self.assertEqual(refresh.call_count, 2)

    def test_play_my_music_never_pauses(self):
        for out, keys in (("True", 0), ("", 1)):
            with self.subTest(out=out), mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)), \
                    mock.patch.object(actions, "_media_key") as key:
                actions.resume_spotify()
                self.assertEqual(key.call_count, keys)


if __name__ == "__main__":
    unittest.main()
