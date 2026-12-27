"""Tests for the dot next to Smooth's bar. Run:  python -m unittest -v test_taskbar_dot

The numbers are from a real PC: a 4K main monitor at 150%, and a Full HD one to its left.
Nothing appears on the screen, and it doesn't matter whether Smooth is running.
"""
import ctypes
import unittest
from unittest import mock

import taskbar_dot

LEFT, MAIN = (-1920, 0, 0, 1080), (0, 0, 3840, 2160)


class SmoothSpots(unittest.TestCase):
    def setUp(self):
        self.bars = {11: (-1689, 0, -231, 54), 12: (827, 0, 3014, 81)}      # window -> its place
        self.islands = {11: [(0, 51), (136, 51), (601, 54)],                # window -> (left, reach)
                        12: [(0, 77), (204, 77), (902, 81)]}
        self.trays = {21: "explorer", 22: "smooth"}                         # window -> its program
        self.look = mock.Mock(side_effect=lambda bar, line, height=0: self.islands[bar])
        windows = mock.Mock()
        windows.GetWindowRect.side_effect = self.get_rect
        for name, fake in {
                "user32": windows,
                "_monitors": lambda: [(LEFT, LEFT, False, 1.0), (MAIN, MAIN, True, 1.5)],
                "_windows": lambda cls, title=None: self.bars if cls == "SmoothShell" else self.trays,
                "_process": lambda window: self.trays.get(window, "smooth"),
                "_islands": self.look}.items():
            patch = mock.patch.object(taskbar_dot, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def get_rect(self, window, rect):
        r = rect._obj
        r.left, r.top, r.right, r.bottom = self.bars[window]
        return True

    def test_left_of_the_bar_on_every_monitor(self):
        self.assertEqual(taskbar_dot._smooth_spots(), {LEFT: (-1689 - 48, 11, 40, -1689 + 14),
                                                       MAIN: (827 - 72, 17, 60, 827 + 21)})

    def test_bar_at_the_bottom(self):
        self.bars = {12: (485, 1097, 3357, 2160)}
        self.assertEqual(taskbar_dot._smooth_spots(), {MAIN: (485 - 72, 2160 - 77, 60, 485 + 21)})
        self.look.assert_called_once_with(12, 46, 2160 - 1097)

    def test_first_island_is_open_as_a_panel(self):
        self.islands[12] = [(0, 700), (612, 77), (902, 81)]
        # Left of the panel, but not as high as the panel, and with the colours of a normal island.
        self.assertEqual(taskbar_dot._smooth_spots()[MAIN], (827 - 72, 17, 60, 827 + 612 + 21))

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
        return taskbar_dot._islands(window, 31, *args)

    def test_islands_with_a_wider_panel_below_them(self):
        self.assertEqual(self.look(self.ROW + [(5, 61, 400, 600)]), [(40, 51), (176, 51), (317, 54)])

    def test_bar_at_the_bottom(self):
        row = [(left, 700 - bottom, right, 700) for left, _, right, bottom in self.ROW]
        self.assertEqual(self.look(row + [(5, 100, 400, 639)], 700), [(40, 51), (176, 51), (317, 54)])

    def test_open_panel(self):
        self.assertEqual(self.look([(5, 11, 168, 600)] + self.ROW[1:]), [(5, 600), (176, 51), (317, 54)])

    def test_hidden_bar(self):
        self.assertEqual(self.look([]), [])


class Picture(unittest.TestCase):
    def pixel(self, picture, x, y):                   # from the middle, as (red, green, blue, alpha)
        pixels, width = picture
        at = 4 * ((width // 2 + y) * width + width // 2 + x)
        blue, green, red, alpha = pixels[at:at + 4]
        return red, green, blue, alpha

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
