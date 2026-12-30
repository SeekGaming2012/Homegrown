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
        self.icon = mock.Mock(visible=True, _message_handlers={})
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

    def start(self):
        with mock.patch.object(self.tray.threading, "Thread"):
            self.tray.start()
        self.addCleanup(self.tray.atexit.unregister, self.tray._remove_icon)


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


if __name__ == "__main__":
    unittest.main()
