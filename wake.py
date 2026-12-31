"""STEP 5: wake word. Runs in the background and waits for you to say the wake word.

Say "Hey Jarvis" -> it beeps -> say your command -> it answers.
Test it:          python wake.py
Run it hidden:    pythonw wake.py   (no terminal window)
"""
import io
import os
import re
import sys
import threading
import time
import traceback
from collections import deque

# Always work from this project's folder (needed when started from the Startup folder)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

MAX_LOG = 1_000_000      # bytes, about 10,000 lines


def _open_log(name="homegrown.log", old="homegrown.old.log"):
    """What you say is in the log, so don't keep it forever: a full one becomes the old one, and that one goes."""
    try:
        if os.path.getsize(name) > MAX_LOG:
            os.replace(name, old)
    except OSError:          # there is no log yet, or another copy of Nova has it open
        pass
    return open(name, "a", buffering=1, encoding="utf-8")


class _Log(io.TextIOBase):
    """The log file. Nova can run for weeks, so also look if it's full while Nova is running."""

    def __init__(self):
        self._lock = threading.RLock()       # more threads write at the same time
        self._file = _open_log()
        self._look_at = MAX_LOG

    def write(self, text):
        with self._lock:
            if self._file.closed:            # it was full
                try:
                    self._file = _open_log()
                except OSError:              # not possible right now: better a missing line than Nova stopping
                    return len(text)
                # Still the full one, because another program has it open? Then try again a bit later.
                self._look_at = max(MAX_LOG, self._file.buffer.tell() + MAX_LOG // 10)
            self._file.write(text)
            if text.endswith("\n") and self._file.buffer.tell() > self._look_at:
                self._file.close()           # or Windows doesn't let it become the old one
        return len(text)

    def flush(self):
        with self._lock:
            if not self._file.closed:
                self._file.flush()

    def close(self):
        super().close()
        self._file.close()


# With pythonw there is no terminal, so write messages and errors to a log file instead
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = _Log()

# Only allow ONE copy of Jarvis to run (double-clicking the shortcut twice used to start two)
import ctypes
import queue
_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "HomegrownJarvisSingleInstance")
if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
    print("Jarvis is already running - not starting a second copy.")
    sys.exit(0)

import numpy as np
import offline      # before openwakeword, which loads ONNX Runtime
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
import timing
from wakescore import FRAME, Scorer, load_wake_words

offline.no_reports()
THRESHOLD = getattr(config, "WAKE_THRESHOLD", 0.3)
HITS_NEEDED = 1       # how many 80 ms chunks in a row must sound like the wake word
JUST_HEARD = 15       # chunks (1.2 seconds) that are kept: long enough for "Hey Nova"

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
    detector, EXTRA = load_wake_words(Model, WAKE_WORD, EXTRA)     # a wrong backup is left out
    if EXTRA:
        WAKE_PHRASE += " (or " + ", ".join(w.replace("_", " ").title() for w in EXTRA) + ")"
except Exception as e:   # e.g. a name that isn't a built-in wake word
    print(f"(Wake word '{WAKE_WORD}' could not be loaded: {e} - using Hey Jarvis)")
    WAKE_WORD, WAKE_PHRASE = "hey_jarvis", "Hey Jarvis"
    detector = Model(wakeword_models=[WAKE_WORD], inference_framework="onnx")


FOLLOW_UP_SECONDS = getattr(config, "FOLLOW_UP_SECONDS", 0)   # 0 = only listen after the wake word


def _in_background(work, *args, **options):
    threading.Thread(target=work, args=args, kwargs=options, daemon=True).start()


def _listening_sound(ms):
    """High beep = I'm listening. What you say before this returns is only kept with ears.EarlyWords,
    so the silence after it is short."""
    tray.set_state("listening")
    sounds.beep((880, ms), tail=0.1, awake=True)


def _thinking_sound():
    """You stopped talking."""
    hotkey.pressed.clear()           # pressed while you were talking: Nova was listening already
    tray.set_state("thinking")
    # Low "bloop" = got it, thinking. In the background, so Whisper doesn't wait for it.
    # The answer does have to wait for it, so the silence after it is short.
    _in_background(sounds.beep, (500, 90), tail=0.2, awake=True)


def _done_sound():
    timing.forget()
    tray.set_state("waiting")
    sounds.beep((660, 70), (440, 110))   # falling tone = back to waiting for "Hey Jarvis"


# "Are you sure?" closes a game and loses unsaved progress, so only a clear yes counts:
# the reply needs a yes word, and every other word must be a harmless one from OK_WORDS.
# Anything else ("I'm not sure", "yes, but wait", a misheard word) leaves the game open.
# Written without accents, because language.plain() removes them.
YES_WORDS = set("yes yeah yep yup sure confirm "
                "da sigur sigura siguranta confirm confirma desigur bineinteles exact evident absolut categoric "
                "oui ouais sur certain certaine confirme absolument exactement evidemment affirmatif carrement".split())
CLOSE_WORDS = set("close inchide ferme".split())                    # also a yes, if Nova asked to close something
DELETE_WORDS = set("delete sterge stergi supprime".split())
# Fine next to a yes: "Yes, cancel it". Not a yes on its own, because "cancel" can also mean "no, stop"
WITH_A_DELETE = ("cancel remove them all timer timers reminder reminders note notes anuleaza anulezi le pe toate cronometrul "
                 "mementoul notita notitele annule annuler enleve minuteur rappel tous toutes")
OK_WORDS = set("i m am it the game please do ok okay now go ahead just that and nova thank you thanks "
               "te rog jocul l il o acum sunt bine ca multumesc cu chiar hai poti sa inchizi va "
               "le la jeu s te plait vas y je suis bien merci vous tu peux fermer".split())
# These mean yes too, but one of their words could also be in a no, like "vreau să mai joc" and "oui, mais attends"
YES_PHRASES = {"da vreau", "da vreau sa l inchizi",
               "oui je veux", "mais oui", "mais bien sur", "bien sur que oui", "tout a fait", "oui tout a fait"}
# These can be next to a yes. "Stop it" alone is no yes, because it can also mean: don't do it
_WITH_YES = re.compile(r"\b(e in regula|j en|c est)\b|\b(stop|opreste|arrete) (it|l|le|jocul|the game|le jeu|qwen|coding mode|modul coding|le mode code)$")
# These only look like a yes. "Sûr" (sure) without its accent is "sur" (on): "je suis sur le jeu".
# "Ferme-la" and "închide-te" are for Nova, not for the game
_NO_YES = re.compile(r"\bsur (le|la|les|l|un|une|ce|cet|cette|mon|ma|mes)\b|\bferme la\b|\binchide te\b(?! rog)")


def is_yes(reply, game="", verbs=CLOSE_WORDS):
    """True only for a clear yes, in English, Romanian or French."""
    plain = language.plain(reply)
    if "?" in reply or _NO_YES.search(plain):
        return False
    if plain in YES_PHRASES:
        return True
    said, yes = set(_WITH_YES.sub("", plain).split()), YES_WORDS | verbs
    if not said <= yes | OK_WORDS | set(language.plain(game).split()):
        return False
    return bool(said & yes) or {"do", "it"} <= said


def confirm_pending(stream):
    """Listen for yes/no after an "are you sure?" question (closing a game, stopping a busy Qwen, or deleting)."""
    action, brain.pending_action = brain.pending_action, None
    lang = ears.last_language          # of the command: a short "da" is easily heard as another language
    with ears.EarlyWords(stream) as early:       # a quick "yes" is often said during the beep
        _listening_sound(80)
    reply = listen(stream, wait_for_speech=5, on_recorded=_thinking_sound, early=early).lower()
    print("You:", reply or "(nothing)")
    deleting = action in ("delete_notes", "cancel_alarm")
    if deleting and is_yes(reply, game=WITH_A_DELETE, verbs=DELETE_WORDS):
        result = brain.confirmed(action, lang)
    elif deleting:
        result = "Okay, I won't delete anything."
    elif is_yes(reply, game=action.replace("close_game_", "").replace("_", " ")):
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


def _hear(scorer, audio):
    """The phrase and score of this bit of audio. Nova's own "Hey Nova" from the speakers doesn't count."""
    phrase, score = scorer.score(audio)
    if score > THRESHOLD and mouth.saying_wake_word():
        print(f"(ignored {phrase}, score {score:.2f}: Nova said it itself)")
        score = 0.0
    return phrase, score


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
        scorer, best = Scorer(detector), 0.0
        print("(listening for the wake word while talking)")
        while self.running:
            try:
                audio, _ = self.stream.read(FRAME)
            except Exception as e:
                print(f"(interrupt watcher stopped: {e})")
                return
            phrase, score = _hear(scorer, audio)
            if hotkey.pressed.is_set():          # the hotkey also interrupts
                hotkey.pressed.clear()
                print("(interrupted by the hotkey)")
                mouth.STOP.set()
                return
            if score > best + 0.05:
                best = score
                print(f"(while talking: {phrase} score {score:.2f}, mic level {scorer.level:.2f})")
            if score > THRESHOLD:
                print(f"(interrupted by {phrase}, score {score:.2f}, at {time.strftime('%H:%M:%S')})")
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
              "taci", "taci din gură", "gata", "ajunge", "destul", "e destul", "liniște", "oprește", "oprește-te",
              "încetează", "termină", "stai", "las-o baltă", "las-o", "lasă", "lasă asta", "renunță", "anulează",
              "nu contează", "nu mai contează", "nimic",
              "tais-toi", "ferme-la", "silence", "chut", "arrête", "arrête-toi", "arrête de parler", "stoppe", "ça suffit", "assez",
              "c'est bon", "laisse", "laisse tomber", "oublie", "oublie ça", "annule", "peu importe", "rien", "non rien"}
STOP_WORDS = {language.plain(words) for words in STOP_WORDS}      # Whisper doesn't always write the accents


def is_stop(heard):
    """Did you only say "stop", also like "Gata, ajunge" or "Arrête, s'il te plaît"?"""
    parts = {language.command(part) for part in re.split(r"[,.!]+", heard)} - {""}
    return language.command(heard) in STOP_WORDS or bool(parts) and parts <= STOP_WORDS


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
            speak(sentence, ears.last_language)      # blue only for this: the model may still be thinking

    class _Interrupted(Exception):
        pass

    def say(sentence):
        if mouth.STOP.is_set():      # you interrupted - stop reading the answer
            raise _Interrupted
        if sentence:                 # "" only asks if you interrupted, while there is nothing to say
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
    """Get the model ready while you talk, unless you're playing: then only a sentence that needs it loads it.
    Runs in its own thread, so looking for the game never delays the beep or the recording."""
    if gaming.coding:
        coding.warm_up()
    elif not gaming.on and not actions.running_game():
        brain.warm_up()


def handle_command(stream, just_heard=None):
    """Beep, record the command from the SAME open mic, answer.

    After answering it keeps listening a few seconds for a follow-up,
    so you don't have to say "Hey Jarvis" again for every command.
    just_heard: the sound of the wake word, unless you used the hotkey
    """
    with ears.EarlyWords(stream, just_heard) as early:
        _listening_sound(150)
    _in_background(_warm_up)
    _in_background(mouth.prepare, ears.last_language)
    first = True
    while True:
        brain.pending_action = None      # an "are you sure?" that was interrupted or failed is cancelled
        heard = listen(stream,
                       wait_for_speech=None if first else FOLLOW_UP_SECONDS,
                       on_recorded=_thinking_sound, early=early)
        early = None
        if not heard:
            if first:
                print("(heard nothing useful)")
                tray.set_state("talking")
                lang = "en" if language.setting() == "auto" else language.setting()
                speak(brain.translate("Sorry, I didn't catch that.", lang), lang)
            _done_sound()
            return
        print("You:", heard)
        _in_background(mouth.prepare, ears.last_language)
        if is_stop(heard):                         # "stop" = just go quiet
            _done_sound()
            return
        with _InterruptWatcher(stream):
            asked = time.time()
            answer, already_spoken = _think_and_talk(heard)
            print(f"(model answered after {time.time() - asked:.1f}s)")
            print(f"{config.ASSISTANT_NAME}:", f"(about your screen or what you copied: {len(answer)} characters, "
                  "not written down)" if brain.was_private else answer)
            if not already_spoken:               # actions: say the result now
                print(f"(end of speech to action: {time.time() - ears.speech_ended:.1f}s, "
                      f"{'instant' if brain.was_instant else 'model'})")
                tray.set_state("talking")
                speak(answer, ears.last_language)
        if mouth.STOP.is_set():              # you said the wake word while it talked
            mouth.STOP.clear()
            first = True                     # listen for a fresh command
            with ears.EarlyWords(stream, np.zeros(0, dtype=np.float32)) as early:
                _listening_sound(150)
            continue
        while brain.pending_action and not mouth.STOP.is_set():    # it asked "are you sure?", maybe twice
            confirm_pending(stream)
        if not FOLLOW_UP_SECONDS:          # no follow-ups: wait for the wake word again
            _done_sound()
            return
        first = False
        _listening_sound(80)         # short beep = you can say another command now


def _command_failed(error):
    """A command crashed: log the full error, say so, and go back to waiting."""
    traceback.print_exc()
    if brain.history[-1]["role"] == "user":   # never answered: don't let the model act on it later
        brain.history.pop()
    try:
        mouth.STOP.clear()
        tray.set_state("talking")
        problem = ("Ollama isn't running. Open it from the Start menu, then ask me again." if gaming.ollama_is_off(error)
                   else "Sorry, something went wrong.")
        speak(brain.translate(problem, ears.last_language), ears.last_language)
    except Exception:                         # e.g. the voice itself is what's broken
        traceback.print_exc()
    timing.forget()
    tray.set_state("waiting")


def run_forever():
    """Keep ONE mic stream open the whole time.

    Bluetooth headsets cut out the sound for a moment every time a program
    opens or closes the mic, so the mic is only reopened if something breaks
    (or every 5 s while the headset isn't connected yet).
    """
    last_device, last_problem = "unset", ""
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
                scorer = Scorer(detector)
                hits, i, best, best_phrase = 0, 0, 0.0, ""
                just_heard = deque(maxlen=JUST_HEARD)
                while device is not None or i < int(5 / 0.08):   # fallback mic: re-check every 5 s
                    if i % int(5 / 0.08) == 0 and ears.devices_changed():
                        print("(a microphone or speaker was connected or disconnected, or another speaker was chosen)")
                        last_device = None               # maybe your real mic is back
                        break
                    i += 1
                    audio, _ = stream.read(FRAME)
                    just_heard.append(audio[:, 0])
                    if i == int(5 / 0.08):
                        last_problem = ""            # it really works again: the next problem is a new one
                    phrase, score = _hear(scorer, audio)
                    if score > max(best, 0.2):
                        best, best_phrase = score, phrase
                    by_hotkey = hotkey.pressed.is_set()
                    if by_hotkey:                        # hotkey = same as saying the wake word
                        hotkey.pressed.clear()
                        print("(hotkey pressed)")
                        mouth.hush()                     # a reminder. "Hey Nova" waits for its end: that may be its echo
                        hits = HITS_NEEDED - 1
                    if by_hotkey or score > THRESHOLD:
                        hits += 1
                        if hits >= HITS_NEEDED:
                            if not by_hotkey:
                                print(f"(woke up: {phrase} score {score:.2f}, needs {THRESHOLD}, mic level "
                                      f"{scorer.level:.2f}, boost x{scorer.gain:.1f}, at {time.strftime('%H:%M:%S')})")
                            woke_up = time.monotonic()
                            with gaming.lock:      # the tray can't switch modes halfway
                                # If Nova was saying a reminder, that is what the microphone heard since then
                                waited = time.monotonic() - woke_up > 0.2
                                try:
                                    mouth.STOP.clear()     # hush() may have set it
                                    handle_command(stream, None if by_hotkey or waited else np.concatenate(just_heard))
                                except sd.PortAudioError:
                                    raise            # mic problem: reconnect below
                                except Exception as e:
                                    _command_failed(e)
                            detector.reset()
                            just_heard.clear()
                            hits, best = 0, 0.0
                            stream.read(stream.read_available or 1)  # drop audio from while it talked
                    else:
                        if best and score < 0.05:   # a near miss just ended - log its best score
                            print(f"(almost: {best_phrase} score {best:.2f}, needs {THRESHOLD}, mic level "
                                  f"{scorer.level:.2f}, boost x{scorer.gain:.1f}, at {time.strftime('%H:%M:%S')})")
                            best = 0.0
                        hits = 0
        except sd.PortAudioError as e:   # e.g. headset switched off, or no mic at all
            if str(e) != last_problem:   # only once, or a night without a microphone fills the log
                print(f"(mic problem: {e} - retrying)")
                last_problem = str(e)
            timing.forget()
            tray.set_state("waiting")
            last_device = None
            time.sleep(2)
            hotkey.pressed.clear()       # or Nova starts listening by itself when the microphone is back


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
