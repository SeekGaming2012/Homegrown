"""Tests for gaming mode. Run:  python -m unittest -v test_gaming

Uses the same fakes as test_nova.py, plus a fake Ollama that remembers which models are loaded.
"""
import contextlib
import importlib.util
import io
import os
import threading
import unittest
from json import dumps
from unittest import mock

import requests

import test_nova
from test_nova import _fake

BIG, SMALL = "gemma4:12b", "small:test"


def setUpModule():
    global actions, brain, clipboard, config, ears, gaming, phrases, screen
    test_nova.setUpModule()
    import actions, brain, clipboard, config, ears, gaming, phrases, screen  # noqa: E401


class FakeOllama:
    def __init__(self):
        self.installed, self.sees = {BIG, SMALL}, {BIG, SMALL}
        self.loaded = {}            # model -> the options it was loaded with
        self.chats = []             # every question asked
        self.down = False
        self.broken_unload = False
        self.answer = '{"action": "none", "reply": "Hi."}'

    def post(self, url, json=None, **kwargs):
        if self.down:
            raise requests.ConnectionError("ollama is off")
        response, model = mock.MagicMock(), json["model"]
        response.__enter__.return_value = response
        if model not in self.installed:
            response.raise_for_status.side_effect = requests.HTTPError("404 model not found")
            return response
        if url.endswith("/api/show"):
            response.json.return_value = {"capabilities": ["vision"] if model in self.sees else []}
        elif json["keep_alive"] == 0:
            if self.broken_unload:
                response.raise_for_status.side_effect = requests.HTTPError("500")
            else:
                self.loaded.pop(model, None)
        else:
            self.loaded[model] = json["options"]
            response.json.return_value = {"message": {"content": self.answer}}
        if url.endswith("/api/chat"):
            self.chats.append(json)
            response.iter_lines.return_value = [
                dumps({"message": {"content": self.answer}, "done": True})]
        return response


class GamingTest(unittest.TestCase):
    def setUp(self):
        self.ollama = FakeOllama()
        self.ollama.loaded[BIG] = {}
        self.opened, self.keys = [], []
        self.whisper = mock.Mock(side_effect=self.load_whisper)
        self.broken_whisper = set()                # devices where loading fails
        self.normal_whisper = object()
        gaming.on = ears._gaming = False
        ears._model, ears._on_gpu = self.normal_whisper, True
        ears.last_language = "en"
        del brain.history[1:]
        self.log = contextlib.redirect_stdout(io.StringIO())
        self.log.__enter__()
        self.addCleanup(self.log.__exit__, None, None, None)

        def launch(app_id):
            return lambda: self.opened.append(app_id) or "Starting the game."

        for patch in (
                mock.patch.multiple(config, MODEL_NAME=BIG, GAMING_MODEL=SMALL, GAMING_CPU_THREADS=4,
                                    GAMING_WHISPER_SIZE="small", GAMING_OPEN_DISCORD=True,
                                    GAMING_VOLUME=None),
                mock.patch.object(requests, "post", self.ollama.post),
                mock.patch.object(ears, "WhisperModel", self.whisper),
                mock.patch.object(actions, "open_app", self.open_app),
                mock.patch.object(actions, "_media_key", self.keys.append),
                mock.patch.dict(actions.ACTIONS, open_game_phasmophobia=launch("phasmophobia"),
                                open_game_fc_27=launch("fc_27"))):
            patch.start()
            self.addCleanup(patch.stop)
        _fake("tray", set_state=mock.Mock(), start=mock.Mock(), refresh_menu=mock.Mock())

    def load_whisper(self, size, device, **kwargs):
        if device in self.broken_whisper:
            raise RuntimeError(f"no whisper on {device}")
        model = mock.MagicMock(size=size, device=device, kwargs=kwargs)
        model.transcribe.return_value = ([], None)
        return model

    def open_app(self, name):
        self.opened.append(name)
        return f"Opening {name}."

    def say(self, text, lang="en"):
        return brain.think_stream(text, lambda sentence: None, lang)[0]

    def check(self, on):
        """Everything is completely in gaming mode, or completely out of it."""
        self.assertEqual(gaming.on, on)
        self.assertEqual(list(self.ollama.loaded), [SMALL if on else BIG])
        if ears._model is not self.normal_whisper:
            self.assertEqual((ears._model.size, ears._model.device),
                             ("small", "cpu") if on else (config.WHISPER_SIZE, "cuda"))
        else:
            self.assertFalse(on)


class Switching(GamingTest):
    def test_on(self):
        self.assertEqual(self.say("Gaming mode."), "Gaming mode is on.")
        self.check(on=True)
        self.assertEqual(self.ollama.loaded[SMALL],
                         {"num_ctx": config.CONTEXT_SIZE, "temperature": 0.3, "num_gpu": 0, "num_thread": 4})
        self.assertEqual(ears._model.kwargs["cpu_threads"], 4)
        self.assertEqual(self.opened, ["Discord"])
        self.assertEqual(self.keys, [])                 # volume None = not touched

    def test_on_with_a_game(self):
        self.assertEqual(self.say("Gaming mode for Phasmophobia"),
                         "Gaming mode is on. Starting the game.")
        self.check(on=True)
        self.assertEqual(self.opened, ["Discord", "phasmophobia"])

    def test_on_and_stop_a_game(self):
        self.addCleanup(setattr, brain, "pending_action", None)
        self.assertEqual(self.say("Stop Phasmophobia and turn on gaming mode"),
                         "Gaming mode is on. Are you sure you want to close phasmophobia? "
                         "Anything not saved will be lost. Say yes or no.")
        self.check(on=True)
        self.assertEqual(self.opened, ["Discord"])              # it doesn't start the game that you stop
        self.assertEqual(brain.pending_action, "close_game_phasmophobia")

    def test_off_and_start_a_game(self):
        self.say("Gaming mode")
        self.opened.clear()
        self.assertEqual(self.say("Turn off gaming mode and open FC 27"), "Gaming mode is off. Starting the game.")
        self.check(on=False)
        self.assertEqual(self.opened, ["fc_27"])
        self.assertEqual(self.say("Oprește modul gaming și deschide FC 27", "ro"),
                         f"{phrases.lookup('Gaming mode is off.', 'ro')} Pornesc jocul.")

    def test_game_names_as_whisper_writes_them(self):
        for text in ("gaming mode for FC 27", "Gaming mode for FC27.", "mode jeu pour FC-27"):
            with self.subTest(text=text):
                self.opened.clear()
                self.say(text)
                self.assertIn("fc_27", self.opened)

    def test_unknown_game_just_switches(self):
        self.ollama.answer = '{"action": "gaming_mode_on", "query": "minecraft"}'
        self.assertEqual(self.say("Gaming mode for Minecraft"), "Gaming mode is on.")
        self.check(on=True)
        self.assertEqual(self.opened, ["Discord"])

    def test_model_forgets_the_game(self):
        self.ollama.answer = '{"action": "gaming_mode_on"}'
        self.say("I want gaming mode for Phasmophobia")
        self.assertEqual(self.opened, ["Discord", "phasmophobia"])

    def test_on_twice(self):
        self.say("Gaming mode")
        self.assertEqual(self.say("Gaming mode"), "Gaming mode is on.")
        self.check(on=True)
        self.assertEqual(self.opened, ["Discord"])
        self.assertEqual(self.whisper.call_count, 1)

    def test_off(self):
        self.say("Gaming mode for Phasmophobia")
        self.opened.clear()
        self.assertEqual(self.say("Stop gaming mode"), "Gaming mode is off.")
        self.check(on=False)
        self.assertEqual(self.ollama.loaded[BIG], {"num_ctx": config.CONTEXT_SIZE, "temperature": 0.3})
        self.assertEqual(self.opened, [])
        self.say("Gaming mode off")                      # twice is safe
        self.check(on=False)
        self.assertEqual(self.whisper.call_count, 2)

    def test_discord_off_and_volume_in_config(self):
        config.GAMING_OPEN_DISCORD, config.GAMING_VOLUME = False, 30
        self.say("Gaming mode")
        self.assertEqual(self.opened, [])
        self.assertEqual(self.keys, [0xAE] * 50 + [0xAF] * 15)


class Failures(GamingTest):
    def test_ollama_not_running(self):
        self.ollama.down = True
        self.assertEqual(self.say("Gaming mode"),
                         "Gaming mode is off. I couldn't load the small model.")
        self.assertFalse(gaming.on)
        self.assertIs(ears._model, self.normal_whisper)

    def test_ollama_stops_during_gaming_mode(self):
        self.say("Gaming mode")
        self.ollama.down = True
        self.assertEqual(self.say("Gaming mode off"),
                         "Gaming mode is on. I couldn't load the normal model.")
        self.check(on=True)
        self.ollama.down = False
        self.assertEqual(self.say("Gaming mode off"), "Gaming mode is off.")
        self.check(on=False)

    def test_small_model_missing(self):
        self.ollama.installed.remove(SMALL)
        self.assertIn("I couldn't load the small model.", self.say("Gaming mode"))
        self.check(on=False)
        self.assertEqual(self.say("Hello"), "Hi.")       # Nova still answers

    def test_whisper_fails_to_load(self):
        self.broken_whisper = {"cpu"}
        self.assertIn("I couldn't switch Whisper", self.say("Gaming mode"))
        self.assertTrue(gaming.on)
        self.assertIs(ears._model, self.normal_whisper)
        self.assertTrue(ears._on_gpu)
        self.broken_whisper = set()
        self.assertEqual(self.say("Gaming mode"), "Gaming mode is on.")    # again = try again
        self.check(on=True)

    def test_normal_whisper_fails_to_come_back(self):
        self.say("Gaming mode")
        small = ears._model
        self.broken_whisper = {"cuda", "cpu"}
        self.assertIn("I couldn't switch Whisper", self.say("Gaming mode off"))
        self.assertIs(ears._model, small)
        self.broken_whisper = set()
        self.assertEqual(self.say("Gaming mode off"), "Gaming mode is off.")
        self.check(on=False)

    def test_other_steps_fail(self):
        self.ollama.broken_unload = True
        config.GAMING_VOLUME = 30
        with mock.patch.object(actions, "open_app", return_value="I couldn't find an app called Discord."), \
                mock.patch.object(actions, "_media_key", side_effect=OSError), \
                mock.patch.dict(actions.ACTIONS, open_game_fc_27=mock.Mock(side_effect=OSError)):
            self.assertEqual(self.say("Gaming mode for FC 27"),
                             "Gaming mode is on. I couldn't unload the normal model. "
                             "I couldn't open Discord. I couldn't set the volume. "
                             "I couldn't start the game.")


class EveryRequestUsesTheRightModel(GamingTest):
    def ask_everything(self):
        self.ollama.chats.clear()
        brain.warm_up()
        self.say("Hello")
        brain.translate("Something not in phrases.py.", "ro")
        self.ollama.answer = "Some text."
        with mock.patch.object(clipboard, "get_text", return_value="copied"), \
                mock.patch.object(clipboard, "set_text"), \
                mock.patch.object(screen, "_screenshot_jpeg", return_value="jpg"):
            clipboard.ask("summarise")
            screen.look("what is this")
        self.ollama.answer = '{"action": "none", "reply": "Hi."}'
        self.assertEqual(len(self.ollama.chats), 5)
        return self.ollama.chats

    def test_all_requests(self):
        for on in (False, True, False):
            self.say("Gaming mode" if on else "Gaming mode off")
            for chat in self.ask_everything():
                self.assertEqual(chat["model"], SMALL if on else BIG)
                self.assertEqual(chat["options"].get("num_gpu"), 0 if on else None)
            self.assertEqual(list(self.ollama.loaded), [SMALL if on else BIG])

    def test_screen_without_vision(self):
        self.ollama.sees.remove(SMALL)
        self.say("Gaming mode")
        self.ollama.answer = '{"action": "look_at_screen", "query": "what is this"}'
        with mock.patch.object(screen, "look", return_value="A cat.") as look:
            self.assertEqual(self.say("What's on my screen?", "fr"),
                             "Je ne peux pas regarder l'écran en mode jeu.")
            look.assert_not_called()
            self.ollama.sees.add(SMALL)
            self.assertEqual(self.say("What's on my screen?"), "A cat.")
        self.assertEqual(list(self.ollama.loaded), [SMALL])


class Words(GamingTest):
    def test_commands(self):
        for text, wanted in {
                "Gaming mode": "on", "Turn on gaming mode, please.": "on", "Game mode on": "on",
                "Gaming mode for Phasmophobia": "on", "Gaming mode off.": "off",
                "Stop gaming mode": "off", "Turn off gaming mode": "off",
                "Modul gaming": "on", "Pornește modul gaming pentru Phasmophobia": "on",
                "Oprește modul gaming": "off", "Dezactivează modul de joc": "off",
                "Mode jeu": "on", "Active le mode jeu, s'il te plaît": "on",
                "Arrête le mode jeu": "off", "Désactive le mode gaming": "off",
                "Pirate mode": None, "Commentator mode": None, "Back to normal": None,
                "Mod pirat": None, "Mode pirate": None, "What is gaming mode?": None,
                "Don't turn on gaming mode": None, "Open Phasmophobia": None, "": None}.items():
            with self.subTest(text=text):
                self.assertEqual(gaming.command(text), wanted)

    def test_leave_it_on(self):
        for text in ("Leave gaming mode on.", "Please leave the gaming mode on", "Leave on gaming mode"):
            self.assertIsNone(gaming.command(text), text)
            with mock.patch.object(gaming, "on", True):
                self.assertEqual(gaming.command(text), "on", text)
        with mock.patch.object(gaming, "on", True):
            self.assertEqual(gaming.command("Leave gaming mode"), "off")

    def test_with_a_command_for_a_game(self):
        for text, wanted in {
                "Stop Phasmophobia and turn on gaming mode": ("on", [], ["phasmophobia"]),
                "Turn Phasmophobia off, then gaming mode on.": ("on", [], ["phasmophobia"]),
                "Gaming mode on and close FC 27": ("on", [], ["fc_27"]),
                "Gaming mode and close FC 27": ("on", [], ["fc_27"]),
                "Stop Phasmophobia and turn off gaming mode": ("off", [], ["phasmophobia"]),
                "Stop Phasmophobia and gaming mode": ("off", [], ["phasmophobia"]),
                "Close Phasmophobia, open FC27 and turn on gaming mode": ("on", ["fc_27"], ["phasmophobia"]),
                "Turn off gaming mode and open FC 27": ("off", ["fc_27"], []),
                "Launch FC 27 and turn off gaming mode": ("off", ["fc_27"], []),
                "Închide Phasmophobia și pornește modul gaming": ("on", [], ["phasmophobia"]),
                "Oprește modul gaming și deschide FC 27": ("off", ["fc_27"], []),
                "Ferme Phasmophobia et active le mode jeu": ("on", [], ["phasmophobia"]),
                "Arrête le mode jeu et lance FC 27": ("off", ["fc_27"], []),
                "Turn off gaming mode for Phasmophobia": ("off", [], []),
                # not clear, or more than Nova can do at once: the model decides
                "Stop Phasmophobia, gaming mode": (None, [], ["phasmophobia"]),
                "Stop Phasmophobia and FC 27 and turn on gaming mode": (None, [], ["phasmophobia", "fc_27"]),
                "Leave Phasmophobia on and turn on gaming mode": (None, [], []),
                "Don't stop Phasmophobia and turn on gaming mode": (None, [], ["phasmophobia"])}.items():
            with self.subTest(text=text):
                self.assertEqual((gaming.command(text), *gaming.games_said(text)[1:]), wanted)

    def test_no_games(self):
        with mock.patch.object(actions, "GAMES", {"new_game": None}):
            self.assertEqual(gaming.command("Turn off gaming mode"), "off")
            self.assertEqual(gaming.games_said("Open FC 27 now"), ("open fc 27", [], []))

    def test_misheard_off(self):
        heard = ("Gaming Mode Open", "I said gaming mode up", "Gaming mode of.")
        for text in heard:                               # it's off: this can only mean "on"
            self.assertEqual(gaming.command(text), "on", text)
        for text in heard:
            self.say("Gaming mode")
            self.assertEqual(self.say(text), "Gaming mode is off.", text)
        self.say("Gaming mode")
        for text in ("Open gaming mode, start gaming mode", "Gaming mode, open Phasmophobia", "Gaming mode on"):
            self.assertEqual(gaming.command(text), "on", text)

    def test_personality_still_works(self):
        self.ollama.answer = '{"action": "change_personality", "query": "pirate"}'
        self.addCleanup(lambda: os.path.exists("personality.txt") and os.remove("personality.txt"))
        self.assertEqual(self.say("Pirate mode"), "Okay, Pirate mode is on.")
        self.assertFalse(gaming.on)

    def test_answers_in_romanian_and_french_without_the_model(self):
        self.assertEqual(self.say("Mod gaming pentru Phasmophobia", "ro"),
                         "Modul gaming este pornit. Pornesc jocul.")
        self.assertEqual(self.say("Arrête le mode jeu", "fr"), "Le mode jeu est désactivé.")
        self.ollama.down = True
        self.assertEqual(self.say("Modul gaming", "ro"),
                         "Modul gaming este oprit. Nu am putut încărca modelul mic.")
        self.assertEqual(self.ollama.chats, [])

    def test_every_problem_is_translated(self):
        import inspect
        import re
        found = re.findall(r'"(I couldn\'t [^"]+\.)"', inspect.getsource(gaming))
        self.assertEqual(len(set(found)), 8)
        for text in found:
            for lang in ("ro", "fr"):
                self.assertTrue(phrases.lookup(text, lang), text)


class NotWhileListening(test_nova.NovaTest):
    def test_tray_waits_for_a_voice_command(self):
        free = []

        def listen(*args, **kwargs):            # recording and transcribing happen in here
            self.replies.pop(0)
            t = threading.Thread(target=lambda: free.append(gaming.lock.acquire(blocking=False)))
            t.start()
            t.join()
            return ""

        with mock.patch.object(test_nova.wake, "listen", listen):
            self.nova_hears("Hello")
        self.assertEqual(free, [False])
        self.assertTrue(gaming.lock.acquire(blocking=False))     # free again afterwards
        gaming.lock.release()


class Tray(GamingTest):
    def test_menu_item(self):
        _fake("pystray")
        _fake("PIL", Image=mock.Mock(), ImageDraw=mock.Mock())
        spec = importlib.util.spec_from_file_location("real_tray", os.path.join(test_nova.HERE, "tray.py"))
        tray = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tray)
        import mouth
        mouth.speak.reset_mock()

        def click():
            before = set(threading.enumerate())
            tray._toggle_gaming(None, None)
            for t in set(threading.enumerate()) - before:
                t.join(5)

        self.assertFalse(tray._gaming_is_on(None))
        click()
        self.assertTrue(tray._gaming_is_on(None))
        self.check(on=True)
        mouth.speak.assert_called_with("Gaming mode is on.", "en")
        click()
        self.assertFalse(tray._gaming_is_on(None))
        self.check(on=False)
        tray._icon = mock.Mock()
        tray.refresh_menu()
        tray._icon.update_menu.assert_called_once()


if __name__ == "__main__":
    unittest.main()
