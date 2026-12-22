"""STEP 3: the mouth. Turns text into speech with Piper and plays it.

Test it on its own:  python mouth.py
"""
import glob
import io
import os
import threading
import wave

import numpy as np

from piper import PiperVoice

import config
import sounds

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
        with open(VOICE_CHOICE_FILE, encoding="utf-8") as f:
            path = f.read().strip()
        if os.path.exists(path):
            return path
    except OSError:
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


# Set this to make Nova stop talking right away (wake.py does that when you
# say the wake word while it's talking). Cleared again before the next answer.
STOP = threading.Event()
_making_speech = threading.Lock()     # Piper makes one sentence at a time (a reminder can come during an answer)


def speak(text, lang="en"):
    """Say text out loud. Returns False if it was interrupted."""
    if STOP.is_set():
        return False
    sound = io.BytesIO()
    with _making_speech, wave.open(sound, "wb") as wav_file:
        voice = _voice_for(lang)
        if hasattr(voice, "synthesize_wav"):    # newer piper-tts
            voice.synthesize_wav(text, wav_file)
        else:                                   # older piper-tts
            voice.synthesize(text, wav_file)
    sound.seek(0)
    with wave.open(sound, "rb") as w:
        rate = w.getframerate()
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return sounds.play(audio.astype(np.float32) / 32768, rate, STOP)

if __name__ == "__main__":
    speak("Hello! If you can hear me, the mouth works.")
