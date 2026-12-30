"""STEP 2: the ears. Records your mic and turns speech into text with Whisper.

Test it on its own:  python ears.py
"""
import ctypes
import glob
import itertools
import os
import re
import site
import sys
import threading
import time
from ctypes import wintypes


def _add_nvidia_dlls():
    """On Windows, let Whisper find NVIDIA's GPU libraries if they were pip-installed."""
    if sys.platform != "win32":
        return
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]


_add_nvidia_dlls()

import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402
from faster_whisper import WhisperModel, download_model  # noqa: E402
from faster_whisper.vad import collect_chunks, get_speech_timestamps  # noqa: E402

import config  # noqa: E402
import language  # noqa: E402
import timing  # noqa: E402

SAMPLE_RATE = 16000
_model = None
_on_gpu = False


def _remember_last(encode):
    """Whisper listens to everything twice: to find out the language, and to write down what you said.
    By far the slowest part ("encode") is the same both times, so this keeps the last result."""
    last = []

    def encode_once(features):
        if not last or not np.array_equal(last[0], features):
            last[:] = features, encode(features)
        return last[1]
    return encode_once


def _whisper(size, **options):
    """Load Whisper from this PC. By its name alone, it would ask huggingface.co for a newer version every time.
    Only when it isn't (completely) here yet, it is downloaded."""
    try:
        folder = download_model(size, local_files_only=True)
        if all(glob.glob(os.path.join(glob.escape(folder), name))
               for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.*")):
            size = folder
    except Exception:       # not downloaded yet, or size is a folder of your own
        pass
    model = WhisperModel(size, **options)
    model.encode = _remember_last(model.encode)
    return model


def _load(gpu):
    global _model, _on_gpu
    if gpu:
        _model = _whisper(config.WHISPER_SIZE, device="cuda", compute_type="float16")
        _on_gpu = True
    else:
        _model = _whisper(config.WHISPER_SIZE, device="cpu", compute_type="int8")
        _on_gpu = False


def load_best():
    """Use the graphics card if it really works, otherwise the CPU.

    config.WHISPER_DEVICE: "auto" (default), "gpu" or "cpu".
    "auto" loads Whisper on the GPU and does a tiny test run, because on
    Windows the GPU version can load fine and only fail when it's first used.
    """
    choice = str(getattr(config, "WHISPER_DEVICE", "auto")).lower()
    if choice in ("auto", "gpu"):
        try:
            _load(gpu=True)
            list(_model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), language="en")[0])
            print("(Whisper is running on the graphics card)")
            return
        except Exception as e:
            print(f"(Whisper can't use the graphics card: {e} - using the CPU)")
    _load(gpu=False)
    print("(Whisper is running on the CPU)")


_gaming = False     # is the small Whisper (gaming and coding mode) loaded?


def switch(gaming):
    """Gaming mode and coding mode: a small Whisper on the CPU. Otherwise the normal one.
    If loading fails, the Whisper that was already working stays loaded."""
    global _model, _on_gpu, _gaming
    if gaming == _gaming:
        return
    before = _model, _on_gpu
    try:
        if gaming:
            _model = _whisper(config.GAMING_WHISPER_SIZE, device="cpu", compute_type="int8",
                              cpu_threads=config.GAMING_CPU_THREADS)
            _on_gpu = False
        else:
            load_best()
    except Exception:
        _model, _on_gpu = before
        raise
    _gaming = gaming


last_language = "en"   # language of the last thing you said ("en", "ro", "fr")


def _is_echo(text, hints):
    """Hearing only noise, Whisper sometimes repeats its hint words as if you said them.
    Only 7 words or more count: every single command in the hints is shorter than that."""
    said, hint = (" ".join(re.findall(r"\w+", t.lower())) for t in (text, hints or ""))
    return len(said.split()) >= 7 and said in hint


def _transcribe(audio):
    global last_language
    parts = get_speech_timestamps(audio)
    if not parts:
        return ""
    audio = np.concatenate(collect_chunks(audio, parts)[0])     # skip silent parts
    chosen = language.setting()
    if chosen != "auto":
        lang = chosen
    else:
        # Let Whisper guess, but only choose between the languages Nova speaks
        # (otherwise Romanian often gets mistaken for Italian, Spanish, ...).
        # Without the last bit (0.01 s), because transcribe() leaves that out too: see _remember_last()
        probs = dict(_model.detect_language(features=_model.feature_extractor(audio)[..., :-1])[2])
        ours = {code: probs.get(code, 0.0) for code in language.LANGUAGES}
        best = max(ours, key=ours.get)
        # Whisper isn't sure (short sound, noise): stay in the language you used last
        lang = best if ours[best] >= 0.3 else last_language
        print("(language: " + ", ".join(f"{c} {p:.2f}" for c, p in ours.items())
              + f" -> {lang})")
    last_language = lang
    print(f"(language: {language.name(lang)})")
    hints = language.HINTS.get(lang)
    segments, _ = _model.transcribe(audio, language=lang, initial_prompt=hints)
    text = " ".join(s.text for s in segments).strip()
    if _is_echo(text, hints):
        print(f"(Whisper repeated its hint words: {text!r} - ignored)")
        return ""
    return text


class _WAVEOUTCAPS(ctypes.Structure):
    _fields_ = [("maker", wintypes.WORD), ("product", wintypes.WORD), ("version", wintypes.UINT),
                ("name", wintypes.WCHAR * 32), ("formats", wintypes.DWORD), ("channels", wintypes.WORD),
                ("reserved", wintypes.WORD), ("support", wintypes.DWORD)]


def _default_speaker():
    """The name of the speaker that is chosen in Windows, or "" if there is none."""
    winmm = ctypes.windll.winmm
    ANY_SPEAKER, WHICH_IS_IT = ctypes.c_void_p(0xFFFFFFFF), 0x2015     # the sound library asks it like this too
    number, flags, speaker = wintypes.DWORD(0xFFFFFFFF), wintypes.DWORD(), _WAVEOUTCAPS()
    winmm.waveOutMessage(ANY_SPEAKER, WHICH_IS_IT, ctypes.byref(number), ctypes.byref(flags))
    if number.value != 0xFFFFFFFF:
        winmm.waveOutGetDevCapsW(ctypes.c_void_p(number.value), ctypes.byref(speaker), ctypes.sizeof(speaker))
    return speaker.name


def _look_at_devices():
    """How many microphones and speakers Windows has right now, and which speaker is chosen.
    This is quick and disturbs nothing."""
    return ctypes.windll.winmm.waveInGetNumDevs(), ctypes.windll.winmm.waveOutGetNumDevs(), _default_speaker()


_known_devices = _look_at_devices()     # when the sound library made its list


def devices_changed():
    """Was something plugged in or out, or another speaker chosen? The sound library only looks when it
    starts, so until it is restarted it doesn't know a new device, and keeps talking to the old speaker."""
    return _look_at_devices() != _known_devices


def restart_audio():
    """Let the sound library look for devices again. This cuts off everything that is playing."""
    global _known_devices
    sd.stop()                   # first, or it would close the last sound again later, when that is gone
    sd._terminate()
    _known_devices = _look_at_devices()
    sd._initialize()


# Names that are NOT real microphones (virtual devices, system mixers, line inputs)
_NOT_A_MIC = ("steam", "sound mapper", "primary sound capture", "stereo mix", "wave",
              "line", "analog connector", "virtual", "cable output", "voicemeeter")
_cached_device = "unset"


def _mic_score(name):
    """Higher = better choice. Dedicated USB mics first, Bluetooth headsets last."""
    n = name.lower()
    if any(bad in n for bad in _NOT_A_MIC):
        return None
    score = 0
    if any(good in n for good in ("hyperx", "solocast", "quadcast", "yeti", "rode", "fifine",
                                  "shure", "razer", "elgato", "usb", "webcam", "camera")):
        score += 3
    if "microphone" in n or "mic" in n:
        score += 1
    if "realtek" in n:           # onboard jack - often nothing is plugged into it
        score -= 2
    if "hands-free" in n or "headset" in n:   # Bluetooth headsets: muffled + cut out the sound
        score -= 4
    return score


def _has_signal(index):
    """Listen for a moment: a real, plugged-in mic always picks up a little room noise."""
    try:
        a = sd.rec(int(0.6 * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1,
                   dtype="float32", device=index)
        sd.wait()
        # A muted or unplugged mic gives (almost) exact silence. Good USB mics like
        # the HyperX are VERY quiet in a silent room, so the bar has to be low.
        return float(np.abs(a).max()) > 0.00001
    except Exception:
        return False


def _auto_detect():
    devices = sd.query_devices()
    default_api = sd.default.hostapi if sd.default.hostapi >= 0 else 0
    candidates = []
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0 and d["hostapi"] == default_api:
            sc = _mic_score(d["name"])
            if sc is not None:
                candidates.append((sc, i, d["name"]))
    candidates.sort(key=lambda c: -c[0])
    for sc, i, name in candidates:
        if _has_signal(i):
            print(f"(auto-picked mic: {name})")
            return i
    if candidates:   # nothing had signal - just take the best-looking one
        print(f"(auto-picked mic without signal check: {candidates[0][2]})")
        return candidates[0][1]
    return None


def _input_device(refresh=False):
    """Which mic to use.

    config.INPUT_DEVICE = "auto"  -> pick the best real mic automatically
    config.INPUT_DEVICE = "HyperX" -> the first mic whose name contains that text
    config.INPUT_DEVICE = None    -> the Windows default mic
    """
    global _cached_device
    if _cached_device != "unset" and not refresh:
        return _cached_device
    wanted = getattr(config, "INPUT_DEVICE", "auto")
    if not wanted:
        _cached_device = sd.query_devices(kind="input")["index"]
    elif str(wanted).lower() == "auto":
        _cached_device = _auto_detect()
    else:
        _cached_device = None
        for i, dev in enumerate(sd.query_devices()):
            if wanted.lower() in dev["name"].lower() and dev["max_input_channels"] > 0:
                _cached_device = i
                break
        if _cached_device is None:
            print(f"(No mic matching '{wanted}' found - trying auto-detect)")
            _cached_device = _auto_detect()
    return _cached_device

MAX_SECONDS = 20         # never record longer than this, counted from when you start talking
WAIT_FOR_SPEECH = 5      # give up if you don't start talking within this time
SILENCE_TO_STOP = 0.8    # stop this long after you stop talking
HEAD_START = 0.4         # on the graphics card, Whisper already starts after this much of that silence

# Things Whisper "hears" in silence or noise - treat them as nothing
_HALLUCINATIONS = {"thanks for watching", "thank you for watching", "thank you",
                   "you", "bye", "subtitles by the amara.org community",
                   # French and Romanian versions of the same thing
                   "merci d'avoir regardé cette vidéo", "merci d'avoir regardé", "merci",
                   "sous-titrage st' 501", "sous-titres réalisés par la communauté d'amara.org",
                   "mulțumesc pentru vizionare", "vă mulțumesc pentru vizionare",
                   "abonează-te", "nu uitați să vă abonați"}


def _flush(stream):
    """Throw away audio that piled up (e.g. the end of 'Hey Jarvis' or the beep)."""
    n = stream.read_available
    if n:
        stream.read(n)


speech_ended = 0.0      # when you stopped talking (time.time()), for the log
silence_level = 0.0     # anything softer than this in the last recording is not a word, not even a soft one
BLOCK = SAMPLE_RATE // 10                       # record in pieces of 100 ms


class _HeadStart:
    """Lets Whisper start while Nova still waits to see if you're really done talking. If you go on
    talking, or if there was any sound after all, that work is thrown away."""

    def __init__(self):
        self.thread = None

    def start(self, audio):
        if self.thread and self.thread.is_alive():      # still busy with an earlier pause
            return
        self.length, self.text, self.language_before = len(audio), None, last_language
        self.thread = threading.Thread(target=self._work, args=(audio,), daemon=True)
        self.thread.start()

    def _work(self, audio):
        try:
            self.text = _transcribe(audio)
        except Exception as e:              # listen() tries again, and knows what to do then
            print(f"(Whisper's head start failed: {e})")

    def finish(self, audio):
        """The text, or None if Whisper has to listen to the whole recording."""
        global last_language
        if not self.thread:
            return None
        self.thread.join()
        rest = audio[self.length:]
        rest = rest[:len(rest) // BLOCK * BLOCK].reshape(-1, BLOCK)
        if self.text is not None and np.sqrt(np.mean(rest ** 2, axis=1)).max(initial=0) <= silence_level:
            return self.text
        last_language = self.language_before
        return None


def _record_until_quiet(stream=None, wait_for_speech=None, on_pause=None):
    """Record until you stop talking (instead of always waiting a fixed time).
    on_pause: gets the recording so far when you have been quiet for HEAD_START seconds.

    If an open mic stream is passed in, it records from that one, so a
    Bluetooth headset doesn't have to reconnect its mic (which cuts the sound).
    """
    if stream is None:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            device=_input_device()) as own:
            return _record_until_quiet(own, wait_for_speech, on_pause)
    global speech_ended, silence_level
    _flush(stream)
    chunks, noise, peak, heard, quiet = [], None, 0.0, False, 0
    for i in itertools.count():
        data, _ = stream.read(BLOCK)
        chunks.append(data.copy())
        rms = float(np.sqrt(np.mean(data ** 2)))
        noise = rms if noise is None else min(noise, rms)
        peak = max(peak, rms)
        if not heard:
            if rms > max(3 * noise, 0.004) and i >= 2:
                heard, started = True, i
            elif i * 0.1 >= (wait_for_speech or WAIT_FOR_SPEECH):
                break
        else:
            quiet = quiet + 1 if rms < max(0.25 * peak, 2 * noise) else 0
            if quiet * 0.1 >= SILENCE_TO_STOP or (i - started + 1) * 0.1 >= MAX_SECONDS:
                break
            if on_pause and quiet == round(HEAD_START * 10):
                on_pause(np.concatenate(chunks)[:, 0])
    speech_ended = time.time() - quiet * 0.1
    silence_level = max(2 * noise, 0.02 * peak)
    audio = np.squeeze(np.concatenate(chunks))
    print(f"(recorded {len(audio)/SAMPLE_RATE:.1f}s, speech heard: {heard}, "
          f"loudest {peak:.3f}, background {noise or 0:.4f})")
    return audio, heard


def _clean(text):
    """Remove a repeated wake word and ignore Whisper's silence hallucinations."""
    t = text.strip()
    low = t.lower()
    phrase = str(getattr(config, "WAKE_PHRASE", "Hey Jarvis")).lower()
    name = phrase.replace("hey", "").strip(" ,")
    for wake in (phrase, phrase.replace(" ", ", ", 1), name, "hey jarvis", "jarvis"):
        if re.match(re.escape(wake) + r"(?![\w'’])", low):      # not "Novak" or "Nova's"
            t = t[len(wake):].lstrip(" ,.!?")
            low = t.lower()
    if low.strip(" .!?") in _HALLUCINATIONS:
        return ""
    return t


def listen(stream=None, wait_for_speech=None, on_recorded=None):
    """Record until you stop talking and return the text you said.

    wait_for_speech: seconds to wait for you to start talking (default WAIT_FOR_SPEECH)
    on_recorded: called the moment recording stops (e.g. to play a "thinking" sound)
    """
    if _model is None:
        load_best()

    print("Listening...")
    early = _HeadStart()        # not on the processor: too slow to be done in time, and your game needs it
    audio, heard = _record_until_quiet(stream, wait_for_speech, early.start if _on_gpu else None)
    if on_recorded:
        on_recorded()
    if not heard:
        return ""   # nobody talked - don't let Whisper invent something

    timing.start(speech_ended)
    timing.done("silence")
    started = time.time()
    try:
        text = early.finish(audio)
        if text is None:
            text = _transcribe(audio)
    except RuntimeError:
        if not _on_gpu:
            raise
        # GPU loaded but its libraries are missing -> switch to CPU for good
        print("(GPU Whisper failed, switching to CPU)")
        _load(gpu=False)
        text = _transcribe(audio)
    timing.done("Whisper")
    print(f"(understood in {time.time() - started:.1f}s)")
    if text.strip() and not _clean(text):
        print(f"(Whisper heard: {text.strip()!r} - ignored)")
    return _clean(text)

if __name__ == "__main__":
    input("Press Enter and say something...")
    print("You said:", listen())
