"""Tests for your choices: the voice, the language, the personality and the tray menu.
Run:  python -m unittest -v test_settings

Uses the same fakes as test_nova.py. The voices are empty files in a temporary folder.
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import test_nova


def setUpModule():
    global actions, brain, config, language, personality, wake
    test_nova.setUpModule()
    wake = test_nova.wake
    import actions, brain, config, language, personality  # noqa: E401


def load(name, **fakes):
    """The real module (like mouth.py) as if Nova just started, next to the fake one the other tests use."""
    spec = importlib.util.spec_from_file_location("real_" + name, os.path.join(test_nova.HERE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, fakes):
        spec.loader.exec_module(module)
    return module


class SettingsTest(unittest.TestCase):
    """Every test starts in an empty folder, with the voices Amy, Ryan and Mihai."""

    def setUp(self):
        log = contextlib.redirect_stdout(io.StringIO())
        log.__enter__()
        self.addCleanup(log.__exit__, None, None, None)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.addCleanup(brain.apply_personality)      # runs first, so personality.txt must go before it
        self.addCleanup(lambda: os.path.exists("personality.txt") and os.remove("personality.txt"))
        brain.apply_personality()                     # Normal, whatever an earlier test chose
        os.mkdir("models")
        self.amy, self.ryan, self.mihai = (os.path.join("models", name + ".onnx") for name in (
            "en_US-amy-medium", "en_US-ryan-high", "ro_RO-mihai-medium"))
        for path in (self.amy, self.ryan, self.mihai):
            self.add_voice(path)
        patch = mock.patch.object(config, "PIPER_VOICE", self.ryan)
        patch.start()
        self.addCleanup(patch.stop)
        self.start_nova()

    def add_voice(self, path):
        for name in (path, path + ".json"):
            open(name, "w").close()

    def start_nova(self):
        """Nova (again), with the real mouth.py. A loaded voice is just its path."""
        piper = types.SimpleNamespace(PiperVoice=mock.Mock(load=lambda path: path))
        self.mouth = load("mouth", piper=piper)
        self.mouth.speak = mock.Mock()
        patch = mock.patch.dict(sys.modules, mouth=self.mouth)
        patch.start()
        self.addCleanup(patch.stop)

    def voice(self, lang="en"):
        return self.mouth._voice_for(lang)


class Voices(SettingsTest):
    def test_only_real_voices_are_offered(self):
        open(os.path.join("models", "en_US-half-medium.onnx"), "w").close()       # its .json is missing
        self.add_voice(os.path.join("models", "hey_nova.onnx"))                    # a wake word
        self.assertEqual(list(self.mouth.available_voices().values()), [self.amy, self.ryan])
        self.assertEqual(list(self.mouth.available_voices("ro").values()), [self.mihai])

    def test_choice_is_remembered(self):
        self.assertEqual(self.voice(), self.ryan)              # the one from config.py
        self.assertIn("Amy", actions.change_voice("Amy"))
        self.assertEqual(self.voice(), self.amy)
        self.start_nova()
        self.assertEqual(self.voice(), self.amy)

    def test_next_voice(self):
        third = os.path.join("models", "en_GB-alan-low.onnx")
        self.add_voice(third)
        heard = []
        for _ in range(4):
            actions.change_voice()
            heard.append(self.voice())
        self.assertEqual(set(heard[:3]), {self.amy, self.ryan, third})
        self.assertEqual(heard[3], heard[0])                   # and round again

    def test_unknown_voice_changes_nothing(self):
        actions.change_voice("Amy")
        self.assertIn("I don't have a voice called Bob", actions.change_voice("Bob"))
        self.start_nova()
        self.assertEqual(self.voice(), self.amy)

    def test_chosen_voice_was_deleted(self):
        actions.change_voice("Amy")
        os.remove(self.amy)
        self.start_nova()
        self.assertEqual(self.voice(), self.ryan)

    def test_chosen_voice_is_missing_its_json(self):
        """Piper can't load a voice without its .onnx.json file."""
        actions.change_voice("Amy")
        os.remove(self.amy + ".json")
        self.start_nova()
        self.assertEqual(self.mouth.current_voice_path(), self.ryan)
        self.assertEqual(self.voice(), self.ryan)

    def test_voice_that_cannot_be_loaded_is_not_chosen(self):
        """Otherwise Nova has no voice at all after a restart."""
        actions.change_voice("Amy")
        with mock.patch.object(self.mouth, "PiperVoice", mock.Mock(load=mock.Mock(side_effect=ValueError("damaged")))), \
                self.assertRaises(ValueError):
            actions.change_voice("Ryan")
        self.assertEqual(self.voice(), self.amy)
        self.start_nova()
        self.assertEqual(self.voice(), self.amy)

    def test_other_languages(self):
        actions.change_voice("Amy")
        self.assertEqual(self.voice("ro"), self.mihai)
        self.assertEqual(self.voice("fr"), self.amy)           # no French voice: better than silence
        self.assertEqual(self.voice("en"), self.amy)


class Personality(SettingsTest):
    def test_choice_is_used_and_remembered(self):
        normal = brain.history[0]["content"]
        brain.history.append({"role": "user", "content": "Hello"})
        self.addCleanup(brain.history.pop)
        actions.change_personality("pirate mode")
        self.assertIn(personality.STYLES["Pirate"], brain.history[0]["content"])
        self.assertEqual(brain.history[-1]["content"], "Hello")           # the conversation goes on
        self.assertEqual(personality.current(), "Pirate")                 # from the file, so also after a restart
        actions.change_personality("normal")
        self.assertEqual((brain.history[0]["content"], personality.current()), (normal, "Normal"))

    def test_every_name_can_be_said(self):
        for name in personality.STYLES:
            for said in (name, name.lower() + " mode", name.split()[0].upper()):
                self.assertEqual(personality.find(said), name, said)

    def test_unknown_name_changes_nothing(self):
        actions.change_personality("butler")
        for said in ("robot", "", None, "mode"):
            with self.subTest(said=said):
                self.assertTrue(actions.change_personality(said).endswith("Which one?"))
                self.assertEqual(personality.current(), "Butler")


class Tray(SettingsTest):
    """The real tray.py. A click calls what the menu item would call."""

    def setUp(self):
        super().setUp()
        pystray = types.SimpleNamespace(
            Icon=lambda name, image, title, menu: mock.Mock(icon=image, title=title, menu=menu),
            Menu=lambda *items: items,
            MenuItem=lambda text, action, checked=None, **options: types.SimpleNamespace(
                text=text, action=action, checked=checked))
        self.dot = types.SimpleNamespace(start=mock.Mock(), set_state=mock.Mock())
        self.tray = load("tray", pystray=pystray, PIL=mock.Mock())
        self.tray._keep_menu_on_top = mock.Mock()              # it never ends
        self.tray._make_image = lambda colour: colour
        patch = mock.patch.dict(sys.modules, taskbar_dot=self.dot)
        patch.start()
        self.addCleanup(patch.stop)
        self.tray.start()

    def item(self, name):
        return next(i for i in self.tray._icon.menu if i.text.startswith(name))

    def submenu(self, name):
        (build,) = self.item(name).action                      # made again each time you open it
        return {i.text: i for i in build()}

    def check(self, name, chosen):
        """Only this one has a tick."""
        self.assertEqual([text for text, i in self.submenu(name).items() if i.checked(i)], [chosen])

    def click(self, name, choice):
        item = self.submenu(name)[choice]
        item.action(self.tray._icon, item)
        self.check(name, choice)

    def test_language(self):
        first = next(iter(self.submenu("Language")))
        self.check("Language", first)
        for code, name in language.LANGUAGES.items():
            self.click("Language", name)
            self.assertEqual(language.setting(), code)
        self.click("Language", first)
        self.assertEqual(language.setting(), "auto")

    def test_personality(self):
        for name in personality.STYLES:
            self.click("Personality", name)
            self.assertEqual(personality.current(), name)
            self.assertIn(personality.STYLES[name], brain.history[0]["content"])

    def test_voice(self):
        for name, path in self.mouth.available_voices().items():
            self.click("Voice", name)
            self.assertEqual(self.voice(), path)
        for name in os.listdir("models"):
            os.remove(os.path.join("models", name))
        self.assertEqual(len(self.submenu("Voice")), 1)         # "No voices found", and the menu still opens

    def test_quit(self):
        with mock.patch("os._exit") as leave:
            self.item("Quit").action(self.tray._icon, None)
        self.tray._icon.stop.assert_called_once()
        leave.assert_called_once()

    def test_what_nova_is_doing(self):
        for state, colour in self.tray.COLOURS.items():
            self.tray.set_state(state)
            self.assertEqual(self.tray._icon.icon, colour)
            self.dot.set_state.assert_called_with(state)

    def test_nova_works_without_the_icon(self):
        broken = mock.Mock(**{"update_menu.side_effect": OSError("no taskbar")})
        type(broken).icon = mock.PropertyMock(side_effect=OSError("no taskbar"))
        self.dot.set_state.side_effect = OSError("no taskbar")
        for icon in (broken, None):
            self.tray._icon = icon
            self.tray.set_state("talking")
            self.tray.refresh_menu()
            self.tray.show_menu()
        with mock.patch.object(self.tray, "pystray", None):     # not installed
            self.tray.start()
        self.assertIsNone(self.tray._icon)


def broken(wrong):
    """openWakeWord, which loads nothing at all if one of the wake words is wrong."""
    def load_model(wakeword_models, **_):
        if wrong in wakeword_models:
            raise ValueError(f"no model for {wrong}")
        return mock.DEFAULT
    return mock.Mock(side_effect=load_model)


class Starting(SettingsTest):
    """wake.py from the first line until it listens. The fake microphone presses Ctrl+C then."""

    def start(self, model=None, already_running=False):
        """How it ended, and the wake words it listens for."""
        self.model = model or mock.Mock()
        kernel32 = mock.Mock(**{"GetLastError.return_value": 183 if already_running else 0})
        with mock.patch.dict(sys.modules, {"openwakeword.model": types.SimpleNamespace(Model=self.model)}), \
                mock.patch("ctypes.windll.kernel32", kernel32), mock.patch("os.chdir"), \
                mock.patch.object(brain, "interrupted", None, create=True), \
                self.assertRaises(BaseException) as end:
            load("wake")
        return type(end.exception), self.model.call_args and self.model.call_args.kwargs["wakeword_models"]

    def test_second_copy_stops_right_away(self):
        """Two copies would both answer, and both ring every timer."""
        with mock.patch.object(wake.tray, "start") as icon, mock.patch.object(wake.hotkey, "start") as hotkey:
            self.assertEqual(self.start(already_running=True), (SystemExit, None))
            icon.assert_not_called()
            hotkey.assert_not_called()
            self.assertEqual(self.start()[0], KeyboardInterrupt)       # the first copy does start
            icon.assert_called_once()
            hotkey.assert_called_once()

    def test_wake_word(self):
        os.mkdir("wakewords")
        name = "wakewords/hey_nova.onnx"
        with mock.patch.multiple(config, WAKE_WORD=name, EXTRA_WAKE_WORDS=["hey_jarvis"]):
            self.assertEqual(self.start()[1], ["hey_jarvis"])          # the file is gone: still reachable
            open(name, "w").close()
            self.assertEqual(self.start()[1], [name, "hey_jarvis"])
            self.assertEqual(self.start(broken(name)), (KeyboardInterrupt, ["hey_jarvis"]))
            config.EXTRA_WAKE_WORDS = []
            self.assertEqual(self.start()[1], [name])

    def test_wrong_backup_wake_word(self):
        """Only the wrong one is left out: "Hey Nova" and the other backups keep working."""
        os.mkdir("wakewords")
        name = "wakewords/hey_nova.onnx"
        open(name, "w").close()
        for extra, left in ((["hey_jarvs"], []), (["hey_jarvs", "hey_jarvis"], ["hey_jarvis"])):
            with mock.patch.multiple(config, WAKE_WORD=name, EXTRA_WAKE_WORDS=extra), \
                    contextlib.redirect_stdout(io.StringIO()) as log:
                self.assertEqual(self.start(broken("hey_jarvs")), (KeyboardInterrupt, [name] + left))
            self.assertIn("Backup wake word 'hey_jarvs' could not be loaded", log.getvalue())
            self.assertNotIn("using Hey Jarvis", log.getvalue())
            self.assertIn("Say 'Hey Nova" + (" (or Hey Jarvis)'" if left else "'"), log.getvalue())


if __name__ == "__main__":
    unittest.main()
