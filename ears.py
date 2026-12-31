"""STEP 2: the ears. Records your mic and turns speech into text with Whisper.

Test it on its own:  python ears.py
"""
import contextlib
import ctypes
import glob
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
from faster_whisper.vad import collect_chunks, get_speech_timestamps, get_vad_model  # noqa: E402

import config  # noqa: E402
import language  # noqa: E402
import timing  # noqa: E402

SAMPLE_RATE = 16000
_model = None
_on_gpu = False


@contextlib.contextmanager
def _encode_once(model):
    """Whisper listens to everything twice: to find out the language, and to write down what you said.
    By far the slowest part ("encode") is the same both times, so in this block the last result is kept."""
    encode, last = model.encode, []

    def encode_once(features):
        if not last or not np.array_equal(last[0], features):
            last[:] = features, encode(features)
        return last[1]

    model.encode = encode_once
    try:
        yield
    finally:
        del model.encode        # or the model points to itself, and stays on the graphics card after switch()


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
    return WhisperModel(size, **options)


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


NOTHING = -9.0
DOUBT = -1.0            # text that fits the sound worse than this is invented
DOUBT_HINTS = -0.6      # stricter for a command from the hint words: a cough was once "Coding mode on."
SURE = 0.5              # below this, Whisper is only guessing which language you speak
# When Nova has to compare the languages (see _best_language), next to how well the text fits the sound:
SAME_LANGUAGE = 0.15    # head start for the language you used last
SOUNDS_LIKE = 0.05      # how much Whisper's own guess counts
OTHER_WORDS = 0.4       # for text with the words of another language, like "Set a timer" as Romanian


def _is_hint(text, hints):
    """Is this exactly one of the example commands in the hints, or a few of them?"""
    said, commands = ({language.plain(command) for command in re.split(r"[.?!]", t)} for t in (text, hints or ""))
    return said <= commands | {""}


def _is_loop(text):
    """Hearing only a scrap of a word, Whisper sometimes writes the same thing over and over, and is sure of it.
    Four times counts: "yes, yes, yes" can be you."""
    said = [language.plain(part) for part in re.split(r"[.,?!]", text)]
    return any(said.count(part) >= 4 for part in said if part)


def _write_down(audio, lang):
    """What was said, if it was in this language, and how well that fits the sound (0 = perfect, -1 = badly)."""
    hints = language.HINTS.get(lang)
    # With sounds it can't make out, Whisper can go on inventing words for many seconds, so there is a limit
    # on how often it tries again and how much it writes (you say about 4 of these word pieces per second).
    # Never more than 200: with the hints and what it already wrote, its limit is 448, and then it stops with an error.
    segments, _ = _model.transcribe(audio, language=lang, initial_prompt=hints, temperature=[0.0, 0.2, 0.4],
                                    max_new_tokens=min(200, 20 + 10 * len(audio) // SAMPLE_RATE))
    segments = list(segments)
    text = " ".join(s.text for s in segments).strip()
    fit = float(np.mean([s.avg_logprob for s in segments])) if text else NOTHING
    if text and (_is_echo(text, hints) or fit < DOUBT_HINTS and _is_hint(text, hints)):
        print(f"(Whisper repeated its hint words: {text!r}, fits {fit:.2f} - ignored)")
        return "", NOTHING
    if text and (fit < DOUBT or _is_loop(text)):
        print(f"(Whisper only guessed: {text!r}, fits {fit:.2f} - ignored)")
        return "", NOTHING
    return text, fit


def _transcribe(audio):
    parts = get_speech_timestamps(audio)
    if not parts:
        return ""
    with _encode_once(_model):
        return _in_your_language(np.concatenate(collect_chunks(audio, parts)[0]))     # skip silent parts


def _best_language(probs, tried):
    """The language you most likely spoke. probs: Whisper's guess, tried: what it wrote down in each language.
    How well the text fits isn't enough: in English with an accent, Romanian often fits just as well."""
    def score(code):
        text, fit = tried[code]
        return (fit + SOUNDS_LIKE * np.log(max(probs[code], 0.02)) + (SAME_LANGUAGE if code == last_language else 0)
                - (OTHER_WORDS if language.not_in(text, code) else 0))
    return max(tried, key=score) if any(text for text, _ in tried.values()) else last_language


def _in_your_language(audio):
    """Find out which language you speak, and write down what you said."""
    global last_language
    lang = language.setting()
    if lang != "auto":
        last_language = lang
        return _write_down(audio, lang)[0]
    # Let Whisper guess, but only choose between the languages Nova speaks
    # (otherwise Romanian often gets mistaken for Italian, Spanish, ...).
    # Without the last bit (0.01 s), because transcribe() leaves that out too: see _encode_once()
    probs = dict(_model.detect_language(features=_model.feature_extractor(audio)[..., :-1])[2])
    ours = {code: probs.get(code, 0.0) for code in language.LANGUAGES}
    lang = max(ours, key=ours.get)
    found = ", ".join(f"{c} {p:.2f}" for c, p in ours.items())
    if ours[lang] >= SURE:
        text = _write_down(audio, lang)[0]
    else:
        # A short command like "mai tare" says little about the language. Write it down in each one, and
        # compare them. The slowest part of Whisper's work is not done again for this.
        tried = {code: _write_down(audio, code) for code in ours}
        lang = _best_language(ours, tried)
        text = tried[lang][0]
        found += "; how well it fits: " + ", ".join(f"{c} {fit:.2f}" for c, (_, fit) in tried.items())
    last_language = lang
    print(f"(language: {found} -> {language.name(lang)})")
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
SILENCE_TO_STOP = 0.7    # stop this long after your last word
GO_ON_WITHIN = 1.0       # talk again this soon after that, while Whisper is still busy, and it's one command
SOFTEST = 0.15           # softer than this part of your loudest word isn't you: a game, a video, someone else
BEFORE_SPEECH = 0.4      # Whisper also gets this much from before your first word
END_OF_WAKE_WORD = 0.3   # Nova can wake up just before you finish saying "Nova", so this part is no command yet
SPEECH_TO_START = 3      # this many pieces of 32 ms with speech in them, or it was only a click

# Things Whisper "hears" in silence or noise - treat them as nothing
_HALLUCINATIONS = {"thanks for watching", "thank you for watching", "thank you",
                   "you", "bye", "subtitles by the amara.org community",
                   # French and Romanian versions of the same thing
                   "merci d'avoir regardé cette vidéo", "merci d'avoir regardé", "merci",
                   "sous-titrage st' 501", "sous-titrage société radio-canada",
                   "sous-titres réalisés par la communauté d'amara.org",
                   "mulțumesc pentru vizionare", "vă mulțumesc pentru vizionare",
                   "abonează-te", "nu uitați să vă abonați"}


def _flush(stream):
    """Throw away audio that piled up (e.g. the end of 'Hey Jarvis' or the beep)."""
    n = stream.read_available
    if n:
        stream.read(n)


speech_ended = 0.0      # when you stopped talking (time.time()), for the log
_FRAME = 512            # the speech detector looks at pieces of 32 ms
_LOOK_BACK = 48         # and hears the last 1.5 s again each time, because it needs to know what came before


def _is_speech(audio):
    """For the last 1.5 s of this recording, in pieces of 32 ms: are you talking? The same small model decides
    that also cuts the silence out for Whisper, in a few milliseconds. Loudness alone can't tell: a key press
    is louder than a soft voice."""
    pieces = min(len(audio) // _FRAME, _LOOK_BACK)
    if not pieces:
        return np.zeros(0, dtype=bool)
    audio = audio[-pieces * _FRAME:]
    louder = min(100, 0.3 / max(float(np.abs(audio).max()), 1e-6))      # some microphones are very quiet
    return get_vad_model()(audio * louder).ravel() > 0.5


class _Recording:
    """What the microphone hears. just_heard: the sound of the wake word, when it was just said. Empty if you
    interrupted Nova: that sound has Nova's own voice in it.
    heard_already: a part that was recorded before, but may be the start of your command."""

    def __init__(self, stream, just_heard=None, heard_already=None):
        self.stream = stream
        self.audio = np.zeros(0, dtype=np.float32) if just_heard is None else just_heard
        self.woke_up = self.seconds
        self.after_wake_word = just_heard is not None       # its end can still be in the recording
        self.count_from = self.seconds + (0 if just_heard is None else END_OF_WAKE_WORD)
        self.talking = False
        self.started = None         # when you started talking, in seconds from the start of the recording
        self.last = 0.0             # when you said the last thing
        self.loudest = 0.0
        if heard_already is not None:       # it can be longer than the 1.5 s that _is_speech() looks back
            for start in range(0, len(heard_already), SAMPLE_RATE // 10):
                self._add(heard_already[start:start + SAMPLE_RATE // 10])

    @property
    def seconds(self):
        return len(self.audio) / SAMPLE_RATE

    def hear(self):
        """Record 100 ms more, and notice if you're talking in it."""
        data, _ = self.stream.read(SAMPLE_RATE // 10)
        self._add(data[:, 0])

    def _add(self, sound):
        """This was heard next. Speech from before count_from doesn't count."""
        self.audio = np.concatenate([self.audio, sound])
        speech = _is_speech(self.audio)
        if not len(speech):
            return
        pieces = self.audio[-len(speech) * _FRAME:].reshape(-1, _FRAME)
        loud = np.sqrt(np.mean(pieces ** 2, axis=1))
        ends = self.seconds - np.arange(len(speech))[::-1] * _FRAME / SAMPLE_RATE
        speech &= (loud > SOFTEST * self.loudest) & (ends > self.count_from)
        if speech.sum() < (1 if self.talking else SPEECH_TO_START):
            return
        self.talking = True
        self.loudest = max(self.loudest, float(loud[speech].max()))
        self.last = max(self.last, float(ends[speech][-1]))
        if self.started is None:
            self.started = float(ends[speech][0])

    def until_quiet(self, wait_for_speech=None):
        """Record until you stop talking (instead of always waiting a fixed time)."""
        global speech_ended
        give_up = self.seconds + (wait_for_speech or WAIT_FOR_SPEECH)
        while True:
            self.hear()
            if self.started is None:
                if self.seconds >= give_up:
                    break
            elif self.seconds - self.last >= SILENCE_TO_STOP or self.seconds - self.started >= MAX_SECONDS:
                break
        heard = self.started is not None
        speech_ended = time.time() - (self.seconds - self.last if heard else 0)
        print(f"(recorded {self.seconds:.1f}s, speech heard: {heard}, loudest {self.loudest:.4f})")
        return heard

    def goes_on(self, busy):
        """While Whisper is busy: do you go on talking after all?"""
        self.talking, self.count_from = False, self.seconds
        while busy() and not self.talking and self.seconds - self.count_from < GO_ON_WITHIN \
                and self.seconds - self.started < MAX_SECONDS:
            self.hear()
        return self.talking

    @property
    def one_breath(self):
        """Did your command follow right after "Hey Nova"?"""
        return self.woke_up > 0 and self.started < self.woke_up + END_OF_WAKE_WORD + 0.1

    def command(self):
        """The part for Whisper. "Hey Nova, open Steam" in one breath stays whole: half a "Nova" at the start
        confuses Whisper more."""
        if self.one_breath:
            return self.audio
        return self.audio[max(0, int((self.started - BEFORE_SPEECH) * SAMPLE_RATE)):]


class EarlyWords:
    """Records while the beep plays, for when you don't wait for it. The beep can take a second, because
    headphones have to wake up first.

    Use:  with EarlyWords(stream) as early: ...beep...
          listen(stream, early=early)
    """

    def __init__(self, stream, just_heard=None):
        if just_heard is None or not len(just_heard):       # otherwise your first word follows right after it
            _flush(stream)
        self.recording = _Recording(stream, just_heard)

    def _record(self):
        while self.running:
            self.recording.hear()

    def __enter__(self):
        self.running = True
        self.reading = _InBackground(self._record)
        return self

    def __exit__(self, *exc):
        self.running = False
        self.reading.result()


def _without_wake_word(text):
    """For "Hey Nova, open Steam" in one breath. Whisper also writes it as "Hei Nova" or "Et Nova"."""
    names = "|".join(re.escape(str(phrase).replace("_", " ").split()[-1])
                     for phrase in (getattr(config, "WAKE_PHRASE", "Hey Jarvis"), "Hey Jarvis"))
    # Only what "Hey" can sound like, so that "Stop, Nova" and "Open Nova settings" stay whole
    hey = r"[hk]?[aeiyàâéèêëîï]{1,3}[thdj]?"
    return re.sub(rf"\A\W*({hey}\W+)?({names})(?![\w'’])\W*", "", text, flags=re.IGNORECASE)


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


def _understand(audio):
    try:
        return _transcribe(audio)
    except RuntimeError:
        if not _on_gpu:
            raise
        # GPU loaded but its libraries are missing -> switch to CPU for good
        print("(GPU Whisper failed, switching to CPU)")
        _load(gpu=False)
        return _transcribe(audio)


class _InBackground(threading.Thread):
    """Runs work(*args) while this thread goes on. result() waits for it, and raises its error if it failed."""

    def __init__(self, work, *args):
        super().__init__(daemon=True)
        self._work, self._args, self._result, self._error = work, args, None, None
        self.start()

    def run(self):
        try:
            self._result = self._work(*self._args)
        except BaseException as e:
            self._error = e

    def result(self):
        self.join()
        if self._error:
            raise self._error
        return self._result


def listen(stream=None, wait_for_speech=None, on_recorded=None, early=None):
    """Record until you stop talking and return the text you said.

    wait_for_speech: seconds to wait for you to start talking (default WAIT_FOR_SPEECH)
    on_recorded: called the moment recording stops (e.g. to play a "thinking" sound). If you only paused and
        go on talking, it is called again later.
    early: the EarlyWords from during the beep

    If an open mic stream is passed in, it records from that one, so a
    Bluetooth headset doesn't have to reconnect its mic (which cuts the sound).
    """
    global last_language
    if _model is None:
        load_best()

    if stream is None:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=_input_device()) as own:
            return listen(own, wait_for_speech, on_recorded)     # never early: that needs an open mic

    print("Listening...")
    if early:
        recording = early.recording
    else:
        _flush(stream)
        recording = _Recording(stream)
    while True:
        heard = recording.until_quiet(wait_for_speech)
        if on_recorded:
            on_recorded()
        if not heard:
            return ""   # nobody talked - don't let Whisper invent something
        timing.start(speech_ended)
        timing.done("silence")
        started, language_before = time.time(), last_language
        whisper, stopped = _InBackground(_understand, recording.command()), len(recording.audio)
        goes_on = recording.goes_on(whisper.is_alive)
        while (goes_on or recording.after_wake_word) and whisper.is_alive():     # the microphone only remembers a moment
            recording.hear()
        text = whisper.result()
        if recording.after_wake_word:
            text = _without_wake_word(text)
        if goes_on:
            print("(you went on talking, so Whisper listens to all of it again)")
        elif recording.after_wake_word and not _clean(text):
            # Nova can wake up at the "Hey" already. Then "Nova" seemed to be your command, but you wait for the beep
            print("(that was only the wake word, or nothing: still listening)")
            recording = _Recording(stream, heard_already=recording.audio[stopped:])
        else:
            break
        last_language = language_before
    timing.done("Whisper")
    print(f"(understood in {time.time() - started:.1f}s)")
    if text.strip() and not _clean(text):
        print(f"(Whisper heard: {text.strip()!r} - ignored)")
    return _clean(text)

if __name__ == "__main__":
    input("Press Enter and say something...")
    print("You said:", listen())
