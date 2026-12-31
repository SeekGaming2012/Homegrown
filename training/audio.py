"""Small helpers shared by record.py, train.py and measure.py."""
import glob
import os
import wave

import numpy as np

RATE = 16000
HERE = os.path.dirname(os.path.abspath(__file__))
RECORDINGS = os.path.join(HERE, "recordings")     # your voice: stays on your PC, never in git
DATA = os.path.join(HERE, "data")                 # downloads and other big files, never in git


def save(path, audio):
    """Write int16 audio to a wav file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(np.asarray(audio, dtype=np.int16).tobytes())


def load(path):
    with wave.open(path, "rb") as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (RATE, 1, 2):
            raise ValueError(f"{path} must be a 16 kHz mono 16-bit wav")
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)


def tune_recordings(folder):
    """The wav files that wake_tune.py made. folder: "wake_word" or "other"."""
    return sorted(glob.glob(os.path.join(os.path.dirname(HERE), "recordings", folder, "*.wav")))


def recordings(session, kind):
    """The wav files of one session ("train" or "test"). kind: "hey", "talk" or "room"."""
    return sorted(glob.glob(os.path.join(RECORDINGS, session, f"{kind}_*.wav")))


def find_speech(audio):
    """Where the speech starts and ends (in samples), or None if there is none."""
    step = RATE // 50                                        # 20 ms pieces
    x = np.asarray(audio, dtype=np.float32) / 32768
    pieces = x[:len(x) // step * step].reshape(-1, step)
    if not len(pieces):
        return None
    loud = np.sqrt((pieces ** 2).mean(axis=1))
    limit = max(3 * np.percentile(loud, 10), 0.08 * loud.max(), 0.0005)
    speech = np.flatnonzero(loud > limit)
    if len(speech) < 5:
        return None
    return int(speech[0]) * step, int(speech[-1] + 1) * step
