"""STEP 5: wake word. Runs in the background and waits for you to say the wake word.

Say "Hey Jarvis" -> it beeps -> say your command -> it answers.
Test it:          python wake.py
Run it hidden:    pythonw wake.py   (no terminal window)
"""
import os
import sys
import time
import traceback

# Always work from this project's folder (needed when started from the Startup folder)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# With pythonw there is no terminal, so write messages and errors to a log file instead
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open("homegrown.log", "a", buffering=1, encoding="utf-8")

# Only allow ONE copy of Jarvis to run (double-clicking the shortcut twice used to start two)
import ctypes
import queue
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
import coding
import hotkey
import sounds
import tray
import config
import ears
import gaming
import language
from ears import _input_device, listen
import mouth
from mouth import speak

FRAME = 1280          # 80 ms of audio at 16 kHz - what openWakeWord expects
THRESHOLD = 0.3       # raise it (max 1.0) if it wakes up by accident, lower it if it misses you
HITS_NEEDED = 1       # how many 80 ms chunks in a row must sound like the wake word

openwakeword.utils.download_models()  # only downloads the first time
# WAKE_WORD is either a built-in name ("hey_jarvis") or a path to your own
# trained model, e.g. "models/hey_nova.onnx"
WAKE_WORD = getattr(config, "WAKE_WORD", "hey_jarvis")
WAKE_PHRASE = getattr(config, "WAKE_PHRASE", "Hey Jarvis")
if WAKE_WORD.endswith(".onnx") and not os.path.exists(WAKE_WORD):
    print(f"(Wake word file {WAKE_WORD} not found - using Hey Jarvis)")
    WAKE_WORD, WAKE_PHRASE = "hey_jarvis", "Hey Jarvis"
# Backup wake words that ALSO work (config.EXTRA_WAKE_WORDS), e.g. "hey_jarvis",
# for when the main one misses you.
EXTRA = [w for w in getattr(config, "EXTRA_WAKE_WORDS", ["hey_jarvis"]) if w != WAKE_WORD]
try:
    detector = Model(wakeword_models=[WAKE_WORD] + EXTRA, inference_framework="onnx")
    if EXTRA:
        WAKE_PHRASE += " (or " + ", ".join(w.replace("_", " ").title() for w in EXTRA) + ")"
except Exception as e:   # e.g. a name that isn't a built-in wake word
    print(f"(Wake word '{WAKE_WORD}' could not be loaded: {e} - using Hey Jarvis)")
    WAKE_WORD, WAKE_PHRASE = "hey_jarvis", "Hey Jarvis"
    detector = Model(wakeword_models=[WAKE_WORD], inference_framework="onnx")


FOLLOW_UP_SECONDS = getattr(config, "FOLLOW_UP_SECONDS", 0)   # 0 = only listen after the wake word


def _listening_sound(ms):
    """High beep = I'm listening. What you say before this returns is lost, so the silence after it is short."""
    tray.set_state("listening")
    sounds.beep((880, ms), tail=0.1)


def _thinking_sound():
    """You stopped talking."""
    hotkey.pressed.clear()           # pressed while you were talking: Nova was listening already
    tray.set_state("thinking")
    # Low "bloop" = got it, thinking. In the background, so Whisper doesn't wait for it.
    threading.Thread(target=sounds.beep, args=((500, 90),), daemon=True).start()


def _done_sound():
    tray.set_state("waiting")
    sounds.beep((660, 70), (440, 110))   # falling tone = back to waiting for "Hey Jarvis"


# "Are you sure?" closes a game and loses unsaved progress, so only a clear yes counts:
# the reply needs a yes word, and every other word must be a harmless one from OK_WORDS.
# Anything else ("I'm not sure", "yes, but wait", a misheard word) leaves the game open.
# Written without accents, because language.plain() removes them.
YES_WORDS = set("yes yeah yep yup sure confirm close "
                "da sigur sigura inchide confirm "
                "oui ouais sur ferme".split())
OK_WORDS = set("i m am it the game please do ok okay now go ahead just that and nova thank you thanks "
               "te rog jocul l il o acum sunt bine ca multumesc "
               "le la jeu s te plait vas y je suis bien merci".split())


def is_yes(reply, game=""):
    """True only for a clear yes, in English, Romanian or French."""
    said = set(language.plain(reply).split())
    if "?" in reply or not said <= YES_WORDS | OK_WORDS | set(language.plain(game).split()):
        return False
    return bool(said & YES_WORDS) or {"do", "it"} <= said


def confirm_pending(stream):
    """Listen for yes/no after an "are you sure?" question (closing a game, or stopping a busy Qwen)."""
    action, brain.pending_action = brain.pending_action, None
    lang = ears.last_language          # of the command: a short "da" is easily heard as another language
    _listening_sound(80)
    reply = listen(stream, wait_for_speech=5, on_recorded=_thinking_sound).lower()
    print("You:", reply or "(nothing)")
    if is_yes(reply, game=action.replace("close_game_", "").replace("_", " ")):
        speak(brain.translate("Closing.", lang), lang)   # instant feedback - closing can take a few seconds
        result = brain.confirmed(action, lang)
    elif action in ("coding_mode_off", "gaming_mode_on"):
        result = "Okay, coding mode stays on."
    else:
        result = "Okay, I'll leave it open."
    result = brain.translate(result, lang)
    print(f"{config.ASSISTANT_NAME}:", result)
    tray.set_state("talking")
    speak(result, lang)


def _score(audio, level):
    """How much this sounds like the wake word (0 to 1). level: how loud it was before this.
    Quiet mics are boosted first. Returns the score, the new level and the boost."""
    audio = np.squeeze(audio)
    # Aim for loud speech around half of full volume
    level = max(level * 0.995, float(np.abs(audio).max()))
    gain = min(8.0, max(1.0, 0.5 / level)) if level > 0.003 else 1.0   # only boost, never turn down
    pcm = (np.clip(audio * gain, -1, 1) * 32767).astype(np.int16)
    return max(detector.predict(pcm).values()), level, gain


class _InterruptWatcher:
    """While Nova talks, keep listening for the wake word. Hearing it stops Nova.

    Use:  with _InterruptWatcher(stream): ...talking...
    Works best with headphones, so Nova doesn't hear its own voice.
    """

    def __init__(self, stream):
        self.stream = stream
        self.running = False

    def _watch(self):
        detector.reset()
        level, best = 0.0, 0.0
        print("(listening for the wake word while talking)")
        while self.running:
            try:
                audio, _ = self.stream.read(FRAME)
            except Exception as e:
                print(f"(interrupt watcher stopped: {e})")
                return
            score, level, _ = _score(audio, level)
            if hotkey.pressed.is_set():          # the hotkey also interrupts
                hotkey.pressed.clear()
                score = 1.0
            if score > best + 0.05:
                best = score
                print(f"(while talking: wake word score {score:.2f}, mic level {level:.2f})")
            if score > THRESHOLD:
                print("(interrupted)")
                mouth.STOP.set()
                return

    def __enter__(self):
        mouth.STOP.clear()
        self.running = True
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.running = False
        self.thread.join(timeout=1)
        detector.reset()


brain.interrupted = mouth.STOP.is_set


STOP_WORDS = {"stop", "be quiet", "quiet", "shut up", "never mind", "nevermind", "cancel",
              "that's enough", "enough",
              "taci", "gata", "ajunge", "las-o baltă", "lasă", "oprește-te", "tais-toi", "arrête", "arrête-toi", "ça suffit"}
STOP_WORDS = {language.plain(words) for words in STOP_WORDS}      # Whisper doesn't always write the accents


def _think_and_talk(heard):
    """Start speaking the first sentence while the model is still writing the rest."""
    sentences = queue.Queue()

    started = time.time()

    def speaker():
        first = True
        while True:
            sentence = sentences.get()
            if sentence is None:
                return
            if first:
                print(f"(first sentence ready after {time.time() - started:.1f}s)")
                first = False
            tray.set_state("talking")
            speak(sentence, ears.last_language)

    class _Interrupted(Exception):
        pass

    def say(sentence):
        if mouth.STOP.is_set():      # you interrupted - stop reading the answer
            raise _Interrupted
        sentences.put(sentence)

    t = threading.Thread(target=speaker, daemon=True)
    t.start()
    try:
        return brain.think_stream(heard, say, ears.last_language)
    except brain.Interrupted:        # it did nothing, so the model must not see your question later
        if brain.history[-1]["role"] == "user":
            brain.history.pop()
        return "(interrupted)", True
    except _Interrupted:             # answered, as far as the model knows: don't let it start again
        brain.history.append({"role": "assistant", "content": '{"action": "none", "reply": "(interrupted)"}'})
        return "(interrupted)", True
    finally:
        sentences.put(None)      # no more sentences
        t.join()                 # wait until everything has been said


def _warm_up():
    """Load the model while you talk, unless you're playing: then only a sentence that needs it loads it.
    Never in coding mode.
    Runs in its own thread, so looking for the game never delays the beep or the recording."""
    if not gaming.on and not gaming.coding and not actions.running_game():
        brain.warm_up()


def handle_command(stream):
    """Beep, record the command from the SAME open mic, answer.

    After answering it keeps listening a few seconds for a follow-up,
    so you don't have to say "Hey Jarvis" again for every command.
    """
    _listening_sound(150)
    threading.Thread(target=_warm_up, daemon=True).start()
    first = True
    while True:
        brain.pending_action = None      # an "are you sure?" that was interrupted or failed is cancelled
        heard = listen(stream,
                       wait_for_speech=None if first else FOLLOW_UP_SECONDS,
                       on_recorded=_thinking_sound)
        if not heard:
            if first:
                print("(heard nothing useful)")
                tray.set_state("talking")
                lang = "en" if language.setting() == "auto" else language.setting()
                speak(brain.translate("Sorry, I didn't catch that.", lang), lang)
            _done_sound()
            return
        print("You:", heard)
        if language.plain(heard) in STOP_WORDS:    # "stop" = just go quiet
            _done_sound()
            return
        with _InterruptWatcher(stream):
            asked = time.time()
            answer, already_spoken = _think_and_talk(heard)
            print(f"(model answered after {time.time() - asked:.1f}s)")
            print(f"{config.ASSISTANT_NAME}:", answer)
            if not already_spoken:               # actions: say the result now
                print(f"(end of speech to action: {time.time() - ears.speech_ended:.1f}s, "
                      f"{'instant' if brain.was_instant else 'model'})")
                tray.set_state("talking")
                speak(answer, ears.last_language)
        if mouth.STOP.is_set():              # you said the wake word while it talked
            mouth.STOP.clear()
            first = True                     # listen for a fresh command
            _listening_sound(150)
            continue
        if brain.pending_action:           # it asked "are you sure?"
            confirm_pending(stream)
        if not FOLLOW_UP_SECONDS:          # no follow-ups: wait for the wake word again
            _done_sound()
            return
        first = False
        _listening_sound(80)         # short beep = you can say another command now


def _command_failed():
    """A command crashed: log the full error, say so, and go back to waiting."""
    traceback.print_exc()
    if brain.history[-1]["role"] == "user":   # never answered: don't let the model act on it later
        brain.history.pop()
    try:
        mouth.STOP.clear()
        tray.set_state("talking")
        speak(brain.translate("Sorry, something went wrong.", ears.last_language), ears.last_language)
    except Exception:                         # e.g. the voice itself is what's broken
        traceback.print_exc()
    tray.set_state("waiting")


def run_forever():
    """Keep ONE mic stream open the whole time.

    Bluetooth headsets cut out the sound for a moment every time a program
    opens or closes the mic, so the mic is only reopened if something breaks
    (or every 5 s while the headset isn't connected yet).
    """
    last_device = "unset"
    while True:
        try:
            with gaming.lock:            # not while Nova says a reminder: this would cut it off
                if last_device is None:
                    ears.restart_audio()
                device = _input_device(refresh=(last_device is None))
            if device != last_device:
                name = sd.query_devices(device, "input")["name"]
                print(f"Listening for the wake word on: {name}")
                last_device = device
            with sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                blocksize=FRAME, device=device) as stream:
                detector.reset()
                hits, i, best, level = 0, 0, 0.0, 0.0
                while device is not None or i < int(5 / 0.08):   # fallback mic: re-check every 5 s
                    if i % int(5 / 0.08) == 0 and ears.devices_changed():
                        print("(a microphone or speaker was connected or disconnected, or another speaker was chosen)")
                        last_device = None               # maybe your real mic is back
                        break
                    i += 1
                    audio, _ = stream.read(FRAME)
                    score, level, gain = _score(audio, level)
                    if score > 0.2:
                        best = max(best, score)
                    if hotkey.pressed.is_set():          # hotkey = same as saying the wake word
                        hotkey.pressed.clear()
                        print("(hotkey pressed)")
                        score, hits = 1.0, HITS_NEEDED - 1
                    if score > THRESHOLD:
                        hits += 1
                        if hits >= HITS_NEEDED:
                            try:
                                with gaming.lock:      # the tray can't switch modes halfway
                                    handle_command(stream)
                            except sd.PortAudioError:
                                raise                # mic problem: reconnect below
                            except Exception:
                                _command_failed()
                            detector.reset()
                            hits, best = 0, 0.0
                            stream.read(stream.read_available or 1)  # drop audio from while it talked
                    else:
                        if best and score < 0.05:   # a near miss just ended - log its best score
                            print(f"(almost: best wake word score {best:.2f}, needs {THRESHOLD}, "
                                  f"mic level {level:.2f}, boost x{gain:.1f})")
                            best = 0.0
                        hits = 0
        except sd.PortAudioError as e:   # e.g. headset switched off, or no mic at all
            print(f"(mic problem: {e} - retrying)")
            tray.set_state("waiting")
            last_device = None
            time.sleep(2)


# Load Whisper now (graphics card if it works, otherwise CPU),
# so there's no loading delay after the beep.
# If the coding model is still loaded from before, it keeps the graphics card.
import ears  # noqa: E402
if coding.resume():
    try:
        ears.switch(True)
    except Exception as e:
        print(f"(could not load the small Whisper: {e})")
        ears.load_best()
else:
    ears.load_best()

# Write every microphone Windows reports into the log (helps when choosing INPUT_DEVICE)
with gaming.lock:             # not while Nova says a missed reminder
    ears.restart_audio()      # loading took a while: maybe a headset was connected since then
print("Microphones found:")
_seen = set()
for _d in sd.query_devices():
    if _d["max_input_channels"] > 0 and _d["name"] not in _seen:
        _seen.add(_d["name"])
        print("   ", _d["name"])

tray.start()
hotkey.start()
print(f"{config.ASSISTANT_NAME} is waiting. Say '{WAKE_PHRASE}' (Ctrl+C to quit)")
run_forever()
