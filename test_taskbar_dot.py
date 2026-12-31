"""Tests for the dot next to Smooth's bar. Run:  python -m unittest -v test_taskbar_dot

The numbers are from a real PC: a 4K main monitor at 150%, and a Full HD one to its left.
Nothing appears on the screen, and it doesn't matter whether Smooth is running.
"""
import ctypes
import math
import os
import time
import tkinter
import unittest
from unittest import mock

import taskbar_dot

LEFT, MAIN = (-1920, 0, 0, 1080), (0, 0, 3840, 2160)
SHIFT, PANEL = (19, 1), (15, 0.78)       # Smooth's own springs, from its source (crates/motion)


class SmoothSpots(unittest.TestCase):
    def setUp(self):
        self.bars = {11: (-1689, 0, -231, 54), 12: (827, 0, 3014, 81)}      # window -> its place
        self.islands = {11: [(0, 51), (136, 51), (601, 54)],                # window -> (left, reach)
                        12: [(0, 77), (204, 77), (902, 81)]}
        self.trays = {21: "explorer", 22: "smooth"}                         # window -> its program
        self.look = mock.Mock(side_effect=lambda shape, line, height=0: self.islands[shape])
        windows = mock.Mock()
        windows.GetWindowRect.side_effect = self.get_rect
        for name, fake in {
                "user32": windows,
                "_monitors": lambda: [(LEFT, LEFT, False, 1.0), (MAIN, MAIN, True, 1.5)],
                "_windows": lambda cls, title=None: self.bars if cls == "SmoothShell" else self.trays,
                "_process": lambda window: self.trays.get(window, "smooth"),
                "_shape": lambda window: window,
                "_islands": self.look}.items():
            patch = mock.patch.object(taskbar_dot, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def get_rect(self, window, rect):
        r = rect._obj
        r.left, r.top, r.right, r.bottom = self.bars[window]
        return True

    def test_left_of_the_bar_on_every_monitor(self):
        self.assertEqual(taskbar_dot._smooth_spots(), {LEFT: (-1689 - 48, 11, 40, -1689 + 14, SHIFT),
                                                       MAIN: (827 - 72, 17, 60, 827 + 21, SHIFT)})

    def test_bar_at_the_bottom(self):
        self.bars = {12: (485, 1097, 3357, 2160)}
        self.assertEqual(taskbar_dot._smooth_spots(), {MAIN: (485 - 72, 2160 - 77, 60, 485 + 21, SHIFT)})
        self.look.assert_called_once_with(12, 46, 2160 - 1097)

    def test_first_island_is_open_as_a_panel(self):
        self.islands[12] = [(0, 700), (612, 77), (902, 81)]
        # Left of the panel, but not as high as the panel, and with the colours of a normal island.
        self.assertEqual(taskbar_dot._smooth_spots()[MAIN], (827 - 72, 17, 60, 827 + 612 + 21, PANEL))

    def test_windows_taskbar(self):
        self.trays = {21: "explorer"}                 # smooth --try: the tray icons stay with Windows
        self.assertIsNone(taskbar_dot._smooth_spots())
        self.bars = {}                                # not running
        self.assertIsNone(taskbar_dot._smooth_spots())

    def test_no_dot_when_the_bar_is_hidden_or_fills_the_monitor(self):
        self.bars = {11: (-1912, 0, -8, 54)}
        self.assertEqual(taskbar_dot._smooth_spots(), {})
        self.bars = {12: (827, 0, 3014, 81)}
        for hidden in [], [(300, 81)]:                # a fullscreen game; a message while it's hidden
            self.islands[12] = hidden
            self.assertEqual(taskbar_dot._smooth_spots(), {})


class Islands(unittest.TestCase):
    """With a real window (never shown) that has the shape Smooth gives its own."""
    ROW = [(40, 0, 168, 51), (176, 0, 309, 51), (317, 0, 500, 54)]

    def look(self, boxes, *args):
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        POPUP, OR = 0x80000000, 2
        window = user32.CreateWindowExW(0, "STATIC", None, POPUP, 0, 0, 900, 900, None, None, None, None)
        self.addCleanup(user32.DestroyWindow, window)
        shape = gdi32.CreateRectRgn(0, 0, 0, 0)
        for left, top, right, bottom in boxes:
            part = gdi32.CreateRoundRectRgn(left, top, right + 1, bottom + 1, 40, 40)
            gdi32.CombineRgn(shape, shape, part, OR)
            gdi32.DeleteObject(part)
        user32.SetWindowRgn(window, shape, False)     # from here on the shape belongs to Windows
        return taskbar_dot._islands(taskbar_dot._shape(window), 31, *args)

    def test_islands_with_a_wider_panel_below_them(self):
        self.assertEqual(self.look(self.ROW + [(5, 61, 400, 600)]), [(40, 51), (176, 51), (317, 54)])

    def test_bar_at_the_bottom(self):
        row = [(left, 700 - bottom, right, 700) for left, _, right, bottom in self.ROW]
        self.assertEqual(self.look(row + [(5, 100, 400, 639)], 700), [(40, 51), (176, 51), (317, 54)])

    def test_open_panel(self):
        self.assertEqual(self.look([(5, 11, 168, 600)] + self.ROW[1:]), [(5, 600), (176, 51), (317, 54)])

    def test_hidden_bar(self):
        self.assertEqual(self.look([]), [])


class Spring(unittest.TestCase):
    def test_in_step_with_smooth(self):
        for ms in 30, 100, 200, 400:                  # how much of the way is left, by Smooth's formula
            t = 19 * ms / 1000
            place, _ = taskbar_dot._spring(1000, 0, 0, *SHIFT, ms)
            self.assertAlmostEqual(place, 1000 * (1 + t) * math.exp(-t), delta=10)

    def test_a_panel_swings_a_bit_and_then_rests(self):
        path = [taskbar_dot._spring(1000, 0, 0, *PANEL, ms)[0] for ms in range(0, 1000, 5)]
        self.assertAlmostEqual(min(path), -20, delta=3)
        self.assertAlmostEqual(path[-1], 0, delta=1)

    def test_a_new_goal_on_the_way(self):             # goes on from where it is, as fast as it was
        place, speed = taskbar_dot._spring(0, 0, 100 + 50j, *SHIFT, 80)
        after = taskbar_dot._spring(place, speed, 0, *SHIFT, 1)[0]
        self.assertLess(abs(after - place), 1)
        self.assertGreater(after.real, place.real)
        self.assertLess(abs(taskbar_dot._spring(place, speed, 0, *SHIFT, 1000)[0]), 0.01)


class Flight(unittest.TestCase):
    """The whole dot from start to end, only without its windows."""

    def test_it_comes_and_follows_and_leaves(self):
        steps = [{MAIN: (755, 17, 60, 848, SHIFT)}, {MAIN: (655, 17, 60, 748, SHIFT)}, {}]
        path = []                                     # everywhere the bubble was drawn, None = nowhere
        end = time.perf_counter() + 10

        def smooth():                                 # the bar does the next step when the bubble is there
            if path and steps[0] and path[-1] == steps[0][MAIN][:2]:
                steps.pop(0)
            if path and path[-1] is None or time.perf_counter() > end:
                tkinter._default_root.quit()
            return steps[0]

        def show(window, pixels, width, x, y, monitor):
            room = (width - 60) // 2                  # for the shadow
            path.append((x + room, y + room) if width > 1 else None)

        with mock.patch("tkinter.Toplevel"), mock.patch.multiple(
                taskbar_dot, _smooth_spots=smooth, _show=show, _windows=lambda *_: [], _pace=lambda: 1,
                _screen_colour=lambda x, y: (20, 15, 15)):
            taskbar_dot._run()
        tkinter._default_root.destroy()

        self.assertIsNone(path[-1])
        first, last = path[0], path[-2]
        came, left = path.index((755, 17)), path.index((655, 17))
        for x, y in first, last:                      # over the top edge of the screen
            self.assertLess(y + 60, 0)
        shift = [x for x, y in path[came:left + 1] if y == 17]
        self.assertEqual(len(shift), left + 1 - came)             # straight on
        self.assertEqual(shift, sorted(shift, reverse=True))      # and never back
        self.assertGreater(len(set(shift)), 5)                    # and not in one jump


class Fullscreen(unittest.TestCase):
    """With real windows, on a made-up monitor far away from the real ones. They're only there for a moment."""
    SCREEN = (20000, 0, 21920, 1080)
    TOPMOST, POPUP, VISIBLE = 0x8, 0x80000000, 0x10000000

    def full(self, left, top, right, bottom, style=0):
        """Does the dot hide for a window with this place and extended style?"""
        user32 = ctypes.windll.user32
        window = user32.CreateWindowExW(self.TOPMOST | 0x8000000 | style, "STATIC", None, self.POPUP | self.VISIBLE,
                                        left, top, right - left, bottom - top, None, None, None, None)
        self.addCleanup(user32.DestroyWindow, window)
        self.assertEqual(taskbar_dot._rect(window), (left, top, right, bottom))
        with mock.patch("os.getpid", return_value=0):           # as if it's from another program
            return taskbar_dot._fullscreen_on(self.SCREEN)

    def test_a_game(self):
        self.assertTrue(self.full(*self.SCREEN))

    def test_a_game_with_a_border_outside_the_screen(self):
        self.assertTrue(self.full(19992, -31, 21928, 1088))
        self.assertTrue(self.full(20000, 0, 21920, 1081))

    def test_a_normal_window(self):
        self.assertFalse(self.full(20000, 0, 21920, 1032))
        self.assertFalse(self.full(19992, -8, 21928, 1040))      # maximised: a bit bigger than its place

    def test_a_window_over_all_monitors(self):        # like the desktop itself
        self.assertFalse(self.full(18080, 0, 21920, 1080))

    def test_an_overlay_you_see_through(self):        # NVIDIA's is always there
        LAYERED, CLICK_THROUGH = 0x80000, 0x20
        self.assertFalse(self.full(*self.SCREEN, LAYERED | CLICK_THROUGH))


class OnTheTaskbar(unittest.TestCase):
    """The real dot and its real windows, on a made-up monitor with a taskbar of 48 pixels."""
    SCREEN = (0, 0, 800, 600)

    def run_dot(self, *steps):
        """Do each step a moment after the one before, with the dot's (window for clicks, picture)."""
        user32, steps, results = ctypes.windll.user32, list(steps), []

        def windows():
            found = {}

            def visit(window, _):
                name = ctypes.create_unicode_buffer(32)
                user32.GetClassNameW(window, name, 32)
                if user32.IsWindowVisible(window) and taskbar_dot._process(window) == os.getpid():
                    found.setdefault(name.value, window)      # from the top down
                return True

            user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(visit), 0)
            return found["TkTopLevel"], found["Static"]

        def spots():                                  # the dot asks this once a second
            root = tkinter._default_root
            root.after(500, lambda: results.append(steps.pop(0)(*windows())) if steps else root.quit())
            return {self.SCREEN: (600, 560, 32, None, None)}

        with mock.patch.multiple(taskbar_dot, _smooth_spots=lambda: None, _spots=spots,
                                 _windows=lambda *_: []):
            taskbar_dot._run()
        tkinter._default_root.destroy()
        return results

    def test_a_click_does_not_take_the_focus_from_a_game(self):
        NOACTIVATE = 0x8000000
        styles = self.run_dot(lambda clicks, picture: ctypes.windll.user32.GetWindowLongW(clicks, -20))
        self.assertTrue(styles[0] & NOACTIVATE)

    def test_goes_back_if_windows_moves_it(self):     # like when the monitor was off for a moment
        NO_SIZE, NO_ORDER, NO_FOCUS = 1, 4, 16

        def move(clicks, picture):
            ctypes.windll.user32.SetWindowPos(picture, None, 100, 100, 0, 0, NO_SIZE | NO_ORDER | NO_FOCUS)
            return taskbar_dot._rect(picture)

        places = self.run_dot(move, lambda clicks, picture: taskbar_dot._rect(picture))
        self.assertEqual(places, [(100, 100, 132, 132), (600, 560, 632, 592)])


class Picture(unittest.TestCase):
    def pixel(self, picture, x, y):                   # from the middle, as (red, green, blue, alpha)
        pixels, width = picture
        at = 4 * ((width // 2 + y) * width + width // 2 + x)
        blue, green, red, alpha = pixels[at:at + 4]
        return red, green, blue, alpha

    def test_nothing_of_it_on_the_next_monitor(self):
        LAYERED, POPUP = 0x80000, 0x80000000
        window = ctypes.windll.user32.CreateWindowExW(LAYERED, "STATIC", None, POPUP, 0, 0, 0, 0,
                                                      None, None, None, None)
        self.addCleanup(ctypes.windll.user32.DestroyWindow, window)
        for at, place in {(500, 500): (500, 500, 600, 600), (500, -40): (500, 0, 600, 60),
                          (-30, 2100): (0, 2100, 70, 2160)}.items():
            taskbar_dot._show(window, bytes(4 * 100 * 100), 100, *at, MAIN)
            self.assertEqual(taskbar_dot._rect(window), place)

    def test_only_the_dot(self):
        picture = taskbar_dot._picture((40, 200, 90), 32)
        self.assertEqual(self.pixel(picture, 0, 0), (40, 200, 90, 255))
        self.assertEqual(self.pixel(picture, 10, 0), (0, 0, 0, 0))          # the taskbar shows through

    def test_dot_in_a_bubble(self):
        picture = taskbar_dot._picture((40, 200, 90), 40, ((24, 18, 18), (18, 12, 12)))
        self.assertEqual(self.pixel(picture, 0, 0), (40, 200, 90, 255))
        self.assertEqual(self.pixel(picture, 12, 0), (21, 15, 15, 255))     # glass, halfway the gradient
        red, green, blue, shadow = self.pixel(picture, 0, 24)
        self.assertEqual((red, green, blue), (0, 0, 0))
        self.assertTrue(100 < shadow < 255)
        self.assertEqual(self.pixel(picture, -56, -56), (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
