"""Train a new "Hey Nova" model on your own voice plus 900 computer voices.

    pip install torch onnx
    python training/train.py

Needs the recordings from "python training/record.py train" (and also uses those of wake_tune.py). Everything runs on your PC (no graphics
card needed). The first run downloads about 1.3 GB. The new model is saved as
training/data/hey_nova_new.onnx, so nothing changes in Nova until you copy it to models/
and set WAKE_WORD in config.py. (Not to wakewords/: that folder is on GitHub, and the model is made from your voice.)
Compare it with the current one: python training/measure.py
"""
import argparse
import ast
import os
import sys

import numpy as np
import requests

from audio import DATA, RATE, find_speech, load, recordings, tune_recordings
from measure import CHECK, NEW, wake_ups

VOICES = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/libritts_r/medium/"
VOICE = "en_US-libritts_r-medium.onnx"          # one file with 904 different speakers
FEATURES = "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/"
# 2000 hours of other people's speech, music and noise, as ready-made features. We only take a part.
OTHERS = "openwakeword_features_ACAV100M_2000_hrs_16bit.npy"
OTHERS_ROWS = 330_000                            # of 2 seconds each: about 180 hours, 1 GB
OTHERS_AT_ONCE = 2048                            # pieces of it in every training step
PENALTY = 300                                    # how much worse an accident is than a miss, at the end

CLIP = 2 * RATE                                  # the model looks at the last 2 seconds
WAKE = ["Hey Nova.", "Hey Nova!", "Hey, Nova.", "Hey Nova?", "hey nova"]
NOT_WAKE = ["Hey Nora.", "Hey Noah.", "Hey Nola.", "Hey, no.", "Hey, now.", "Hey.", "Nova.", "Hey, over there.",
            "Hey Google.", "Hey Jarvis.", "Hello Nova.", "Okay Nova.", "Supernova.", "Casanova.", "Bossa nova.",
            "They know her.", "Hey, no worries.", "Hey, know what?", "A new sofa.", "Hey Rover.", "Hey Nina.",
            "Hey mama.", "Hey, no way.", "Nova is my assistant.", "Hey, move over.", "Stay over.", "Say no more.",
            "I moved to Nova Scotia.", "Hey November.", "Hey, not now.", "Heino.", "He never does that."]
TALK = ["Can you pass me the salt, please? I think it is on the other table.",
        "The weather was terrible yesterday, so we stayed home and watched a film.",
        "I will call you back in ten minutes, I am in the middle of a game.",
        "Did you see what happened in the second half? That was never a penalty."]


# --- Downloads -------------------------------------------------------------------------------

def download(url, path, first_bytes=None):
    """Download a file, or only its first part. Continues a download that was cut off."""
    if os.path.exists(path):
        return path
    part = path + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if not first_bytes or have < first_bytes:
        headers = {"Range": f"bytes={have}-{first_bytes - 1 if first_bytes else ''}"}
        with requests.get(url, headers=headers, stream=True, timeout=60) as r:
            r.raise_for_status()
            if r.status_code != 206:             # the server starts from the beginning
                have = 0
            total = have + int(r.headers.get("content-length", 0))
            with open(part, "ab" if have else "wb") as f:
                for piece in r.iter_content(1 << 20):
                    f.write(piece)
                    have += len(piece)
                    print(f"\r  {os.path.basename(path)}: {have / 1e6:.0f} of {total / 1e6:.0f} MB",
                          end="", flush=True)
        print()
    os.replace(part, path)
    return path


def others():
    """The first part of the big features file, as an array of (rows, 16, 96)."""
    path = os.path.join(DATA, "others.part_of_npy")
    if not os.path.exists(path):
        head = requests.get(FEATURES + OTHERS, headers={"Range": "bytes=0-1023"}, timeout=60)
        head.raise_for_status()
        start = 10 + int.from_bytes(head.content[8:10], "little")     # where the numbers start
        shape = ast.literal_eval(head.content[10:start].decode())
        if shape["descr"] != "<f2" or shape["shape"][1:] != (16, 96) or shape["fortran_order"]:
            raise ValueError(f"The file at {FEATURES} has changed: {shape}")
        download(FEATURES + OTHERS, path, start + OTHERS_ROWS * 16 * 96 * 2)
    with open(path, "rb") as f:
        start = 10 + int.from_bytes(f.read(10)[8:10], "little")
    return np.memmap(path, dtype="<f2", mode="r", offset=start, shape=(OTHERS_ROWS, 16, 96))


# --- Sounds ----------------------------------------------------------------------------------

def speak_all(name, texts, count, rng):
    """Say the texts with random computer voices. Returns a list of int16 clips, kept for next time."""
    path = os.path.join(DATA, f"spoken_{name}_{count}.npz")
    if os.path.exists(path):
        with np.load(path) as f:
            return np.split(f["audio"], f["ends"][:-1])
    from piper import PiperVoice, SynthesisConfig
    voice = PiperVoice.load(os.path.join(DATA, VOICE))
    speakers = voice.config.num_speakers
    clips = []
    for i in range(count):
        how = SynthesisConfig(speaker_id=int(rng.integers(speakers)), length_scale=rng.uniform(0.7, 1.35),
                              noise_scale=rng.uniform(0.4, 1.0), noise_w_scale=rng.uniform(0.5, 1.1))
        parts = list(voice.synthesize(texts[i % len(texts)], how))
        sound = np.concatenate([p.audio_int16_array for p in parts])
        clips.append(resample(sound, RATE / parts[0].sample_rate).astype(np.int16))
        if i % 100 == 99:
            print(f"\r  computer voices, {name}: {i + 1} of {count}", end="", flush=True)
    print()
    part = path + ".part.npz"                    # so a file that was cut off is never used
    np.savez(part, audio=np.concatenate(clips), ends=np.cumsum([len(c) for c in clips]))
    os.replace(part, path)
    return clips


def resample(x, factor):
    """Make a sound longer (factor above 1) or shorter. The pitch changes with it."""
    from scipy.signal import resample_poly
    up, down = round(factor * 441), 441
    return np.clip(resample_poly(x.astype(np.float32), up, down), -32768, 32767)


def noise(rng, pool):
    """2 seconds of noise: something from your room, other voices, or hiss and hum."""
    if pool and rng.random() < 0.75:
        source = pool[rng.integers(len(pool))]
        at = rng.integers(max(1, len(source) - CLIP))
        return np.resize(source[at:at + CLIP], CLIP).astype(np.float32)
    spectrum = np.fft.rfft(rng.normal(size=CLIP))
    spectrum[1:] /= np.arange(1, len(spectrum)) ** rng.uniform(0, 1)      # from hiss to rumble
    return np.fft.irfft(spectrum, CLIP).astype(np.float32)


def vary(clip, rng, pool, whole=False):
    """One training example of 2 seconds: the clip in another room, with noise and another volume.
    A short clip ends at most a quarter of a second before the end, as when you have just said it.
    whole: the clip is a piece of a long recording and already fills the 2 seconds."""
    x = clip.astype(np.float32)
    if not whole:
        x = resample(x, rng.uniform(0.92, 1.08))
    if rng.random() < 0.5:                                                 # an echoing room
        length = int(rng.uniform(0.1, 0.5) * RATE)
        echo = rng.normal(size=length) * np.exp(-6.9 * np.arange(length) / length) * rng.uniform(0.02, 0.15)
        echo[0] = 1
        x = np.convolve(x, echo)[:len(x)].astype(np.float32)
    if whole:
        out = x
    else:
        out = np.zeros(CLIP, dtype=np.float32)
        end = CLIP - int(rng.integers(RATE // 4))
        x = x[-end:]
        out[end - len(x):end] = x
    if rng.random() < 0.8:
        n = noise(rng, pool)
        strength = np.sqrt((x ** 2).mean()) / (np.sqrt((n ** 2).mean()) + 1e-6)
        out = out + n * strength * 10 ** (-rng.uniform(3, 30) / 20)
    # wakescore.py boosts quiet mics to about half volume, but at most 8 times
    out *= 32767 * rng.choice([rng.uniform(0.3, 0.7), rng.uniform(0.02, 1.0)]) / (np.abs(out).max() + 1e-6)
    return out.astype(np.int16)


def trimmed(audio):
    """Only the part with speech."""
    speech = find_speech(audio)
    return audio if speech is None else audio[speech[0]:speech[1]]


def long_enough(paths):
    """Load the long recordings. One of 2 seconds or less has no pieces to train on."""
    sounds = []
    for path in paths:
        audio = load(path)
        if len(audio) > CLIP:
            sounds.append(audio)
        else:
            print(f"  skipped {os.path.basename(path)}: it must be longer than 2 seconds")
    return sounds


# --- Training --------------------------------------------------------------------------------

def features(examples):
    """What the model sees: (examples, 16, 96)."""
    from openwakeword.utils import AudioFeatures
    maker = AudioFeatures(inference_framework="onnx", ncpu=os.cpu_count())
    return maker.embed_clips(np.stack(examples), batch_size=256, ncpu=os.cpu_count()).astype(np.float32)


def fit(yes, no, other, yes_check, other_check, steps, seed, penalty=PENALTY):
    """Train the same small network as the current model. Returns the best version of it.

    Accidents get a heavier penalty as the training goes on. The version that is kept catches the most
    of yes_check, among those that rarely wake up on other_check."""
    import torch
    from torch import nn
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    model = nn.Sequential(nn.Flatten(), nn.Linear(16 * 96, 128), nn.LayerNorm(128), nn.ReLU(), nn.Linear(128, 1))
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 1e-3, total_steps=steps)
    yes, no, yes_check = (torch.from_numpy(a) for a in (yes, no, yes_check))
    # Nova listens every 80 ms, so look at every position in the stream, not only once per 2 seconds
    other = np.lib.stride_tricks.sliding_window_view(other.reshape(-1, 96), 16, axis=0)
    listen = np.lib.stride_tricks.sliding_window_view(other_check.reshape(-1, 96), 16, axis=0)
    hours = len(listen) * 0.08 / 3600

    def accidents_per_hour():
        p = np.concatenate([torch.sigmoid(model(windows(listen, slice(i, i + 8192)))).numpy().ravel()
                            for i in range(0, len(listen), 8192)])
        return wake_ups(p, 0.3) / hours

    def windows(source, which):
        return torch.from_numpy(source[which].transpose(0, 2, 1).astype(np.float32))

    best, best_score = None, None
    for step in range(steps):
        rows = np.sort(rng.integers(len(other), size=OTHERS_AT_ONCE))
        x = torch.cat([yes[torch.randint(len(yes), (256,))], no[torch.randint(len(no), (256,))],
                       windows(other, rows)])
        y = torch.zeros(len(x))
        y[:256] = 1
        out = model(x).squeeze(1)
        loss = nn.functional.binary_cross_entropy_with_logits(out, y, reduction="none")
        with torch.no_grad():                     # only learn from what is not perfect yet
            p = torch.sigmoid(out)
            weight = torch.where(y == 1, (p < 0.999).float(), (p > 0.001).float() * (1 + penalty * step / steps))
        loss = (loss * weight).sum() / weight.sum().clamp(min=1)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        schedule.step()
        if step >= steps // 2 and step % 500 == 499 or step == steps - 1:
            model.eval()
            with torch.no_grad():
                caught = (torch.sigmoid(model(yes_check)) > 0.3).float().mean().item()
                accidents = accidents_per_hour()
            model.train()
            score = caught - 0.1 * max(0.0, accidents - 0.5)      # 1 more accident per hour = 10% fewer caught
            if best_score is None or score >= best_score:
                best_score = score
                best = {k: v.clone() for k, v in model.state_dict().items()}
            print(f"  step {step + 1}: catches {caught:.1%}, {accidents:.2f} accidents per hour", flush=True)
    model.load_state_dict(best)
    return model.eval()


def export(model, path):
    import torch
    torch.onnx.export(torch.nn.Sequential(model, torch.nn.Sigmoid()), torch.zeros(1, 16, 96), path,
                      input_names=["input"], output_names=["output"], opset_version=17, dynamo=False,
                      dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}})


def main(args):
    import openwakeword
    os.makedirs(DATA, exist_ok=True)
    rng = np.random.default_rng(args.seed)
    mine = [load(p) for p in recordings("train", "hey") + tune_recordings("wake_word")]
    mine = [trimmed(a) for a in mine if find_speech(a) is not None]
    if not mine and not args.without_my_voice:
        sys.exit("No recordings yet. Make them first: python training/record.py train")
    talk = long_enough(recordings("train", "talk"))
    room = long_enough(recordings("train", "room") + tune_recordings("other"))

    print("Downloading what is missing")
    openwakeword.utils.download_models(["hey_jarvis"])
    for file in (VOICE, VOICE + ".json"):
        download(VOICES + file, os.path.join(DATA, file))
    download(FEATURES + "validation_set_features.npy", CHECK)
    other = others()

    print("Making the examples")
    wake = [trimmed(c) for c in speak_all("wake", WAKE, args.voices, rng)]
    not_wake = [trimmed(c) for c in speak_all("not_wake", NOT_WAKE, args.voices, rng)]
    chatter = speak_all("talk", TALK, 200, rng)
    pool = [a for a in room + chatter if len(a) >= CLIP]

    # Every fifth clip is kept apart, to choose the best version of the model
    def split(clips):
        return [c for i, c in enumerate(clips) if i % 5], clips[::5]

    (mine_train, mine_check), (wake_train, wake_check) = split(mine), split(wake)
    yes = [vary(c, rng, pool) for c in wake_train for _ in range(2)]
    if mine_train:                               # your voice counts as much as all computer voices together
        yes += [vary(mine_train[i % len(mine_train)], rng, pool) for i in range(len(yes))]
    yes_check = [vary(c, rng, pool) for c in (mine_check * 10 if mine else wake_check)]
    no = [vary(c, rng, pool) for c in not_wake for _ in range(2)]
    for source in talk + room:
        starts = rng.integers(len(source) - CLIP, size=len(source) // (RATE // 2))
        no += [vary(source[s:s + CLIP], rng, pool, whole=True) for s in starts]
    print(f"  {len(yes)} times Hey Nova, {len(no)} times something else")
    yes, no, yes_check = features(yes), features(no), features(yes_check)

    print("Training")
    last = len(other) // 10                      # the last part is only for checking
    model = fit(yes, no, other[:-last], yes_check, other[-last:], args.steps, args.seed)
    export(model, NEW)
    print(f"\nSaved {os.path.relpath(NEW)}\nNow compare it: python training/measure.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--without-my-voice", action="store_true", help="only use the computer voices")
    parser.add_argument("--voices", type=int, default=4000, help="how many computer voice clips of each kind")
    parser.add_argument("--steps", type=int, default=14000)
    parser.add_argument("--seed", type=int, default=0)
    main(parser.parse_args())
