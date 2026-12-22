"""Nova's coloured dot on your OTHER monitors' taskbars.

Windows only shows tray icons on the main monitor. So, like Bluebatt does, Nova
draws its own small see-through window on top of each second taskbar, left of
the clock. Same colours as the tray icon. Left-click = talk (like F9),
right-click = the same menu as the tray icon.

Turn it off with SECOND_TASKBAR_DOT = False in config.py.
"""
import ctypes
import os
import threading
from ctypes import wintypes

import config

SLOT = 32                 # like a tray icon at 100% scale: 32 px slot
DOT = 16                  # the dot itself
CLOCK_WIDTH = 108         # room for the clock at the right end of a second taskbar
SECONDS_WIDTH = 24        # extra room when the clock shows seconds
TRANSPARENT = "#010203"   # this colour becomes see-through

COLOURS = {"waiting": (150, 150, 150), "listening": (40, 200, 90),
           "thinking": (240, 190, 30), "talking": (60, 140, 240)}


def _screen_colour(x, y):
    """The colour of the screen at x, y (to blend the dot's edges with the taskbar)."""
    dc = user32.GetDC(0)
    c = ctypes.windll.gdi32.GetPixel(dc, x, y)
    user32.ReleaseDC(0, dc)
    if c == 0xFFFFFFFF:
        return (32, 32, 32)
    return (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)


def _dot_image(rgb, background):
    """A smooth dot like the tray icon: drawn 8x bigger, then shrunk (no jagged edges).
    Its edges are blended with the taskbar colour; the rest becomes see-through."""
    from PIL import Image, ImageDraw
    big = 8 * DOT
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0.09 * big, 0.09 * big, 0.91 * big, 0.91 * big), fill=255)
    art = Image.new("RGB", (big, big), background)
    d = ImageDraw.Draw(art)
    d.ellipse((0.09 * big, 0.09 * big, 0.91 * big, 0.91 * big), fill=(255, 255, 255))
    d.ellipse((0.155 * big, 0.155 * big, 0.845 * big, 0.845 * big), fill=rgb)
    art = art.resize((DOT, DOT), Image.LANCZOS)
    mask = mask.resize((DOT, DOT), Image.LANCZOS)
    key = tuple(int(TRANSPARENT[i:i + 2], 16) for i in (1, 3, 5))
    out = Image.new("RGB", (SLOT, SLOT), key)
    pad = (SLOT - DOT) // 2
    out.paste(art, (pad, pad), mask.point(lambda a: 255 if a > 8 else 0))
    return out

_state = "waiting"
user32 = ctypes.windll.user32


def set_state(state):
    global _state
    if state in COLOURS:
        _state = state


# ---------- Monitors and taskbars ----------
class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _monitors():
    """[(monitor rect, work area rect, is_main)] as (left, top, right, bottom)."""
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def visit(hmon, hdc, rect, data):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            m, w = info.rcMonitor, info.rcWork
            found.append(((m.left, m.top, m.right, m.bottom),
                          (w.left, w.top, w.right, w.bottom), bool(info.dwFlags & 1)))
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
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        if (r.left, r.top, r.right, r.bottom) == mon:
            result["full"] = True
            return False
        name = ctypes.create_unicode_buffer(32)
        user32.GetClassNameW(hwnd, name, 32)
        on_mon = r.left >= mon[0] and r.right <= mon[2] and r.top >= mon[1] and r.bottom <= mon[3]
        return not (name.value == "Shell_SecondaryTrayWnd" and on_mon)   # taskbar reached: stop

    user32.EnumWindows(proc(visit), 0)
    return result["full"]


def _spots():
    """Where the dot goes on each second taskbar (bottom taskbars only)."""
    clock = CLOCK_WIDTH + (SECONDS_WIDTH if _clock_shows_seconds() else 0)
    gap = int(getattr(config, "SECOND_TASKBAR_DOT_GAP", 0))
    spots = []
    for mon, work, main in _monitors():
        bar = mon[3] - work[3]
        if main or bar < SLOT or _fullscreen_on(mon):
            continue
        x = mon[2] - clock - gap - SLOT
        y = work[3] + (bar - SLOT) // 2
        spots.append((x, y))
    return spots


# ---------- The windows ----------
def _run():
    import tkinter as tk
    import hotkey

    root = tk.Tk()
    root.withdraw()
    dots = []        # [(window, canvas, circle)]
    images = {}      # (state, background) -> picture, made once
    backgrounds = {} # dot number -> taskbar colour next to it

    def make_dot():
        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.config(bg=TRANSPARENT)
        win.attributes("-transparentcolor", TRANSPARENT)
        canvas = tk.Canvas(win, width=SLOT, height=SLOT, bg=TRANSPARENT,
                           highlightthickness=0, bd=0)
        canvas.pack()
        circle = canvas.create_image(0, 0, anchor="nw")
        canvas.bind("<Button-1>", lambda e: hotkey.pressed.set())          # talk, like F9
        canvas.bind("<ButtonRelease-3>", lambda e: _show_tray_menu())          # same menu as the tray
        return win, canvas, circle

    def place():                     # every second: follow monitors, hide in fullscreen
        try:
            spots = _spots()
        except Exception:
            spots = []
        while len(dots) < len(spots):
            dots.append(make_dot())
        for i, (win, _, _) in enumerate(dots):
            if i < len(spots):
                x, y = spots[i]
                if win.state() == "withdrawn" or i not in backgrounds:
                    backgrounds[i] = _screen_colour(x - 3, y + SLOT // 2)
                win.geometry(f"{SLOT}x{SLOT}+{x}+{y}")
                win.deiconify()
                try:   # clicking a taskbar puts it above us: go back on top, without focus
                    hwnd = int(win.wm_frame(), 16)
                    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                except Exception:
                    pass
            else:
                win.withdraw()
        root.after(1000, place)

    def recolour():
        from PIL import ImageTk
        for i, (_, canvas, circle) in enumerate(dots):
            key = (_state, backgrounds.get(i, (32, 32, 32)))
            if key not in images:
                images[key] = ImageTk.PhotoImage(_dot_image(COLOURS[key[0]], key[1]))
            if canvas.itemcget(circle, "image") != str(images[key]):
                canvas.itemconfig(circle, image=images[key])
        root.after(100, recolour)

    place()
    recolour()
    root.mainloop()


def _show_tray_menu():
    """Open the tray icon's own menu at the mouse, so it looks the same (Windows 11 style)."""
    import tray
    tray.show_menu()


def start():
    if not getattr(config, "SECOND_TASKBAR_DOT", True):
        return
    if len([m for m in _monitors() if not m[2]]) == 0:
        return                          # only one monitor: the tray icon is enough
    threading.Thread(target=_run, daemon=True).start()
