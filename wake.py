"""STEP 5: wake word. Runs in the background and waits for you to say the wake word.

Say "Hey Jarvis" -> it beeps -> say your command -> it answers.
Test it:          python wake.py
Run it hidden:    pythonw wake.py   (no terminal window)
"""
import os
import sys
import time
import winsound

# Always work from this project's folder (needed when started from the Startup folder)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# With pythonw there is no terminal, so write messages and errors to a log file instead
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open("homegrown.log", "a", buffering=1, encoding="utf-8")

# Only allow ONE copy of Jarvis to run (double-clicking the shortcut twice used to start two)
import ctypes
import threading
_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "HomegrownJarvisSingleInstance")
if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
    print("Jarvis is already running - not starting a second copy.")
    sys.exit(0)

import numpy as np
import openwakeword
import sounddevice as sd
from openwakeword.model import Model

import actions
import brain
import config
from ears import _input_device, listen
from mouth import speak

FRAME = 1280          # 80 ms of audio at 16 kHz - what openWakeWord expects
THRESHOLD = 0.5       # raise it (max 1.0) if it wakes up by accident, lower it if it misses you
HITS_NEEDED = 2       # how many 80 ms chunks in a row must sound like the wake word

openwakeword.utils.download_models()  # only downloads the first time
detector = Model(wakeword_models=[getattr(config, "WAKE_WORD", "hey_jarvis")], inference_framework="onnx")


FOLLOW_UP_SECONDS = 5   # after answering, keep listening this long for another command


def _thinking_sound():
    winsound.Beep(500, 90)           # low "bloop" = got it, thinking


def _done_sound():
    winsound.Beep(660, 70)
    winsound.Beep(440, 110)          # falling tone = back to waiting for "Hey Jarvis"


YES_WORDS = ("yes", "yeah", "yep", "sure", "do it", "close it", "confirm")


def confirm_pending(stream):
    """Listen for yes/no after an "are you sure?" question."""
    action, brain.pending_action = brain.pending_action, None
    winsound.Beep(880, 80)
    reply = listen(stream, wait_for_speech=5, on_recorded=_thinking_sound).lower()
    print("You:", reply or "(nothing)")
    if any(w in reply for w in YES_WORDS) and "no" not in reply.split():
        speak("Closing.")                  # instant feedback - closing can take a few seconds
        result = actions.run(action)
    else:
        result = "Okay, I'll leave it open."
    print(f"{config.ASSISTANT_NAME}:", result)
    speak(result)


def handle_command(stream):
    """Beep, record the command from the SAME open mic, answer.

    After answering it keeps listening a few seconds for a follow-up,
    so you don't have to say "Hey Jarvis" again for every command.
    """
    winsound.Beep(880, 150)          # high beep = I'm listening
    threading.Thread(target=brain.warm_up, daemon=True).start()  # load the model while you talk
    first = True
    while True:
        heard = listen(stream,
                       wait_for_speech=None if first else FOLLOW_UP_SECONDS,
                       on_recorded=_thinking_sound)
        if not heard:
            if first:
                print("(heard nothing useful)")
                speak("Sorry, I didn't catch that.")
            _done_sound()
            return
        print("You:", heard)
        answer = brain.think(heard)
        print(f"{config.ASSISTANT_NAME}:", answer)
        speak(answer)
        if brain.pending_action:           # it asked "are you sure?"
            confirm_pending(stream)
        first = False
        winsound.Beep(880, 80)       # short beep = you can say another command now

def run_forever():
    """Keep ONE mic stream open the whole time.

    Bluetooth headsets cut out the sound for a moment every time a program
    opens or closes the mic, so the mic is only reopened if something breaks
    (or every 5 s while the headset isn't connected yet).
    """
    last_device = "unset"
    while True:
        if last_device is None:
            # Windows only reports newly connected mics after a refresh
            sd._terminate()
            sd._initialize()
        device = _input_device(refresh=(last_device is None))
        if device != last_device:
            name = sd.query_devices(device, "input")["name"]
            print(f"Listening for the wake word on: {name}")
            last_device = device
        try:
            with sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                blocksize=FRAME, device=device) as stream:
                detector.reset()
                hits, i = 0, 0
                while device is not None or i < int(5 / 0.08):   # fallback mic: re-check every 5 s
                    i += 1
                    audio, _ = stream.read(FRAME)
                    pcm = (np.squeeze(audio) * 32767).astype(np.int16)
                    score = max(detector.predict(pcm).values())
                    if score > THRESHOLD:
                        hits += 1
                        if hits >= HITS_NEEDED:
                            handle_command(stream)
                            detector.reset()
                            hits = 0
                            stream.read(stream.read_available or 1)  # drop audio from while it talked
                    else:
                        if hits:   # it started to hear the wake word but not enough
                            print(f"(almost: wake word score {score:.2f}, {hits} hit(s))")
                        hits = 0
        except sd.PortAudioError as e:   # e.g. headset switched off
            print(f"(mic problem: {e} - retrying)")
            last_device = None
            time.sleep(2)


# Load Whisper now (on the CPU - the GPU version is missing NVIDIA files on this PC),
# so there's no loading delay after the beep.
import ears  # noqa: E402
ears._load(gpu=False)

# Write every microphone Windows reports into the log (helps when choosing INPUT_DEVICE)
print("Microphones found:")
_seen = set()
for _d in sd.query_devices():
    if _d["max_input_channels"] > 0 and _d["name"] not in _seen:
        _seen.add(_d["name"])
        print("   ", _d["name"])

print(f"{config.ASSISTANT_NAME} is waiting. Say 'Hey Jarvis' (Ctrl+C to quit)")
run_forever()
