"""Nova's coloured dot on taskbars that don't show its tray icon.

Windows only shows tray icons on the main monitor. So, like Bluebatt does, Nova
draws its own small see-through window on top of each second taskbar, left of
the clock. Same colours as the tray icon. Left-click = talk (like F9),
right-click = the same menu as the tray icon.

Smooth (github.com/fursonek/smooth) replaces the taskbar and keeps tray icons inside its
quick settings. While it runs, the dot sits left of Smooth's bar on every monitor, in a
bubble that looks and moves like Smooth's own islands. Nova keeps checking which of the two
is there, so Smooth can be started and closed at any time.

Turn it off with SECOND_TASKBAR_DOT = False in config.py.
"""
import ctypes
import functools
import os
import struct
import threading
import time
from ctypes import wintypes

import numpy as np

import config
from tray import COLOURS

SLOT = 32                 # like a tray icon at 100% scale: 32 px slot
DOT = 16                  # the dot itself
CLOCK_WIDTH = 108         # room for the clock at the right end of a second taskbar
SECONDS_WIDTH = 24        # extra room when the clock shows seconds
ISLAND = 40               # how high Smooth's islands are...
ISLAND_EDGE = 11          # ...and how far from the edge of the screen
SHIFTING, PANEL_OPEN, LEAVING = (19, 1), (15, 0.78), (24, 1)     # (strength, damping), see _spring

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


def _show(window, pixels, width, x, y, monitor):
    """Make this picture the whole window. Tk can't do that: it only knows one see-through colour.
    What would be on the next monitor is cut off."""
    left, top = max(x, monitor[0]), max(y, monitor[1])
    right, bottom = min(x + width, monitor[2]), min(y + width, monitor[3])
    PER_PIXEL = 2
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateBitmap(width, width, 1, 32, pixels)
    gdi32.SelectObject(dc, bitmap)
    user32.UpdateLayeredWindow(
        window, screen, ctypes.byref(wintypes.POINT(left, top)),
        ctypes.byref(wintypes.SIZE(right - left, bottom - top)),
        dc, ctypes.byref(wintypes.POINT(left - x, top - y)), 0, ctypes.byref(_BLEND(0, 0, 255, 1)), PER_PIXEL)
    gdi32.DeleteDC(dc)
    gdi32.DeleteObject(bitmap)
    user32.ReleaseDC(None, screen)


def _keep_focus(window):
    """A click on this window leaves the focus where it is. Or a game would lose it, and many games
    then pause or minimise."""
    EX_STYLE, NO_FOCUS = -20, 0x8000000
    user32.SetWindowLongW(window, EX_STYLE, user32.GetWindowLongW(window, EX_STYLE) | NO_FOCUS)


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
        EX_STYLE, LAYERED, CLICK_THROUGH, NO_FOCUS = -20, 0x80000, 0x20, 0x8000000
        style = user32.GetWindowLongW(hwnd, EX_STYLE)
        if style & LAYERED and style & (CLICK_THROUGH | NO_FOCUS):
            return True                       # an overlay, like NVIDIA's: always there, and you see through it
        BORDER = 100                          # some games have one, just outside the screen
        outside = mon[0] - r.left, mon[1] - r.top, r.right - mon[2], r.bottom - mon[3]
        if all(0 <= pixels < BORDER for pixels in outside):
            result["full"] = True
            return False
        on_mon = r.left >= mon[0] and r.right <= mon[2] and r.top >= mon[1] and r.bottom <= mon[3]
        return not (name.value == "Shell_SecondaryTrayWnd" and on_mon)   # taskbar reached: stop

    user32.EnumWindows(proc(visit), 0)
    return result["full"]


def _spots():
    """{monitor: (x, y, size, None, None)}: the dot's place on each second Windows taskbar (bottom
    ones only). None = no bubble, just the dot, and it doesn't glide."""
    clock = CLOCK_WIDTH + (SECONDS_WIDTH if _clock_shows_seconds() else 0)
    gap = int(getattr(config, "SECOND_TASKBAR_DOT_GAP", 0))
    spots = {}
    for mon, work, main, scale in _monitors():
        bar, slot = mon[3] - work[3], round(SLOT * scale)
        if main or bar < slot or _fullscreen_on(mon):
            continue
        x = mon[2] - round((clock + gap) * scale) - slot
        y = work[3] + (bar - slot) // 2
        spots[mon] = x, y, slot, None, None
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


def _rect(window):
    r = wintypes.RECT()
    user32.GetWindowRect(window, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _shape(window):
    """The shape of a window. Windows stores it as a header and a list of rectangles, from top to bottom."""
    shape = gdi32.CreateRectRgn(0, 0, 0, 0)
    user32.GetWindowRgn(window, shape)
    data = ctypes.create_string_buffer(gdi32.GetRegionData(shape, 0, None))
    gdi32.GetRegionData(shape, len(data), data)
    gdi32.DeleteObject(shape)
    return data.raw


@functools.lru_cache(maxsize=8)      # it's nearly always the same shape
def _islands(shape, line, height=0):
    """[(left, reach)] of the islands on this line, from left to right: where each one starts, and
    how far it reaches from the edge of the screen. height = of the window, if it's at the bottom.
    Smooth's window only takes clicks on the islands, so its shape is exactly theirs."""
    HEADER = 32
    slices = list(struct.iter_unpack("4i", shape[HEADER:]))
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
    """{monitor: (x, y, size, glass, spring)}: left of Smooth's bar, wherever that is shown and leaves room.
    glass = the x of a place on an island without text or icons: the bubble copies its colours.
    spring = what moves the islands now.
    None = use the Windows taskbar: Smooth isn't running, or only next to it (smooth --try)."""
    bars = list(_windows("SmoothShell", "Smooth"))
    # To get the tray icons, Smooth has a hidden window with the same name as the Windows taskbar.
    # (Not "is the taskbar visible": Windows shows it for a moment now and then.)
    if not bars or _process(bars[0]) not in map(_process, _windows("Shell_TrayWnd")):
        return None
    spots = {}
    for mon, _, _, scale in _monitors():
        for bar in bars:
            left, top, _, bottom = _rect(bar)
            if not (user32.IsWindowVisible(bar) and mon[0] <= left < mon[2] and mon[1] <= top < mon[3]):
                continue
            at_top = top == mon[1]
            islands = _islands(_shape(bar), round((ISLAND_EDGE + ISLAND / 2) * scale),
                               0 if at_top else bottom - top)
            if len(islands) < 2:     # a single one is the pill, showing a message while the bar is hidden
                continue
            reach, glass = min((reach, start) for start, reach in islands)   # so not one with an open panel
            size = round(reach * ISLAND / (ISLAND + ISLAND_EDGE))
            x = left + islands[0][0] - size // 5 - size                      # they are 8 apart, a fifth of 40
            y = mon[1] + reach - size if at_top else mon[3] - reach
            panel_open = max(reach for _, reach in islands) > 2 * reach
            if x >= mon[0]:
                spots[mon] = (x, y, size, left + glass + round(0.35 * size),
                              PANEL_OPEN if panel_open else SHIFTING)
    return spots


def _spring(at, speed, goal, strength, damping, ms):
    """Smooth moves its islands as if a spring pulls them to their goal. This gives the place and
    the speed (in pixels per second) after so many milliseconds. Damping below 1 = it swings a bit."""
    for _ in range(ms):
        speed += (strength ** 2 * (goal - at) - 2 * damping * strength * speed) / 1000
        at += speed / 1000
    return at, speed


def _pace():
    """How fast Smooth's islands move: 1 = normal, 0 = they jump."""
    animations = wintypes.BOOL(True)             # "Animation effects" in the settings of Windows
    GET_ANIMATIONS = 0x1042
    user32.SystemParametersInfoW(GET_ANIMATIONS, 0, ctypes.byref(animations), 0)
    if not animations.value:
        return 0
    # shortcut: doesn't read the style "calm", so the bubble still swings a bit (2%) next to an open panel.
    # Read it here too if anyone sees that.
    try:
        with open(os.path.expandvars(r"%LOCALAPPDATA%\Smooth\config.toml"), encoding="utf-8") as f:
            settings = f.read()
    except (OSError, ValueError):
        return 1
    return 1.4 if 'speed = "snappy"' in settings else 0.72 if 'speed = "relaxed"' in settings else 1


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
    at = {}          # monitor -> (place, speed) of its picture on the way to that spot, as x + y * 1j
    glass = {}       # monitor -> the colours of its bubble
    look_at = {}     # monitor -> when to look at those of the islands again
    drawn = {}       # monitor -> what its picture shows
    seen = None      # what _smooth_spots() said last time
    bars = {}        # Smooth's window -> where it was then
    pace = 1         # of the bubbles, see _pace
    clock = time.perf_counter()      # the pictures are where they should be at this time
    count = 0

    def make_dot():
        win = tk.Toplevel(root, bg="black")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.01)                                  # invisible, but takes clicks
        win.bind("<Button-1>", lambda e: hotkey.pressed.set())          # talk, like F9
        win.bind("<ButtonRelease-3>", lambda e: _show_tray_menu())      # same menu as the tray
        # Clicks go through the picture, or its shadow would block what is around the bubble.
        ON_TOP, CLICK_THROUGH, NOT_AN_APP, LAYERED, NO_FOCUS = 0x8, 0x20, 0x80, 0x80000, 0x8000000
        POPUP = 0x80000000
        picture = user32.CreateWindowExW(ON_TOP | CLICK_THROUGH | NOT_AN_APP | LAYERED | NO_FOCUS,
                                         "STATIC", None, POPUP, 0, 0, 0, 0, None, None, None, None)
        return win, picture

    def outside(mon, x, y, size):    # over the edge of the screen, where the islands come from and go to
        edge = -76 if y < (mon[1] + mon[3]) / 2 else 76
        return x + 90 * size / ISLAND, y + edge * size / ISLAND

    def on_the_way(mon):
        return at[mon][0] != complex(*placed[mon][:2])

    def place(now):                  # follow monitors and bars, hide in fullscreen
        nonlocal seen, bars, pace, clock
        try:
            bars = {bar: _rect(bar) for bar in _windows("SmoothShell", "Smooth")}
            smooth = _smooth_spots()
            if (smooth and smooth.keys()) != (seen and seen.keys()):
                time.sleep(0.02)                 # Smooth may be halfway through a change, so look again
                smooth = _smooth_spots()
            spots = _spots() if smooth is None else smooth
        except Exception:
            smooth, spots = None, {}
        seen = smooth
        for mon in spots.keys() - dots.keys():
            dots[mon] = make_dot()
        for mon, (win, picture) in dots.items():
            if mon not in spots:
                if mon not in placed:
                    continue
                win.withdraw()
                x, y, size, island, spring = placed[mon]
                if island is not None and spring != LEAVING:
                    placed[mon] = *outside(mon, x, y, size), size, island, LEAVING
                elif not on_the_way(mon):
                    _show(picture, bytes(4), 1, *mon[:2], mon)   # empty, or it flashes up when it comes back
                    user32.ShowWindow(picture, 0)        # really gone: anything on top can slow a game down
                    del placed[mon]
                    drawn.pop(mon, None)
            elif smooth is None or placed.get(mon) != spots[mon]:
                old = placed.get(mon)
                x, y, size, island, _ = placed[mon] = spots[mon]
                look_at[mon] = now + 0.5         # when the islands stand still
                pace = _pace()
                clock = now - 0.01               # the islands left a bit before Nova saw it
                if island is None:
                    at[mon] = complex(x, y), 0
                    drawn.pop(mon, None)         # draw it again: Windows may have moved it (monitor off and on)
                elif old is None or old[3] is None:
                    at[mon] = complex(*outside(mon, x, y, size)), 0
                win.geometry(f"{size}x{size}+{x}+{y}")
                win.deiconify()
                win.update_idletasks()           # do it now, because it puts the window above Smooth
                try:   # clicking a taskbar puts it above us: go back on top, without focus
                    # But stay below Smooth: the shadow mustn't fall on the island next to it.
                    TOPMOST = wintypes.HWND(-1)          # a plain -1 has too few bits, Windows refuses it
                    below = TOPMOST if smooth is None else list(_windows("SmoothShell"))[-1]
                    clicks = int(win.wm_frame(), 16)
                    _keep_focus(clicks)
                    for hwnd in (picture, clicks):
                        user32.SetWindowPos(hwnd, below, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
                except Exception:
                    pass

    def glide(ms):                   # move the pictures on, like Smooth's islands
        for mon, (x, y, _, _, spring) in placed.items():
            if on_the_way(mon):
                goal = complex(x, y)
                here, speed = _spring(*at[mon], goal, spring[0] * pace, spring[1], ms)
                there = not pace or abs(goal - here) < 0.5 and abs(speed) < 20
                at[mon] = (goal, 0) if there else (here, speed)

    def match(now):                  # give each bubble the colours of the islands on its monitor
        mouse = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(mouse))
        for mon, (x, y, size, island, _) in (seen or {}).items():
            if mon[0] <= mouse.x < mon[2] and abs(mouse.y - y) < 2 * size:
                look_at[mon] = now + 0.5         # not now: islands light up near the mouse
            if mon not in glass or now > look_at[mon]:
                glass[mon] = tuple(_screen_colour(island, y + round(size * part)) for part in (0.08, 0.92))
                look_at[mon] = now + 2

    def draw():
        for mon, (_, _, size, island, _) in placed.items():
            x, y = round(at[mon][0].real), round(at[mon][0].imag)
            look = COLOURS[_state], size, None if island is None else glass[mon]
            if drawn.get(mon) != (x, y, look):
                pixels, width = _picture(*look)
                room = (width - size) // 2
                _show(dots[mon][1], pixels, width, x - room, y - room, mon)
                drawn[mon] = x, y, look

    def tick():
        nonlocal clock, count
        wait = 100
        try:
            # It's quick to see that Smooth's bars haven't moved, so look often. All the rest: each 6th time.
            gliding = any(map(on_the_way, placed))
            if seen and count % 6 and not gliding and all(_rect(bar) == bars[bar] for bar in bars):
                wait = 15
                return
            now = time.perf_counter()
            ms = round((now - clock) * 1000)
            clock += ms / 1000
            glide(min(ms, 1000))                 # a night asleep doesn't count
            if seen is not None or count % 10 == 0:      # a taskbar doesn't move, so once a second is enough
                place(now)
            match(now)
            draw()
            if any(map(on_the_way, placed)):
                ctypes.windll.dwmapi.DwmFlush()  # until the screen shows its next frame
                wait = 0
            elif seen:
                wait = 15
        finally:                                 # so an error can't stop the dot for good
            count += 1
            root.tk.call("after", wait, again)   # root.after() makes a new command every time, that's slow

    again = root.register(tick)
    tick()
    root.mainloop()


def _show_tray_menu():
    """Open the tray icon's own menu at the mouse, so it looks the same (Windows 11 style)."""
    import tray
    tray.show_menu()


def start():
    if getattr(config, "SECOND_TASKBAR_DOT", True):      # also with one monitor: Smooth may start later
        threading.Thread(target=_run, daemon=True).start()
