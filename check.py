"""Is everything here that Nova needs? Says in plain words what is ready and what is missing.

    python check.py

It works before anything is installed. Checking changes nothing, uses no internet and doesn't turn on the
microphone. It can also download or install what is missing and test your sound, but it asks first, every time.
"""
import contextlib
import glob
import importlib
import importlib.metadata
import io
import json
import os
import shutil
import site
import subprocess
import sys
import urllib.request
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
TESTED = (3, 14)                       # the Python version Nova is made with
OLDEST = (3, 12)                       # the libraries in requirements.txt don't work with older ones
# What Python calls a library, if that isn't the name in requirements.txt
IMPORT_NAMES = {"piper-tts": "piper", "pillow": "PIL"}
NO_WINDOW = 0x08000000

READY, MISSING, NOTE = "ready", "MISSING", "note"

missing = []                           # what Nova can't work without
offers = []                            # (question, what to do after a yes)


def say(status, text, todo=""):
    """One line of the report, with what to do about it below."""
    print(f"  {'[' + status + ']':<10} {text}")
    for line in todo.splitlines():
        print(f"  {'':<10} {line}")
    if status == MISSING:
        missing.append(text)


def ask(question):
    """Only a clear yes counts. Enter means no."""
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes", "da", "oui")
    except EOFError:                   # nobody is there to answer
        print()
        return False


def run(*command):
    """Run a program that shows its own progress. True if it worked."""
    return subprocess.run(command).returncode == 0


def python(*args):
    return run(sys.executable, *args)


@contextlib.contextmanager
def quiet():
    """Nova's own files and the libraries print things that only matter in the log."""
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def short(error):
    return (str(error).strip().splitlines() or [type(error).__name__])[0][:200]


# ---- Needed ----
def check_python():
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.maxsize < 2 ** 32:
        say(MISSING, f"This is a 32-bit Python ({version}), and Nova's libraries need the 64-bit one.",
            "Install Python 3.14 (64-bit), see Setup in README.md.")
    elif sys.version_info[:2] < OLDEST:
        say(MISSING, f"Python {version} is too old.", "Install Python 3.14, see Setup in README.md.")
    elif sys.version_info[:2] != TESTED:
        say(NOTE, f"Python {version}. Nova is tested with Python 3.14.")
    else:
        say(READY, f"Python {version}")


def requirements():
    """[(name, version)] from requirements.txt."""
    with open("requirements.txt", encoding="utf-8") as f:
        lines = [line.split("#")[0].strip() for line in f]
    return [tuple(line.split("==")) for line in lines if line]


def check_libraries():
    """True if they all work. Without them, most other things can't be checked."""
    absent, broken, other = [], [], []
    for name, wanted in requirements():
        try:
            version = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            absent.append(name)
            continue
        if version != wanted:
            other.append(f"{name} {version} (tested: {wanted})")
        try:
            with quiet():
                importlib.import_module(IMPORT_NAMES.get(name, name.replace("-", "_")))
        except Exception as e:
            broken.append((name, short(e)))
    if absent:
        fits = OLDEST <= sys.version_info[:2] <= TESTED    # on another one, pip fails with a page of errors
        say(MISSING, "Python libraries: " + ", ".join(absent),
            "To install them yourself: python -m pip install -r requirements.txt" if fits else
            "They may not work with this Python. Install Python 3.14 next to it (see Setup in README.md) and use:\n"
            "py -V:3.14 check.py")
        if fits:
            offers.append(("Install the missing Python libraries? (about 190 MB. Quit Nova first)",
                           lambda: python("-m", "pip", "install", "-r", "requirements.txt")))
    for name, error in broken:
        todo = "Install it again: python -m pip install --force-reinstall -r requirements.txt"
        if "DLL load failed" in error:
            todo = ("Usually a part of Windows is missing. Install this one from Microsoft and restart the PC:\n"
                    "https://aka.ms/vc14/vc_redist.x64.exe")
        say(MISSING, f"The library {name} is installed but doesn't start: {error}", todo)
    if absent or broken:
        return False
    say(READY, "Python libraries")
    if other:
        say(NOTE, "Other versions than the tested ones: " + ", ".join(other),
            "Only if something goes wrong: python -m pip install -r requirements.txt")
    return True


def check_sound_devices(config):
    import sounddevice as sd
    import ears
    devices = sd.query_devices()
    api = max(sd.default.hostapi, 0)             # Windows lists every device several times
    names = [d["name"] for d in devices if d["hostapi"] == api and d["max_input_channels"] > 0]
    mics = [name for name in names if ears._mic_score(name) is not None]
    wanted = config.INPUT_DEVICE
    if not names:
        say(MISSING, "A microphone. Windows doesn't see one.",
            "Plug one in. If it is plugged in: Windows Settings, System, Sound, Input.")
    elif not mics:
        say(MISSING, "A real microphone. Windows only sees: " + ", ".join(names))
    else:
        say(READY, "Microphone: " + ", ".join(mics))
        # In every sound system, like ears.py: the default one cuts names off after 31 letters
        everywhere = [d["name"].lower() for d in devices if d["max_input_channels"] > 0]
        if wanted and wanted.lower() != "auto" and not any(wanted.lower() in name for name in everywhere):
            say(NOTE, f'No microphone is called "{wanted}" (INPUT_DEVICE in config.py), so Nova picks one itself.')
    speakers = any(d["hostapi"] == api and d["max_output_channels"] > 0 for d in devices)
    if speakers:
        say(READY, "Speaker or headphones: " + sd.query_devices(kind="output")["name"])
    else:
        say(MISSING, "A speaker or headphones. Windows doesn't see any.")
    return bool(mics) and speakers


def ollama_program():
    path = shutil.which("ollama") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    return path if os.path.exists(path) else None


def ollama(config, path, body=None):
    """Ask Ollama something on this PC. Nothing here loads a model."""
    request = urllib.request.Request(config.OLLAMA_URL.replace("/api/chat", path),
                                     json.dumps(body).encode() if body else None)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as answer:
        return json.load(answer)


def full_name(model):
    return (model if ":" in model else model + ":latest").lower()


def pull(model):
    return lambda: run(ollama_program() or "ollama", "pull", model)


def check_ollama(config):
    """The models that Ollama has, or None if it can't be asked."""
    try:
        models = [m["name"] for m in ollama(config, "/api/tags")["models"]]
    except (OSError, ValueError, KeyError):
        if ollama_program():
            say(MISSING, "Ollama is installed, but it isn't running.",
                "Open Ollama from the Start menu, then run this check again to see if its model is there.")
        else:
            say(MISSING, "Ollama, the program that runs the AI model.",
                "Download it from https://ollama.com/download, install it and run this check again.")
        return None
    model = config.MODEL_NAME
    if full_name(model) not in map(full_name, models):
        say(MISSING, f"The AI model {model} in Ollama.",
            f"To download it yourself: ollama pull {model}"
            + (f"\nOr use one you have, as MODEL_NAME in config.py: {', '.join(models)}" if models else ""))
        size = " (about 8 GB)" if model == "gemma4:12b" else ""
        offers.append((f"Download the AI model {model}?{size}", pull(model)))
        return models
    say(READY, f"Ollama, with the AI model {model}")
    try:
        sees = "vision" in ollama(config, "/api/show", {"model": model})["capabilities"]
    except (OSError, ValueError, KeyError):      # an older Ollama doesn't say it
        return models
    if not sees:
        say(NOTE, f"{model} can't see images, so \"What's on my screen?\" won't work.")
    return models


def whisper_is_here(size):
    """The same test as in ears.py: is it downloaded completely?"""
    from faster_whisper import download_model
    try:
        folder = size if os.path.isdir(size) else download_model(size, local_files_only=True)
    except Exception:
        return False
    return all(glob.glob(os.path.join(glob.escape(folder), name))
               for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.*"))


def get_whisper(size):
    def download():
        import faster_whisper
        from tqdm.auto import tqdm
        faster_whisper.utils.disabled_tqdm = tqdm          # it hides the progress, and this takes minutes
        faster_whisper.download_model(size)
        return whisper_is_here(size)
    return download


WHISPER_SIZES = {"small": " (about 0.5 GB)", "large-v3-turbo": " (about 1.6 GB)"}


def check_whisper(config):
    size = config.WHISPER_SIZE
    if whisper_is_here(size):
        say(READY, f"Speech recognition: Whisper {size}")
    else:
        say(MISSING, f"Speech recognition: Whisper {size}",
            "Nova also downloads it by itself the first time it starts, if there is internet then.")
        offers.append((f"Download Whisper {size}?{WHISPER_SIZES.get(size, '')}", get_whisper(size)))


def voice_name(path):
    """models/en_US-lessac-medium.onnx -> en_US-lessac-medium, or None if it isn't a voice in models/."""
    folder, name = os.path.split(os.path.normpath(path))
    return name[:-5] if folder == "models" and name.endswith(".onnx") and name.count("-") >= 2 else None


def get_voice(name):
    return lambda: python("-m", "piper_tts.download_voices", "--data-dir", "models", name)


def check_voice(config):
    from piper import PiperVoice
    import mouth
    path = mouth._chosen_voice_path()            # the one you picked, or else PIPER_VOICE
    name = voice_name(path)
    absent = [p for p in (path, path + ".json") if not os.path.exists(p)]
    if absent:
        say(MISSING, "Nova's voice: " + " and ".join(absent),
            f"To download it yourself: python -m piper_tts.download_voices --data-dir models {name}" if name else
            "Check PIPER_VOICE in config.py.")
        if name:
            offers.append((f"Download the voice {name}? (about 63 MB)", get_voice(name)))
        return
    try:
        with quiet():
            PiperVoice.load(path)
    except Exception:
        say(MISSING, f"Nova's voice is damaged: {path}",
            "Delete that file and the .onnx.json file next to it, and run this check again.")
        return
    say(READY, f"Nova's voice: {name or path}")


def wake_files():
    """{file: where to download it} of everything the wake word library wants. If one is missing, wake.py
    goes online for it, or doesn't start."""
    import openwakeword as oww
    urls = [m["download_url"] for group in (oww.FEATURE_MODELS, oww.VAD_MODELS, oww.MODELS) for m in group.values()]
    urls += [url.replace(".tflite", ".onnx") for url in urls if url.endswith(".tflite")]
    folder = os.path.join(os.path.dirname(oww.__file__), "resources", "models")
    return {os.path.join(folder, url.split("/")[-1]): url for url in urls}


def get_wake_files():
    """Not with download_models(): after a download that stopped halfway, that skips files that are missing."""
    from openwakeword.utils import download_file
    for path, url in wake_files().items():
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            download_file(url, os.path.dirname(path))
    return True


def check_wake_word(config):
    from openwakeword.model import Model
    own = config.WAKE_WORD
    if own.endswith(".onnx") and not os.path.exists(own):
        say(NOTE, f"The wake word file {own} is missing, so Nova only listens to \"Hey Jarvis\".",
            "Download Nova again, or check WAKE_WORD in config.py.")
        own = "hey_jarvis"
    files = wake_files()
    if not all(map(os.path.exists, files)):
        say(MISSING, "The files that recognise the wake word",
            "A download stopped halfway, and Nova can't repair that by itself." if any(map(os.path.exists, files)) else
            "Nova also downloads them by itself the first time it starts, if there is internet then.")
        offers.append(("Download the wake word files? (about 20 MB)", get_wake_files))
        return
    extra = [w for w in config.EXTRA_WAKE_WORDS if w != own]
    try:
        from wakescore import load_wake_words
        with quiet():
            _, good = load_wake_words(Model, own, extra)
    except Exception as e:
        say(MISSING, f"The wake word can't be loaded: {short(e)}",
            f"If WAKE_WORD in config.py is right, delete this folder and run this check again:\n"
            f"{os.path.dirname(next(iter(files)))}")
        return
    say(READY, f"Wake word: {config.WAKE_PHRASE if own == config.WAKE_WORD else 'Hey Jarvis'}")
    for word in extra:
        if word not in good:
            say(NOTE, f"The backup wake word \"{word}\" can't be loaded, so Nova works without it.",
                "Check EXTRA_WAKE_WORDS in config.py.")


# ---- Faster, or extra ----
def check_graphics_card(config):
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW).stdout
        name, memory = out.strip().splitlines()[0].rsplit(",", 1)
        gigabytes = round(int(memory) / 1024)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        say(NOTE, "No NVIDIA graphics card found. Nova works without one, but every answer takes longer.")
        return
    say(READY, f"Graphics card: {name}, {gigabytes} GB")
    if gigabytes < 12:
        say(NOTE, "The normal settings need 12 GB. See \"How much VRAM it needs\" in README.md.")
    if str(config.WHISPER_DEVICE).lower() == "cpu":
        return
    folders = os.environ["PATH"].split(os.pathsep)
    for packages in site.getsitepackages() + [site.getusersitepackages()]:      # the same places as ears.py
        folders += glob.glob(os.path.join(packages, "nvidia", "*", "bin"))
    if all(any(os.path.exists(os.path.join(folder, dll)) for folder in folders)
           for dll in ("cublas64_12.dll", "cudnn_ops64_9.dll")):
        say(READY, "NVIDIA files, so Whisper can use the graphics card")
    else:
        say(NOTE, "Whisper runs on the processor, which is slower: two NVIDIA files are missing.",
            "To install them yourself: python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12")
        offers.append(("Install the NVIDIA files, so Whisper can use the graphics card? (about 1.3 GB)",
                       lambda: python("-m", "pip", "install", "nvidia-cublas-cu12", "nvidia-cudnn-cu12")))


def check_languages():
    import language
    import mouth
    voices = {"ro": "ro_RO-mihai-medium", "fr": "fr_FR-siwis-medium"}      # the ones in README.md
    for code, name in language.LANGUAGES.items():
        if code == "en":
            continue
        if mouth.available_voices(code):
            say(READY, f"{name} voice")
        else:
            say(NOTE, f"No {name} voice, so Nova reads {name} with the English one.")
            if code in voices:
                offers.append((f"Download a {name} voice? (about 63 MB)", get_voice(voices[code])))


def check_small_models(config, models, libraries):
    """Gaming mode uses both, coding mode only the small Whisper."""
    model, size = config.GAMING_MODEL, config.GAMING_WHISPER_SIZE
    if models is not None:
        if full_name(model) in map(full_name, models):
            say(READY, f"Gaming mode: the small AI model {model}")
        else:
            say(NOTE, f"Gaming mode doesn't work without the small AI model {model}.")
            about = " (5 to 8 GB)" if model == "gemma4:e2b" else ""
            offers.append((f"Download {model} for gaming mode?{about}", pull(model)))
    if libraries and size != config.WHISPER_SIZE:
        if whisper_is_here(size):
            say(READY, f"Gaming mode and coding mode: Whisper {size}")
        else:
            say(NOTE, f"Gaming mode and coding mode need Whisper {size}. Without it, they go online for it once.")
            offers.append((f"Download Whisper {size}?{WHISPER_SIZES.get(size, '')}", get_whisper(size)))


def check_lm_studio(config):
    """Only looks: any lms command starts LM Studio if it is closed, so then it only looks at the files."""
    model = config.CODING_MODEL
    how = f"In LM Studio, press Ctrl+2, search for {model} and download it (about 22 GB)."
    home = os.path.expanduser(r"~\.lmstudio")
    lms = shutil.which("lms") or os.path.join(home, "bin", "lms.exe")
    if not os.path.exists(lms):
        say(NOTE, "Coding mode doesn't work without LM Studio.",
            "Download it from https://lmstudio.ai and open it once. " + how)
        return
    running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq LM Studio.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, creationflags=NO_WINDOW).stdout
    if b"LM Studio.exe" in running:
        try:
            out = subprocess.run([lms, "ls", "--json"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                                 creationflags=NO_WINDOW).stdout
            here = any(m["modelKey"] == model for m in json.loads(out))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            say(NOTE, "Coding mode: LM Studio is open but doesn't answer, so I can't see if its model is there.")
            return
        if here:
            say(READY, f"Coding mode: LM Studio, with {model}")
        else:
            say(NOTE, f"Coding mode: LM Studio is here, but its model {model} isn't.", how)
        return
    word = model.split("/")[-1].lower()
    if any(word in path.lower() for path in glob.iglob(os.path.join(home, "models", "**", "*.gguf"), recursive=True)):
        say(READY, f"Coding mode: LM Studio, with a file of {word}")
    else:
        say(NOTE, f"Coding mode: LM Studio is here, but I can't find its model {model} while LM Studio is closed.",
            "Open LM Studio and run this check again to be sure. If it isn't there: " + how)


# ---- After a yes ----
def test_sound():
    """Record a moment with the microphone that Nova would use, and beep."""
    import numpy as np
    import sounddevice as sd
    import ears
    import sounds
    try:
        with quiet():
            device = ears._input_device()
        print(f"  Listening for 3 seconds with: {sd.query_devices(device, 'input')['name']}. Say something now.")
        audio = sd.rec(3 * ears.SAMPLE_RATE, samplerate=ears.SAMPLE_RATE, channels=1, dtype="float32", device=device)
        sd.wait()
        loudest = float(np.abs(audio).max())
        if loudest < 0.0001:
            say(MISSING, "The microphone gives only silence.",
                "Is it muted? Also look in Windows Settings, Privacy & security, Microphone:\n"
                "\"Let desktop apps access your microphone\" must be on.")
        elif loudest < 0.01:
            say(NOTE, f"The microphone works, but it heard almost nothing (loudest {loudest:.3f}).",
                "If you did say something, talk closer to it or make it louder in Windows Settings, System, Sound.")
        else:
            say(READY, f"The microphone heard something (loudest {loudest:.3f}).")
    except sd.PortAudioError as e:
        say(MISSING, f"The microphone doesn't work: {short(e)}",
            "Look in Windows Settings, Privacy & security, Microphone, and close other programs that use it.")
    try:
        sounds.beep((880, 300))
    except sd.PortAudioError as e:
        say(MISSING, f"The speaker doesn't work: {short(e)}")
        return
    if ask("  Did you hear a beep?"):
        say(READY, "The speaker works.")
    else:
        say(MISSING, "The beep wasn't heard.",
            "Nova uses the speaker that is chosen in Windows Settings, System, Sound, Output. Check it and its volume.")


def fix_what_you_want():
    """Ask about everything that can be downloaded or installed.
    Returns if anything was, and the questions that don't have to be asked again."""
    done, asked = False, sys.argv[1:]
    for question, fix in offers:
        if question in asked:
            continue
        if not ask(question):
            asked.append(question)
            continue
        try:
            worked = fix()
        except Exception as e:
            print(f"  ({short(e)})")
            worked = False
        print("  Done." if worked else "  That didn't work. Check your internet connection and try again.")
        if worked:
            done = True
        else:
            asked.append(question)
    return done, asked


def main():
    os.chdir(HERE)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace", line_buffering=True)      # a microphone can have any name
    if sys.platform != "win32":
        print("Nova only works on Windows 10 and 11.")
        return 1
    try:
        import config
    except Exception as e:
        print(f"config.py has a mistake in it: {e}\nUndo your last change there and run this check again.")
        return 1

    print("Looking at what Nova needs. This changes nothing and can take half a minute.\n\nNeeded:")
    check_python()
    libraries = check_libraries()
    if libraries:
        sound = check_sound_devices(config)
        check_wake_word(config)
        check_whisper(config)
        check_voice(config)
    else:
        sound = False
        print(f"  {'':<10} The microphone, speaker, wake word, Whisper and voice are checked once that is solved.")
    models = check_ollama(config)

    print("\nFaster, or extra:")
    check_graphics_card(config)
    if libraries:
        check_languages()
    check_small_models(config, models, libraries)
    check_lm_studio(config)

    print()
    if any(question not in sys.argv for question, _ in offers):
        print("I can do these for you. They use the internet. Type y for yes, or press Enter for no.")
        done, asked = fix_what_you_want()
        if done:                       # in a new Python, which also knows what was just installed
            print("\nLooking again.\n")
            return subprocess.run([sys.executable, os.path.abspath(__file__), *asked]).returncode
        print()
    if sound and ask("Test the microphone and speaker? It listens for 3 seconds, saves nothing, and beeps."):
        test_sound()
        print()

    if missing:
        print("Nova isn't ready yet. Still missing:")
        for text in missing:
            print("  - " + text)
        return 1
    print(f"Everything Nova needs is here. Start it with: python wake.py\n"
          f"Then say \"{config.WAKE_PHRASE}\"" + (f" or press {config.HOTKEY}." if config.HOTKEY else "."))
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if os.path.exists(pythonw):
        print(f"\nTo start it together with Windows, make a shortcut (see README.md) with this location:\n"
              f"\"{pythonw}\" \"{os.path.join(HERE, 'wake.py')}\"")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped.")
