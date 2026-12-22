"""Tests for Nova. Run:  python -m unittest -v test_nova

Everything real is faked: mic, Whisper, Piper, Ollama, tray icon and Windows. No program is
opened or closed, and the tests work in a temporary folder, away from your notes and timers.
"""
import contextlib
import importlib.util
import io
import os
import re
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
    _fake("faster_whisper", WhisperModel=mock.MagicMock())
    _fake("mouth", STOP=threading.Event(), speak=mock.Mock())
    _fake("sounds", beep=mock.Mock())
    _fake("tray", set_state=mock.Mock(), start=mock.Mock())
    _fake("hotkey", pressed=threading.Event(), start=mock.Mock())

    spec = importlib.util.spec_from_file_location("wake", os.path.join(HERE, "wake.py"))
    module = importlib.util.module_from_spec(spec)
    with mock.patch("os.chdir"):
        try:
            spec.loader.exec_module(module)
        except KeyboardInterrupt:
            pass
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

    def listen(self, stream, wait_for_speech=None, on_recorded=None):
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
        if url.endswith("/api/generate"):        # warm_up
            response.json.return_value = {}
            return response
        question = json["messages"][-1]["content"].split("] ", 1)[1]
        answer = self.model[question]
        if isinstance(answer, Exception):
            raise answer
        line = {"message": {"content": answer}, "done": True}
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

    def test_json_that_is_not_an_object(self):
        for raw in ("[]", "5", "null", '"hi"'):
            with self.subTest(raw=raw):
                self.said.clear()
                self.model["Hello"] = raw
                self.check_next_command_works("Hello", error=None)
                self.assertEqual(self.said[0], "Hmm, I'm not sure.")

    def test_error_message_fails_too(self):
        self.model["Hello"] = requests.ConnectionError("ollama is off")
        self.speak_error = ("went wrong", OSError("no voice"))
        self.check_next_command_works("Hello", error="no voice")

    def test_microphone_reconnects(self):
        self.check_next_command_works(PortAudioError("headset off"), error=None)
        self.assertIn("mic problem: headset off", self.log.getvalue())
        self.assertNotIn("Sorry, something went wrong.", self.said)

    def test_tray_is_waiting_while_microphone_reconnects(self):
        self.nova_hears(PortAudioError("headset off"))
        self.assertEqual(self.states[-1], "waiting")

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
                             "Okay, I'll remind you in 0.001 minutes.")
            self.assertTrue(rang.wait(5))
        speak.assert_called_once_with("Memento: gunoiul", "ro")
        for _ in range(100):                      # the loop still has to take it out of the file
            if not actions._alarms:
                break
            threading.Event().wait(0.02)
        with actions._alarms_lock:
            self.assertEqual(actions._load_list("alarms.json"), [])

    def test_restart_says_missed_reminders_and_forgets_old_ones(self):
        now = actions.time.time()
        actions._save_list("alarms.json", [
            {"id": "1", "kind": "reminder", "text": "old", "due": now - 13 * 3600},
            {"id": "2", "kind": "reminder", "text": "missed", "due": now - 3600},
            {"id": "3", "kind": "timer", "minutes": 5, "due": now + 3600}])
        actions.load_saved_alarms()
        self.assertEqual([(a["id"], a.get("missed", False)) for a in actions._alarms],
                         [("2", True), ("3", False)])


class AuditFixes(NovaTest):
    def test_other_game_is_not_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("Phasmophobia.exe", "UnityCrashHandler64.exe"):
                open(os.path.join(folder, name), "w").close()
            self.assertEqual(actions._game_exe_names(folder), {"phasmophobia.exe"})
            with mock.patch.object(actions, "_running_exes", return_value={"unitycrashhandler64.exe"}):
                self.assertEqual(actions._close_programs_in(folder), "That game isn't running.")
            with mock.patch.object(actions, "_running_exes", return_value={"phasmophobia.exe"}):
                self.assertEqual(actions._close_programs_in(folder), "I couldn't close the game.")
            with mock.patch.object(actions, "_running_exes", side_effect=[{"phasmophobia.exe"}, set()]):
                self.assertEqual(actions._close_programs_in(folder), "Game closed.")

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

    def test_play_my_music_never_pauses(self):
        for out, keys in (("True", 0), ("", 1)):
            with self.subTest(out=out), mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)), \
                    mock.patch.object(actions, "_media_key") as key:
                actions.resume_spotify()
                self.assertEqual(key.call_count, keys)


if __name__ == "__main__":
    unittest.main()
