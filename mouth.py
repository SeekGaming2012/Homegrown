"""STEP 3: the mouth. Turns text into speech with Piper and plays it.

Test it on its own:  python mouth.py
"""
import threading
import wave

import numpy as np

from piper import PiperVoice

import config
import sounds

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
        rate = w.getframerate()
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return sounds.play(audio.astype(np.float32) / 32768, rate, STOP)

if __name__ == "__main__":
    speak("Hello! If you can hear me, the mouth works.")
