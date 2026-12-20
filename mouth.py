"""STEP 3: the mouth. Turns text into speech with Piper and plays it.

Test it on its own:  python mouth.py
"""
import threading
import time
import wave
import winsound  # built into Python on Windows

from piper import PiperVoice

import config

_voice = None
OUT_FILE = "reply.wav"


# Set this to make Nova stop talking right away (wake.py does that when you
# say the wake word while it's talking). Cleared again before the next answer.
STOP = threading.Event()


def speak(text):
    """Say text out loud. Returns False if it was interrupted."""
    global _voice
    if STOP.is_set():
        return False
    if _voice is None:
        _voice = PiperVoice.load(config.PIPER_VOICE)
    with wave.open(OUT_FILE, "wb") as wav_file:
        if hasattr(_voice, "synthesize_wav"):   # newer piper-tts
            _voice.synthesize_wav(text, wav_file)
        else:                                   # older piper-tts
            _voice.synthesize(text, wav_file)
    with wave.open(OUT_FILE, "rb") as w:
        seconds = w.getnframes() / float(w.getframerate())
    winsound.PlaySound(OUT_FILE, winsound.SND_FILENAME | winsound.SND_ASYNC)
    end = time.time() + seconds
    while time.time() < end:                  # wait, but stop early if interrupted
        if STOP.is_set():
            winsound.PlaySound(None, 0)       # cut the sound off
            return False
        time.sleep(0.05)
    return True


if __name__ == "__main__":
    speak("Hello! If you can hear me, the mouth works.")
