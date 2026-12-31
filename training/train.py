"""Teach the "Hey Nova" model that Nova uses now to recognise your voice.

    pip install torch onnx
    python training/train.py

Needs the recordings from "python training/record.py train" (and also uses those of wake_tune.py). Everything runs on your PC (no graphics
card needed). The first run downloads about 1.3 GB. The new model is saved as
training/data/hey_nova_new.onnx, so nothing changes in Nova until you copy it to models/
and set WAKE_WORD in config.py. (Not to wakewords/: that folder is on GitHub, and the model is made from your voice.)
Compare it with the current one: python training/measure.py

It starts from wakewords/hey_nova.onnx, which already knows many computer voices, and adds yours.
"""
import argparse
import ast
import os
import sys

import numpy as np
import requests

from audio import DATA, RATE, find_speech, load, recordings, tune_recordings
from measure import CHECK, CURRENT, NEW, wake_ups

VOICES = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/libritts_r/medium/"
VOICE = "en_US-libritts_r-medium.onnx"          # one file with 904 different speakers
FEATURES = "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/"
# 2000 hours of other people's speech, music and noise, as ready-made features. We only take a part.
OTHERS = "openwakeword_features_ACAV100M_2000_hrs_16bit.npy"
OTHERS_ROWS = 330_000                            # of 2 seconds each: about 180 hours, 1 GB
HARDEST = 40_000                                 # pieces of it that sound the most like Hey Nova
LR = 3e-4
ACCIDENT = 20                                    # how much worse waking up by accident is than missing you
KEEP = 1.0                                       # how much the model must stay as it was for everything else

CLIP = 2 * RATE                                  # the model looks at the last 2 seconds
WAKE = ["Hey Nova.", "Hey Nova!", "Hey, Nova.", "Hey Nova?", "hey nova"]
NOT_WAKE = ["Hey Nora.", "Hey Noah.", "Hey Nola.", "Hey, no.", "Hey, now.", "Hey.", "Nova.", "Hey, over there.",
            "Hey Google.", "Hey Jarvis.", "Hello Nova.", "Okay Nova.", "Supernova.", "Casanova.", "Bossa nova.",
            "They know her.", "Hey, no worries.", "Hey, know what?", "A new sofa.", "Hey Rover.", "Hey Nina.",
            "Hey mama.", "Hey, no way.", "Nova is my assistant.", "Hey, move over.", "Stay over.", "Say no more.",
            "I moved to Nova Scotia.", "Hey November.", "Hey, not now.", "Heino.", "He never does that.",
            "Hey Ava.", "Hey Rosa.", "Hey Norma.", "Hey Nolan.", "Hey Oliver.", "Hey Laura.", "Hey, never mind.",
            "Hey, over here.", "Say Nora.", "Play Nova.", "Oh no.", "Innovation.", "Game over.", "Hangover.", "Novel."]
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


def start_from(path):
    """The model in an .onnx file, ready to be trained further."""
    import onnx
    import torch
    from torch import nn
    layers = [nn.Flatten()]
    numbers = [torch.from_numpy(onnx.numpy_helper.to_array(i).copy()) for i in onnx.load(path).graph.initializer]
    for weight, bias in zip(numbers[::2], numbers[1::2]):
        if weight.dim() == 2:
            layer = nn.Linear(weight.shape[1], weight.shape[0])
        else:
            layer = nn.LayerNorm(len(weight))
        with torch.no_grad():
            layer.weight.copy_(weight)
            layer.bias.copy_(bias)
        layers += [layer] if weight.dim() == 2 else [layer, nn.ReLU()]
    return nn.Sequential(*layers)


def fit(model, mine, yes, no, other, mine_check, other_check, steps, seed):
    """Train the model further on your voice (mine). Returns the best version of it.

    It must not forget what it knows: other voices (yes) may not score lower than they do now, and other
    sounds (no, other) not higher. Then it goes back towards the model from the start, as far as that is
    good for the balance between hearing you and waking up by accident."""
    import copy
    import torch
    from torch.nn import functional
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    start = copy.deepcopy(model)
    mine, yes, no, mine_check = (torch.from_numpy(a) for a in (mine, yes, no, mine_check))
    no, no_check = no[len(no) // 10:], no[:len(no) // 10]
    # Nova listens every 80 ms, so look at every position in the stream, not only once per 2 seconds
    other = np.lib.stride_tricks.sliding_window_view(other.reshape(-1, 96), 16, axis=0)
    listen = np.lib.stride_tricks.sliding_window_view(other_check.reshape(-1, 96), 16, axis=0)
    hours = len(listen) * 0.08 / 3600

    def windows(source, which):
        return torch.from_numpy(source[which].transpose(0, 2, 1).astype(np.float32))

    def scores(source, step=1):
        with torch.no_grad():
            parts = [model(windows(source, slice(i, i + 8192 * step, step)))
                     for i in range(0, len(source), 8192 * step)]
            return torch.sigmoid(torch.cat(parts)).numpy().ravel()

    def check(name):
        """How good the model is: 1 more accident per hour is as bad as missing you 10% more often."""
        with torch.no_grad():
            caught, similar = ((torch.sigmoid(model(x)) > 0.3).float().mean().item() for x in (mine_check, no_check))
        accidents = wake_ups(scores(listen), 0.3) / hours
        print(f"  {name}: catches {caught:.1%} of you, wakes up for {similar:.1%} of the other sounds and "
              f"{accidents:.2f} times per hour", flush=True)
        return caught - similar - 0.1 * accidents

    best, best_score = start.state_dict(), check("now")
    hard = np.sort(np.argsort(scores(other, 3))[-HARDEST:]) * 3
    optimizer = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-3)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, LR, total_steps=steps)
    for step in range(steps):
        x = torch.cat([mine[torch.randint(len(mine), (256,))], yes[torch.randint(len(yes), (256,))],
                       no[torch.randint(len(no), (512,))], windows(other, rng.integers(len(other), size=1024)),
                       windows(other, hard[rng.integers(len(hard), size=512)])])
        y = torch.zeros(len(x))
        y[:512] = 1
        with torch.no_grad():
            before = start(x).squeeze(1)
        out = model(x).squeeze(1)
        wrong = functional.binary_cross_entropy_with_logits(out, y, reduction="none")
        worse = functional.relu(torch.where(y == 1, before - out, out - before))
        loss = wrong[:512].mean() + ACCIDENT * wrong[512:].mean() + KEEP * worse[256:].mean()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        schedule.step()
        if step % 500 == 499:
            print(f"  step {step + 1} of {steps}", flush=True)
    old, new = start.state_dict(), copy.deepcopy(model.state_dict())
    for part in (0.2, 0.4, 0.6, 0.8, 1.0):
        mixed = {k: old[k] + part * (new[k] - old[k]) for k in old}
        model.load_state_dict(mixed)
        score = check(f"{part:.0%} new")
        if score > best_score:
            best, best_score = mixed, score
    model.load_state_dict(best)
    return model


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
    if len(mine) < 5:
        sys.exit("Not enough recordings yet. Make them first: python training/record.py train")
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

    # Every fifth recording is kept apart, to choose the best version of the model
    mine_check = [vary(c, rng, pool) for c in mine[::5] for _ in range(20)]
    mine = [c for i, c in enumerate(mine) if i % 5]
    mine = [vary(mine[i % len(mine)], rng, pool) for i in range(args.voices * 2)]
    yes = [vary(c, rng, pool) for c in wake]
    no = [vary(c, rng, pool) for c in not_wake for _ in range(2)]
    for source in talk + room:
        starts = rng.integers(len(source) - CLIP, size=len(source) // (RATE // 2))
        no += [vary(source[s:s + CLIP], rng, pool, whole=True) for s in starts]
    print(f"  {len(mine) + len(yes)} times Hey Nova, {len(no)} times something else")

    print("Training")
    last = len(other) // 10                      # the last part is only for checking
    model = fit(start_from(CURRENT), features(mine), features(yes), features(no), other[:-last],
                features(mine_check), other[-last:], args.steps, args.seed)
    export(model, NEW)
    print(f"\nSaved {os.path.relpath(NEW)}\nNow compare it: python training/measure.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--voices", type=int, default=3000, help="how many computer voice clips of each kind")
    parser.add_argument("--steps", type=int, default=2500)
    parser.add_argument("--seed", type=int, default=0)
    main(parser.parse_args())
