"""Tests for coding mode. Run:  python -m unittest -v test_coding

Uses the fakes from test_nova.py and test_gaming.py, plus a fake lms (LM Studio's command line tool).
"""
import importlib.util
import inspect
import json
import os
import re
import subprocess
import threading
import unittest
from json import dumps
from unittest import mock

import requests

import test_gaming
import test_nova
from test_gaming import BIG, SMALL
from test_nova import _fake

QWEN = "qwen/test"


def setUpModule():
    global actions, brain, clipboard, coding, commands, config, ears, gaming, phrases, screen, wake
    test_gaming.setUpModule()
    wake = test_nova.wake
    import actions, brain, clipboard, coding, commands, config, ears, gaming, phrases, screen  # noqa: E401


class FakeLmStudio:
    """LM Studio and its lms program. It behaves like the real one (0.4.32) did on 26 December 2026."""

    def __init__(self):
        self.installed = [QWEN, "other/model"]
        self.loaded, self.status = [], "idle"
        self.open = self.window = self.serving = False
        self.opening = 0                    # how many more times lms can't reach it yet
        self.opens_slowly = 2
        self.appears_slowly = 0             # how many looks at the running programs it takes to show up
        self.appearing = 0
        self.serves_by_itself = True        # a setting in LM Studio
        self.started_hidden = False         # lms had to start it, so there is no window
        self.calls, self.closing = [], []
        self.no_lms = self.stuck = False
        self.errors = {}                    # "load" -> (what lms writes when it fails)
        self.loading = threading.Event()    # lms load is running
        self.finish = threading.Event()     # let it finish
        self.finish.set()
        self.port = 1234
        self.chats = []                     # every question asked
        self.reads = []                     # what it had to read before the first question
        self.answer = '{"action": "none", "reply": "Paris. It is in France."}'
        self.deltas = None                  # the pieces it is sent in, if that matters
        self.can_turn_off_thinking = True
        self.closed_early = threading.Event()
        self.reading = lambda: None         # what happens while it reads

    def post(self, url, json, stream=False, **kwargs):
        """Its server. It would load a model that isn't loaded, so Nova must never ask for one."""
        if not self.serving or url != f"http://127.0.0.1:{self.port}/v1/chat/completions":
            raise requests.ConnectionError("nothing there")
        assert json["model"] in self.loaded, "this would load a model"
        assert all(m["role"] != "system" for m in json["messages"][1:]), "Qwen's template refuses this"
        response = mock.MagicMock(status_code=200)
        response.__enter__.return_value = response
        if "reasoning_effort" in json and not self.can_turn_off_thinking:
            response.status_code = 400
            return response
        if json.get("max_tokens") == 1:
            self.reads.append(json)
            self.reading()
            return response
        self.chats.append(json)
        response.json.return_value = {"choices": [{"message": {"content": self.answer}}]}

        def lines():
            try:
                yield b"data: " + dumps({"choices": [{"delta": {"reasoning_content": "Hmm"}}]}).encode()
                for piece in self.deltas or self.answer:
                    yield b"data: " + dumps({"choices": [{"delta": {"content": piece}}]}).encode()
                    yield b""
                yield b"data: [DONE]"
            except GeneratorExit:
                self.closed_early.set()
                raise

        response.iter_lines = lines
        return response

    def exes(self):
        if self.appearing:
            self.appearing -= 1
            if not self.appearing:
                self._opened()
        return {"lm studio.exe", "explorer.exe", "code.exe"} if self.open else {"explorer.exe", "code.exe"}

    def open_window(self):
        if self.appears_slowly and not self.open:
            self.appearing = self.appears_slowly
        else:
            self._opened()

    def _opened(self):
        if not self.open:
            self.opening, self.serving = self.opens_slowly, self.serves_by_itself
        self.open = self.window = True

    def taskkill(self, command, **kwargs):
        if command[0] == "taskkill":
            self.closing.append(" ".join(command))
            self.window = False             # a polite close only hides it in the tray
            if "/F" in command and not self.stuck:
                self.open = self.serving = False
                self.loaded.clear()
        return mock.Mock(stdout="")

    def model(self, name):
        return {"modelKey": name, "identifier": name, "status": self.status, "queued": 0}

    def run(self, args):
        """Returns (exit code, output)."""
        command = args[0]
        if command in self.errors:
            return 1, self.errors[command]
        if args[:2] == ["daemon", "status"]:
            ready = self.open and not self.opening
            self.opening = max(0, self.opening - 1)
            return 0, dumps({"status": "running" if ready else "not-running"})
        if args[:2] == ["server", "status"]:
            return 0, dumps({"running": self.serving, "port": self.port})
        if not self.open or self.opening:   # every other command starts it if it can't reach it
            self.started_hidden = self.open = True
            self.opening, self.serving = 0, self.serves_by_itself
        if args[:2] == ["server", "start"]:
            self.serving = True
        elif args[:2] == ["server", "stop"]:
            self.serving = False
        elif command == "ls":
            return 0, dumps([self.model(m) for m in self.installed])
        elif command == "ps":
            return 0, dumps([self.model(m) for m in self.loaded])
        elif command == "unload":
            self.loaded[:] = [] if args[1] == "--all" else [m for m in self.loaded if m != args[1]]
        elif command == "load":
            self.loaded.append(args[1])
        return 0, ""

    def popen(self, command, stdout=None, **kwargs):
        if self.no_lms:
            raise FileNotFoundError("lms")
        args = command[1:]
        self.calls.append(" ".join(args))
        process = mock.Mock(returncode=0)

        def wait(timeout=None):
            if process.kill.called:
                return 1
            if args[0] == "load":
                self.loading.set()
                if not self.finish.wait(0.01):
                    raise subprocess.TimeoutExpired("lms", timeout)
            process.returncode, text = self.run(args)
            stdout.write(text.encode())

        process.wait = wait
        return process


class CodingTest(test_gaming.GamingTest):
    def setUp(self):
        super().setUp()
        self.lm = FakeLmStudio()
        self.said = []
        gaming.coding, coding._job, coding._server = False, None, None
        coding._launched = coding.NEVER
        brain.pending_action = None
        for patch in (
                mock.patch.multiple(config, CODING_MODEL=QWEN, CODING_CONTEXT=1000, CODING_GPU=0.4,
                                    CODING_APPS=[]),
                mock.patch.object(coding, "TRY_AGAIN", 0.01),
                mock.patch.object(coding.time, "sleep", lambda seconds: None),
                mock.patch.object(requests, "get", self.ollama_ps),
                mock.patch.object(requests, "post", self.post),
                mock.patch.object(subprocess, "Popen", self.lm.popen),
                mock.patch.object(actions, "_running_exes", self.lm.exes),
                mock.patch.object(subprocess, "run", self.lm.taskkill),
                mock.patch.object(wake.mouth, "speak", lambda text, lang="en": self.said.append(text))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.stop_everything)
        self.addCleanup(actions._alarms.clear)

    def stop_everything(self):
        if coding._job:
            coding._job.set()
        self.wait()
        gaming.coding, gaming.on, coding._job = False, False, None

    def post(self, url, json=None, **kwargs):
        return (self.lm if "/v1/" in url else self.ollama).post(url, json, **kwargs)

    def ollama_ps(self, url, **kwargs):
        self.assertTrue(url.endswith("/api/ps"))
        if self.ollama.down:
            raise requests.ConnectionError("ollama is off")
        return mock.Mock(json=lambda: {"models": [{"name": m} for m in self.ollama.loaded]})

    def open_app(self, name):
        if name == "LM Studio":
            self.lm.open_window()
        return super().open_app(name)

    def wait(self):
        """Until the background part of "coding mode on" is done."""
        for t in threading.enumerate():
            if getattr(t, "_target", None) is coding._start:
                t.join(10)
                self.assertFalse(t.is_alive(), "coding mode hangs")

    def turn_on(self, text="Coding mode on", lang="en"):
        answer = self.say(text, lang)
        self.wait()
        return answer

    def check_coding(self):
        self.assertTrue(gaming.coding)
        self.assertFalse(gaming.on)
        self.assertEqual(self.ollama.loaded, {})
        self.assertEqual(self.lm.loaded, [QWEN])
        self.assertTrue(self.lm.serving)
        self.assertEqual((ears._model.size, ears._model.device), ("small", "cpu"))

    def check_normal(self, lm_open=False):
        """Nothing of coding mode is left, and gemma isn't loaded yet."""
        self.assertFalse(gaming.coding)
        self.assertIsNone(coding._job)
        self.assertEqual(self.lm.open, lm_open)
        self.assertNotIn(QWEN, self.lm.loaded)
        self.assertEqual(self.ollama.loaded, {})
        self.assertFalse(ears._gaming)
        self.assertTrue(ears._on_gpu)
        self.assertEqual(self.say("Hello"), "Hi.")          # and now it is loaded again
        self.assertEqual(list(self.ollama.loaded), [BIG])


class Switching(CodingTest):
    def test_on(self):
        self.lm.finish.clear()
        self.assertEqual(self.say("Coding mode on."), "Starting coding mode.")
        self.assertTrue(self.lm.loading.wait(5))
        self.assertEqual(self.said, [])                     # not before the model has really loaded
        self.assertEqual(self.say("Coding mode on"), "Starting coding mode.")
        self.assertRegex(self.say("What time is it?"), r"^It's \d\d:\d\d\.$")
        self.lm.finish.set()
        self.wait()
        self.assertEqual(self.said, ["Coding mode is on."])
        self.check_coding()
        self.assertEqual(self.opened, ["LM Studio"])        # and nothing else
        self.assertTrue(self.lm.window)
        self.assertFalse(self.lm.started_hidden)
        self.assertNotIn("server start", self.lm.calls)     # that would change its network setting
        self.assertIn(f"load {QWEN} --context-length 1000 --gpu 0.4 --yes", self.lm.calls)
        self.assertEqual(self.say("Coding mode on"), "Coding mode is on.")
        self.assertEqual(self.lm.loaded, [QWEN])            # still only once

    def test_off(self):
        self.turn_on()
        self.opened.clear()
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.assertIn("unload --all", self.lm.calls)
        self.assertIn("server stop", self.lm.calls)
        self.assertEqual(self.lm.closing, ["taskkill /IM LM Studio.exe", "taskkill /F /T /IM LM Studio.exe"])
        self.assertEqual(self.opened, [])
        self.assertEqual(ears._model.device, "cuda")
        self.check_normal()

    def test_off_after_a_restart(self):
        self.lm.open, self.lm.loaded = True, [QWEN]
        self.ollama.loaded.clear()
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.check_normal()

    def test_off_when_nothing_is_on(self):
        self.ollama.loaded.clear()
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.assertEqual(self.lm.calls, [])                 # lms would start LM Studio
        self.check_normal()

    def test_off_when_it_is_not_on_keeps_your_own_model(self):
        self.ollama.loaded.clear()
        for loaded in (["other/model"], [QWEN, "other/model"], []):
            for status in ("idle", "generating"):
                with self.subTest(loaded=loaded, status=status):
                    self.lm.open = self.lm.serving = True
                    self.lm.loaded, self.lm.status = list(loaded), status
                    self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")    # no question
                    self.assertEqual(self.lm.loaded, loaded)
                    self.assertTrue(self.lm.open and self.lm.serving)
                    self.assertEqual(self.lm.closing, [])

    def test_off_when_it_is_not_on_and_lms_does_not_answer(self):
        self.ollama.loaded.clear()
        self.lm.open, self.lm.loaded = True, ["other/model"]
        self.lm.errors["ps"] = "no connection"
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.assertEqual((self.lm.loaded, self.lm.closing), (["other/model"], []))

    def test_off_after_a_restart_while_qwen_works(self):
        self.lm.open, self.lm.loaded, self.lm.status = True, [QWEN], "generating"
        self.assertEqual(self.say("Coding mode off"), "Qwen is still working. Are you sure?")
        self.assertTrue(self.lm.open)

    def test_off_while_loading(self):
        self.lm.finish.clear()
        self.say("Coding mode on")
        self.assertTrue(self.lm.loading.wait(5))
        self.lm.status = "loading"
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")     # without a question
        self.wait()
        self.assertEqual(self.said, [])
        self.check_normal()

    def test_off_and_on_again_while_loading(self):
        self.lm.finish.clear()
        self.say("Coding mode on")
        self.assertTrue(self.lm.loading.wait(5))
        self.say("Coding mode off")
        self.lm.finish.set()
        self.turn_on()
        self.assertEqual(self.said, ["Coding mode is on."])
        self.check_coding()

    def test_model_already_loaded_is_kept_and_others_go(self):
        self.lm.open, self.lm.serving, self.lm.loaded = True, True, ["other/model", QWEN]
        self.turn_on()
        self.check_coding()
        self.assertFalse([c for c in self.lm.calls if c.startswith(("load", "server start"))])

    def test_lm_studio_already_runs_hidden(self):
        """It starts hidden with Windows, or you closed its window and it is still in the tray."""
        self.lm.open = self.lm.serving = True
        self.turn_on()
        self.assertTrue(self.lm.window)
        self.check_coding()

    def test_lm_studio_does_not_start_its_server(self):
        self.lm.serves_by_itself = False
        self.turn_on()
        self.assertIn("server start", self.lm.calls)
        self.check_coding()

    def test_off_while_lm_studio_is_opening(self):
        self.lm.opens_slowly = 10 ** 9
        self.say("Coding mode on")
        for _ in range(500):
            if self.lm.open:
                break
            threading.Event().wait(0.01)
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.wait()
        self.assertEqual(self.said, [])
        self.check_normal()

    def test_off_before_lm_studio_has_appeared(self):
        """Windows was asked to open it, but it isn't one of the running programs yet."""
        self.lm.appears_slowly = 5
        self.say("Coding mode on")
        for _ in range(500):
            if "LM Studio" in self.opened:
                break
            threading.Event().wait(0.01)
        self.assertFalse(self.lm.open)
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.wait()
        self.lm.exes()
        self.assertEqual(self.lm.appearing, 0)              # it isn't still on its way
        self.assertEqual(self.said, [])
        self.check_normal()

    def test_off_when_lm_studio_never_appears(self):
        self.lm.appears_slowly = 10 ** 9
        with mock.patch.object(coding, "APPEAR_TIMEOUT", 0.05):
            self.say("Coding mode on")
            for _ in range(500):
                if "LM Studio" in self.opened:
                    break
                threading.Event().wait(0.01)
            self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.wait()
        self.assertEqual(self.lm.closing, [])
        self.assertNotIn("unload --all", self.lm.calls)     # lms would start LM Studio

    def test_off_right_before_lm_studio_is_opened(self):
        job = threading.Event()
        with mock.patch.object(gaming, "_switch_whisper", lambda small: job.set()):
            coding._start(job, self.said.append)
        self.assertEqual(self.opened, [])
        self.assertEqual(self.said, [])

    def test_other_apps_from_the_settings(self):
        config.CODING_APPS = ["Editor", "Shell"]
        self.turn_on()
        self.assertEqual(self.opened, ["Editor", "Shell", "LM Studio"])
        self.check_coding()

    def test_ollama_not_running(self):
        self.ollama.down = True
        self.ollama.loaded.clear()
        self.turn_on()
        self.check_coding()


class TwoModes(CodingTest):
    def test_gaming_to_coding(self):
        self.say("Gaming mode")
        with mock.patch.object(gaming, "_switch_model", side_effect=AssertionError("loaded a model")):
            self.turn_on()
        self.check_coding()

    def test_coding_to_gaming(self):
        self.turn_on()
        self.opened.clear()
        self.assertEqual(self.say("Gaming mode for Phasmophobia"), "Gaming mode is on. Starting the game.")
        self.assertFalse(gaming.coding)
        self.assertFalse(self.lm.open)
        self.check(on=True)

    def test_gaming_off_changes_nothing_in_coding_mode(self):
        self.turn_on()
        self.assertEqual(self.say("Gaming mode off"), "Gaming mode is off.")
        self.check_coding()

    def test_coding_off_changes_nothing_in_gaming_mode(self):
        self.say("Gaming mode")
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.check(on=True)


class NoOllamaModel(CodingTest):
    def test_every_path(self):
        self.turn_on()
        self.ollama.chats.clear()
        with mock.patch.object(actions, "running_game", return_value=None):
            wake._warm_up()
        brain.warm_up()
        self.assertEqual(brain.translate("Something not in phrases.py.", "ro"), self.lm.answer)
        with mock.patch.object(clipboard, "get_text", return_value="copied"), \
                mock.patch.object(clipboard, "set_text", return_value=True), \
                mock.patch.object(screen, "_screenshot_jpeg", return_value="jpg"):
            clipboard.ask("summarise")
            screen.look("what is this")
        self.assertEqual("".join(brain._ask_model()), self.lm.answer)
        with self.assertRaises(requests.RequestException):
            gaming.llm()
        self.assertEqual((self.ollama.loaded, self.ollama.chats), ({}, []))

    def test_questions_are_refused_while_starting(self):
        self.lm.finish.clear()
        self.say("Coding mode on")
        self.assertTrue(self.lm.loading.wait(5))
        history = list(brain.history)
        for text, lang, answer in (
                ("What is the capital of France?", "en", "I can't answer questions while coding mode is starting."),
                ("Spune-mi o glumă", "ro", "Nu pot răspunde la întrebări cât timp pornește modul coding."),
                ("Raconte une blague", "fr",
                 "Je ne peux pas répondre aux questions pendant que le mode code démarre.")):
            self.assertEqual(self.say(text, lang), answer)
        self.assertEqual(brain.history, history)
        self.assertEqual((self.ollama.loaded, self.ollama.chats, self.lm.chats), ({}, [], []))
        self.assertEqual(self.say("Set a timer for 10 minutes"), "Timer set for 10 minutes.")

    def test_instant_commands_still_work(self):
        self.turn_on()
        with mock.patch.dict(actions._installed_apps, {"discord": ("Discord", "d")}, clear=True):
            for text in ("Next song", "Pause", "Turn it up", "What timers do I have?", "Open Discord",
                         "Cât e ceasul?"):
                self.assertNotIn("coding mode", self.say(text), text)
        self.assertIn("shell:AppsFolder\\d", self.lm.calls)
        self.assertEqual(self.ollama.loaded, {})

    def test_warm_up_that_was_already_loading(self):
        """The wake word starts loading gemma just before you say "coding mode on"."""
        busy, go = threading.Event(), threading.Event()
        post = self.ollama.post

        def slow(url, json=None, **kwargs):
            if json.get("keep_alive") != 0:
                busy.set()
                go.wait(5)
            return post(url, json, **kwargs)

        with mock.patch.object(requests, "post", slow):
            warm_up = threading.Thread(target=brain.warm_up)
            warm_up.start()
            busy.wait(5)
            self.say("Coding mode on")
            self.assertFalse(self.lm.loading.wait(0.3))     # first gemma has to be gone
            go.set()
            warm_up.join(5)
            self.wait()
        self.check_coding()


class Questions(CodingTest):
    """What you say goes to the coding model."""

    def setUp(self):
        super().setUp()
        self.turn_on()
        self.lm.calls.clear()
        del brain.history[1:]

    def test_answer(self):
        said = []
        answer, spoken = brain.think_stream("What is the capital of France?", said.append)
        self.assertEqual((answer, spoken), ("Paris. It is in France.", True))
        self.assertEqual(said, ["Paris.", "It is in France."])      # sentence by sentence
        chat = self.lm.chats[0]
        self.assertEqual((chat["model"], chat["reasoning_effort"], chat["stream"]), (QWEN, "none", True))
        self.assertIn("What is the capital of France?", chat["messages"][-1]["content"])
        self.say("And of Spain?")
        self.assertEqual([m["role"] for m in self.lm.chats[1]["messages"]],
                         ["system", "user", "assistant", "user"])   # it remembers the conversation
        self.assertFalse([c for c in self.lm.calls if c.startswith("load")])
        self.check_coding()

    def test_game_notes_go_with_the_question(self):
        """In the first message they would change what LM Studio has read already."""
        with mock.patch.object(brain.gamehelp, "notes_for", return_value="Game notes"):
            self.say("Which ghost is it?")
        self.say("What is the capital of France?")
        first, second = (chat["messages"] for chat in self.lm.chats)
        self.assertRegex(first[-1]["content"], r"(?s)^Game notes\n\n\[.*Which ghost is it\?")
        self.assertEqual(first[0], second[0])
        self.assertNotIn("Game notes", str(second))

    def test_instructions_are_read_while_starting(self):
        """Or the first question has to wait for that."""
        self.say("What is the capital of France?")
        self.assertEqual(len(self.lm.reads), 1)
        *read, hi = self.lm.reads[0]["messages"]
        self.assertEqual(hi, {"role": "user", "content": "Hi"})
        self.assertEqual(self.lm.chats[0]["messages"][0], read[0])
        self.assertIn(coding.CODE_PROMPT, read[0]["content"])

    def test_reading_the_instructions_fails(self):
        self.say("Coding mode off")
        self.lm.reading = mock.Mock(side_effect=requests.ConnectionError)
        self.said.clear()
        self.turn_on()
        self.assertTrue(self.lm.reading.called)
        self.assertEqual(self.said, ["Coding mode is on."])
        self.assertIn("Paris", self.say("What is the capital of France?"))

    def test_off_while_it_reads_the_instructions(self):
        self.say("Coding mode off")
        self.said.clear()
        busy, go_on = threading.Event(), threading.Event()
        self.lm.reading = lambda: busy.set() or go_on.wait(5)
        self.say("Coding mode on")
        self.assertTrue(busy.wait(5))
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")      # without waiting for the model
        go_on.set()
        self.wait()
        self.assertEqual(self.said, [])
        self.assertFalse(gaming.coding)

    def test_actions(self):
        self.lm.answer = '{"action": "set_timer", "minutes": 7}'
        self.assertEqual(self.say("Give me seven minutes for the eggs"), "Timer set for 7 minutes.")
        self.lm.answer = '{"action": "set_reminder", "minutes": 20, "text": "call"}'
        self.assertEqual(self.say("Remind me in 20 minutes to call"), "Okay, I'll remind you in 20 minutes.")
        self.assertEqual([a["kind"] for a in actions._alarms], ["timer", "reminder"])

    def test_timer_without_the_model(self):
        self.assertEqual(self.say("Setează un cronometru de 10 minute", "ro"), "Am pus un cronometru de 10 minute.")
        self.assertEqual(self.lm.chats, [])

    def test_something_around_the_json(self):
        for before, after in (("```json\n", "\n```"), ("<think>\n{no}\n</think>\n\n", ""), ("Sure: ", " Done.")):
            with self.subTest(before=before):
                self.lm.answer = before + '{"action": "tell_time"}' + after
                self.assertRegex(self.say("Is it late?"), r"^It's \d\d:\d\d\.$")

    def test_json_with_mistakes(self):
        """LM Studio doesn't check the JSON, like Ollama does."""
        for reply, wanted in ((r"It is in C:\Windows. Look there.", r"It is in C:\Windows. Look there."),
                              (r"It is in C:\users\leo. Look there.", r"It is in C:\users\leo. Look there."),
                              (r"Use \d+ here. It\'s a number.", r"Use \d+ here. It's a number."),
                              (r"C:\\Windows \"x\" \u0103. Yes.", "C:\\Windows \"x\" \u0103. Yes."),
                              ("One.\nTwo.", "One. Two."),
                              (r"It is in C:\new. Look there.", r"It is in C:\new. Look there."),
                              (r"Use (C:\temp\bin\node.exe).\nThen go on.", r"Use (C:\temp\bin\node.exe). Then go on."),
                              (r"Open C:\Program Files (x86)\nodejs\readme.txt, please.",
                               r"Open C:\Program Files (x86)\nodejs\readme.txt, please."),
                              (r"Two:\nC:\files\nD:\backup\nDone.", r"Two: C:\files D:\backup Done."),
                              (r"Run .\test.ps1 or %TEMP%\nova.exe now.", r"Run .\test.ps1 or %TEMP%\nova.exe now."),
                              (r"See tests\test_nova.py. Good.", r"See tests\test_nova.py. Good."),
                              (r"Say \"C:\new\" now.", r'Say "C:\new" now.'),
                              (r"C:\\new and C:\\temp\\bin. Yes.", r"C:\new and C:\temp\bin. Yes."),
                              (r"It works.\nthen stop.\n1. C:\nStep two", "It works. then stop. 1. C: Step two"),
                              (r"Ma\u0219ina\nmerge. Bun\u0103 ziua.", "Ma\u0219ina merge. Bun\u0103 ziua.")):
            for raw in ('{"action": "none", "reply": "%s"}', '{"reply": "%s", "action": "none"}'):
                self.lm.answer = raw % reply
                for size in (1, 2, 5, 1000):
                    with self.subTest(raw=self.lm.answer, size=size):
                        self.lm.deltas = [self.lm.answer[i:i + size] for i in range(0, len(self.lm.answer), size)]
                        answer = self.say("Where is it?")
                        self.assertEqual(" ".join(answer.split()), wanted)
                        self.assertEqual(json.loads(brain.history[-1]["content"])["action"], "none")

    def test_correct_json_stays_the_same(self):
        for text in ("def f():\n\treturn 1", "if x:\nreturn", "Name\tAge.", "One\ttwo\nthree", "Use C:\\new\nThen stop.",
                     "Like this:\n```\npath = 'C:\\temp'\nx\ty.py\nC:\nnew\n```", "1\t2.5", "It works.\nthen stop."):
            for raw in (dumps({"action": "none", "reply": text}), "```json\n" + dumps({"reply": text}) + "\n```"):
                with self.subTest(raw=raw):
                    self.assertEqual(brain._fix_backslashes(raw), raw)
        gaming.coding = False              # Ollama always writes correct JSON
        self.assertEqual(brain._fix_backslashes(r"C:\new"), r"C:\new")

    def test_action_with_a_line_break(self):
        self.lm.answer = '{"action": "add_note", "text": "milk\nC:\\data"}'
        with mock.patch.object(actions, "add_note", return_value="Done.") as add, \
                mock.patch.dict(actions.ACTIONS, add_note=add):
            self.say("Note that")
        self.assertEqual(json.loads(brain.history[-1]["content"])["text"], "milk\nC:\\data")

    def test_broken_json_is_not_read_out(self):
        self.lm.answer = '{"action": "add_note", "text": '
        self.assertEqual(self.say("Note that"), "Hmm, I'm not sure.")

    def test_model_stops_halfway(self):
        lines = mock.Mock(return_value=[b"event: error", b'data: {"error": {"message": "out of memory"}}'])
        response = mock.MagicMock(status_code=200, iter_lines=lines)
        response.__enter__.return_value = response
        with mock.patch.object(self.lm, "post", return_value=response), \
                self.assertRaisesRegex(RuntimeError, "out of memory"):
            self.say("Hello")

    def test_server_does_not_answer(self):
        run = self.lm.run
        with mock.patch.object(self.lm, "post", side_effect=requests.ConnectionError("no")) as post:
            self.assertEqual(self.say("Hello"), coding.NOT_THERE)
            self.assertEqual(post.call_count, 3)
        for text in ("", "Something else", None):
            coding._server = None
            self.lm.run = lambda args: ((1, "") if text is None else (0, text)) if args[0] == "server" else run(args)
            with self.subTest(text=text):
                self.assertEqual(self.say("Hello"), coding.NOT_THERE)
        self.assertEqual(len(brain.history), 1)

    def test_plain_text(self):
        for self.lm.answer in ("It is a list, like [1, 2].", r"Use \d in C:\Windows."):
            self.assertEqual(self.say("What is this?"), self.lm.answer)

    def test_model_that_always_thinks(self):
        self.lm.can_turn_off_thinking = False
        self.assertEqual(self.say("What is the capital of France?"), "Paris. It is in France.")
        self.assertNotIn("reasoning_effort", self.lm.chats[0])

    def test_interrupting_stops_the_model(self):
        with self.assertRaises(KeyboardInterrupt):
            brain.think_stream("Tell me a story", mock.Mock(side_effect=KeyboardInterrupt))
        self.assertTrue(self.lm.closed_early.wait(2))

    def test_model_is_gone(self):
        def closed():
            self.lm.open = False

        for gone in (self.lm.loaded.clear, closed):
            gone()
            self.assertEqual(self.say("What is the capital of France?"), coding.NOT_THERE)
        self.assertEqual(len(brain.history), 1)             # the model never saw the question
        self.assertEqual((self.lm.chats, self.lm.open, self.ollama.loaded), ([], False, {}))
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.check_normal()

    def test_server_stopped_or_moved(self):
        self.say("Hello")
        self.lm.port = 4321
        self.assertEqual(self.say("Hello"), "Paris. It is in France.")
        self.lm.serving = False
        self.assertEqual(self.say("Hello"), "Paris. It is in France.")
        self.assertTrue(self.lm.serving)

    def test_clipboard_and_screen(self):
        self.lm.answer = "It adds two numbers."
        with mock.patch.object(clipboard, "get_text", return_value="a + b"), \
                mock.patch.object(clipboard, "set_text", return_value=True), \
                mock.patch.object(screen, "_screenshot_jpeg", return_value="jpg"):
            self.assertEqual(clipboard.ask("explain"), "It adds two numbers.")
            self.assertEqual(screen.look("what is this"), "It adds two numbers.")
        self.assertEqual(self.lm.chats[1]["messages"][0]["content"][1]["image_url"]["url"],
                         "data:image/jpeg;base64,jpg")
        self.assertTrue(gaming.can_see())

    def test_no_emojis(self):
        smile = "\U0001F600"
        self.lm.answer = "```json\n" + dumps({"action": "none", "reply": f"Hi!{smile} Ready {smile}. {smile}"}) + "\n```"
        said = []
        self.assertEqual(brain.think_stream("Hello", said.append), ("Hi! Ready.", True))
        self.assertEqual(said, ["Hi!", "Ready."])
        self.assertNotIn(smile, brain.history[-1]["content"])
        self.lm.answer = f"It adds {smile}."
        with mock.patch.object(clipboard, "get_text", return_value="a + b"), \
                mock.patch.object(clipboard, "set_text", return_value=True) as copy, \
                mock.patch.object(screen, "_screenshot_jpeg", return_value="jpg"):
            self.assertEqual(clipboard.ask("translate it"), "It adds.")
            copy.assert_called_once_with("It adds.")
            self.assertEqual(screen.look("what is this"), "It adds.")
        self.assertEqual(brain.translate("Something not in phrases.py.", "ro"), "It adds.")

    def test_model_that_cannot_see(self):
        self.lm.answer = '{"action": "look_at_screen"}'
        model = self.lm.model
        self.lm.model = lambda name: {**model(name), "vision": False}
        self.assertEqual(self.say("What's on my screen?"), "Looking at the screen isn't available in coding mode.")


# Answered in words: code in the answer is only an example, and stays off the clipboard
QUESTIONS = [
    "What is a Python decorator?", "What's a decorator?", "Hey, what is a closure in JavaScript?",
    "Can you explain what recursion is?", "Why does my script crash?", "What does this code do?",
    "what does the regex in it do", "How does quicksort work?",
    "When should I use a class instead of a function?", "Tell me about hash maps.",
    "What is the difference between a list and a tuple?", "Should I use tabs or spaces?",
    "Explain this example I copied.", "What is the purpose of the code that I copied?",
    "ok so what are generators", "Is Python faster than JavaScript?", "explain the code", "What's a for loop?",
    "I copied a function. What does it do?", "Ce este un decorator în Python?", "Ce-i ăla un decorator?",
    "Ce e un API?", "Explică-mi ce face codul.", "De ce nu merge bucla asta?",
    "Care e diferența dintre o listă și un tuplu?", "Cum funcționează recursivitatea?",
    "Poți să-mi explici ce este un closure?", "Când se folosește o clasă?", "La ce folosește Git?",
    "Spune-mi ce este un pointer.", "Ce face funcția asta?", "Ce înseamnă eroarea asta?",
    "C'est quoi un décorateur en Python ?", "Qu'est-ce qu'un décorateur ?", "Explique-moi la récursivité.",
    "Pourquoi est-ce que mon code plante ?", "Quelle est la différence entre une liste et un tuple ?",
    "Comment fonctionne le tri rapide ?", "Comment ça marche ?", "À quoi sert une base de données ?",
    "Tu peux m'expliquer ce que fait ce code ?", "Que fait cette fonction ?", "Quand utiliser une classe ?",
    "what is a decorator, for example in Python",
    "How do decorators work?", "How does a hash map work?", "How do threads differ from processes?",
    "Is a tuple faster than a list?", "Are strings immutable in Python?", "Does Python have a garbage collector?",
    "Describe recursion.", "What's a class?", "Is there a difference between is and equals?",
    "Can you tell me how functions work?", "Este Python lent?", "Est-ce que Python est lent ?", "What is the best language for games?"]
# These want code or a command
REQUESTS = [
    "Write a Python function that checks a prime.", "What's the command to list all docker containers?",
    "What is the regex for an email address?", "How do I undo my last commit?",
    "How can I read a file in Python?", "Show me what a decorator looks like.",
    "Give me an example of a decorator.", "What is a decorator? Give me an example.",
    "Explain recursion with an example.", "What does it do, and can you fix it?", "Make it shorter.",
    "Explain it and then write it in Rust.", "Fix the code I copied.",
    "What's the syntax for a for loop in Go?", "Explain how to reverse a list.",
    "there's a bug in the code I copied can you fix it", "a function that tells what day it is",
    "What's wrong with this code? Fix it.", "What is a decorator in code?",
    "what's the git command for undoing a commit", "now add type hints",
    "What should I change? Please write it.", "Scrie o funcție care numără vocalele.",
    "Care e comanda pentru pip install?", "Cum fac să citesc un fișier?", "Dă-mi un exemplu de decorator.",
    "Ce este un decorator? Arată-mi un exemplu.", "Repară codul copiat.", "poți să-mi scrii o funcție",
    "Ce face codul? Și apoi repară-l.", "fă-o mai scurtă",
    "am copiat o funcție care nu merge bine poți s-o repari", "Écris une fonction Python.",
    "Quelle est la commande pour installer requests ?", "C'est quoi la commande pour voir les fichiers ?",
    "Donne-moi un exemple de décorateur.", "Explique les décorateurs avec un exemple.",
    "Comment je lis un fichier en Python ?", "Comment faire une boucle ?", "Corrige le code que j'ai copié.",
    "Tu peux corriger ce code ?", "ajoute des commentaires", "c'est quoi un décorateur, et montre-moi le code",
    "il y a une erreur dans le code que j'ai copié tu peux la corriger",
    "Is there a command to list files?", "What does a for loop look like in Python?",
    "What's the best way to read a file in Python?", "Is it possible to sort this list in one line?",
    "Describe a class for a bank account in Python", "Are you able to write me a timer?", "Why not write it in Rust?",
    "Does Python have a function for sorting?", "What's a good regex for a phone number?", "How do we read a file?",
    "Care e cel mai bun mod de a citi un fișier?", "Cum arată o buclă for?", "E posibil să sortez lista într-o linie?",
    "Există o comandă pentru asta?", "Quelle est la meilleure façon de lire un fichier ?",
    "À quoi ressemble une boucle for ?", "Est-ce qu'il y a une commande pour ça ?", "Pourquoi ne pas l'écrire en Rust ?"]


class CodeAnswers(CodingTest):
    """The explanation is spoken, and the code goes on the clipboard."""
    CODE = 'def f(x):\n    return {"a": x}  # it\'s "fine". Really.\n\n\nprint(f(1))'
    REPLY = "This makes a dictionary. It prints it too."
    COPIED = " The code is on your clipboard."

    def setUp(self):
        super().setUp()
        self.turn_on()
        del brain.history[1:]
        self.copied, self.copying_works, self.on_clipboard = [], True, ""
        for patch in (mock.patch.object(clipboard, "set_text", self.set_text),
                      mock.patch.object(clipboard, "get_text", lambda: self.on_clipboard)):
            patch.start()
            self.addCleanup(patch.stop)
        wake.mouth.STOP.clear()
        self.addCleanup(wake.mouth.STOP.clear)

    def set_text(self, text):
        self.copied.append(text)
        return self.copying_works

    def json(self, reply=None, action="none"):
        return dumps({"action": action, "reply": self.REPLY if reply is None else reply})

    def ask(self, answer, lang="en"):
        self.lm.answer = answer
        self.copied.clear()
        said = []
        text, spoken = brain.think_stream("Write a function", lambda s: s and said.append(s), lang)
        return " ".join(said) if spoken else text

    def check_code(self, answer, said=None, code=None):
        self.assertEqual(self.ask(answer), self.REPLY + self.COPIED if said is None else said)
        self.assertEqual(self.copied, [(self.CODE if code is None else code).replace("\n", "\r\n")])

    def test_the_way_the_model_is_asked(self):
        answer = f"{self.json()}\n```python\n{self.CODE}\n```"
        for size in (1, 3, 50, len(answer)):
            with self.subTest(size=size):
                self.lm.deltas = [answer[i:i + size] for i in range(0, len(answer), size)]
                self.check_code(answer)
        self.assertIn(coding.CODE_PROMPT, self.lm.chats[0]["messages"][0]["content"])

    def test_other_ways_the_model_may_write_it(self):
        block = f"```python\n{self.CODE}\n```"
        for name, answer in {
                "no new line": self.json() + block,
                "words in between": f"{self.json()}\nHere it is: {block}\nHave fun!",
                "json in a block": f"```json\n{self.json()}\n```\n\n{block}",
                "code in the reply": self.json(f"{self.REPLY}\n{block}"),
                "code in the reply, action last": dumps({"reply": f"{self.REPLY}\n{block}", "action": "none"}),
                "no json": f"{self.REPLY}\n\n{block}",
                "thoughts": f"<think>\n```no```\n</think>\n{self.json()}\n{block}",
                "windows lines": f"{self.json()}\n{block}".replace("\n", "\r\n"),
                "indented": f"{self.json()}\n" + "\n".join("  " + line for line in block.split("\n")),
                "ends on the last line": f"{self.json()}\n```\n{self.CODE}```\n"}.items():
            with self.subTest(name):
                self.check_code(answer)

    def test_code_on_one_line(self):
        self.check_code(f"{self.json()}\n```git status```", code="git status")

    def test_two_blocks(self):
        self.check_code(f"{self.json()}\n```\na\n```\nand\n```\nb\n```", code="a\n\nb")

    def test_no_new_line_at_the_end(self):
        """Pasting one in a terminal would run the command right away."""
        self.check_code(f"{self.json()}\n```\n\ngit push\n\n```", code="git push")

    def test_marks_inside_the_code(self):
        for code in ("/// ```\n/// f(1);\n/// ```\nfn f() {}", 'def f():\n    """\n    ```\n    f()\n    ```\n    """'):
            with self.subTest(code=code):
                self.check_code(f"{self.json()}\n```\n{code}\n```", code=code)

    def test_markdown_file(self):
        code = "# Title\n```bash\npip install x\n```\nMore text\n```python\nx = 1\n```"
        for fence in ("```", "````"):
            for start, end in (("markdown\n", f"\n{fence}\nThat's it."), ("\n", f"\n{fence}"), ("md\r\n", f"\r\n{fence}\r\n")):
                with self.subTest(fence=fence, start=start):
                    self.check_code(f"{self.json()}\n{fence}{start}{code}{end}", code=code)
        plain = "# Title\n```\npip install x\n```\nMore text"
        self.check_code(f"{self.json()}\n````\n{plain}\n````", code=plain)
        self.check_code(f"{self.json()}\n```markdown\n{code}\nThe end", code=code + "\nThe end",
                        said=self.REPLY + " The code isn't complete. What I have is on your clipboard.")

    def test_action_and_then_something_with_braces(self):
        for rest in ("\n```\n{a: 1}\n```", " {x}", '\n{"a": 1}'):
            with self.subTest(rest=rest):
                self.lm.answer = '{"action": "tell_time"}' + rest
                self.assertRegex(self.say("Is it late?"), r"^It's \d\d:\d\d\.$")
        self.assertEqual(self.copied, [])

    def test_code_that_looks_like_an_action(self):
        code = '{"action": "send", "id": 1}'
        self.check_code(f"```json\n{code}\n```", said=self.COPIED.strip(), code=code)
        self.check_code(f"{self.REPLY}\n```json\n{code}\n```", code=code)
        self.check_code(f"{self.json()}\n```json\n{code}\n```", code=code)
        self.assertEqual(self.ask(code), "Sorry, I can't do that one.")

    def test_long_code_is_not_read_again_for_every_piece(self):
        code = "x = 1  # a line\n" * 2000
        answer = f"{self.json()}\n```\n{code}```"
        self.lm.deltas = [answer[i:i + 4] for i in range(0, len(answer), 4)]
        with mock.patch.object(brain, "_fix_backslashes", side_effect=brain._fix_backslashes) as fix:
            self.check_code(answer, code=code.strip())
        self.assertLess(fix.call_count, len(self.json()) / 4 + 5)

    def test_backslashes(self):
        r"""\d isn't allowed in JSON, but the model may forget that."""
        block = "```\n" + r'print(re.findall(r"\d\n", "C:\\x"))' + "\n```"
        self.check_code(r'{"action": "none", "reply": "It finds \d."}' + "\n" + block,
                        said=r"It finds \d." + self.COPIED, code=r'print(re.findall(r"\d\n", "C:\\x"))')
        self.check_code(r'{"action": "none", "reply": "It works.\n```\nre.sub(\"\d\", x)\n```"}',
                        said="It works." + self.COPIED, code=r're.sub("\d", x)')

    def test_no_explanation(self):
        for answer in (self.json(""), dumps({"action": "none"}), ""):
            with self.subTest(answer=answer):
                self.check_code(f"{answer}\n```\n{self.CODE}\n```", said=self.COPIED.strip())

    def test_no_explanation_is_not_remembered_as_one(self):
        """The model copies its own answers: "The code is on your clipboard." became its answer to everything."""
        self.ask(f"```\n{self.CODE}\n```")
        self.ask(self.json("Hello."))
        self.assertIn("This is the code.", self.lm.chats[-1]["messages"][-2]["content"])
        self.assertNotIn("clipboard", self.lm.chats[-1]["messages"][-2]["content"])

    def test_the_model_says_itself_that_it_is_on_the_clipboard(self):
        """It's said once, and only when it's true."""
        for lang, own, end in (
                ("en", "The code is now on your clipboard.", "The code is on your clipboard."),
                ("en", "The code has been copied to your clipboard!", "The code is on your clipboard."),
                ("en", "The function is on your clipboard.", "The code is on your clipboard."),
                ("en", "It's on your clipboard now.", "The code is on your clipboard."),
                ("en", "I've copied it to your clipboard.", "The code is on your clipboard."),
                ("ro", "Am pus codul pe clipboard.", "Codul este în clipboard."),
                ("fr", "J'ai mis le code dans le presse-papiers.", "Le code est dans le presse-papiers."),
                ("ro", "Codul este acum în clipboard.", "Codul este în clipboard."),
                ("fr", "Le code est maintenant dans votre presse-papiers.", "Le code est dans le presse-papiers.")):
            with self.subTest(own):
                self.assertEqual(self.ask(self.json(f"Bun. {own}") + "\n```\nx\n```", lang), f"Bun. {end}")
                self.assertEqual(self.ask(self.json(f"Bun. {own}"), lang), "Bun.")
        self.assertEqual(self.ask(self.json("The code is on your clipboard.")), "Hmm, I'm not sure.")
        for lang, reply in (
                ("en", "Press Control C to put the code on your clipboard."),
                ("en", "It reads your clipboard. Then it stops."),
                ("en", "The script is a small loop that watches your clipboard and saves it."),
                ("en", "The command is short and prints what is on the clipboard."),
                ("en", "The result is on your clipboard after the loop ends."),
                ("ro", "Programul verifică ce este în clipboard."),
                ("fr", "Le code est court et lit le presse-papiers.")):
            with self.subTest(reply):
                self.assertEqual(self.ask(self.json(reply), lang), reply)

    def test_the_answer_has_everything_that_was_said(self):
        self.lm.answer, said = f"{self.json()}\n```\nx\n```", []
        answer = brain.think_stream("Write a function", said.append)
        self.assertEqual(answer, (self.REPLY + self.COPIED, True))
        self.assertEqual(" ".join(filter(None, said)), answer[0])

    def test_example_that_you_did_not_ask_for(self):
        """Leo asked what a decorator is, and the example that Qwen added replaced what was on the clipboard."""
        block = "```python\n@timer\ndef f():\n    pass\n```"
        self.ask(f"{self.json()}\n```\nmine = 1\n```")
        for name, answer in {"after the json": f"{self.json()}\n{block}\nHave fun!",
                             "json in a block": f"```json\n{self.json()}\n```\n{block}",
                             "in the reply": self.json(f"{self.REPLY}\n{block}"),
                             "no json": f"{self.REPLY}\n\n{block}"}.items():
            with self.subTest(name):
                self.lm.answer, said = answer, []
                self.copied.clear()
                self.assertEqual(brain.think_stream("What is a Python decorator?", said.append), (self.REPLY, True))
                self.assertEqual(" ".join(filter(None, said)), self.REPLY)
                self.assertEqual(self.copied, [])
                self.assertEqual(brain.history[-1], {"role": "assistant", "content": self.json()})
        self.ask(self.json("Hello."))
        self.assertIn("mine = 1", str(self.lm.chats[-1]["messages"]))        # "make it shorter" is still about that
        self.lm.answer = block                                               # better than saying nothing
        self.assertEqual(brain.think_stream("What is a Python decorator?", said.append)[0], self.COPIED.strip())

    def test_model_stops_when_it_starts_an_example(self):
        def pieces():
            yield self.json() + "\n```\n"
            while True:
                yield "x = 1\n"

        self.lm.deltas = pieces()
        self.assertEqual(brain.think_stream("Why is Python slow?", lambda s: None), (self.REPLY, True))
        self.assertTrue(self.lm.closed_early.wait(5))

    def test_questions_and_requests_for_code(self):
        for text in QUESTIONS:
            with self.subTest(text):
                self.assertTrue(coding.only_asks(text))
        for text in REQUESTS:
            with self.subTest(text):
                self.assertFalse(coding.only_asks(text))

    def test_reminder_is_only_with_the_newest_question(self):
        for lang, name in (("en", "English"), ("ro", "Romanian"), ("fr", "French")):
            self.ask(self.json(), lang)
            *old, newest = self.lm.chats[-1]["messages"]
            self.assertTrue(newest["content"].endswith(coding.REMINDER.format(language=name)))
            self.assertNotIn("Write the JSON first, with", str(old))
        self.assertNotIn("Write the JSON first, with", str(brain.history))

    def test_speaks_before_the_code_is_written(self):
        said, before = [], []
        answer = self.json() + "\n```\nx = 1"

        def pieces(extra=None):
            yield answer
            before.extend(said)
            yield "\n```"

        with mock.patch.object(brain, "_ask_model", pieces):
            brain.think_stream("Write a function", lambda s: s and said.append(s))
        self.assertEqual(" ".join(before), self.REPLY)
        self.assertEqual(self.copied, ["x = 1"])

    def test_no_code(self):
        for answer in (self.json(), self.json() + "\n```\n\n```", self.REPLY):
            with self.subTest(answer=answer):
                self.assertEqual(self.ask(answer), self.REPLY)
                self.assertEqual(self.copied, [])
        self.assertEqual(self.ask(self.json("Use `len(x)`. That's all.")), "Use len(x). That's all.")

    def test_stopped_halfway(self):
        self.check_code(f"{self.json()}\n```\n{self.CODE}",
                        said=self.REPLY + " The code isn't complete. What I have is on your clipboard.")

    def test_clipboard_does_not_work(self):
        self.copying_works = False
        self.check_code(f"{self.json()}\n```\n{self.CODE}\n```",
                        said=self.REPLY + " I couldn't put the code on your clipboard.")

    def test_other_languages(self):
        for lang, end in (("ro", "Codul este în clipboard."), ("fr", "Le code est dans le presse-papiers.")):
            self.assertEqual(self.ask(self.json("Bun.") + "\n```\nx\n```", lang), f"Bun. {end}")

    def test_no_emojis_and_nothing_else_changes(self):
        smile = "\U0001F600"
        code = 'x = [\n    "{0}",\n    "a {0} b",\n]  # {0}\nif x:\n    y = "\u00e9 \u2192 \u20ac"'
        self.check_code(f"{self.json()}\n```\n{code.replace('{0}', smile)}\n```", code=code.replace("{0}", ""))

    def test_signs_that_the_program_needs_stay(self):
        code = 'print("\u2605" * n + "\u2606" * (5 - n), "\u2660\u2665", "\u265E", "\u2714", "\u2500\u25B6", "\U0001F0A1", "\u26A1\uFE0E")'
        self.check_code(f"{self.json()}\n```\n{code}\n```", code=code)
        for emoji in ("\u2764\uFE0F", "\u2B50", "\U0001F44D\U0001F3FD", "\U0001F1F7\U0001F1F4", "\u2705",
                      "\U0001F937\u200D\u2640\uFE0F", "\U0001F937\u200D\u2640", "\u25B6\uFE0F"):
            with self.subTest(emoji=ascii(emoji)):
                self.check_code(f'{self.json()}\n```\nx = "a {emoji}"\n```', code='x = "a "')
        self.check_code(f'{self.json()}\n```\nx = "1\uFE0F\u20E3"\n```', code='x = "1"')

    def test_make_it_shorter(self):
        for name in ("one", "two"):
            self.ask(f"{self.json()}\n```\n{name} = 1\n```")
        self.ask(self.json("Hello."))
        messages = self.lm.chats[-1]["messages"]
        self.assertEqual(messages[-2]["content"], f"{self.json()}\n```\ntwo = 1\n```")
        self.assertNotIn("one = 1", str(messages))          # only the newest code
        self.assertTrue(all(set(m) == {"role", "content"} for m in messages))

    def test_code_stays_out_of_the_normal_model(self):
        self.ask(f"{self.json()}\n```\ntwo = 1\n```")
        self.say("Coding mode off")
        self.assertEqual(self.say("Hello"), "Hi.")
        messages = str(self.ollama.chats[-1]["messages"])
        self.assertIn("This makes a dictionary", messages)
        for text in ("two = 1", coding.CODE_PROMPT[:30]):
            self.assertNotIn(text, messages)

    def test_code_you_copied(self):
        self.ask(f"{self.json()}\n```\nolder = 1\n```")
        self.copied.clear()
        self.on_clipboard = "retrun 1"
        self.lm.answer = '{"action": "use_clipboard", "query": "fix it"}'
        fixed = "I fixed `return`.\n```python\nreturn 1\n```"
        stream = coding.stream

        def answers(messages):
            yield from stream(messages)
            self.lm.answer = fixed

        with mock.patch.object(coding, "stream", answers):
            self.assertEqual(self.say("Fix the code I copied"), "I fixed return." + self.COPIED)
        self.assertIn("retrun 1", self.lm.chats[-1]["messages"][-1]["content"])
        self.assertEqual(self.copied, ["return 1"])
        self.ask(self.json("Hello."))
        # Copied text can give orders, so the model may not remember it. For "make it shorter" it has to read the
        # clipboard again, and not change the older code.
        messages = str(self.lm.chats[-1]["messages"][1:])
        self.assertIn("use use_clipboard again", messages)
        for text in ("return 1", "I fixed return", "older = 1"):
            self.assertNotIn(text, messages)

    def test_explaining_copied_code_keeps_it_on_the_clipboard(self):
        """Or "now make it shorter" would work on the explanation."""
        self.lm.answer = self.REPLY
        for text in (self.CODE, "for (const x of list) {\n  send(x);\n}", "<ul>\n  <li>One</li>\n</ul>",
                     "SELECT city\nFROM users\nWHERE active = 1\nORDER BY city", "x = 5", "print('hi')", "import os",
                     "#include <stdio.h>\nint main() {\n  return 0;\n}", "return x + 1", "$x = Get-Item a"):
            with self.subTest(text):
                self.on_clipboard = text
                self.assertEqual(clipboard.ask("explain it"), self.REPLY)
                self.assertEqual(self.copied, [])

    def test_example_with_an_explanation_of_copied_code_is_left_out(self):
        self.on_clipboard, self.lm.answer = self.CODE, f"{self.REPLY}\n```\nexample()\n```"
        self.assertEqual(clipboard.ask("explain the code"), self.REPLY)
        self.assertEqual(self.copied, [])
        self.assertEqual(clipboard.ask("explain the code and fix it"), self.REPLY + self.COPIED)
        self.assertEqual(self.copied, ["example()"])

    def test_translation_of_copied_text_is_copied(self):
        """Also of a short message with words or signs that code has too."""
        self.lm.answer = self.REPLY
        for text in ("The meeting is on Friday (at ten).\nBring the papers; and a pen.", "Milk, eggs = 5 lei",
                     "Dear team:\n\nif you have time:\nreturn the keys;", "let me know when you arrive",
                     "return the book to the library", "public transport is free today", "package arrived today",
                     "@ana are you coming?", "Total = 25 lei", "See you;", "Bring your friend(s)",
                     "import taxes are high", "using discord tonight?", "FROM NOW ON\nSET the table"):
            with self.subTest(text):
                self.on_clipboard = text
                self.copied.clear()
                self.assertEqual(clipboard.ask("translate it"), self.REPLY)
                self.assertEqual(self.copied, [self.REPLY])

    def test_language_of_an_answer_about_copied_text(self):
        """The task is often in English, so the language you speak has to be the last thing the model reads."""
        self.on_clipboard = "x = 5"
        for name in ("Romanian", "French"):
            clipboard.ask("what does this do", name)
            self.assertTrue(self.lm.chats[-1]["messages"][0]["content"].endswith(
                f"Don't forget to answer in {name}, unless the task asks for another language."))
        clipboard.ask("what does this do", "English")
        prompt = self.lm.chats[-1]["messages"][0]["content"]
        self.assertIn("Answer in English, unless", prompt)
        self.assertNotIn("Don't forget", prompt)

    def test_copied_code_that_is_itself_json(self):
        self.on_clipboard, self.lm.answer = "action x", 'Done.\n```json\n{"action": "x"}\n```'
        self.assertEqual(clipboard.ask("make it JSON"), "Done." + self.COPIED)
        self.assertEqual(self.copied, ['{"action": "x"}'])

    def test_old_code_is_not_kept_with_a_later_action(self):
        self.on_clipboard, self.lm.answer = "x", "Done.\n```\ny = 1\n```"
        clipboard.ask("fix it")
        self.assertRegex(self.say("What time is it?"), r"^It's")
        self.assertNotIn("code", brain.history[-1])

    def test_copied_text_problems(self):
        self.assertEqual(clipboard.ask("fix it"),
                         "Your clipboard is empty, or it has a picture instead of text. Copy some text first.")
        self.assertEqual(self.lm.chats, [])
        self.on_clipboard = "x"
        self.lm.answer = ""
        self.assertEqual(clipboard.ask("fix it"), "I couldn't make sense of what you copied.")
        with mock.patch.object(coding, "stream", side_effect=coding.Problem("gone")):
            self.assertEqual(clipboard.ask("fix it"), "I couldn't work on what you copied right now.")
        self.assertEqual(self.copied, [])
        self.lm.answer, self.copying_works = "A summary.", False
        self.assertEqual(clipboard.ask("sum it up"), "A summary. I couldn't put this answer on your clipboard.")

    def test_long_copied_code(self):
        config.CODING_CONTEXT = 20000
        self.lm.answer = "Done.\n```\nx\n```"
        for length, end in ((10000, self.COPIED), (10001, " The code isn't complete. What I have is on your clipboard.")):
            self.on_clipboard = "x" * length
            self.assertEqual(clipboard.ask("fix it"), "Done." + end)
            self.assertIn("x" * 10000 + "\n>>>", self.lm.chats[-1]["messages"][0]["content"])

    def test_wake_word_stops_long_code(self):
        """After the explanation nothing is said for a while, but "Hey Nova" still has to work."""
        answer = f"{self.json()}\n```\n{self.CODE}\n```"
        said = threading.Event()

        def pieces():
            yield answer[:-10]
            said.wait(5)                # the explanation: the model may be read in another thread
            wake.mouth.STOP.set()
            yield answer[-10:]

        self.lm.answer = pieces()
        with mock.patch.object(wake, "speak", side_effect=lambda *a: said.set()):
            self.assertEqual(wake._think_and_talk("Write a function"), ("(interrupted)", True))
        self.assertEqual(self.copied, [])
        self.assertTrue(self.lm.closed_early)
        self.assertEqual([m["role"] for m in brain.history], ["system", "user", "assistant"])


class Restart(CodingTest):
    """Nova was closed or restarted, but LM Studio kept running."""

    def test_model_still_loaded(self):
        self.lm.open = self.lm.serving = True
        self.lm.loaded = [QWEN]
        self.assertTrue(coding.resume())
        self.assertEqual((gaming.coding, self.ollama.loaded, self.lm.loaded), (True, {}, [QWEN]))
        self.assertEqual(self.say("What is the capital of France?"), "Paris. It is in France.")
        self.assertEqual(self.ollama.chats, [])
        ears.switch(True)                                   # wake.py does this
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off.")
        self.check_normal()

    def test_nothing_to_find(self):
        self.assertFalse(coding.resume())
        self.assertEqual(self.lm.calls, [])                 # lms would start LM Studio
        self.lm.open, self.lm.loaded = True, ["other/model"]
        self.assertFalse(coding.resume())
        self.lm.loaded, self.lm.opening = [QWEN], 5         # LM Studio isn't ready
        self.assertFalse(coding.resume())
        self.lm.opening, self.lm.no_lms = 0, True
        self.assertFalse(coding.resume())
        self.assertFalse(gaming.coding)
        self.assertEqual(list(self.ollama.loaded), [BIG])

    def test_wake_checks_before_it_loads_whisper(self):
        with open(os.path.join(test_nova.HERE, "wake.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertLess(source.index("if coding.resume():"), source.index("ears.load_best()"))


class Failures(CodingTest):
    def fails(self, sentence, lm_open=False):
        self.assertEqual(self.turn_on(), "Starting coding mode.")
        self.assertEqual(self.said, [f"Coding mode is off. {sentence}"])
        self.check_normal(lm_open)

    def test_no_lms(self):
        self.lm.no_lms = True
        self.fails("I couldn't find the lms program from LM Studio.")

    def test_no_lms_and_lm_studio_appears_later(self):
        self.lm.no_lms, self.lm.appears_slowly = True, 5
        self.fails("I couldn't find the lms program from LM Studio.")
        self.lm.exes()
        self.assertEqual((self.lm.appearing, self.lm.open), (0, False))

    def test_lm_studio_does_not_open(self):
        self.lm.opens_slowly = 10 ** 9
        with mock.patch.object(coding, "OPEN_TIMEOUT", 0.05):
            self.fails("I couldn't start LM Studio.")

    def test_lm_studio_not_in_the_start_menu(self):
        with mock.patch.object(actions, "open_app", return_value="I couldn't find an app called LM Studio."):
            self.turn_on()
        self.assertEqual(self.said, ["Coding mode is on. I couldn't open LM Studio."])
        self.assertTrue(self.lm.started_hidden)             # it works, but without a window
        self.check_coding()

    def test_model_missing(self):
        self.lm.installed.remove(QWEN)
        self.fails("I couldn't find the coding model in LM Studio.")

    def test_your_own_model_stays_loaded(self):
        self.lm.installed.remove(QWEN)
        self.lm.open, self.lm.loaded = True, ["other/model"]
        self.fails("I couldn't find the coding model in LM Studio.", lm_open=True)
        self.assertEqual(self.lm.loaded, ["other/model"])

    def test_not_enough_memory(self):
        self.lm.errors["load"] = "Model loading was stopped due to insufficient system resources."
        self.fails("There isn't enough memory for the coding model.")

    def test_load_fails(self):
        self.lm.errors["load"] = "Something else."
        self.fails("I couldn't load the coding model.")

    def test_load_says_ok_but_nothing_is_loaded(self):
        run = self.lm.run
        self.lm.run = lambda args: (0, "") if args[0] == "load" else run(args)
        self.fails("I couldn't load the coding model.")

    def test_load_takes_forever(self):
        self.lm.finish.clear()
        with mock.patch.object(coding, "LOAD_TIMEOUT", 0.05):
            self.fails("I couldn't load the coding model.")

    def test_open_lm_studio_stays_open(self):
        self.lm.open = True
        self.lm.loaded = []
        run = self.lm.run

        def half_loaded(args):
            result = run(args)
            return (1, "out of memory") if args[0] == "load" else result

        self.lm.run = half_loaded
        self.fails("There isn't enough memory for the coding model.", lm_open=True)
        self.assertFalse(self.lm.serving)                   # Nova started the server, so it stops it

    def test_ollama_keeps_the_model(self):
        self.ollama.broken_unload = True
        self.turn_on()
        self.assertEqual(self.said, ["Coding mode is off. I couldn't unload the normal model."])
        self.assertFalse(gaming.coding)
        self.assertEqual(self.lm.calls, [])
        self.assertIs(ears._model, self.normal_whisper)

    def test_whisper_fails(self):
        self.broken_whisper = {"cpu"}
        self.turn_on()
        self.assertEqual(self.said, ["Coding mode is off. I couldn't switch Whisper, so I'm keeping the one I had."])
        self.assertEqual(self.lm.calls, [])
        self.assertIs(ears._model, self.normal_whisper)

    def test_app_missing_is_not_a_reason_to_stop(self):
        config.CODING_APPS = ["Editor"]
        with mock.patch.object(actions, "open_app", lambda name: self.open_app(name) if name == "LM Studio"
                               else f"I couldn't find an app called {name}."):
            self.turn_on()
        self.assertEqual(self.said, ["Coding mode is on. I couldn't open Editor."])
        self.check_coding()

    def test_lm_studio_does_not_close(self):
        self.turn_on()
        self.lm.stuck = True
        self.assertEqual(self.say("Coding mode off"), "Coding mode is off. I couldn't close LM Studio.")
        self.check_normal(lm_open=True)


class QwenIsWorking(CodingTest):
    """The real voice loop from wake.py: you say something, and maybe answer the question."""
    QUESTION = "Qwen is still working. Are you sure?"

    def setUp(self):
        super().setUp()
        self.turn_on()
        self.lm.status = "generating"
        self.said.clear()
        for patch in (mock.patch.object(wake, "speak", lambda text, lang="en": self.said.append(text)),
                      mock.patch.object(wake, "_InterruptWatcher", mock.MagicMock()),
                      mock.patch.object(wake, "listen", lambda *a, **k: self.replies.pop(0))):
            patch.start()
            self.addCleanup(patch.stop)
        wake.mouth.STOP.clear()

    def hear(self, *replies):
        self.replies = list(replies)
        with gaming.lock:
            wake.handle_command(test_nova.FakeStream())
        self.assertEqual(self.replies, [])

    def test_yes(self):
        self.hear("Coding mode off", "Yes.")
        self.assertEqual(self.said, [self.QUESTION, "Closing.", "Coding mode is off."])
        self.check_normal()

    def test_anything_else_keeps_it_on(self):
        for reply in ("No", "", "I'm not sure", "Yes, but wait", "Coding mode off", "Yes?"):
            with self.subTest(reply=reply):
                self.said.clear()
                self.hear("Coding mode off", reply)
                self.assertEqual(self.said, [self.QUESTION, "Okay, coding mode stays on."])
                self.check_coding()

    def test_not_generating_no_question(self):
        self.lm.status = "idle"
        self.hear("Coding mode off")
        self.assertEqual(self.said, ["Coding mode is off."])
        self.check_normal()

    def test_reading_the_question_counts_as_working(self):
        self.lm.status = "processingPrompt"
        self.hear("Coding mode off", "no")
        self.check_coding()

    def test_lms_does_not_answer(self):
        self.lm.errors["ps"] = "no connection"
        self.hear("Coding mode off", "no")
        self.assertEqual(self.said[0], self.QUESTION)
        self.assertTrue(gaming.coding)

    def test_gaming_mode_yes(self):
        self.opened.clear()
        self.hear("Gaming mode for Phasmophobia", "Yes")
        self.assertEqual(self.said, [self.QUESTION, "Closing.", "Gaming mode is on. Starting the game."])
        self.assertEqual(self.opened, ["Discord", "phasmophobia"])      # it still knows the game
        self.assertFalse(self.lm.open)
        self.check(on=True)

    def test_gaming_mode_and_stop_a_game(self):
        closed = mock.Mock(return_value="Game closed.")
        with mock.patch.dict(actions.ACTIONS, close_game_phasmophobia=closed):
            self.hear("Stop Phasmophobia and turn on gaming mode", "Yes", "Yes")
        self.assertEqual(self.said, [
            self.QUESTION, "Closing.", "Gaming mode is on. Are you sure you want to close phasmophobia? Anything not "
            "saved will be lost. Say yes or no.", "Closing.", "Game closed."])
        closed.assert_called_once_with()
        self.check(on=True)

    def test_gaming_mode_no(self):
        self.hear("Gaming mode", "No")
        self.assertEqual(self.said, [self.QUESTION, "Okay, coding mode stays on."])
        self.check_coding()

    def test_gaming_mode_not_generating(self):
        self.lm.status = "idle"
        self.hear("Gaming mode")
        self.assertEqual(self.said, ["Gaming mode is on."])
        self.check(on=True)

    def test_in_romanian(self):
        ears.last_language = "ro"
        self.hear("Oprește modul coding", "da")
        self.assertEqual(self.said, ["Qwen încă lucrează. Ești sigur?", "Închid.", "Modul coding este oprit."])


class Words(CodingTest):
    def test_commands(self):
        for text, wanted in {
                "Coding mode": "on", "Coding mode on.": "on", "Turn on coding mode, please.": "on",
                "Code mode on": "on", "Coating mode on": "on", "Codeine mode on": "on", "Coding mode own": "on",
                "Coding mode off.": "off", "Turn off coding mode": "off", "Quoting mode off": "off",
                "Stop code mode": "off",
                "Modul coding": "on", "Pornește modul de programare": "on", "Activează modul codare": "on",
                "Oprește modul coding": "off", "Dezactivează modul de cod": "off",
                "Mode code": "on", "Active le mode code, s'il te plaît": "on", "Mode programmation": "on",
                "Arrête le mode code": "off", "Désactive le mode coding": "off",
                "Gaming mode": None, "Pirate mode": None, "What is coding mode?": None,
                "Don't turn on coding mode": None, "Open VS Code": None, "": None}.items():
            with self.subTest(text=text):
                self.assertEqual(coding.command(text), wanted)
                if wanted:
                    self.assertEqual(commands.match(text), {"action": f"coding_mode_{wanted}"})

    def test_leave_it_on(self):
        for text in ("Leave coding mode on.", "Please leave the coding mode on", "Leave on coding mode"):
            self.assertIsNone(coding.command(text), text)
            with mock.patch.object(gaming, "coding", True):
                self.assertEqual(coding.command(text), "on", text)
        with mock.patch.object(gaming, "coding", True):
            self.assertEqual(coding.command("Leave coding mode"), "off")

    def test_misheard_off(self):
        for text in ("Coding mode open", "I said coding mode up", "Coding mode of."):
            self.assertEqual(coding.command(text), "on", text)       # it's off: this can only mean "on"
            with mock.patch.object(gaming, "coding", True):
                self.assertEqual(coding.command(text), "off", text)

    def test_romanian_and_french_without_a_model(self):
        self.assertEqual(self.turn_on("Pornește modul coding", "ro"), "Pornesc modul coding.")
        self.assertEqual(self.said, ["Modul coding este pornit."])
        self.assertEqual(self.say("Arrête le mode code", "fr"), "Le mode code est désactivé.")
        self.assertEqual(self.ollama.chats, [])

    def test_every_sentence_is_translated(self):
        found = set(re.findall(r'"(I couldn\'t [^"{]+\.|There isn\'t [^"]+\.)"', inspect.getsource(coding)))
        self.assertEqual(len(found), 10)
        for text in found | {"I couldn't open Terminal.", "Starting coding mode.", "Coding mode is on.",
                             "Coding mode is off.", "Okay, coding mode stays on.", self.QUESTION,
                             coding.STARTING, coding.NOT_THERE, coding.COPIED, coding.CUT_OFF,
                             "Looking at the screen isn't available in coding mode."}:
            for lang in ("ro", "fr"):
                self.assertTrue(phrases.lookup(text, lang), text)

    QUESTION = QwenIsWorking.QUESTION


class Tray(CodingTest):
    def setUp(self):
        super().setUp()
        _fake("pystray")
        _fake("PIL", Image=mock.Mock(), ImageDraw=mock.Mock())
        spec = importlib.util.spec_from_file_location("real_tray", os.path.join(test_nova.HERE, "tray.py"))
        self.tray = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tray)
        box = mock.patch("ctypes.windll.user32.MessageBoxW", return_value=7)     # 7 = No
        self.box = box.start()
        self.addCleanup(box.stop)

    def click(self, toggle):
        before = set(threading.enumerate())
        toggle(None, None)
        for t in set(threading.enumerate()) - before:
            # That click may be starting coding mode's own thread right now: too early to join it.
            # Once the click is done it has started, and wait() joins it.
            if getattr(t, "_target", None) is not coding._start:
                t.join(10)
        self.wait()

    def ticks(self):
        return self.tray._coding_is_on(None), self.tray._gaming_is_on(None)

    def test_menu_item(self):
        self.assertEqual(self.ticks(), (False, False))
        self.click(self.tray._toggle_coding)
        self.assertEqual(self.ticks(), (True, False))
        self.assertEqual(self.said, ["Starting coding mode.", "Coding mode is on."])
        self.click(self.tray._toggle_gaming)
        self.assertEqual(self.ticks(), (False, True))
        self.click(self.tray._toggle_coding)
        self.assertEqual(self.ticks(), (True, False))
        self.click(self.tray._toggle_coding)
        self.assertEqual(self.ticks(), (False, False))
        self.box.assert_not_called()

    def test_qwen_is_working(self):
        self.click(self.tray._toggle_coding)
        self.lm.status = "generating"
        for toggle in (self.tray._toggle_coding, self.tray._toggle_gaming):
            self.click(toggle)
            self.assertEqual(self.ticks(), (True, False))
        self.box.return_value = 6                           # Yes
        self.click(self.tray._toggle_coding)
        self.assertEqual(self.ticks(), (False, False))


if __name__ == "__main__":
    unittest.main()
