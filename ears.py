"""STEP 2: the ears. Records your mic and turns speech into text with Whisper.

Test it on its own:  python ears.py
"""
import glob
import os
import site
import sys


def _add_nvidia_dlls():
    """On Windows, let Whisper find NVIDIA's GPU libraries if they were pip-installed."""
    if sys.platform != "win32":
        return
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]


_add_nvidia_dlls()

import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

import config  # noqa: E402

SAMPLE_RATE = 16000
_model = None
_on_gpu = False


def _load(gpu):
    global _model, _on_gpu
    if gpu:
        _model = WhisperModel(config.WHISPER_SIZE, device="cuda", compute_type="float16")
        _on_gpu = True
    else:
        _model = WhisperModel(config.WHISPER_SIZE, device="cpu", compute_type="int8")
        _on_gpu = False


def _transcribe(audio):
    # Hint words help Whisper spell names right (e.g. "FC 27" instead of "AC27")
    hints = getattr(config, "WHISPER_HINTS", "Jarvis, Spotify, Steam, FC 27, Phasmophobia")
    segments, _ = _model.transcribe(audio, language="en", initial_prompt=hints)
    return " ".join(s.text for s in segments).strip()


def _input_device():
    """Find the mic whose name contains config.INPUT_DEVICE (None = Windows default)."""
    wanted = getattr(config, "INPUT_DEVICE", None)
    if not wanted:
        return None
    for i, dev in enumerate(sd.query_devices()):
        if wanted.lower() in dev["name"].lower() and dev["max_input_channels"] > 0:
            return i
    print(f"(No mic matching '{wanted}' found, using the default one)")
    return None


def listen():
    """Record for RECORD_SECONDS and return the text you said."""
    if _model is None:
        try:
            _load(gpu=True)
        except Exception:
            print("(GPU Whisper not available, using CPU)")
            _load(gpu=False)

    print("Listening...")
    audio = sd.rec(int(config.RECORD_SECONDS * SAMPLE_RATE),
                   samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                   device=_input_device())
    sd.wait()
    audio = np.squeeze(audio)

    try:
        return _transcribe(audio)
    except RuntimeError:
        if not _on_gpu:
            raise
        # GPU loaded but its libraries are missing -> switch to CPU for good
        print("(GPU Whisper failed, switching to CPU)")
        _load(gpu=False)
        return _transcribe(audio)


if __name__ == "__main__":
    input("Press Enter and say something...")
    print("You said:", listen())
