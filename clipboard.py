"""Clipboard helper: Nova works with the text you copied (Ctrl+C).

"Summarise what I copied", "translate what I copied into Romanian",
"explain this code I copied". The answer is also put back on the clipboard,
so you can paste it (Ctrl+V). Everything stays on your PC.
"""
import ctypes
import re
import time
from ctypes import wintypes

import coding
import config
import emojis
import gaming

new_code = ""           # the code that was put on the clipboard last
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
    if gaming.coding:
        return _ask_coding_model(task, language_name)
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


# ---- Coding mode ----
def copy_code(code, complete):
    """Put code on the clipboard and return what to say about it."""
    global new_code
    new_code = code
    copied = set_text(re.sub(r"\r?\n", "\r\n", code))      # Windows' own line ends, for programs that need them
    print(f"(code: {len(code.splitlines())} lines, {'' if copied else 'NOT '}on the clipboard)")
    return (coding.COPIED if complete else coding.CUT_OFF) if copied else coding.NOT_COPIED


# Lines that only code has: a function, a tag, a call, SQL, or something gets a value
_CODE = re.compile(r"""^\s*(?:
        (?:async\s+)?(?:def|function|func|fn)\s*\w*\s*\( | class\s+\w+\s*(?:\(.*\))?\s*[:{]\s*$
      | from\s+[\w.]+\s+import\b | import\s+(?:[\w.]+;?|.*[{*"'].*|[\w.]+\s+as\s+\w+)\s*$ | \#include\b | <\?
      | (?:using|package)\s+[\w.:]+;\s*$ | (?:public|private|protected|static)\b.*(?:[{;=]|\w\()
      | (?:const|let|var)\s+[\w$\s,{}\[\]:<>|]+= | return\s+(?:\S+;\s*$|.*[=\[({+*/<>"])
      | (?:SELECT\s|INSERT\s+INTO|UPDATE\s+\S+\s+SET|DELETE\s+FROM|CREATE\s+(?:TABLE|VIEW|INDEX))
      | </?[a-zA-Z][\w-]*(?:\s[^>]*)?>|<!(?:--|doctype)
      | (?:await\s+|new\s+)?[\w.$]+\(.*\);?\s*$ | \$\w+\s*[-+*/.]?=
      | (?:[\w$*&:<>]+\s+)?[\w.\[\]$"']+\s*[-+*/|]?=\s*(?:
            ["'\[({]|.*(?:\w[(\[]|\w\.[a-z]|\s[-+*/]\s|;\s*$))
      | [a-z_][\w.]*(?:\[.*\])?\s*[-+*/|]?=\s*[\w.-]+\s*$
    )|^.*(?:\)|=>|else|try|do)\s*\{\s*$|^\s*\}[\s;,)]*$""", re.VERBOSE)
# Lines that code has a lot too, but normal text now and then: "Total = 25 lei", "Dear Ana:", "See you;"
_MAYBE_CODE = re.compile(r"""[{};]\s*$ | \w\(.*\)\s*$ | ^\s*(?:
        (?:if|elif|else|for|while|try|except|with)\b.*:\s*(?:\#.*)?$ | return\b | // | /\* | \#\s | @\w
      | (?:FROM|WHERE|GROUP|ORDER|HAVING|JOIN|SET)\s | [\w.\[\]$:]+\s*[-+*/|]?=\s*\S)""", re.VERBOSE)


def _is_code(text):
    """Is this code, and not normal text? Then at least one line can't be anything else, and many look like code."""
    lines = [line[:200] for line in text.splitlines() if line.strip()]
    sure = sum(bool(_CODE.search(line)) for line in lines)
    maybe = sum(bool(_MAYBE_CODE.search(line) and not _CODE.search(line)) for line in lines)
    return sure > 0 and sure + maybe >= 0.4 * len(lines)


def _ask_coding_model(task, language_name):
    """The same as ask(), for the coding model. If it writes code, only that goes on the clipboard, and isn't read out."""
    import brain                # imported here because brain.py imports this file

    def say(text):
        return brain.translate(text, brain._lang)

    text = get_text().strip()
    if not text:
        return say("Your clipboard is empty, or it has a picture instead of text. Copy some text first.")
    # This model remembers more. Half of it, because the changed code has to fit too
    limit = max(MAX_CHARS, config.CODING_CONTEXT // 2)
    cut = len(text) > limit
    prompt = (f"The user copied this text:\n<<<\n{text[:limit]}\n>>>\n"
              + ("(The text was too long and has been cut off here.)\n" if cut else "")
              + f"Task: {task or 'Summarise this.'}\n"
              f"Answer in {language_name}, unless the task asks for another language. Never use emojis.\n"
              "If the task is to write, change or fix code: say in one or two sentences what you did, and then "
              "give the complete code in one ``` block. The code is not read out loud, everything else is, so use "
              "words there and not signs like <=.\n"
              "For any other task, like explaining code: no code, no markdown and no bullet points. "
              "Keep it short (at most 5 sentences) unless the task is a translation; then give only the full "
              "translation, without the original text.\n"
              # Again at the end: the task is often in English, and then the model forgot this
              + (f"Don't forget to answer in {language_name}, unless the task asks for another language."
                 if language_name != "English" else ""))
    try:       # in pieces, because long code takes longer than one request may wait
        answer = "".join(coding.stream([{"role": "user", "content": prompt}]))
    except Exception as e:
        print("(clipboard question failed:", e, ")")
        return say("I couldn't work on what you copied right now.")
    answer, code, complete = coding.code_blocks(answer)
    answer = emojis.strip(answer).strip()
    if code and answer and coding.only_asks(task or ""):        # keep what you copied
        print("(left out the code: you only asked a question)")
        code, answer = "", answer.replace("`", "")
    if code:
        return f"{answer.replace('`', '')} {say(copy_code(code, complete and not cut))}".strip()
    if not answer:
        return say("I couldn't make sense of what you copied.")
    if _is_code(text):          # keep it: "now make it shorter" needs the code, not the explanation
        return answer
    if not set_text(answer):    # so you can paste the summary or translation
        answer += " " + say("I couldn't put this answer on your clipboard.")
    return answer
