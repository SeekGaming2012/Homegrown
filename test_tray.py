"""Tests for the tray icon and its menu. Run:  python -m unittest -v test_tray

The icon, the voice and the mode switches are faked. Nothing appears on the screen.
"""
import contextlib
import importlib.util
import io
import os
import sys
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


class TrayTest(unittest.TestCase):
    def setUp(self):
        self.gaming = types.SimpleNamespace(lock=threading.RLock(), on=False, coding=False)
        self.mouth = types.SimpleNamespace(speak=mock.Mock(), set_voice=mock.Mock())
        self.dot = types.SimpleNamespace(set_state=mock.Mock(), start=mock.Mock())
        self.icon = mock.Mock(visible=True, _message_handlers={0x40B: self.show})
        fakes = {"pystray": mock.Mock(Icon=mock.Mock(return_value=self.icon)),
                 "PIL": mock.Mock(), "gaming": self.gaming, "mouth": self.mouth, "taskbar_dot": self.dot,
                 "brain": mock.Mock(), "ears": types.SimpleNamespace(last_language="en"),
                 "language": types.SimpleNamespace(setting=lambda: "auto")}
        spec = importlib.util.spec_from_file_location("real_tray", os.path.join(HERE, "tray.py"))
        self.tray = importlib.util.module_from_spec(spec)
        for patch in (mock.patch.dict(sys.modules, fakes), contextlib.redirect_stdout(io.StringIO())):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)
        spec.loader.exec_module(self.tray)

    def show(self, wparam, button):
        """pystray's own answer to a mouse button on the icon."""

    def start(self):
        with mock.patch.object(self.tray.threading, "Thread"):
            self.tray.start()
        self.addCleanup(self.tray.atexit.unregister, self.tray._remove_icon)


def new_threads(act):
    """Do it, and return the threads it started."""
    before = set(threading.enumerate())
    act()
    return set(threading.enumerate()) - before


class Voice(TrayTest):
    def test_example_waits_until_you_are_done_talking(self):
        self.mouth.available_voices = lambda: {"Amy": "amy.onnx"}
        item = sys.modules["pystray"].MenuItem
        self.tray._voice_items()
        choose = item.call_args.args[1]
        with self.gaming.lock:                        # Nova is listening to you
            threads = new_threads(lambda: choose(self.icon, None))
            for t in threads:
                t.join(0.2)
            self.mouth.set_voice.assert_called_once_with("amy.onnx")
            self.mouth.speak.assert_not_called()
        for t in threads:
            t.join(5)
        self.mouth.speak.assert_called_once_with("This is my new voice.")


class Colour(TrayTest):
    def colour(self):
        return self.dot.set_state.call_args.args[0]

    def test_blue_while_nova_talks(self):             # also for a reminder, when nothing else sets the colour
        self.start()
        self.tray.set_state("thinking")
        with self.mouth.talking():
            self.assertEqual(self.colour(), "talking")
            with self.mouth.talking():
                self.tray.set_state("waiting")
            self.assertEqual(self.colour(), "talking")
        self.assertEqual(self.colour(), "waiting")

    def test_yellow_while_a_mode_switches(self):
        self.start()
        colours = []
        switch = mock.Mock(side_effect=lambda lang: colours.append(self.colour()) or "Gaming mode is on.")
        for error in None, RuntimeError("no model"):
            self.mouth.speak.side_effect = error
            with mock.patch("threading.excepthook"):
                for t in new_threads(lambda: self.tray._switch_mode(switch, False)):
                    t.join(5)
            colours.append(self.colour())
        self.assertEqual(colours, ["thinking", "waiting"] * 2)

    def test_not_blue_for_ever_if_the_voice_fails(self):
        self.start()
        with self.assertRaises(OSError), self.mouth.talking():
            raise OSError("no speaker")
        self.assertEqual(self.colour(), "waiting")


class Quit(TrayTest):
    def test_no_icon_stays_behind(self):
        self.start()
        shown = []
        with mock.patch("os._exit", lambda code: shown.append(self.icon.visible)):
            self.tray._quit(self.icon, None)
        self.assertEqual(shown, [False])              # gone before Nova stops

    def test_quits_even_if_the_icon_is_broken(self):
        type(self.icon).visible = mock.PropertyMock(side_effect=OSError)
        self.start()
        with mock.patch("os._exit") as stop:
            self.tray._quit(self.icon, None)
        stop.assert_called_once_with(0)


class Menu(TrayTest):
    LEFT, RIGHT = 0x0202, 0x0205

    def show(self, wparam, button):
        self.shown.append((button, self.icon.update_menu.call_count))
        self.tray.refresh_menu()                      # something changes by voice while it's open

    def test_new_before_it_opens_and_never_while_it_is_open(self):
        self.shown = []
        self.start()
        click = self.icon._message_handlers[0x40B]
        click(0, self.RIGHT)
        click(0, self.RIGHT)
        self.assertEqual(self.shown, [(self.RIGHT, 1), (self.RIGHT, 2)])
        self.assertEqual(self.icon.update_menu.call_count, 2)
        self.tray.refresh_menu()                      # closed again
        self.assertEqual(self.icon.update_menu.call_count, 3)

    def test_opens_even_if_a_new_one_cannot_be_made(self):
        self.shown = []
        self.start()
        click = self.icon._message_handlers[0x40B]
        self.icon.update_menu.side_effect = OSError
        click(0, self.RIGHT)
        self.icon.update_menu.side_effect = None
        click(0, self.RIGHT)
        self.assertEqual([button for button, _ in self.shown], [self.RIGHT, self.RIGHT])


if __name__ == "__main__":
    unittest.main()
