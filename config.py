"""Settings you can change without touching the rest of the code."""

# Where your model server runs. Ollama in WSL is usually reachable from Windows here.
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"   # not "localhost": Windows tries IPv6 first, 2 s slower

# Use a 12B model - the 35B one is too slow for talking back and forth.
MODEL_NAME = "gemma4:12b"  # change to whatever `ollama list` shows

# Whisper size: "small" is fine for English only. "large-v3-turbo" understands
# Romanian and French much better and is still fast on a graphics card
# (first start downloads it, about 1.6 GB). On a CPU only, use "small".
WHISPER_SIZE = "large-v3-turbo"

# Piper voice file (download it into the models/ folder, see README)
PIPER_VOICE = "models/en_US-lessac-medium.onnx"

# Which microphone to use:
#   "auto"    -> picks the best real mic by itself (USB mics first, Bluetooth headsets last)
#   "HyperX"  -> use the mic whose name contains this text
#   None      -> the Windows default mic (restart Nova after you choose another one in Windows)
INPUT_DEVICE = "auto"

ASSISTANT_NAME = "Nova"

# Whisper (speech-to-text): "auto" uses the graphics card if it works, else the CPU
WHISPER_DEVICE = "auto"

# Wake word: a built-in name like "hey_jarvis", or your own trained model file,
# e.g. "models/hey_nova.onnx". WAKE_PHRASE is just how it's written in messages.
WAKE_WORD = "wakewords/hey_nova.onnx"
WAKE_PHRASE = "Hey Nova"

# Backup wake words that also work, for when the main one misses you.
# Use [] to only listen for WAKE_WORD.
EXTRA_WAKE_WORDS = ["hey_jarvis"]

# How sure Nova must be that it heard the wake word, 0 to 1. Lower it if Nova misses you, raise it if
# Nova wakes up by accident. "python wake_tune.py" finds a good number from your own recordings.
WAKE_THRESHOLD = 0.3

# Keyboard shortcut that works like the wake word (F1 to F12). None = off.
HOTKEY = "F9"

# Language: "auto" = answer in the language you speak (English, Romanian or French),
# or "en" / "ro" / "fr" to always use one. You can also change it in the tray icon.
LANGUAGE = "auto"

# After Nova answers, keep listening this many seconds for another command
# without the wake word. 0 = off: Nova only listens after "Hey Nova" (or F9).
FOLLOW_UP_SECONDS = 0

# How much text the AI model keeps in mind at once. Bigger uses more VRAM and is slower.
CONTEXT_SIZE = 8192

# Gaming mode ("gaming mode" / "gaming mode off"): Nova runs on the processor, so the
# graphics card stays free for your game. The model must be in `ollama list`.
GAMING_MODEL = "gemma4:e2b"
GAMING_CPU_THREADS = 4          # more = faster answers, but less processor for the game
GAMING_WHISPER_SIZE = "small"
GAMING_OPEN_DISCORD = True      # open Discord when gaming mode starts
GAMING_VOLUME = None            # Windows volume when it starts, 0 to 100. None = don't change

# Coding mode ("coding mode on" / "coding mode off"): Nova unloads its own AI models and loads a
# big coding model in LM Studio. The model name must be exactly as in `lms ls`.
# To try other numbers without loading anything: lms load <model> --estimate-only -c 65536 --gpu 0.4
CODING_MODEL = "qwen/qwen3.6-35b-a3b"
CODING_CONTEXT = 65536          # how much code it keeps in mind. Bigger uses more memory
CODING_GPU = 0.4                # part of the model on the graphics card, 0 to 1 (0.4 fills 11 of 12 GB, with Windows)
CODING_APPS = []                # other apps to open too, by Start menu name, like ["Visual Studio Code"]

# Windows only shows tray icons on the main monitor. True = Nova also draws its dot
# on the taskbar of your other monitors (left-click = talk, right-click = menu).
# If Smooth replaces your taskbar, the dot sits left of Smooth's bar on every monitor.
SECOND_TASKBAR_DOT = True
# Room (in pixels) to leave between the clock and Nova's dot on the second taskbar,
# for other apps that draw icons there too (Bluebatt with 2 icons = 64). Not used with Smooth.
SECOND_TASKBAR_DOT_GAP = 64
