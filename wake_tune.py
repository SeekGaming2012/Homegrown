"""Find a good WAKE_THRESHOLD (config.py) from recordings of your own voice and room.

1. Quit Nova first (right-click the tray icon, Quit), or it wakes up while you record.
2. python wake_tune.py record     say "Hey Nova" after each beep, then a minute of anything else
3. python wake_tune.py            shows what every threshold would have caught, and suggests one

Record again another day or from another spot: new recordings are added to the old ones.
They stay in the recordings folder on your PC, and *.wav files are never uploaded to GitHub.
You can also put your own .wav files (16 kHz, mono, 16 bit) in the two folders.
"""
import glob
import os
import sys
import time
import wave

import numpy as np

import config
from wakescore import FRAME, Scorer

HERE = os.path.dirname(os.path.abspath(__file__))
SAID = os.path.join(HERE, "recordings", "wake_word")       # one "Hey Nova" in every file
OTHER = os.path.join(HERE, "recordings", "other")          # no "Hey Nova" at all
RATE = 16000
TIMES = 10                # how often you say it
SAY_SECONDS = 3
OTHER_SECONDS = 60
THRESHOLDS = [n / 20 for n in range(2, 19)]                # 0.10, 0.15 ... 0.90
AWAKE = 25                # chunks (2 seconds) after a wake-up that can't be a second one


# ---- recording (needs the microphone) ----

def _save(folder, audio):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, time.strftime("%Y%m%d_%H%M%S.wav"))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(np.squeeze(audio), -1, 1) * 32767).astype(np.int16).tobytes())


def record():
    import sounddevice as sd
    import sounds
    from ears import _input_device

    def take(seconds):
        """Beep, then record from the open mic."""
        sounds.beep((880, 150), tail=0.1)
        if stream.read_available:
            stream.read(stream.read_available)             # drop the beep
        return stream.read(int(seconds * RATE))[0]

    phrase = getattr(config, "WAKE_PHRASE", "Hey Nova")
    device = _input_device()
    print("Microphone:", sd.query_devices(device, "input")["name"])
    print(f'Say "{phrase}" once after each beep, {TIMES} times. Sit where you normally sit and talk normally.')
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", device=device) as stream:
        for n in range(1, TIMES + 1):
            print(f"  {n} of {TIMES}")
            _save(SAID, take(SAY_SECONDS))
        print(f'Now {OTHER_SECONDS} seconds of anything EXCEPT "{phrase}": talk, type, play a video or a game.')
        time.sleep(4)                                      # time to read that
        _save(OTHER, take(OTHER_SECONDS))
    print("Saved. Now run: python wake_tune.py")


# ---- trying the recordings (works anywhere) ----

def read_wav(path):
    with wave.open(path, "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
            raise ValueError("must be 16 kHz, mono, 16 bit")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def scores_of(detector, audio):
    """The (phrase, score) of every 80 ms, exactly as Nova would score them."""
    quiet = np.zeros(RATE, dtype=np.float32)               # the detector needs a second to start and to finish
    audio = np.concatenate([quiet, audio, quiet])
    detector.reset()
    scorer = Scorer(detector)
    return [scorer.score(audio[i:i + FRAME]) for i in range(0, len(audio) - FRAME + 1, FRAME)]


def wake_ups(scores, threshold):
    """How many times Nova would wake up."""
    count, asleep_from = 0, 0
    for i, score in enumerate(scores):
        if i >= asleep_from and score > threshold:
            count += 1
            asleep_from = i + AWAKE
    return count


def table(said, other):
    """[(threshold, wake words caught, accidental wake-ups)] from lists of scores, one per recording."""
    return [(t, sum(wake_ups(s, t) > 0 for s in said), sum(wake_ups(s, t) for s in other)) for t in THRESHOLDS]


def suggest(rows):
    """The best row: fewest accidental wake-ups first, then most wake words caught, then the safest (highest) number.
    None if even that one catches nothing."""
    row = min(rows, key=lambda row: (row[2], -row[1], -row[0]))
    return row if row[1] else None


def _score_folder(detector, folder):
    results = []
    for path in sorted(glob.glob(os.path.join(folder, "*.wav"))):
        try:
            scores = scores_of(detector, read_wav(path))
        except (ValueError, wave.Error, EOFError) as e:
            print(f"  {os.path.basename(path)}: skipped, {e}")
            continue
        phrase, best = max(scores, key=lambda s: s[1])
        print(f"  {os.path.basename(path)}: best {best:.2f} ({phrase})")
        results.append([score for _, score in scores])
    return results


def load_detector():
    """The same wake words as wake.py."""
    import openwakeword
    from openwakeword.model import Model
    openwakeword.utils.download_models()
    main = getattr(config, "WAKE_WORD", "hey_jarvis")
    extra = [w for w in getattr(config, "EXTRA_WAKE_WORDS", ["hey_jarvis"]) if w != main]
    return Model(wakeword_models=[main] + extra, inference_framework="onnx")


def report(detector):
    now = getattr(config, "WAKE_THRESHOLD", 0.3)
    print("Recordings with the wake word:")
    said = _score_folder(detector, SAID)
    print("Recordings without it:")
    other = _score_folder(detector, OTHER)
    if not said or not other:
        print("Both kinds of recordings are needed. First run: python wake_tune.py record")
        return
    rows = table(said, other)
    print(f"\nthreshold   caught (of {len(said)})   accidental wake-ups")
    for threshold, caught, accidents in rows:
        print(f"   {threshold:.2f}        {caught:3}               {accidents:3}")
    best = suggest(rows)
    if best is None:
        print("\nNo threshold works without accidental wake-ups. Lowering it won't help: check the microphone, "
              "or train a new wake word model (see README).")
    else:
        threshold, caught, accidents = best
        print(f"\nSuggestion: WAKE_THRESHOLD = {threshold:.2f} in config.py (now {now}), then restart Nova.\n"
              f"It catches {caught} of {len(said)}, with {accidents} accidental wake-ups.")


if __name__ == "__main__":
    os.chdir(HERE)
    if sys.argv[1:] == ["record"]:
        record()
    elif not sys.argv[1:]:
        report(load_detector())
    else:
        print(__doc__)
