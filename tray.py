"""Small icon in the Windows taskbar tray (next to the clock).

Its colour shows what the assistant is doing:
    grey   = waiting for the wake word
    green  = listening to your command
    yellow = thinking
    blue   = talking
Right-click it to open the log or quit.

If pystray or Pillow aren't installed, everything still works, just without the icon.
"""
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


def _make_image(rgb):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=rgb + (255,), outline=(255, 255, 255, 255), width=4)
    return img


def _open_log(icon, item):
    if os.path.exists("homegrown.log"):
        os.startfile("homegrown.log")


def _quit(icon, item):
    icon.stop()
    os._exit(0)   # stops the whole assistant right away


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
            pystray.MenuItem("Open log", _open_log),
            pystray.MenuItem(f"Quit {name}", _quit),
        ),
    )
    threading.Thread(target=_icon.run, daemon=True).start()


def set_state(state):
    """Change the icon colour: "waiting", "listening", "thinking" or "talking"."""
    if _icon is None or state not in _images:
        return
    try:
        _icon.icon = _images[state]
        _icon.title = f"{getattr(config, 'ASSISTANT_NAME', 'Homegrown')}: {LABELS[state]}"
    except Exception:
        pass  # never let the icon break the assistant
