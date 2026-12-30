"""Small icon in the Windows taskbar tray (next to the clock).

Its colour shows what the assistant is doing:
    grey   = waiting for the wake word
    green  = listening to your command
    yellow = thinking
    blue   = talking
Right-click it to open the log or quit.

If pystray or Pillow aren't installed, everything still works, just without the icon.
"""
import atexit
import contextlib
import os
import threading

try:
    import pystray
    from PIL import Image, ImageDraw
except ImportError:  # no tray icon, but the assistant keeps working
    pystray = None

import config

COLOURS = {
    "waiting": (150, 150, 150),
    "listening": (40, 200, 90),
    "thinking": (240, 190, 30),
    "talking": (60, 140, 240),
}
LABELS = {
    "waiting": "waiting for the wake word",
    "listening": "listening",
    "thinking": "thinking",
    "talking": "talking",
}

_icon = None
_images = {}
_state, _talking = "waiting", 0         # what Nova is doing, and how many sentences it's saying meanwhile
_state_lock = threading.Lock()
_menu_is_open = False
_menu_lock = threading.Lock()
WM_NOTIFY, WM_RBUTTONUP = 0x400 + 11, 0x0205       # the message pystray gets for its icon, and a right-click


def _make_image(rgb):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=rgb + (255,), outline=(255, 255, 255, 255), width=4)
    return img


def _open_log(icon, item):
    if os.path.exists("homegrown.log"):
        os.startfile("homegrown.log")


def _voice_items():
    """The "Voice" submenu: every voice in the models folder, the current one ticked."""
    import gaming
    import mouth
    voices = mouth.available_voices()

    def example():
        with gaming.lock:            # not while you're talking to Nova: the mic would hear it
            mouth.speak("This is my new voice.")

    def choose(path):
        def action(icon, item):
            mouth.set_voice(path)
            threading.Thread(target=example, daemon=True).start()
        return action

    def is_current(path):
        return lambda item: os.path.normpath(mouth.current_voice_path()) == os.path.normpath(path)

    if not voices:
        return [pystray.MenuItem("No voices found", None, enabled=False)]
    return [pystray.MenuItem(name, choose(path), checked=is_current(path), radio=True)
            for name, path in voices.items()]


def _language_items():
    """The "Language" submenu: automatic, or always one language."""
    import language

    def choose(value):
        def action(icon, item):
            language.set_setting(value)
        return action

    options = {"auto": "Automatic (answers in the language you speak)"}
    options.update(language.LANGUAGES)
    return [pystray.MenuItem(label, choose(value),
                             checked=lambda item, v=value: language.setting() == v, radio=True)
            for value, label in options.items()]


def _personality_items():
    """The "Personality" submenu: how Nova talks, the current one ticked."""
    import brain
    import personality

    def choose(name):
        def action(icon, item):
            personality.set_style(name)
            brain.apply_personality()
        return action

    return [pystray.MenuItem(name, choose(name),
                             checked=lambda item, n=name: personality.current() == n, radio=True)
            for name in personality.STYLES]


def _stop_qwen():
    """Ask in a window if the coding model may be stopped, if it's working on something."""
    import coding
    import ctypes
    if not coding.busy():
        return True
    YES_NO, WARNING, NO_IS_DEFAULT, ON_TOP, YES = 0x4, 0x30, 0x100, 0x40000, 6
    return ctypes.windll.user32.MessageBoxW(
        None, "Qwen is still working. Are you sure?", getattr(config, "ASSISTANT_NAME", "Homegrown"),
        YES_NO | WARNING | NO_IS_DEFAULT | ON_TOP) == YES


def _switch_mode(switch, stops_coding):
    """Switch a mode in the background. If you're talking to Nova, it waits until that's done.
    switch(language) does it and returns what to say."""
    import ears
    import gaming
    import language
    import mouth

    def work():
        if stops_coding and not _stop_qwen():
            return
        with gaming.lock:
            lang = language.setting()
            lang = ears.last_language if lang == "auto" else lang
            set_state("thinking")            # loading a model takes a while, and Nova can't listen meanwhile
            try:
                answer = switch(lang)
                print(answer)
                mouth.speak(answer, lang)
            finally:
                set_state("waiting")

    threading.Thread(target=work, daemon=True).start()


def _toggle_gaming(icon, item):
    import brain
    import gaming
    turn_on = not gaming.on
    _switch_mode(lambda lang: brain.gaming_mode(turn_on, "", lang, sure=True), turn_on and gaming.coding)


def _gaming_is_on(item):
    import gaming
    return gaming.on


def _toggle_coding(icon, item):
    import brain
    import gaming
    turn_on = not gaming.coding
    _switch_mode(lambda lang: brain.coding_mode(turn_on, lang, sure=True), not turn_on)


def _coding_is_on(item):
    import gaming
    return gaming.coding


def refresh_menu():
    """Update the tick marks after something was changed by voice."""
    with _menu_lock:
        if _icon is None or _menu_is_open:      # a new menu replaces the old one, and an open one gets stuck then
            return
        try:
            _icon.update_menu()
        except Exception:
            pass  # never let the icon break the assistant


def _fresh_menu(show):
    """show is what pystray does with a mouse button on the icon. Before it opens the menu, make a new one,
    so the ticks and the voices are always right."""
    def on_mouse(wparam, button):
        global _menu_is_open
        if button != WM_RBUTTONUP or _menu_is_open:
            return show(wparam, button)
        refresh_menu()
        with _menu_lock:
            _menu_is_open = True
        try:
            return show(wparam, button)         # waits until the menu is closed
        finally:
            _menu_is_open = False
    return on_mouse


def _remove_icon():
    """Otherwise Windows keeps showing it after Nova has stopped, until your mouse passes over it."""
    try:
        _icon.visible = False
    except Exception:
        pass


def _quit(icon, item):
    _remove_icon()
    icon.stop()
    os._exit(0)   # stops the whole assistant right away


def _keep_menu_on_top():
    """Windows 11 opens the hidden-icons window (the ^ next to the clock) above
    everything, so the right-click menu ended up behind it. When Nova's menu
    opens, close that window and put the menu on top."""
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    my_pid = os.getpid()
    HWND_TOPMOST, SW_HIDE = -1, 0
    NO_MOVE_SIZE_ACTIVATE = 0x0001 | 0x0002 | 0x0010
    OVERFLOW_CLASSES = ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow")
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]

    def my_menus():
        found = []

        def check(hwnd, _):
            name = ctypes.create_unicode_buffer(16)
            user32.GetClassNameW(hwnd, name, 16)
            if name.value == "#32768" and user32.IsWindowVisible(hwnd):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == my_pid:
                    found.append(hwnd)
            return True

        user32.EnumWindows(enum_proc(check), 0)
        return found

    handled = set()
    while True:
        time.sleep(0.1)
        try:
            menus = my_menus()
            new = [m for m in menus if m not in handled]
            if new:
                for cls in OVERFLOW_CLASSES:
                    overflow = user32.FindWindowW(cls, None)
                    if overflow and user32.IsWindowVisible(overflow):
                        user32.ShowWindow(overflow, SW_HIDE)
                for menu in new:
                    user32.SetWindowPos(menu, HWND_TOPMOST, 0, 0, 0, 0, NO_MOVE_SIZE_ACTIVATE)
            handled = set(menus)
        except Exception:
            time.sleep(5)      # never let this break the icon


def start():
    """Show the tray icon (runs in the background)."""
    global _icon
    if pystray is None:
        print("(No tray icon: run  pip install pystray pillow  to get one)")
        return
    for state, rgb in COLOURS.items():
        _images[state] = _make_image(rgb)
    name = getattr(config, "ASSISTANT_NAME", "Homegrown")
    _icon = pystray.Icon(
        "homegrown", _images["waiting"], f"{name}: {LABELS['waiting']}",
        menu=pystray.Menu(
            pystray.MenuItem("Voice", pystray.Menu(_voice_items)),
            pystray.MenuItem("Personality", pystray.Menu(_personality_items)),
            pystray.MenuItem("Language", pystray.Menu(_language_items)),
            pystray.MenuItem("Gaming mode", _toggle_gaming, checked=_gaming_is_on),
            pystray.MenuItem("Coding mode", _toggle_coding, checked=_coding_is_on),
            pystray.MenuItem("Open log", _open_log),
            pystray.MenuItem(f"Quit {name}", _quit),
        ),
    )
    try:
        _icon._message_handlers[WM_NOTIFY] = _fresh_menu(_icon._message_handlers[WM_NOTIFY])
    except Exception as e:                  # another pystray may work differently inside
        print("(the tray menu is only updated when something changes:", e, ")")
    threading.Thread(target=_icon.run, daemon=True).start()
    import mouth
    mouth.talking = talking
    atexit.register(_remove_icon)           # Ctrl+C, or an error that stops Nova
    threading.Thread(target=_keep_menu_on_top, daemon=True).start()
    try:
        import taskbar_dot                  # the dot on other monitors' taskbars, or next to Smooth
        taskbar_dot.start()
    except Exception as e:
        print("(no dot on the second taskbar:", e, ")")


def show_menu():
    """Open the tray menu at the mouse (used by the dot on the second taskbar).
    It asks pystray's own window to do it, exactly like a right-click on the tray icon."""
    if _icon is None or not getattr(_icon, "_hwnd", None):
        return
    import ctypes
    ctypes.windll.user32.PostMessageW(_icon._hwnd, WM_NOTIFY, 0, WM_RBUTTONUP)


def set_state(state):
    """Change the icon colour: "waiting", "listening", "thinking" or "talking"."""
    global _state
    with _state_lock:
        _state = state
        _show_state()


@contextlib.contextmanager
def talking():
    """Blue while Nova says something, also when you didn't ask for it just now, like a reminder."""
    global _talking
    with _state_lock:
        _talking += 1
        _show_state()
    try:
        yield
    finally:
        with _state_lock:
            _talking -= 1
            _show_state()


def _show_state():
    state = "talking" if _talking else _state
    try:
        import taskbar_dot
        taskbar_dot.set_state(state)
    except Exception:
        pass
    if _icon is None or state not in _images:
        return
    try:
        _icon.icon = _images[state]
        _icon.title = f"{getattr(config, 'ASSISTANT_NAME', 'Homegrown')}: {LABELS[state]}"
    except Exception:
        pass  # never let the icon break the assistant
