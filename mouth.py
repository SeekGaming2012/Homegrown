"""STEP 3: the mouth. Turns text into speech with Piper and plays it.

Test it on its own:  python mouth.py
"""
import wave
import winsound  # built into Python on Windows

from piper import PiperVoice

import config

_voice = None
OUT_FILE = "reply.wav"


def speak(text):
    global _voice
    if _voice is None:
        _voice = PiperVoice.load(config.PIPER_VOICE)
    with wave.open(OUT_FILE, "wb") as wav_file:
        if hasattr(_voice, "synthesize_wav"):   # newer piper-tts
            _voice.synthesize_wav(text, wav_file)
        else:                                   # older piper-tts
            _voice.synthesize(text, wav_file)
    winsound.PlaySound(OUT_FILE, winsound.SND_FILENAME)


if __name__ == "__main__":
    speak("Hello! If you can hear me, the mouth works.")
