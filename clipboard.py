"""Clipboard helper: Nova works with the text you copied (Ctrl+C).

"Summarise what I copied", "translate what I copied into Romanian",
"explain this code I copied". The answer is also put back on the clipboard,
so you can paste it (Ctrl+V). Everything stays on your PC.
"""
import ctypes
import time
from ctypes import wintypes

import gaming

MAX_CHARS = 8000        # longer text is cut so it (and a translation of it) fits in the model's memory (~3 pages)
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL


def _open():
    """Only one program at a time can have the clipboard open, so keep trying for half a second."""
    for _ in range(10):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def get_text():
    """The text on the clipboard, or "" if there is none (e.g. you copied a picture)."""
    if not _open():
        raise OSError("another program keeps the clipboard open")
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = _kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer) if pointer else ""
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_text(text):
    """Put text on the clipboard, so you can paste it with Ctrl+V. Returns False if that didn't work."""
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not handle:
        return False
    pointer = _kernel32.GlobalLock(handle)
    ctypes.memmove(pointer, data, size)
    _kernel32.GlobalUnlock(handle)
    if not _open():
        return False
    try:
        _user32.EmptyClipboard()
        return bool(_user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        _user32.CloseClipboard()


def _say(text):
    """One of Nova's own sentences, in the language you speak."""
    import brain            # imported here because brain.py imports this file
    return brain.translate(text, brain._lang)


def ask(task, language_name="English"):
    """Do the task (summarise, translate, explain...) with the copied text."""
    text = get_text().strip()
    if not text:
        return _say("Your clipboard is empty, or it has a picture instead of text. Copy some text first.")
    cut = len(text) > MAX_CHARS
    text = text[:MAX_CHARS]
    task = task or "Summarise this."
    prompt = (f"The user copied this text:\n<<<\n{text}\n>>>\n"
              + ("(The text was too long and has been cut off here.)\n" if cut else "")
              + f"Task: {task}\n"
              f"Answer in {language_name}, unless the task asks for another language. "
              "It is read out loud: no markdown, no bullet points, no code blocks, no emojis. "
              "Keep it short (at most 5 sentences) unless the task is a translation; "
              "then give the full translation and nothing else.")
    try:
        answer = gaming.ask(prompt, timeout=180)
    except Exception as e:
        print("(clipboard question failed:", e, ")")
        return _say("I couldn't work on what you copied right now.")
    if not answer:
        return _say("I couldn't make sense of what you copied.")
    copied = set_text(answer)   # so you can paste the summary or translation
    print(f"(clipboard: {len(text)} characters{' (cut)' if cut else ''}, answer {'' if copied else 'NOT '}copied back)")
    if not copied:
        answer += " " + _say("I couldn't put this answer on your clipboard.")
    return answer
