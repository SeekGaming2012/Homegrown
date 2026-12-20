"""A keyboard shortcut that works like the wake word (default: F9).

Press it anywhere, even in a game, and Nova starts listening straight away.
Press it while Nova is talking to interrupt it.
Uses Windows' own RegisterHotKey, so no extra library is needed.
"""
import ctypes
import ctypes.wintypes
import threading

import config

pressed = threading.Event()

_KEYS = {f"F{i}": 0x6F + i for i in range(1, 13)}   # F1 = 0x70 ... F12 = 0x7B
_WM_HOTKEY = 0x0312
_MOD_NOREPEAT = 0x4000


def _listen(vk, name):
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, _MOD_NOREPEAT, vk):
        print(f"(Hotkey {name} is already used by another program - choose another in config.py)")
        return
    print(f"(Press {name} to talk to {getattr(config, 'ASSISTANT_NAME', 'Nova')} without the wake word)")
    msg = ctypes.wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == _WM_HOTKEY:
            pressed.set()


def start():
    """Start watching for the hotkey in the background. config.HOTKEY = None turns it off."""
    name = getattr(config, "HOTKEY", "F9")
    if not name:
        return
    vk = _KEYS.get(str(name).upper())
    if vk is None:
        print(f"(Unknown hotkey '{name}' - use F1 to F12)")
        return
    threading.Thread(target=_listen, args=(vk, str(name).upper()), daemon=True).start()
