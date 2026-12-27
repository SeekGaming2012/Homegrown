"""Nova's coloured dot on taskbars that don't show its tray icon.

Windows only shows tray icons on the main monitor. So, like Bluebatt does, Nova
draws its own small see-through window on top of each second taskbar, left of
the clock. Same colours as the tray icon. Left-click = talk (like F9),
right-click = the same menu as the tray icon.

Smooth (github.com/fursonek/smooth) replaces the taskbar and keeps tray icons inside its
quick settings. While it runs, the dot sits left of Smooth's bar on every monitor, in a
bubble that looks like Smooth's own islands. Nova keeps checking which of the two is there,
so Smooth can be started and closed at any time.

Turn it off with SECOND_TASKBAR_DOT = False in config.py.
"""
import ctypes
import functools
import os
import struct
import threading
from ctypes import wintypes

import numpy as np

import config

SLOT = 32                 # like a tray icon at 100% scale: 32 px slot
DOT = 16                  # the dot itself
CLOCK_WIDTH = 108         # room for the clock at the right end of a second taskbar
SECONDS_WIDTH = 24        # extra room when the clock shows seconds
ISLAND = 40               # how high Smooth's islands are...
ISLAND_EDGE = 11          # ...and how far from the edge of the screen

COLOURS = {"waiting": (150, 150, 150), "listening": (40, 200, 90),
           "thinking": (240, 190, 30), "talking": (60, 140, 240)}

_state = "waiting"
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


def set_state(state):
    global _state
    if state in COLOURS:
        _state = state


# ---------- The picture ----------
@functools.lru_cache(maxsize=16)
def _picture(rgb, size, glass=None):
    """(pixels, width) of the dot, with soft edges. With glass (the colours at the top and bottom)
    it sits in a bubble of this size, made like Smooth's islands: gradient, thin rim, shadow."""
    unit = size / (ISLAND if glass else SLOT)
    room = round(36 * unit) if glass else 0                  # for the shadow
    width = size + 2 * room
    y, x = np.mgrid[:width, :width] + 0.5 - width / 2        # how far each pixel is from the middle
    picture = np.zeros((width, width, 4))
    white = 255, 255, 255, 255

    def disc(radius):
        return np.clip(radius - np.hypot(x, y) + 0.5, 0, 1)

    def paint(colour, alpha):                                # on top of what is there already
        nonlocal picture
        picture = picture + (colour - picture) * alpha[..., None]

    if glass:
        top, bottom = (np.array([*colour, 255]) for colour in glass)
        dark = sum(glass[0]) < 384
        # The shadow is measured from Smooth's islands: a bit bigger than they are, and lower.
        away = (np.hypot(abs(x) + 2 * unit, 1.04 * (y - 7 * unit)) - 22 * unit) / (34 * unit)
        shadow = (0.62 * (1 - np.clip(away + 0.12, 0, 1)) ** 3
                  + 0.30 * (1 - np.clip(away / 0.22, 0, 1)) ** 2)
        down = np.clip(y / size + 0.5, 0, 1)                 # 0 at the top of the bubble, 1 at the bottom
        rim = disc(size / 2) - disc(size / 2 - 1)
        paint((0, 0, 0, 255), shadow * (1 if dark else 0.55))
        paint(top + (bottom - top) * down[..., None], disc(size / 2))
        paint(white, rim * (1 - 0.7 * down) * (0.16 if dark else 0.7))
    paint(white, disc(0.41 * DOT * unit))
    paint((*rgb, 255), disc(0.345 * DOT * unit))
    return picture[..., [2, 1, 0, 3]].round().astype(np.uint8).tobytes(), width


class _BLEND(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ubyte) for name in ("operation", "flags", "alpha", "format")]


def _show(window, pixels, width, x, y):
    """Make this picture the whole window. Tk can't do that: it only knows one see-through colour."""
    PER_PIXEL = 2
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateBitmap(width, width, 1, 32, pixels)
    gdi32.SelectObject(dc, bitmap)
    user32.UpdateLayeredWindow(
        window, screen, ctypes.byref(wintypes.POINT(x, y)), ctypes.byref(wintypes.SIZE(width, width)),
        dc, ctypes.byref(wintypes.POINT()), 0, ctypes.byref(_BLEND(0, 0, 255, 1)), PER_PIXEL)
    gdi32.DeleteDC(dc)
    gdi32.DeleteObject(bitmap)
    user32.ReleaseDC(None, screen)


# ---------- Monitors and taskbars ----------
class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _monitors():
    """[(monitor rect, work area rect, is_main, scale)], rects as (left, top, right, bottom).
    Scale 1.5 = this monitor is set to 150%."""
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def visit(hmon, hdc, rect, data):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            m, w, dpi = info.rcMonitor, info.rcWork, wintypes.UINT(96)
            ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi), ctypes.byref(dpi))
            found.append(((m.left, m.top, m.right, m.bottom),
                          (w.left, w.top, w.right, w.bottom), bool(info.dwFlags & 1), dpi.value / 96))
        return True

    user32.EnumDisplayMonitors(None, None, proc(visit), 0)
    return found


def _clock_shows_seconds():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced") as k:
            return bool(winreg.QueryValueEx(k, "ShowSecondsInSystemClock")[0])
    except OSError:
        return False


def _fullscreen_on(mon):
    """True when a fullscreen game or video covers this monitor (its taskbar is hidden then)."""
    my_pid = os.getpid()
    result = {"full": False}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):                       # from the top window down
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == my_pid:
            return True
        cloaked = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True
        r = wintypes.RECT()
        name = ctypes.create_unicode_buffer(32)
        user32.GetClassNameW(hwnd, name, 32)
        if name.value == "SmoothShell" or not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True                       # Smooth covers the monitor too, but you see through it
        if (r.left, r.top, r.right, r.bottom) == mon:
            result["full"] = True
            return False
        on_mon = r.left >= mon[0] and r.right <= mon[2] and r.top >= mon[1] and r.bottom <= mon[3]
        return not (name.value == "Shell_SecondaryTrayWnd" and on_mon)   # taskbar reached: stop

    user32.EnumWindows(proc(visit), 0)
    return result["full"]


def _spots():
    """{monitor: (x, y, size, None)}: the dot's place on each second Windows taskbar (bottom ones
    only). None = no bubble, just the dot."""
    clock = CLOCK_WIDTH + (SECONDS_WIDTH if _clock_shows_seconds() else 0)
    gap = int(getattr(config, "SECOND_TASKBAR_DOT_GAP", 0))
    spots = {}
    for mon, work, main, scale in _monitors():
        bar, slot = mon[3] - work[3], round(SLOT * scale)
        if main or bar < slot or _fullscreen_on(mon):
            continue
        x = mon[2] - round((clock + gap) * scale) - slot
        y = work[3] + (bar - slot) // 2
        spots[mon] = x, y, slot, None
    return spots


# ---------- Smooth, a bar that replaces the taskbar ----------
def _windows(cls, title=None):
    hwnd = None
    while hwnd := user32.FindWindowExW(None, hwnd, cls, title):
        yield hwnd


def _process(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _islands(bar, line, height=0):
    """[(left, reach)] of the islands on this line, from left to right: where each one starts, and
    how far it reaches from the edge of the screen. height = of the window, if it's at the bottom.
    The window only takes clicks on the islands, so Windows knows their exact shape: a list of
    rectangles, from top to bottom."""
    shape = gdi32.CreateRectRgn(0, 0, 0, 0)
    user32.GetWindowRgn(bar, shape)
    data = ctypes.create_string_buffer(gdi32.GetRegionData(shape, 0, None))
    gdi32.GetRegionData(shape, len(data), data)
    gdi32.DeleteObject(shape)
    HEADER = 32
    slices = list(struct.iter_unpack("4i", data.raw[HEADER:]))
    if height:                       # upside down, so the edge of the screen is always 0
        slices = [(left, height - bottom, right, height - top) for left, top, right, bottom in reversed(slices)]
    islands = []
    for left, top, right, reach in slices:
        if top <= line < reach:
            for l, t, r, b in slices:            # an island is round, so it's many slices: follow them
                if t == reach and l <= (left + right) // 2 < r:
                    reach = b
            islands.append((left, reach))
    return sorted(islands)


def _smooth_spots():
    """{monitor: (x, y, size, glass)}: left of Smooth's bar, wherever that is shown and leaves room.
    glass = the x of a place on an island without text or icons: the bubble copies its colours.
    None = use the Windows taskbar: Smooth isn't running, or only next to it (smooth --try)."""
    bars = list(_windows("SmoothShell", "Smooth"))
    # To get the tray icons, Smooth has a hidden window with the same name as the Windows taskbar.
    # (Not "is the taskbar visible": Windows shows it for a moment now and then.)
    if not bars or _process(bars[0]) not in map(_process, _windows("Shell_TrayWnd")):
        return None
    spots = {}
    for mon, _, _, scale in _monitors():
        for bar in bars:
            r = wintypes.RECT()
            user32.GetWindowRect(bar, ctypes.byref(r))
            if not (user32.IsWindowVisible(bar) and mon[0] <= r.left < mon[2] and mon[1] <= r.top < mon[3]):
                continue
            at_top = r.top == mon[1]
            islands = _islands(bar, round((ISLAND_EDGE + ISLAND / 2) * scale), 0 if at_top else r.bottom - r.top)
            if len(islands) < 2:     # a single one is the pill, showing a message while the bar is hidden
                continue
            reach, glass = min((reach, left) for left, reach in islands)     # so not one with an open panel
            size = round(reach * ISLAND / (ISLAND + ISLAND_EDGE))
            x = r.left + islands[0][0] - size // 5 - size                    # they are 8 apart, a fifth of 40
            y = mon[1] + reach - size if at_top else mon[3] - reach
            if x >= mon[0]:
                spots[mon] = x, y, size, r.left + glass + round(0.35 * size)
    return spots


def _screen_colour(x, y):
    dc = user32.GetDC(0)
    c = gdi32.GetPixel(dc, x, y)
    user32.ReleaseDC(0, dc)
    return c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF


# ---------- The windows ----------
def _run():
    import tkinter as tk
    import hotkey

    PER_MONITOR = ctypes.c_void_p(-4)    # real pixels: a sharp dot, and correct window positions
    user32.SetThreadDpiAwarenessContext(PER_MONITOR)
    root = tk.Tk()
    root.withdraw()
    dots = {}        # monitor -> (window that takes the clicks, window with the picture)
    placed = {}      # monitor -> its spot, only for the dots that are shown
    since = {}       # monitor -> the tick in which it came there
    glass = {}       # monitor -> the colours of its bubble
    drawn = {}       # monitor -> what its picture shows
    seen = None      # what _smooth_spots() said last time

    def make_dot():
        win = tk.Toplevel(root, bg="black")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.01)                                  # invisible, but takes clicks
        win.bind("<Button-1>", lambda e: hotkey.pressed.set())          # talk, like F9
        win.bind("<ButtonRelease-3>", lambda e: _show_tray_menu())      # same menu as the tray
        # Clicks go through the picture, or its shadow would block what is around the bubble.
        ON_TOP, CLICK_THROUGH, NOT_AN_APP, LAYERED, NO_FOCUS = 0x8, 0x20, 0x80, 0x80000, 0x8000000
        POPUP, VISIBLE = 0x80000000, 0x10000000
        picture = user32.CreateWindowExW(ON_TOP | CLICK_THROUGH | NOT_AN_APP | LAYERED | NO_FOCUS, "STATIC",
                                         None, POPUP | VISIBLE, 0, 0, 0, 0, None, None, None, None)
        return win, picture

    def place(n):                    # follow monitors and bars, hide in fullscreen
        nonlocal seen
        try:
            smooth = _smooth_spots()
            spots = _spots() if smooth is None else smooth
            # On top of everything, but below Smooth: the shadow mustn't fall on the island next to it.
            TOPMOST = wintypes.HWND(-1)          # a plain -1 has too few bits, Windows refuses it
            below = TOPMOST if smooth is None else list(_windows("SmoothShell"))[-1]
        except Exception:
            smooth, spots = None, {}
        settled, seen = smooth == seen, smooth
        if not settled:              # Smooth may be halfway through a move: wait until it's twice the same
            return
        for mon in spots.keys() - dots.keys():
            dots[mon] = make_dot()
        for mon, (win, picture) in dots.items():
            if mon not in spots:
                if placed.pop(mon, None):
                    win.withdraw()
                    _show(picture, bytes(4), 1, 0, 0)        # a single see-through pixel
                    drawn.pop(mon, None)
            elif smooth is None or placed.get(mon) != spots[mon]:
                x, y, size, _ = placed[mon] = spots[mon]
                since[mon] = n
                win.geometry(f"{size}x{size}+{x}+{y}")
                win.deiconify()
                win.update_idletasks()           # do it now, because it puts the window above Smooth
                try:   # clicking a taskbar puts it above us: go back on top, without focus
                    for hwnd in (picture, int(win.wm_frame(), 16)):
                        user32.SetWindowPos(hwnd, below, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                except Exception:
                    pass

    def match(n):                    # give each bubble the colours of the islands on its monitor
        mouse = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(mouse))
        for mon, (x, y, size, island) in placed.items():
            if island is None:
                continue
            lit_up = mon[0] <= mouse.x < mon[2] and abs(mouse.y - y) < 2 * size       # by the mouse
            standing_still = (n - since[mon]) % 20 == 5      # after half a second, then every two
            if mon not in glass or standing_still and not lit_up:
                glass[mon] = tuple(_screen_colour(island, y + round(size * part)) for part in (0.08, 0.92))

    def draw():
        for mon, (x, y, size, island) in placed.items():
            look = COLOURS[_state], size, None if island is None else glass[mon]
            if drawn.get(mon) != (x, y, look):
                pixels, width = _picture(*look)
                room = (width - size) // 2
                _show(dots[mon][1], pixels, width, x - room, y - room)
                drawn[mon] = x, y, look

    def tick(n=0):                   # ten times a second
        root.after(100, tick, n + 1)             # first, so an error can't stop the dot for good
        if seen is not None or n % 10 == 0:      # Smooth's islands move a lot, a taskbar doesn't
            place(n)
        match(n)
        draw()

    tick()
    root.mainloop()


def _show_tray_menu():
    """Open the tray icon's own menu at the mouse, so it looks the same (Windows 11 style)."""
    import tray
    tray.show_menu()


def start():
    if getattr(config, "SECOND_TASKBAR_DOT", True):      # also with one monitor: Smooth may start later
        threading.Thread(target=_run, daemon=True).start()
