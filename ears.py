"""STEP 2: the ears. Records your mic and turns speech into text with Whisper.

Test it on its own:  python ears.py
"""
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

import config

SAMPLE_RATE = 16000
_model = None


def _get_model():
    global _model
    if _model is None:
        try:
            _model = WhisperModel(config.WHISPER_SIZE, device="cuda", compute_type="float16")
        except Exception:
            print("(GPU Whisper failed, using CPU - slower but works)")
            _model = WhisperModel(config.WHISPER_SIZE, device="cpu", compute_type="int8")
    return _model


def listen():
    """Record for RECORD_SECONDS and return the text you said."""
    print("Listening...")
    audio = sd.rec(int(config.RECORD_SECONDS * SAMPLE_RATE),
                   samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    segments, _ = _get_model().transcribe(np.squeeze(audio), language="en")
    return " ".join(s.text for s in segments).strip()


if __name__ == "__main__":
    input("Press Enter and say something...")
    print("You said:", listen())
