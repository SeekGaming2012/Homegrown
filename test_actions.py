"""Tests for what Nova does on your PC: closing games, opening apps, timers, reminders and notes.
Run:  python -m unittest -v test_actions

Uses the same fakes as test_nova.py. No program is really opened or closed.
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import requests

import test_nova


def setUpModule():
    global actions, brain, gaming, mouth
    test_nova.setUpModule()
    import actions, brain, gaming, mouth  # noqa: E401


class FakeWindows:
    """The programs that are running, for tasklist and taskkill, and the apps in the Start menu."""

    def __init__(self):
        self.running = set()
        self.stubborn = set()       # stay open when they are asked to close
        self.unkillable = set()     # stay open even when they are forced
        self.start_menu = []
        self.closed = []            # (program, was it forced?, seconds since the start)
        self.seconds = 0.0
        self.numbers = []

    def sleep(self, seconds):
        self.seconds += seconds

    def number(self, program):
        """The process number of a program."""
        if program.lower() not in self.numbers:
            self.numbers.append(program.lower())
        return 1000 + self.numbers.index(program.lower())

    def run(self, command, **options):
        out = ""
        if command[0] == "tasklist":
            out = "".join(f'"{exe}","{self.number(exe)}","Console","1","1,000 K"\n' for exe in sorted(self.running))
        elif command[0] == "taskkill":
            which, force = command[-1].lower(), "/F" in command
            exe = self.numbers[int(which) - 1000] if "/PID" in command else which      # by its name or its number
            self.closed.append((exe, force, self.seconds))
            if exe not in self.unkillable and (force or exe not in self.stubborn):
                self.running = {name for name in self.running if name.lower() != exe}
        elif command[0] == "powershell":
            if isinstance(self.start_menu, Exception):
                raise self.start_menu
            out = self.start_menu if isinstance(self.start_menu, str) else json.dumps(self.start_menu)
        return mock.Mock(stdout=out)


class ActionTest(unittest.TestCase):
    def setUp(self):
        self.windows = FakeWindows()
        log = contextlib.redirect_stdout(io.StringIO())
        log.__enter__()
        self.addCleanup(log.__exit__, None, None, None)
        for patch in (mock.patch("subprocess.run", self.windows.run),
                      mock.patch.dict(actions._installed_apps, clear=True),
                      mock.patch.dict(actions._folder_cache, clear=True),
                      mock.patch.dict(actions._exe_cache, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.start = self.patch("subprocess.Popen")
        self.startfile = self.patch("os.startfile", create=True)

    def patch(self, *args, **kwargs):
        patch = mock.patch(*args, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()


class Games(ActionTest):
    """Steam with Phasmophobia in its own folder, and FC 27 on another disk."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.steam, self.disk = os.path.join(folder.name, "Steam"), os.path.join(folder.name, "Games")
        self.install(self.steam, 739630, "Phasmophobia", "Phasmophobia.exe", "UnityCrashHandler64.exe")
        self.fc_27 = self.install(self.disk, 4080220, "FC 27", "FC27.exe", "FC27_Trial.exe",
                                  "EAAntiCheat.GameServiceLauncher.exe",
                                  os.path.join("__Installer", "redist", "setup.exe"))
        paths = [path.replace("\\", "\\\\") for path in (self.steam, self.disk)]      # like Steam writes them
        self.write(os.path.join(self.steam, "steamapps", "libraryfolders.vdf"),
                   '"libraryfolders"\n{\n' + "".join(
                       f'\t"{i}"\n\t{{\n\t\t"path"\t\t"{path}"\n\t}}\n' for i, path in enumerate(paths)) + "}\n")
        self.patch("winreg.OpenKey", mock.MagicMock())
        self.patch("winreg.QueryValueEx", return_value=(self.steam, 1))
        self.patch("time.sleep", self.windows.sleep)

    def write(self, path, text=""):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def install(self, library, app_id, name, *programs):
        apps = os.path.join(library, "steamapps")
        self.write(os.path.join(apps, f"appmanifest_{app_id}.acf"),
                   f'"AppState"\n{{\n\t"appid"\t\t"{app_id}"\n\t"installdir"\t\t"{name}"\n}}\n')
        for program in programs:
            self.write(os.path.join(apps, "common", name, program))
        return os.path.join(apps, "common", name)

    def test_only_that_game_is_closed(self):
        others = {"Phasmophobia.exe", "Discord.exe", "setup.exe", "EAAntiCheat.GameServiceLauncher.exe"}
        self.windows.running = {"FC27.exe"} | others
        self.assertEqual(actions.run("close_game_fc_27"), "Game closed.")
        self.assertEqual(self.windows.running, others)
        self.assertEqual([(exe, force) for exe, force, _ in self.windows.closed], [("fc27.exe", False)])

    def test_time_to_save_before_it_is_forced(self):
        self.windows.running = {"FC27.exe", "FC27_Trial.exe", "Discord.exe"}
        self.windows.stubborn = {"fc27.exe"}
        self.assertEqual(actions.run("close_game_fc_27"), "Game closed.")
        self.assertEqual(self.windows.running, {"Discord.exe"})
        asked = {exe for exe, force, _ in self.windows.closed if not force}
        forced = [(exe, seconds) for exe, force, seconds in self.windows.closed if force]
        self.assertEqual(asked, {"fc27.exe", "fc27_trial.exe"})
        self.assertEqual([exe for exe, _ in forced], ["fc27.exe"])       # the other one was closed already
        self.assertGreaterEqual(forced[0][1], 5)

    def test_game_that_stays_open(self):
        self.windows.running, self.windows.unkillable = {"FC27.exe"}, {"fc27.exe"}
        self.assertEqual(actions.run("close_game_fc_27"), "I couldn't close the game.")

    def test_nothing_is_closed_without_the_game(self):
        self.windows.running = {"Phasmophobia.exe", "Discord.exe"}
        self.assertEqual(actions.run("close_game_fc_27"), "That game isn't running.")
        os.remove(os.path.join(self.disk, "steamapps", "appmanifest_4080220.acf"))       # uninstalled
        self.assertEqual(actions.run("close_game_fc_27"), "I couldn't find where that game is installed.")
        with mock.patch("winreg.OpenKey", side_effect=FileNotFoundError):                # no Steam at all
            self.assertEqual(actions.run("close_game_phasmophobia"), "I couldn't find where that game is installed.")
        self.assertEqual(self.windows.closed, [])

    def test_which_game_is_running(self):
        for running, game in ((set(), None), ({"Discord.exe"}, None), ({"UnityCrashHandler64.exe"}, None),
                              ({"Discord.exe", "FC27.exe"}, "fc_27"), ({"Phasmophobia.exe"}, "phasmophobia")):
            with self.subTest(running=running):
                self.windows.running = running
                self.assertEqual(actions.running_game(), game)

    def test_every_game_is_only_closed_after_a_yes(self):
        self.addCleanup(setattr, brain, "pending_action", None)
        closing = [name for name in actions.ACTIONS if "close" in name]
        self.assertEqual(len(closing), len(actions.GAMES))
        self.windows.running = {"FC27.exe", "Phasmophobia.exe"}
        for name in closing:
            with self.subTest(name=name):
                brain.pending_action = None
                self.assertIn("Are you sure", brain._handle(json.dumps({"action": name})))
                self.assertEqual(brain.pending_action, name)
        self.assertEqual(self.windows.closed, [])

    def test_every_game_starts_with_its_own_number(self):
        for game, app_id in actions.GAMES.items():
            actions.run(f"open_game_{game}")
            self.startfile.assert_called_with(f"steam://rungameid/{app_id}")


class Apps(ActionTest):
    def opened(self):
        """The AppID of what was started, or None."""
        if not self.start.called:
            return None
        program, app = self.start.call_args.args[0]
        self.assertEqual(program, "explorer.exe")
        self.start.reset_mock()
        return app.removeprefix("shell:AppsFolder\\")

    def test_the_uninstaller_is_never_started(self):
        self.windows.start_menu = [{"Name": "Uninstall Discord", "AppID": "remove"},
                                   {"Name": "Discord", "AppID": "chat"},
                                   {"Name": "Blender Uninstaller", "AppID": "remove too"}]
        self.assertEqual(actions.open_app("Discord"), "Opening Discord.")
        self.assertEqual(self.opened(), "chat")
        for name in ("Uninstall Discord", "Uninstall", "Blender"):
            with self.subTest(name=name):
                self.assertEqual(actions.open_app(name), f"I couldn't find an app called {name}.")
                self.assertIsNone(self.opened())

    def test_the_name_that_fits_best(self):
        self.windows.start_menu = [{"Name": name, "AppID": name} for name in (
            "Visual Studio Code", "Visual Studio Installer", "Claude", "Word", "WordPad", "Microsoft Excel")]
        for said, app in (("vs code", "Visual Studio Code"), ("Cloud", "Claude"), ("word", "Word"),
                          ("wordp", "WordPad"), ("visual studio", "Visual Studio Code"),
                          ("excel", "Microsoft Excel"), ("Claude app", "Claude")):
            with self.subTest(said=said):
                actions.open_app(said)
                self.assertEqual(self.opened(), app)

    def test_only_one_app_in_the_start_menu(self):
        self.windows.start_menu = {"Name": "Discord", "AppID": "chat"}       # then PowerShell writes no list
        self.assertEqual(actions.open_app("Discord"), "Opening Discord.")
        self.assertEqual(self.opened(), "chat")

    def test_start_menu_that_cannot_be_read(self):
        for answer in ("", "not JSON", OSError("no PowerShell"), subprocess.TimeoutExpired("powershell", 30)):
            with self.subTest(answer=answer):
                self.windows.start_menu = answer
                self.assertEqual(actions.open_app("Discord"), "I couldn't find an app called Discord.")
                self.assertIsNone(self.opened())

    def test_nothing_happens_without_a_name(self):
        self.windows.start_menu = [{"Name": "Discord", "AppID": "chat"}]
        for name in (None, "", "  "):
            for action in ("open_app", "play_song", "play_youtube"):
                with self.subTest(action=action, name=name):
                    self.assertTrue(actions.run(action, query=name).endswith("?"))
        self.assertIsNone(self.opened())
        self.startfile.assert_not_called()

    def test_only_actions_from_the_list(self):
        """The model can write any name. Only the ones in ACTIONS may do something."""
        for name in ("shutdown", "delete_file", "os.remove", "_ring", "run", "", None):
            with self.subTest(name=name):
                self.assertIsNone(actions.run(name, minutes=1, query="all", data={"text": "x"}))
                self.assertEqual(brain._handle(json.dumps({"action": name})), "Sorry, I can't do that one.")
        self.assertIsNone(self.opened())
        self.startfile.assert_not_called()

    def test_youtube(self):
        page = mock.Mock(text='{"videoId":"abcdefghij1"},{"videoId":"abcdefghij2"}')
        with mock.patch.object(requests, "get", return_value=page) as get:
            actions.play_youtube("Queen & Bowie")
            self.assertIn("Queen%20%26%20Bowie", get.call_args.args[0])
            self.startfile.assert_called_once_with("https://www.youtube.com/watch?v=abcdefghij1")
            for get.side_effect, get.return_value in ((requests.ConnectionError("offline"), None),
                                                      (None, mock.Mock(text="no videos"))):
                actions.play_youtube("Queen & Bowie")            # then you choose one yourself
                self.startfile.assert_called_with(
                    "https://www.youtube.com/results?search_query=Queen%20%26%20Bowie")


class StopLoop(BaseException):
    pass


class Alarms(ActionTest):
    """Timers and reminders, with a clock that the test moves. Nova's own loop runs in another thread. It waits
    for gaming.lock before it rings something, and the test holds that, so only the test's loop rings."""

    def setUp(self):
        gaming.lock.acquire()
        self.addCleanup(gaming.lock.release)
        super().setUp()
        self.clean_up()
        self.addCleanup(self.clean_up)
        self.now, self.rang = 1.8e9, []
        test = self

        class Clock(actions.datetime.datetime):
            @classmethod
            def now(cls):
                return cls.fromtimestamp(test.clock())

        for patch in (mock.patch.object(actions, "time", mock.Mock(time=self.clock, sleep=lambda s: None)),
                      mock.patch.object(actions.datetime, "datetime", Clock),
                      mock.patch.object(actions.sounds, "beep", side_effect=lambda *tones: self.rang.append("beep")),
                      mock.patch.object(mouth, "speak", side_effect=lambda text, lang: self.rang.append(text))):
            patch.start()
            self.addCleanup(patch.stop)

    def clock(self):
        self.now += 0.00001         # it never stands still, so two alarms never have the same id
        return self.now

    def clean_up(self):
        actions._alarms.clear()
        for f in os.listdir():
            if f.startswith("alarms."):
                os.remove(f)

    def after(self, minutes):
        """What you hear when the clock is this much further and Nova looks at it twice."""
        self.now += minutes * 60
        self.rang.clear()
        ticks = mock.Mock(**{"wait.side_effect": [None, None, StopLoop]})
        with mock.patch.object(actions, "threading", mock.Mock(Event=lambda: ticks)), self.assertRaises(StopLoop):
            actions._alarm_loop()
        return self.rang

    def restart(self, minutes_closed=0):
        actions._alarms.clear()
        actions._alarms_loaded = False
        self.now += minutes_closed * 60
        actions.load_saved_alarms()

    def saved(self):
        return actions._load_list("alarms.json")

    def remind(self, text, minutes):
        self.assertIn("I'll remind you", actions.run("set_reminder", data={"text": text, "minutes": minutes}))

    def test_a_timer_rings_once_and_on_time(self):
        self.assertEqual(actions.run("set_timer", minutes=10), "Timer set for 10 minutes.")
        self.assertEqual(self.after(9.9), [])
        self.assertIn("beep", self.after(0.2))
        self.assertEqual(self.after(30), [])
        self.assertEqual(self.saved(), [])

    @contextlib.contextmanager
    def locked_file(self):
        """alarms.json is there, but another program has it open."""
        def locked(path, *args, **kwargs):
            if path == "alarms.json":
                raise PermissionError(13, "Permission denied", path)
            return open(path, *args, **kwargs)
        with mock.patch.object(actions, "open", locked, create=True):
            yield

    def test_the_file_was_locked_while_nova_started(self):
        self.remind("take the pills", 20)
        with self.locked_file():
            with self.assertRaises(OSError):
                self.restart()
            self.assertEqual(self.after(1), [])             # still locked: Nova keeps trying
        self.assertEqual(self.after(1), [])
        self.assertEqual([a["text"] for a in actions.find_alarms({})], ["take the pills"])
        self.assertEqual(self.after(18.1), ["beep", "Reminder: take the pills"])
        self.assertEqual(self.after(30), [])
        self.assertEqual(self.saved(), [])

    def test_a_timer_set_before_the_saved_ones_were_loaded_rings_once(self):
        self.remind("take the pills", 20)
        with self.locked_file(), self.assertRaises(OSError):
            self.restart()
        self.remind("call mom", 30)
        self.assertEqual(self.after(1), [])
        self.assertEqual([a["text"] for a in actions.find_alarms({})], ["take the pills", "call mom"])
        self.assertCountEqual(self.after(29.1), ["beep", "Missed reminder: take the pills", "beep", "Reminder: call mom"])
        self.assertEqual(self.saved(), [])

    def test_saved_ones_ring_when_the_file_can_only_be_read(self):
        self.remind("take the pills", 20)
        with mock.patch.object(actions, "_save_list", side_effect=PermissionError), self.assertRaises(OSError):
            self.restart()
        self.assertEqual(self.after(20.1), ["beep", "Reminder: take the pills"])

    def test_the_pc_was_asleep(self):
        actions.run("set_timer", minutes=10)
        self.remind("take the pills", 20)
        self.remind("call mom", 600)
        rang = self.after(180)
        self.assertIn("beep", rang)
        self.assertEqual([text for text in rang if text != "beep"], ["Missed reminder: take the pills"])
        self.assertEqual([a["text"] for a in self.saved()], ["call mom"])

    def test_a_missed_reminder_is_still_missed_when_the_headphones_were_not_ready(self):
        self.remind("take the pills", 20)
        with mock.patch.object(actions.sounds, "beep", side_effect=OSError("no speaker")):
            self.after(180)                                  # right after the PC woke up
        self.assertEqual(self.after(2), ["beep", "Missed reminder: take the pills"])

    def test_a_bit_late_is_not_missed(self):
        """You were still talking to Nova."""
        self.remind("take the pills", 20)
        self.assertEqual(self.after(22), ["beep", "Reminder: take the pills"])

    def test_restart_does_not_change_when_it_rings(self):
        actions.run("set_timer", minutes=10)
        self.remind("take the pills", 30)
        self.now += 4 * 60
        self.restart()
        self.restart(minutes_closed=1)
        self.assertEqual(self.after(4.9), [])
        self.assertIn("beep", self.after(0.2))
        self.assertEqual(self.after(19.8), [])
        self.assertEqual(self.after(0.2), ["beep", "Reminder: take the pills"])         # once, not twice
        self.restart()
        self.assertEqual(self.after(600), [])

    def test_missed_while_nova_was_closed(self):
        self.remind("take the pills", 30)
        self.restart(minutes_closed=60)
        self.assertEqual(self.after(1), ["beep", "Missed reminder: take the pills"])
        self.restart()
        self.assertEqual(self.after(1), [])                  # you heard it already

    def test_missed_while_nova_was_closed_for_days(self):
        self.remind("take the pills", 30)
        self.remind("call mom", 60)
        actions.run("set_timer", minutes=10)
        self.restart(minutes_closed=5 * 24 * 60)
        self.restart(minutes_closed=1)                       # closed again before Nova could say them
        self.assertEqual(self.after(1), ["beep", "Missed reminder: take the pills", "beep", "Missed reminder: call mom"])
        self.assertEqual(self.saved(), [])

    def test_another_program_has_the_file_open_for_a_moment(self):
        """Like a virus scanner. Or a reminder you heard stays in the file, and rings again after a restart."""
        self.remind("take the pills", 20)
        replace, busy = os.replace, [PermissionError("in use")] * 3

        def try_to_replace(*names):
            if busy:
                raise busy.pop()
            replace(*names)

        with mock.patch.object(os, "replace", try_to_replace):
            self.assertEqual(self.after(20.1), ["beep", "Reminder: take the pills"])
        self.assertEqual(self.saved(), [])
        with mock.patch.object(os, "replace", side_effect=PermissionError("no access")), \
                self.assertRaises(PermissionError):         # not for a moment, but for good
            actions.add_note("buy milk")

    def test_a_timer_that_could_not_beep_rings_later(self):
        """For example because the headphones just disconnected."""
        actions.run("set_timer", minutes=10)
        with mock.patch.object(actions.sounds, "beep", side_effect=OSError("no speaker")) as beep:
            self.after(11)
            beep.assert_called()
        self.assertEqual(len(self.saved()), 1)
        self.assertIn("beep", self.after(2))
        self.assertEqual(self.saved(), [])

    def test_one_with_a_problem_does_not_stop_the_others(self):
        self.remind("first", 1)
        self.remind("second", 2)
        real = actions._ring

        def ring(alarm):
            if alarm["text"] == "first":
                raise PermissionError("alarms.json is locked")
            real(alarm)

        with mock.patch.object(actions, "_ring", ring):
            self.assertIn("Reminder: second", self.after(3))
        self.assertIn("Reminder: first", self.after(0))      # and the first one isn't lost

    def test_no_alarm_without_a_good_time(self):
        for minutes in (None, "", "soon", 0, -5, 601, float("inf"), float("nan")):
            with self.subTest(minutes=minutes):
                self.assertNotIn("Timer set", actions.run("set_timer", minutes=minutes))
        for data in (None, {}, {"text": "pills"}, {"text": "pills", "minutes": -5}):
            with self.subTest(data=data):
                self.assertEqual(actions.run("set_reminder", data=data), "When should I remind you?")
        self.assertEqual((self.saved(), actions._alarms), ([], []))
        self.assertIn("Timer set", actions.run("set_timer", minutes="600"))     # the model may write text
        self.assertAlmostEqual(self.saved()[0]["due"], self.now + 600 * 60, delta=1)

    def test_not_saved_means_not_set(self):
        """Nova says that something went wrong, so it must not ring anyway."""
        with mock.patch.object(actions, "_save_list", side_effect=OSError("disk full")), self.assertRaises(OSError):
            actions.run("set_timer", minutes=10)
        self.assertEqual(self.after(11), [])


class Notes(ActionTest):
    def setUp(self):
        super().setUp()
        self.clean_up()
        self.addCleanup(self.clean_up)

    def clean_up(self):
        for f in os.listdir():
            if f.startswith("notes."):
                os.remove(f)

    def test_written_down_and_read_back(self):
        self.assertEqual(actions.run("read_notes"), "You have no notes.")
        actions.run("add_note", data={"text": "cumpără pâine și lapte."})
        self.assertEqual(actions.run("read_notes"), "You have one note: cumpără pâine și lapte.")
        actions.run("add_note", query="appeler le café")                 # the model sometimes puts it there
        self.assertEqual(actions.run("read_notes"),
                         "You have 2 notes. 1: cumpără pâine și lapte. 2: appeler le café.")
        for empty in ({}, {"text": " . "}, {"text": None}):
            self.assertEqual(actions.run("add_note", data=empty), "What should I write down?")
        self.assertEqual(len(actions._load_notes()), 2)

    def test_file_with_something_else_in_it_is_kept(self):
        with open("notes.json", "w", encoding="utf-8") as f:
            f.write('{"milk": true}')
        actions.run("add_note", data={"text": "eggs"})
        self.assertEqual(actions._load_notes(), ["eggs"])
        with open("notes.json.bad", encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"milk": true}')

    def test_no_copy_means_not_deleted(self):
        actions.run("add_note", data={"text": "milk"})
        with mock.patch("os.replace", side_effect=PermissionError("in use")), self.assertRaises(PermissionError):
            actions.run("delete_notes", query="all")
        self.assertEqual(actions._load_notes(), ["milk"])


if __name__ == "__main__":
    unittest.main()
