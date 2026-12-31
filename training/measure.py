"""Measure wake word models on your own test recordings, side by side.

    python training/measure.py                              the model Nova uses now, and the new one
    python training/measure.py wakewords/hey_nova.onnx ...   any models you like

It plays every recording through the same scoring as Nova (wakescore.py). It reports how many "Hey Nova"s each
model catches and how often it wakes up by accident, for several values of WAKE_THRESHOLD.
"""
import os
import sys

import numpy as np

from audio import DATA, HERE, RATE, load, recordings

sys.path.insert(0, os.path.dirname(HERE))
import config  # noqa: E402
from wake_tune import wake_ups  # noqa: E402
from wakescore import FRAME, Scorer  # noqa: E402

THRESHOLDS = (0.2, 0.3, 0.4, 0.5)
NEW = os.path.join(DATA, "hey_nova_new.onnx")
CURRENT = os.path.join(os.path.dirname(HERE), config.WAKE_WORD)
CHECK = os.path.join(DATA, "validation_set_features.npy")   # 11 hours of speech, music and noise


def scores(model, audio):
    """The wake word score for every 80 ms, scored exactly as Nova does it."""
    model.reset()
    scorer = Scorer(model)
    audio = audio.astype(np.float32) / 32768
    return np.array([scorer.score(audio[i:i + FRAME])[1] for i in range(0, len(audio) - FRAME + 1, FRAME)])


def with_lead_in(audio):
    """The detector needs a moment to start, so put 2 seconds of the clip's own quiet start before it."""
    quiet = audio[:RATE // 5]
    return np.concatenate([np.tile(quiet, 10), audio, np.tile(quiet, 5)])


def check_set_scores(path):
    """Score the 11 hours, which are stored as ready-made features and not as sound."""
    import onnxruntime
    session = onnxruntime.InferenceSession(path, providers=["CPUExecutionProvider"])
    name = session.get_inputs()[0].name
    features = np.load(CHECK, mmap_mode="r")
    windows = np.lib.stride_tricks.sliding_window_view(features, 16, axis=0).transpose(0, 2, 1)
    size = session.get_inputs()[0].shape[0]
    size = size if isinstance(size, int) else 4096          # built-in models take one at a time
    return np.concatenate([session.run(None, {name: windows[i:i + size].astype(np.float32)})[0].ravel()
                           for i in range(0, len(windows), size)])


def measure(path, clips, long):
    """Print one model's results. clips and long: {name: int16 audio}"""
    from openwakeword.model import Model
    model = Model(wakeword_models=[path], inference_framework="onnx")
    print(f"\n{os.path.relpath(path)}")
    print("  WAKE_THRESHOLD in config.py".ljust(44) + "".join(f"{t:>9}" for t in THRESHOLDS))

    def row(name, cells):
        print(f"  {name:<42}" + "".join(f"{c:>9}" for c in cells))

    best = {name: scores(model, with_lead_in(a)).max() for name, a in clips.items()}
    for group in sorted({n.split("_")[1] for n in best}) + ["ALL"]:
        s = np.array([v for n, v in best.items() if group in ("ALL", n.split("_")[1])])
        if len(s):
            row(f"caught, {group}", [f"{(s > t).sum()}/{len(s)}" for t in THRESHOLDS])
    for name, audio in long.items():
        s = scores(model, audio)
        row(f"woke by accident, {name} ({len(audio) / RATE / 60:.0f} min)",
            [wake_ups(s, t) for t in THRESHOLDS])
    if os.path.exists(CHECK):
        s = check_set_scores(path)
        row(f"woke by accident, others ({len(s) * 0.08 / 3600:.0f} hours)", [wake_ups(s, t) for t in THRESHOLDS])
    else:
        print("  (the 11 hours of other people's sound are downloaded by train.py)")


def main(paths):
    import openwakeword
    openwakeword.utils.download_models(["hey_jarvis"])      # also gets the parts every model needs
    clips = {os.path.basename(p)[:-4]: load(p) for p in recordings("test", "hey")}
    long = {os.path.basename(p)[:-4]: load(p) for kind in ("talk", "room") for p in recordings("test", kind)}
    if not clips:
        print("No test recordings yet. Make them with: python training/record.py test")
    for path in paths or [p for p in (CURRENT, NEW) if os.path.exists(p)]:
        measure(path, clips, long)


if __name__ == "__main__":
    main(sys.argv[1:])
