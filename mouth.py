"""STEP 3: the mouth. Turns text into speech with Piper and plays it.

Test it on its own:  python mouth.py
"""
import contextlib
import glob
import io
import os
import re
import threading
import time
import wave

import numpy as np

from piper import PiperVoice

import aloud
import config
import sounds
import timing
from wakescore import has_wake_word

_voice = None
_voice_path = None
VOICE_CHOICE_FILE = "voice.txt"    # remembers which voice you picked (not uploaded to GitHub)

_ACCENTS = {"en_US": "American", "en_GB": "British", "ro_RO": "Romanian", "fr_FR": "French"}


def available_voices(lang="en"):
    """Piper voices in the models folder for one language: {friendly name: path}.
    A voice needs both its .onnx and its .onnx.json file."""
    voices = {}
    for path in sorted(glob.glob(os.path.join("models", "*.onnx"))):
        if not os.path.exists(path + ".json"):
            continue                       # e.g. a wake word model, not a voice
        base = os.path.basename(path)[:-5]                  # en_US-amy-medium
        if not base.startswith(lang + "_"):
            continue
        parts = base.split("-")
        name = parts[1].replace("_", " ").title() if len(parts) > 1 else base
        accent = _ACCENTS.get(parts[0], parts[0])
        voices[f"{name} ({accent})"] = path
    return voices


def _chosen_voice_path():
    try:
        with open(VOICE_CHOICE_FILE, encoding="utf-8-sig") as f:
            path = f.read().strip()
        if os.path.exists(path) and os.path.exists(path + ".json"):     # Piper needs both
            return path
    except (OSError, ValueError):     # ValueError: the file is damaged
        pass
    return config.PIPER_VOICE


def set_voice(path):
    """Switch to another voice and remember it for next time."""
    global _voice, _voice_path
    _voice = PiperVoice.load(path)
    _voice_path = path
    with open(VOICE_CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(path)


def current_voice_path():
    return _voice_path or _chosen_voice_path()


_other = {}   # loaded voices for other languages: {"ro": PiperVoice}


def _voice_for(lang):
    """English uses the voice you picked. Other languages use the first voice
    for that language in models/ (or the English one if there is none)."""
    global _voice, _voice_path
    if lang != "en":
        if lang not in _other:
            paths = list(available_voices(lang).values())
            _other[lang] = PiperVoice.load(paths[0]) if paths else None
            if not paths:
                print(f"(No {lang} voice in models/ - speaking with the English voice)")
        if _other[lang] is not None:
            return _other[lang]
    if _voice is None:
        _voice_path = _chosen_voice_path()
        _voice = PiperVoice.load(_voice_path)
    return _voice


def prepare(lang):
    """Load the voice for this language already, so the first answer doesn't have to wait for it."""
    try:
        with _making_speech:
            _voice_for(lang)
    except Exception as e:      # speak() has the same problem then, and there it counts
        print(f"(could not load the {lang} voice yet: {e})")


# Set this to make Nova stop talking right away (wake.py does that when you
# say the wake word while it's talking). Cleared again before the next answer.
STOP = threading.Event()


def hush():
    """Stop what Nova is saying by itself, like a reminder. Only if you can hear it already: a reminder that
    is stopped doesn't come back, and STOP would also silence the next thing Nova says."""
    if sounds.speaking:
        STOP.set()


_making_speech = threading.Lock()     # Piper makes one sentence at a time (a reminder can come during an answer)


ECHO_SECONDS = 1.0      # how long after a sentence the microphone can still hear it (Bluetooth speakers are late)
_echo_lock = threading.Lock()
_saying = 0             # sentences with the wake word that are being said right now
_echo_until = 0.0


def saying_wake_word():
    """Is Nova itself saying "Hey Nova" (or did it a moment ago)? Then the microphone hears Nova, not you."""
    return _saying > 0 or time.monotonic() < _echo_until


talking = contextlib.nullcontext      # tray.py replaces it: it makes the icon blue as long as Nova talks


def speak(text, lang="en"):
    """Say text out loud. Returns False if it was interrupted."""
    with talking():
        return _speak(text, lang)


def _speak(text, lang):
    global _saying, _echo_until
    if not has_wake_word(text):
        return _say(text, lang)
    # Sentence by sentence, so you can still interrupt all the other sentences by voice
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    if not any(map(has_wake_word, sentences)):      # "Hey! Nova"
        sentences = [text]
    for sentence in sentences:
        if not has_wake_word(sentence):
            finished = _say(sentence, lang)
        else:
            with _echo_lock:
                _saying += 1
            try:
                finished = _say(sentence, lang)
            finally:
                with _echo_lock:
                    _saying -= 1
                    _echo_until = time.monotonic() + ECHO_SECONDS
        if not finished:
            return False
    return True


def _say(text, lang):
    if STOP.is_set():
        return False
    timing.done("thinking")
    sound = io.BytesIO()
    with _making_speech, wave.open(sound, "wb") as wav_file:
        _voice_for(lang).synthesize_wav(aloud.for_voice(text, lang), wav_file)
    sound.seek(0)
    with wave.open(sound, "rb") as w:
        rate = w.getframerate()
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    timing.done("voice")
    return sounds.play(audio.astype(np.float32) / 32768, rate, STOP)

if __name__ == "__main__":
    speak("Hello! If you can hear me, the mouth works.")
