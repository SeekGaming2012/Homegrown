"""How much a piece of audio sounds like the wake word. Used by wake.py, and by
wake_tune.py, which tries your own recordings. Needs no microphone and no Windows.
"""
import re
from collections import deque

import numpy as np

import config

FRAME = 1280            # 80 ms of audio at 16 kHz - what openWakeWord expects
REMEMBER_LOUDNESS = 25  # chunks (2 seconds): longer than "Hey Nova", so the boost stays steady while you
                        # say it, but a slammed door is forgotten 2 seconds later

# Every phrase that can wake Nova, for finding it in what Nova itself is about to say
_PHRASES = [getattr(config, "WAKE_PHRASE", "Hey Jarvis"), "hey_jarvis", *getattr(config, "EXTRA_WAKE_WORDS", [])]
_WAKE_WORD = re.compile("|".join(r"\b" + r"[\W_]+".join(map(re.escape, re.findall(r"[^\W_]+", p))) + r"\b"
                                 for p in _PHRASES), re.IGNORECASE)


def has_wake_word(text):
    """Would saying this text out loud sound like the wake word?"""
    return bool(_WAKE_WORD.search(text))


def load_wake_words(Model, main, extra):
    """The detector, and the backup wake words in it. A wrong backup is only left out, but a wrong main one is an error."""
    def load(*words):
        return Model(wakeword_models=list(words), inference_framework="onnx")

    try:
        return load(main, *extra), extra
    except Exception:
        if not extra:
            raise
    load(main)                           # this is the error if the main one is wrong
    good = []
    for word in extra:
        try:
            load(word)
            good.append(word)
        except Exception as e:           # e.g. a name that isn't a built-in wake word
            print(f"(Backup wake word '{word}' could not be loaded: {e} - continuing without it)")
    return load(main, *good), good


class Scorer:
    """Scores the mic audio chunk by chunk. Quiet mics are boosted first."""

    def __init__(self, detector):
        self.detector = detector
        self.peaks = deque(maxlen=REMEMBER_LOUDNESS)
        self.level = 0.0       # loudest moment of the last 2 seconds
        self.gain = 1.0        # the boost

    def score(self, audio):
        """Returns the phrase it sounds most like ("Hey Nova") and how much (0 to 1)."""
        audio = np.squeeze(audio)
        self.peaks.append(float(np.abs(audio).max()))
        self.level = max(self.peaks)
        # Aim for loud speech around half of full volume. Only boost, never turn down
        self.gain = min(8.0, max(1.0, 0.5 / self.level)) if self.level > 0.003 else 1.0
        pcm = (np.clip(audio * self.gain, -1, 1) * 32767).astype(np.int16)
        scores = self.detector.predict(pcm)
        name = max(scores, key=scores.get)
        return name.replace("_", " ").title(), float(scores[name])
