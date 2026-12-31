"""Temporary: does the wake word model load on Windows, and does it hear a Windows voice say Hey Nova?"""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.getcwd())
import openwakeword  # noqa: E402
from openwakeword.model import Model  # noqa: E402

import config  # noqa: E402
from wakescore import FRAME, Scorer  # noqa: E402

folder = tempfile.mkdtemp()
subprocess.run(["powershell", "-NoProfile", "-Command", r"""
Add-Type -AssemblyName System.Speech
$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$n = 0
foreach ($v in (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()) {
  foreach ($t in 'Hey Nova', 'Hey Nova.', 'What is the weather like tomorrow?', 'Hello, open the door please.') {
    foreach ($r in -2, 0, 2, 3, 4) {
      $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
      $s.SelectVoice($v.VoiceInfo.Name); $s.Rate = $r
      $s.SetOutputToWaveFile("%s\$n.wav", $f); $s.Speak($t); $s.Dispose()
      Add-Content -Encoding utf8 "%s\list.txt" "$n|$($v.VoiceInfo.Name)|$r|$t"; $n++
    } } }
""" % (folder, folder)], check=True)
openwakeword.utils.download_models(["hey_jarvis"])
MODELS = sys.argv[1:] or [config.WAKE_WORD]
models = [Model(wakeword_models=[path], inference_framework="onnx") for path in MODELS]
print("threshold", config.WAKE_THRESHOLD, *(f"{path} {os.path.getsize(path)} bytes" for path in MODELS), sep="\n")
rng = np.random.default_rng(0)


def best(audio, model):
    model.reset()
    scorer = Scorer(model)
    audio = np.concatenate([np.zeros(32000), audio, np.zeros(16000)]) + rng.normal(0, 0.0005, len(audio) + 48000)
    return max(scorer.score(audio[i:i + FRAME].astype(np.float32))[1] for i in range(0, len(audio) - FRAME + 1, FRAME))


print(*(f"{best(np.zeros(16000), m):.3f}" for m in models), " silence")
for line in open(os.path.join(folder, "list.txt"), encoding="utf-8-sig").read().splitlines():
    n, voice, rate, text = line.split("|")
    with wave.open(os.path.join(folder, n + ".wav")) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768
    print(*(f"{best(audio, m):.3f}" for m in models), f" {text!r}, {voice}, speed {rate}")

# The clips themselves, for scoring other models without Windows
import base64, io, tarfile  # noqa: E401, E402
packed = io.BytesIO()
with tarfile.open(fileobj=packed, mode="w:xz") as tar:
    tar.add(folder, "clips")
text = base64.b64encode(packed.getvalue()).decode()
print("CLIPS", len(text))
for i in range(0, len(text), 4000):
    print("CLIP:" + text[i:i + 4000])
