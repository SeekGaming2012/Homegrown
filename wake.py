"""STEP 5: wake word. Runs in the background and waits for you to say the wake word.

Say "Hey Jarvis" -> it beeps -> say your command -> it answers.
Test it:          python wake.py
Run it hidden:    pythonw wake.py   (no terminal window)
"""
import os
import sys
import winsound

# Always work from this project's folder (needed when started from the Startup folder)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# With pythonw there is no terminal, so write messages and errors to a log file instead
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open("homegrown.log", "a", buffering=1, encoding="utf-8")

# Only allow ONE copy of Jarvis to run (double-clicking the shortcut twice used to start two)
import ctypes
_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "HomegrownJarvisSingleInstance")
if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
    print("Jarvis is already running - not starting a second copy.")
    sys.exit(0)

import numpy as np
import openwakeword
import sounddevice as sd
from openwakeword.model import Model

import brain
import config
from ears import _input_device, listen
from mouth import speak

FRAME = 1280          # 80 ms of audio at 16 kHz - what openWakeWord expects
THRESHOLD = 0.6       # raise it (max 1.0) if it wakes up by accident, lower it if it misses you
HITS_NEEDED = 3       # how many 80 ms chunks in a row must sound like the wake word

openwakeword.utils.download_models()  # only downloads the first time
detector = Model(wakeword_models=[getattr(config, "WAKE_WORD", "hey_jarvis")], inference_framework="onnx")


def wait_for_wake_word():
    """Block until the wake word is heard."""
    detector.reset()
    with sd.InputStream(samplerate=16000, channels=1, dtype="int16",
                        blocksize=FRAME, device=_input_device()) as stream:
        hits = 0
        while True:
            audio, _ = stream.read(FRAME)
            scores = detector.predict(np.squeeze(audio))
            if max(scores.values()) > THRESHOLD:
                hits += 1
                if hits >= HITS_NEEDED:
                    return
            else:
                hits = 0


print(f"{config.ASSISTANT_NAME} is waiting. Say 'Hey Jarvis' (Ctrl+C to quit)")
while True:
    wait_for_wake_word()
    winsound.Beep(880, 150)          # short beep = I'm listening
    heard = listen()
    if not heard:
        continue
    print("You:", heard)
    answer = brain.think(heard)
    print(f"{config.ASSISTANT_NAME}:", answer)
    speak(answer)
