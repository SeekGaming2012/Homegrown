"""Coding mode: gives the graphics card to a big coding model in LM Studio.

On:  Nova's own AI models are unloaded, Whisper runs on the processor, and LM Studio opens and loads the model.
     Nova can't answer questions then, only instant commands work (see commands.py).
Off: the model is unloaded, LM Studio closes, and the normal Whisper comes back.
The settings are in config.py (CODING_...). After a restart it is always off.

Whether it is on is kept in gaming.coding, because gaming.llm() has to refuse every request then.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

import requests

import actions
import config
import gaming

OPEN_TIMEOUT = 90              # seconds
LOAD_TIMEOUT = 600             # seconds. Loading 22 GB from a slow disk takes minutes
TRY_AGAIN = 1                  # seconds between looks, while LM Studio is opening

_job = None                    # set while coding mode is starting: job.set() cancels it
_work = threading.Lock()       # held while something is done with LM Studio


class Problem(Exception):
    """A step failed. The text is what Nova says."""


class _Cancelled(Exception):
    """You said "coding mode off" while it was still starting."""


# ---- LM Studio ----
def _lms(*args, job=None, timeout=60):
    """Run LM Studio's command line tool and return what it wrote. Stops early if job is cancelled."""
    if job and job.is_set():
        raise _Cancelled
    path = shutil.which("lms") or os.path.expanduser(r"~\.lmstudio\bin\lms.exe")
    # A file and not a pipe: if lms starts LM Studio, that would keep the pipe open and Nova waiting
    with tempfile.TemporaryFile() as out:
        try:
            process = subprocess.Popen(
                [path, *args], stdin=subprocess.DEVNULL, stdout=out, creationflags=0x08000000,
                stderr=subprocess.DEVNULL if "--json" in args else subprocess.STDOUT)
        except FileNotFoundError:
            raise Problem("I couldn't find the lms program from LM Studio.") from None
        end = time.time() + timeout
        while True:
            try:
                process.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                cancelled = job and job.is_set()
                if cancelled or time.time() > end:
                    process.kill()
                    process.wait()
                    raise _Cancelled if cancelled else RuntimeError(f"lms {args[0]} took too long")
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    if process.returncode:
        raise RuntimeError(f"lms {args[0]}: {text.strip()}")
    return text


def _json(*args, job=None):
    return json.loads(_lms(*args, "--json", job=job))


def _try_lms(*args):
    """For cleaning up: if this fails, carry on with the rest."""
    try:
        _lms(*args)
    except Exception as e:
        print(f"(coding mode: {e})")


def _is_open():
    return "lm studio.exe" in actions._running_exes()


def _close():
    """Close LM Studio. Everything it had loaded is gone then too."""
    for force in ([], ["/F", "/T"]):       # after a polite close it usually hides in the tray
        if _is_open():
            subprocess.run(["taskkill", *force, "/IM", "LM Studio.exe"],
                           capture_output=True, creationflags=0x08000000)
            time.sleep(1.5)
    if _is_open():
        raise RuntimeError("LM Studio is still running")


def busy():
    """Is a model in LM Studio working on an answer right now?"""
    if _job or not _is_open():
        return False
    try:
        return any(m.get("status", "idle") != "idle" or m.get("queued") for m in _json("ps"))
    except Exception as e:
        print(f"(coding mode: can't see if the model is working: {e})")
        return True                # better one question too many than losing its work


def _open(job, notes):
    """Open LM Studio's window (it may already run hidden) and wait until lms can reach it.
    Any other lms command would start LM Studio too, but without a window."""
    if gaming._try(notes, "I couldn't open LM Studio.", gaming._open_app, "LM Studio"):
        end = time.time() + OPEN_TIMEOUT
        while _json("daemon", "status", job=job)["status"] != "running":
            if time.time() > end:
                raise RuntimeError("LM Studio takes too long to open")
            job.wait(TRY_AGAIN)


def _is_wanted(model):
    return model["modelKey"] == config.CODING_MODEL


def _load_model(job):
    """Load the model from config.py, and nothing next to it."""
    if not any(map(_is_wanted, _json("ls", job=job))):
        raise Problem("I couldn't find the coding model in LM Studio.")
    loaded = _json("ps", job=job)
    for model in loaded:
        if not _is_wanted(model):
            _lms("unload", model["identifier"], job=job)
    if any(map(_is_wanted, loaded)):
        return                     # a second copy would never fit
    try:
        _lms("load", config.CODING_MODEL, "--context-length", str(config.CODING_CONTEXT),
             "--gpu", str(config.CODING_GPU), "--yes", job=job, timeout=LOAD_TIMEOUT)
        if not any(map(_is_wanted, _json("ps", job=job))):
            raise RuntimeError("the model isn't in lms ps")
    except RuntimeError as e:
        no_room = re.search(r"memory|guardrail|insufficient|resources", str(e), re.I)
        raise Problem("There isn't enough memory for the coding model." if no_room
                      else "I couldn't load the coding model.") from e


def _start_lm_studio(job, notes):
    """Open LM Studio, start its server and load the model. If that fails, undo only what was done here."""
    was_open = _is_open()
    was_loaded, was_serving = None, True
    try:
        _open(job, notes)
        was_loaded = [m["identifier"] for m in _json("ps", job=job)]
        was_serving = _json("server", "status", job=job).get("running")
        if not was_serving:        # LM Studio usually does this by itself, with your own server settings
            _lms("server", "start", job=job)
        _load_model(job)
    except Exception:
        if not job.is_set():       # cancelled: switch_off() cleans up
            try:
                _undo(was_open, was_loaded, was_serving)
            except Exception as e:
                print(f"(coding mode: {e})")
        raise


def _undo(was_open, was_loaded, was_serving):
    if not was_open:
        _close()
    elif was_loaded is not None:
        for model in _json("ps"):
            if model["identifier"] not in was_loaded:
                _try_lms("unload", model["identifier"])
        if not was_serving:
            _try_lms("server", "stop")


# ---- Ollama ----
def _unload_ollama():
    """Unload Nova's own models and wait until they have really left the graphics card."""
    url = config.OLLAMA_URL.replace("/api/chat", "/api/ps")
    ours = {m if ":" in m else m + ":latest" for m in (config.MODEL_NAME, config.GAMING_MODEL)}

    def loaded():
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return ours & {m["name"] for m in r.json().get("models", [])}

    try:
        with gaming.loading:       # wait for a warm-up that is still busy
            for model in loaded():
                gaming._ollama("/api/generate", model=model, keep_alive=0)
            end = time.time() + 30
            while loaded():
                if time.time() > end:
                    raise RuntimeError("the model is still loaded")
                time.sleep(0.5)
    except requests.ConnectionError:
        pass                       # Ollama isn't running, so nothing is loaded
    except Exception as e:
        raise Problem("I couldn't unload the normal model.") from e


# ---- On and off ----
def _start(job, say):
    """The slow part of turning it on, in the background. say(sentences) is called at the end."""
    problem, notes = None, []
    try:
        with gaming.lock:          # not while you're talking to Nova
            if job.is_set():
                return
            _unload_ollama()
            try:
                gaming._switch_whisper(True)
            except Exception as e:
                raise Problem("I couldn't switch Whisper, so I'm keeping the one I had.") from e
        with _work:
            for app in config.CODING_APPS:
                if job.is_set():
                    return
                gaming._try(notes, f"I couldn't open {app}.", gaming._open_app, app)
            _start_lm_studio(job, notes)
    except _Cancelled:
        return
    except Problem as e:
        print(f"(coding mode: {e} {e.__cause__ or ''})")
        problem = str(e)
    except Exception as e:
        print(f"(coding mode: {e!r})")
        problem = "I couldn't start LM Studio."

    global _job
    with gaming.lock:
        if job.is_set():
            return
        _job = None
        if problem:
            gaming.coding = False
            notes.insert(0, problem)
            gaming._try(notes, "I couldn't switch Whisper, so I'm keeping the one I had.",
                        gaming._switch_whisper, False)
        say([f"Coding mode is {'on' if gaming.coding else 'off'}."] + list(dict.fromkeys(notes)))


def switch_on(say):
    """Start coding mode. Returns the sentences to say now; say(sentences) is called when it's ready."""
    global _job
    with gaming.lock:
        if gaming.coding:
            return ["Starting coding mode." if _job else "Coding mode is on."]
        gaming.on = False          # without loading the normal model
        gaming.coding = True
        _job = threading.Event()
        threading.Thread(target=_start, args=(_job, say), daemon=True).start()
        return ["Starting coding mode."]


def switch_off(whisper=True):
    """Free everything again. Returns the sentences to say. The normal AI model isn't loaded: that
    happens the next time you use Nova. whisper=False leaves Whisper alone (for gaming mode)."""
    global _job
    problems = []
    with gaming.lock:
        if _job:
            _job.set()
            _job = None
        with _work:
            if _is_open():
                _try_lms("unload", "--all")
                _try_lms("server", "stop")
                gaming._try(problems, "I couldn't close LM Studio.", _close)
        gaming.coding = False
        if whisper and not gaming.on:
            gaming._try(problems, "I couldn't switch Whisper, so I'm keeping the one I had.",
                        gaming._switch_whisper, False)
        return ["Coding mode is off."] + problems


# ---- Recognising the command without the AI model ----
# With what Whisper may write instead of "coding". Without accents, because language.plain() removes them.
_CODING = r"(coding|codding|coating|coting|codin|koding|colding|quoting|cody|codeine|code|codes)"
_MODE = (rf"\b({_CODING} (mode|mod|mood)|mod(ul)? (de )?({_CODING}|codare|codat|cod|programare)"
         rf"|mode (de )?({_CODING}|codage|coder|programmation))\b")


def command(text):
    """ "on" or "off" for a clear "coding mode" command (English, Romanian, French), or None."""
    return gaming.mode_command(text, _MODE, gaming.coding, {"own"})      # "coding mode own" = on
