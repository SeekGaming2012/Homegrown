"""The ONLY things the assistant is allowed to do on your PC.

The model never runs its own commands. It can only pick a name from this list.
To add a new action: write a small function and add it to ACTIONS.
"""
import ctypes
import datetime
import difflib
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from ctypes import wintypes

import emojis
import language
import sounds


# ---- YOUR GAMES -------------------------------------------------------------
# name: Steam App ID. To find a game's ID: in Steam, right-click the game ->
# Properties -> Updates (the App ID is shown there), or look at the number in
# its Steam store link: store.steampowered.com/app/<THIS NUMBER>/
# Use simple lowercase names with underscores - that's what Jarvis will match.
GAMES = {
    "phasmophobia": 739630,
    "fc_27": 4080220,
}
# -----------------------------------------------------------------------------


def _media_key(code):
    """Press a media key (like the ones on a keyboard) - works with Spotify, YouTube, etc."""
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)   # key down
    ctypes.windll.user32.keybd_event(code, 0, 2, 0)   # key up


def open_steam():
    os.startfile("steam://open/main")
    return "Opening Steam."


def open_spotify():
    os.startfile("spotify:")
    return "Opening Spotify."


def open_browser():
    os.startfile("https://www.google.com")
    return "Opening your browser."


def play_pause():
    _media_key(0xB3)
    return "Done."


def next_song():
    _media_key(0xB0)
    return "Skipping."


def previous_song():
    _media_key(0xB1)
    return "Going back."


def play_song(query=None):
    """Open Spotify straight on the search results for a song.

    Without Spotify Premium, apps aren't allowed to start a specific song,
    so you click play on the top result yourself.
    """
    if not query or not str(query).strip():
        return "Which song should I look for?"
    os.startfile("spotify:search:" + urllib.parse.quote(str(query).strip()))
    return f"Here's {query} on Spotify."


# ---- Any installed app (found automatically from the Start menu) ------------
_installed_apps = {}      # lowercase name -> (real name, AppID)
_SKIP_WORDS = ("uninstall", "dezinstal", "désinstall", "readme", "release notes", "documentation", "help", "website",
               "manual", "license", "changelog")


def _load_installed_apps():
    """Ask Windows for everything in the Start menu, including Store apps."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, encoding="utf-8", timeout=30, creationflags=0x08000000).stdout
        data = json.loads(out) if out.strip() else []
    except Exception as e:
        print(f"(Could not read the Start menu apps: {e})")
        return
    if isinstance(data, dict):
        data = [data]
    for app in data:
        name, app_id = app.get("Name", ""), app.get("AppID", "")
        if name and app_id and not any(w in name.lower() for w in _SKIP_WORDS):
            _installed_apps[name.lower()] = (name, app_id)
    print(f"(Found {len(_installed_apps)} apps in the Start menu)")


# Short names people say -> the real Start menu name
_APP_NICKNAMES = {"vs code": "visual studio code", "vscode": "visual studio code",
                  "code": "visual studio code", "explorer": "file explorer",
                  "files": "file explorer", "word": "word", "settings": "settings",
                  "cloud": "claude", "clod": "claude",   # Whisper often hears "Claude" as "Cloud"
                  "setari": "settings", "setarile": "settings", "parametres": "settings", "reglages": "settings",
                  "fisiere": "file explorer", "fisierele": "file explorer", "fichiers": "file explorer",
                  "explorateur": "file explorer", "explorateur de fichiers": "file explorer",
                  "calculatrice": "calculator", "bloc notes": "notepad"}


def _find_app(wanted, guess=True):
    """Match what you said to an installed app name, even if it isn't exact.
    guess: also a name that only looks like it, for when Whisper misheard you."""
    w = wanted.lower().strip().removesuffix(" app")
    if w in _installed_apps:                   # in a Romanian Windows, "setări" is the real name
        return _installed_apps[w]
    w = _APP_NICKNAMES.get(language.plain(w), w)
    if w in _installed_apps:
        return _installed_apps[w]
    starts = [k for k in _installed_apps if k.startswith(w)]
    if starts:
        return _installed_apps[min(starts, key=len)]
    contains = [k for k in _installed_apps if w in k]
    if contains:
        return _installed_apps[min(contains, key=len)]
    if not guess:
        return None
    close = difflib.get_close_matches(w, list(_installed_apps), n=1, cutoff=0.7)
    return _installed_apps[close[0]] if close else None


# Words that are in the names of many apps, or that you say about other things
_NO_APP_NAME = set("""app apps microsoft windows google adobe studio file files the and for your new center centre tool tools
                   manager player viewer editor assistant support desktop launcher game games setup code pro free""".split())


def apps_named(text):
    """The names of installed apps that are in what you said, at most 3: "my OBS doesn't work" -> ["OBS Studio"]."""
    said = language.plain(text)
    for nickname, name in _APP_NICKNAMES.items():
        if nickname != name and nickname not in ("code", "cloud", "clod"):
            said = re.sub(rf"\b{nickname}\b", name, said)
    words, found = set(said.split()), []
    for name, _ in list(_installed_apps.values()):
        parts = language.plain(name).split()
        hits = [p for p in parts if p in words and len(p) > 2 and p not in _NO_APP_NAME]
        if hits:
            found.append((-len(hits), len(parts), name))
    return [name for *_, name in sorted(found)[:3]]


def open_app(name=None):
    """Open any app from the Start menu by name, e.g. "Claude" or "Discord"."""
    if not name or not str(name).strip():
        return "Which app should I open?"
    if not _installed_apps:
        _load_installed_apps()
    found = _find_app(str(name), guess=False)
    if not found:                              # maybe you installed it while Nova was running
        _load_installed_apps()
        found = _find_app(str(name))
    if not found:
        return f"I couldn't find an app called {name}."
    real_name, app_id = found
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], creationflags=0x08000000)
    return f"Opening {real_name}."


def play_youtube(query=None):
    """Find a song or video on YouTube and start playing it in your browser.

    Works without any account. This is the one action that uses the internet:
    it sends your search to YouTube to find the first result.
    """
    if not query or not str(query).strip():
        return "What should I play on YouTube?"
    query = str(query).strip()
    search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    try:
        import requests
        html = requests.get(
            search_url, timeout=6,
            headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"},
            cookies={"CONSENT": "YES+cb", "SOCS": "CAI"},   # skip the EU cookie page
        ).text
        match = re.search(r'"videoId":"([\w-]{11})"', html)
    except Exception:
        match = None
    if match:
        os.startfile("https://www.youtube.com/watch?v=" + match.group(1))
        return f"Playing {query} on YouTube."
    os.startfile(search_url)                       # couldn't find one: show the results instead
    return f"Here are the YouTube results for {query}."


# Lets PowerShell use Windows' media controls: $M is their class, and Await waits for an answer
_MEDIA_CONTROLS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $asTask.MakeGenericMethod($type).Invoke($null, @($op)).Result }
$M = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
"""

# Asks Windows' media controls for Spotify and tells it to play. Prints True if that worked.
_PLAY_SPOTIFY = _MEDIA_CONTROLS + r"""
$spotify = (Await ($M::RequestAsync()) $M).GetSessions() | ? { $_.SourceAppUserModelId -match 'spotify' } | select -First 1
if ($spotify) { Await ($spotify.TryPlayAsync()) ([bool]) }
"""


def _play_spotify():
    """Tell Spotify to play. Unlike the play/pause key, this never pauses it."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", _PLAY_SPOTIFY],
                             capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
        return "True" in out
    except (OSError, subprocess.TimeoutExpired):
        return False


# Pauses everything that is playing. Prints "paused", or "idle" if players are open but none is playing.
_PAUSE_ALL = _MEDIA_CONTROLS + r"""
$all = @((Await ($M::RequestAsync()) $M).GetSessions())
$playing = @($all | ? { $_.GetPlaybackInfo().PlaybackStatus -eq 'Playing' })
$paused = @($playing | ? { Await ($_.TryPauseAsync()) ([bool]) })
if ($paused) { 'paused' } elseif ($all -and -not $playing) { 'idle' }
"""


def pause_music():
    """Pause what is playing. Unlike the play/pause key, this never starts the music."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", _PAUSE_ALL],
                             capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    if "idle" in out:
        return "Nothing is playing."
    if "paused" not in out:
        _media_key(0xB2)   # the player isn't in Windows' media controls: the stop key can't start it either
    return "Done."


def resume_spotify():
    """Open Spotify and continue whatever was playing last."""
    os.startfile("spotify:")
    time.sleep(4)          # give Spotify time to open
    if not _play_spotify():
        _media_key(0xB3)   # Spotify isn't in Windows' media controls yet, so it isn't playing
    return "Playing your music."


# ---- Volume: each media-key press moves Windows volume by 2% ----
def _volume_key(code, presses):
    for _ in range(presses):
        _media_key(code)


def volume_up():
    _volume_key(0xAF, 5)   # about +10%
    return "Turning it up."


def volume_down():
    _volume_key(0xAE, 5)   # about -10%
    return "Turning it down."


def mute():
    _media_key(0xAD)       # press again to unmute
    return "Toggling mute."


# ---- Saved lists (notes and alarms) ----
def _bad_name(path):
    """path.bad, or path.bad2, path.bad3... so an older damaged copy is never overwritten."""
    name, n = path + ".bad", 1
    while os.path.exists(name):
        n += 1
        name = f"{path}.bad{n}"
    return name


def _load_list(path):
    """The list saved in path, or [] if there is none yet. A damaged file is kept as path.bad.
    Any other problem (e.g. no access) is an error, so the file is never overwritten by mistake."""
    try:
        with open(path, encoding="utf-8-sig") as f:       # some editors add a mark at the start (BOM)
            data = json.load(f)
        if isinstance(data, list):
            return data
    except FileNotFoundError:
        return []
    except ValueError:
        pass
    bad = _bad_name(path)
    os.replace(path, bad)
    print(f"({path} was damaged - kept it as {bad})")
    return []


def _save_list(path, data):
    """Write a new file first and then swap it in, so a crash never leaves half a file."""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for wait in (0.1, 0.3, 0.6, None):       # a virus scanner or a backup can have the old file open for a moment
        try:
            os.replace(path + ".tmp", path)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


# ---- Saved alarms: timers and reminders survive a restart ----
ALARMS_FILE = "alarms.json"
MISSED_AFTER = 5 * 60       # seconds. This much too late, Nova says "Missed reminder"
_alarms_lock = threading.Lock()
_alarms = []        # the ones this copy of Nova will ring
_alarms_loaded = False      # False until the saved ones could be read


def _schedule(alarm):
    """Save an alarm (so a restart doesn't lose it) and let _alarm_loop ring it."""
    with _alarms_lock:
        _save_list(ALARMS_FILE, _load_list(ALARMS_FILE) + [alarm])
        _alarms.append(alarm)


def _ring(alarm):
    if alarm not in _alarms:                 # cancelled while it had to wait
        return
    if time.time() - alarm["due"] > MISSED_AFTER:      # the PC was asleep: don't let 14:00 sound like now
        alarm["missed"] = True
    try:
        if alarm["kind"] == "timer":
            _timer_done(alarm.get("minutes"))
        else:
            _say_reminder(alarm.get("text", ""), alarm.get("missed", False), alarm.get("lang", "en"))
    except Exception as e:                   # e.g. the headphones just disconnected
        print(f"(could not play a {alarm['kind']}: {e} - trying again in a minute)")
        alarm["due"] = time.time() + 60
        return
    with _alarms_lock:                       # you heard it: now it can go
        if alarm in _alarms:                 # not cancelled while it was ringing
            _alarms.remove(alarm)
        _save_list(ALARMS_FILE, [a for a in _load_list(ALARMS_FILE) if a.get("id") != alarm.get("id")])


def _alarm_loop():
    """Compare with the clock every second. One long countdown would stand still while the PC sleeps."""
    tick = threading.Event()
    while True:
        tick.wait(1)
        if not _alarms_loaded:               # the file was locked when Nova started
            try:
                load_saved_alarms()
            except OSError:
                pass                         # still locked: try again in a second
        for alarm in [a for a in _alarms if a["due"] <= time.time()]:
            import gaming                    # imported here because gaming.py imports this file
            try:
                with gaming.lock:            # not while you're talking to Nova: the mic would hear it
                    _ring(alarm)
            except Exception as e:           # e.g. the file is locked: the other alarms must still ring
                print(f"(could not update {ALARMS_FILE}: {e})")


def _is_alarm(a):
    """False for something in the file that can't ring, e.g. after you changed it by hand."""
    return (isinstance(a, dict) and "id" in a and isinstance(a.get("due"), (int, float))
            and (a.get("kind") == "timer" and isinstance(a.get("minutes"), (int, float))
                 or a.get("kind") == "reminder" and isinstance(a.get("text"), str)))


def load_saved_alarms():
    """At startup: restart the countdowns that were running before Nova was closed.
    Ones that went off while Nova was closed are said right away. Only a timer more than 12 hours late is dropped.
    If the file is locked this is an OSError, and _alarm_loop tries again until it works."""
    global _alarms_loaded
    with _alarms_lock:
        saved = _load_list(ALARMS_FILE)
        alarms = [a for a in saved if _is_alarm(a)]
        if len(alarms) < len(saved):
            bad = _bad_name(ALARMS_FILE)
            _save_list(bad, saved)
            print(f"({ALARMS_FILE} was damaged - kept it as {bad})")
        now = time.time()
        keep = []
        known = [a["id"] for a in _alarms]     # set by you before the saved ones could be read
        for a in alarms:
            if a["id"] in known:
                keep.append(a)
                continue
            if a["due"] < now - 12 * 3600:
                if a["kind"] == "timer":
                    continue                   # beeps this late mean nothing. A reminder is always said
            if a["due"] < now:
                a["missed"] = True
                a["due"] = now + 5            # say it shortly after starting
            keep.append(a)
        loaded = [a for a in keep if a["id"] not in known]
        _alarms.extend(loaded)                 # before saving: they must ring even if that fails
        _alarms_loaded = True
        _save_list(ALARMS_FILE, keep)
    if loaded:
        print(f"(Loaded {len(loaded)} saved timer(s)/reminder(s))")


def _new_id():
    return f"{time.time():.6f}"


# ---- Timer ----
def _timer_done(minutes):
    for _ in range(3):     # three double-beeps
        sounds.beep((1000, 300), (1300, 300))
        time.sleep(0.4)
    print(f"Timer for {minutes} minutes finished.")


def set_timer(minutes=None):
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return "How many minutes should the timer be?"
    if not 0 < minutes <= 600:
        return "I can only set timers up to 10 hours."
    _schedule({"id": _new_id(), "kind": "timer", "minutes": minutes,
               "due": time.time() + minutes * 60})
    if minutes != int(minutes):
        return f"Timer set for {_span(minutes * 60)}."
    return f"Timer set for {int(minutes)} minute" + ("." if minutes == 1 else "s.")


# ---- Reminders ----
def _say_reminder(text, missed=False, lang="en"):
    import brain
    import mouth                      # imported here so actions.py also works without a voice
    sounds.beep((1000, 200), (1300, 200), (1000, 200))
    said = emojis.strip(brain.translate(f"Missed reminder: {text}" if missed else f"Reminder: {text}", lang))
    print(said)
    mouth.STOP.clear()
    mouth.speak(said, lang)


def set_reminder(data=None):
    """Remind you later, out loud. data has "text" and either "minutes" or "at" ("17:30").
    With "at" there is also a "date" ("2027-01-15") if you said a day."""
    import brain
    data = data or {}
    text = str(data.get("text") or "").strip() or brain.translate("you asked me to remind you", brain._lang)
    now = datetime.datetime.now()
    due = when = None
    if data.get("at"):
        try:
            day, _, clock = str(data["at"]).rpartition("T")    # the model sometimes writes "2027-01-15T17:30"
            h, m = (int(x) for x in clock.split(":")[:2])
            day = day or data.get("date")
            day = datetime.date.fromisoformat(day) if day else now.date()
            target = datetime.datetime.combine(day, datetime.time(h, m))
            if target <= now and day == now.date():
                target += datetime.timedelta(days=1)   # "at 8:00" when it's already 9 -> tomorrow
            due = target.timestamp()                   # not now + seconds: the clocks may change before then
            when = f"at {target:%H:%M}"
            days = (target.date() - now.date()).days
            if days:                                   # Nova says the day, so you hear it if it's wrong
                when = ("tomorrow " if days == 1 else f"on {target:%A} {target.day} {target:%B} ") + when
        except (ValueError, TypeError):
            pass
    if due is None:
        try:
            due = now.timestamp() + float(data.get("minutes")) * 60
        except (TypeError, ValueError):
            return "When should I remind you?"
    seconds = due - now.timestamp()
    if seconds <= 0:
        return "When should I remind you?"
    if seconds > 366 * 24 * 3600:                      # Nova doesn't say the year
        return "I can only set reminders up to a year ahead."
    _schedule({"id": _new_id(), "kind": "reminder", "text": text, "lang": brain._lang, "due": due})
    return f"Okay, I'll remind you {when or 'in ' + _span(seconds)}."


# ---- List and cancel timers and reminders ----
MORE_THAN_ONE_ALARM = "There is more than one, so I didn't cancel anything."
MORE_THAN_ONE_NOTE = "There is more than one, so I didn't delete anything"


def _span(seconds):
    """How long, in words: "1 hour 5 minutes". Seconds are only named under 5 minutes."""
    seconds = max(1, round(seconds))
    if seconds >= 300:
        seconds = round(seconds / 60) * 60
    parts = ((seconds // 86400, "day"), (seconds // 3600 % 24, "hour"), (seconds // 60 % 60, "minute"),
             (seconds % 60, "second"))
    return " ".join(f"{n} {unit}" + ("" if n == 1 else "s") for n, unit in parts if n)


def _kind(data):
    """ "timer", "reminder" or None (both). The model sometimes writes "timers"."""
    kind = str(data.get("kind")).lower().rstrip("s")
    return kind if kind in ("timer", "reminder") else None


# "The" and "my" can be missing in the reminder: "le rappel pour la pilule" is about "prendre une pilule"
_ARTICLES = {"the", "a", "an", "my", "le", "la", "les", "l", "un", "une", "mon", "ma", "mes", "o", "meu", "mea", "mele"}


def _same_word(one, other):
    """Romanian says "the" at the end of a word: "pastile" and "pastilele" are the same, like "doctor" and "doctorul"."""
    short, long = sorted((one, other), key=len)
    return short == long or len(short) >= 4 and long[len(short):] in {"a", "l", "ul", "le"} and long.startswith(short)


def _is_about(alarm, words):
    """Are all these words in the reminder?"""
    text = language.plain(alarm.get("text", "")).split()
    return all(any(_same_word(word, w) for w in text) for word in words)


def find_alarms(data):
    """The timers and reminders that are meant, first one to go off first. data may have
    "kind" ("timer"/"reminder"), "minutes" (a timer's length) and "text" (words from a reminder)."""
    found = sorted(_alarms, key=lambda a: a["due"])
    if _kind(data):
        found = [a for a in found if a["kind"] == _kind(data)]
    if data.get("minutes") not in (None, ""):
        try:
            minutes = float(data["minutes"])
        except (TypeError, ValueError):
            return []
        found = [a for a in found if abs(a.get("minutes", -1) - minutes) < 0.01]
    if data.get("text"):
        words = set(language.plain(str(data["text"])).split())
        exactly = [a for a in found if words and words <= set(language.plain(a.get("text", "")).split())]
        words -= _ARTICLES
        found = exactly or [a for a in found if words and _is_about(a, words)]
    return found


def _no_alarms(data):
    """What to say when find_alarms() found nothing."""
    kind = _kind(data)
    if find_alarms({"kind": kind}):               # there are some, just not this one
        return [f"I couldn't find that {kind or 'timer or reminder'}."]
    return [f"You have no {kind + 's' if kind else 'timers or reminders'}."]


def _time_left(alarms):
    now = time.time()
    return [(f"Timer for {_span(a['minutes'] * 60)}" if a["kind"] == "timer" else f"Reminder, {a['text']}")
            + f": {_span(a['due'] - now)} left." for a in alarms]


def list_alarms(data=None):
    """Every timer and reminder that is meant, with the time left. Returns the sentences to say."""
    found = find_alarms(data or {})
    return _time_left(found) if found else _no_alarms(data or {})


def cancel_alarm(data=None, ask=None):
    """Cancel one, or all with data["all"]. If it isn't clear which one, cancel nothing.
    ask(text or minutes): should Nova ask first? Then nothing is cancelled yet, and you get the question."""
    data = data or {}
    with _alarms_lock:
        found = find_alarms(data)
        if not found:
            return _no_alarms(data)
        if len(found) > 1 and data.get("all") is not True:
            return [MORE_THAN_ONE_ALARM] + _time_left(found)
        if len(found) > 1 and ask and ask(""):
            return f"Should I cancel all {len(found)}? Say yes or no."
        a = found[0]
        if len(found) == 1 and ask and ask(a["minutes"] if a["kind"] == "timer" else a["text"]):
            return (f"Should I cancel the timer for {_span(a['minutes'] * 60)}? Say yes or no." if a["kind"] == "timer"
                    else f"Should I cancel the reminder: {a['text']}? Say yes or no.")
        ids = {a["id"] for a in found}
        _save_list(ALARMS_FILE, [a for a in _load_list(ALARMS_FILE) if a.get("id") not in ids])
        _alarms[:] = [a for a in _alarms if a["id"] not in ids]
    timers = [_span(a["minutes"] * 60) for a in found if a["kind"] == "timer"]
    texts = [a["text"] for a in found if a["kind"] == "reminder"]
    said = []
    if timers:
        listed = " and ".join(filter(None, [", ".join(timers[:-1]), timers[-1]]))
        said.append(f"Cancelled {len(timers)} timer{'s' if len(timers) > 1 else ''}: {listed}.")
    if texts:
        said.append(f"Cancelled {len(texts)} reminder{'s' if len(texts) > 1 else ''}: {', '.join(texts)}.")
    return said


def _refresh_tray():
    """Put the tick in the tray menu at the new choice."""
    import tray
    tray.refresh_menu()


# ---- Voices ----
def change_voice(query=None):
    """Switch Nova's voice. With a name ("Amy") it picks that one, otherwise the next one."""
    import mouth
    voices = mouth.available_voices()
    if len(voices) < 2:
        return "I only have one voice. Put more Piper voices in the models folder."
    names = list(voices)
    if query and str(query).strip():
        wanted = str(query).lower()
        matches = [n for n in names if wanted in n.lower() or n.lower().split(" (")[0] in wanted]
        if not matches:
            return f"I don't have a voice called {query}. I have: {', '.join(names)}."
        name = matches[0]
    else:                                   # no name: go to the next voice
        current = os.path.normpath(mouth.current_voice_path())
        paths = [os.path.normpath(p) for p in voices.values()]
        i = paths.index(current) if current in paths else -1
        name = names[(i + 1) % len(names)]
    mouth.set_voice(voices[name])
    _refresh_tray()
    return f"Okay, this is my new voice. I'm {name.split(' (')[0]}."


def list_voices():
    import mouth
    names = list(mouth.available_voices())
    return "My voices are: " + ", ".join(names) + "." if names else "I couldn't find any voices."


# ---- Personality ----
def change_personality(query=None):
    """Change how Nova talks, e.g. "pirate" or "commentator"."""
    import brain
    import personality
    name = personality.find(query)
    if not name:
        return "I can talk like this: " + ", ".join(personality.STYLES) + ". Which one?"
    personality.set_style(name)
    brain.apply_personality()
    _refresh_tray()
    return f"Okay, {name} mode is on." if name != "Normal" else "Okay, back to normal."


def tell_time():
    return "It's " + datetime.datetime.now().strftime("%H:%M") + "."



# ---- Notes ----
NOTES_FILE = "notes.json"      # your notes (not uploaded to GitHub)


def _load_notes():
    return [str(n) for n in _load_list(NOTES_FILE)]


def add_note(text=None):
    """Write down a note, e.g. "buy milk"."""
    text = str(text or "").strip().rstrip(".")
    if not text:
        return "What should I write down?"
    notes = _load_notes()
    notes.append(text)
    _save_list(NOTES_FILE, notes)
    return f"Noted: {text}."


def read_notes():
    notes = _load_notes()
    if not notes:
        return "You have no notes."
    if len(notes) == 1:
        return f"You have one note: {notes[0]}."
    listed = ". ".join(f"{i}: {n}" for i, n in enumerate(notes, 1))
    return f"You have {len(notes)} notes. {listed}."


def _has_words(note, words):
    """Are these whole words in the note? "Tea" isn't in "buy steak"."""
    note, words = (" ".join(re.findall(r"\w+", text.lower())) for text in (note, words))
    return bool(words) and f" {words} " in f" {note} "


def delete_notes(query=None, said_all=True, ask=None):
    """query: "all", "last", or words from the note to delete. If it isn't clear which one, delete nothing.
    said_all: False if "all" is only what the model made of it, and you didn't say it.
    ask(note): should Nova ask first? Then nothing is deleted yet, and you get the question."""
    notes = _load_notes()
    if not notes:
        return "You have no notes."
    q = str(query or "").strip(" .").lower() or "last"
    said = language.plain(q)
    if re.fullmatch(r"(all|everything|toate|tot|tout|toutes|tous)( (my |the |mes |les )?(notes|notitele|notele)( mele)?)?", said):
        if said_all and ask and ask(""):
            return "Should I delete all your notes? Say yes or no."
        if said_all:
            os.replace(NOTES_FILE, "notes.old.json")     # kept, in case you were misunderstood
            return "All notes deleted."
        q = ""                                       # fits every note, so only a single one gets deleted
    part_of_a_word = False
    if re.fullmatch(r"(the )?last( one| note)?|ultima( notita| nota)?|ultimul|(la )?derniere( note)?|(le )?dernier", said):
        gone = notes.pop()
    else:
        found = ([n for n in notes if n.lower() == q] or [n for n in notes if _has_words(n, q)]
                 # Whisper doesn't always write the accents. Whole words, because "fata" and "față" look the same then
                 or [n for n in notes if said and f" {said} " in f" {language.plain(n)} "])
        if not found:                                # "lapte" is in "laptele", but "tea" is in "steak" too: ask first
            found, part_of_a_word = [n for n in notes if q in n.lower()], bool(q)
        if not found:
            return f"I couldn't find a note about {query}."
        if len(set(found)) > 1:
            return f"{MORE_THAN_ONE_NOTE}: {', '.join(found)}."
        gone = found[0]
        notes.remove(gone)
    if ask and (part_of_a_word or ask(gone)):
        return f"Should I delete the note: {gone}? Say yes or no."
    _save_list(NOTES_FILE, notes)
    return f"Deleted the note: {gone}."

ACTIONS = {
    "open_steam": open_steam,
    "open_spotify": open_spotify,
    "open_browser": open_browser,
    "tell_time": tell_time,
    "play_pause": play_pause,
    "next_song": next_song,
    "previous_song": previous_song,
    "resume_spotify": resume_spotify,
    "play_song": play_song,
    "play_youtube": play_youtube,
    "change_voice": change_voice,
    "list_voices": list_voices,
    "change_personality": change_personality,
    "open_app": open_app,
    "volume_up": volume_up,
    "volume_down": volume_down,
    "mute": mute,
    "set_timer": set_timer,
    "set_reminder": set_reminder,
    "list_alarms": list_alarms,
    "cancel_alarm": cancel_alarm,
    "add_note": add_note,
    "read_notes": read_notes,
    "delete_notes": delete_notes,
}


# ---- Closing games ---------------------------------------------------------
def _steam_game_folder(app_id):
    """Find where Steam installed a game, using Steam's own files."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = winreg.QueryValueEx(key, "SteamPath")[0]
    except OSError:
        return None
    libraries = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.exists(vdf):
        with open(vdf, encoding="utf-8", errors="ignore") as f:
            libraries += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    for lib in libraries:
        manifest = os.path.join(lib, "steamapps", f"appmanifest_{app_id}.acf")
        if os.path.exists(manifest):
            with open(manifest, encoding="utf-8", errors="ignore") as f:
                m = re.search(r'"installdir"\s+"([^"]+)"', f.read())
            if m:
                return os.path.normpath(os.path.join(lib, "steamapps", "common", m.group(1)))
    return None


_exe_cache = {}
# Helper programs that other games have too, so they don't show which game is running
_NOT_THE_GAME = ("crash", "anticheat", "installer", "cleanup", "touchup")


def _game_exe_names(folder):
    """The game's own .exe file names in its folder (cached after the first look)."""
    if not _exe_cache.get(folder):            # none yet: Steam may still be downloading it
        names = set()
        for root, _dirs, files in os.walk(folder):
            if "redist" in root.lower():          # skip installers like vcredist
                continue
            names.update(f.lower() for f in files if f.lower().endswith(".exe")
                         and not any(w in f.lower() for w in _NOT_THE_GAME))
        _exe_cache[folder] = names
    return _exe_cache[folder]


def _running_programs():
    """(name, process number) of all running programs (tasklist is fast and needs no admin rights)."""
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, encoding="oem",
                         errors="replace", creationflags=0x08000000).stdout
    rows = [line.strip('"').split('","') for line in out.splitlines()]
    return [(row[0].lower(), int(row[1])) for row in rows if len(row) > 1 and row[1].isdigit()]


def _running_exes():
    """Names of all running programs."""
    return {name for name, _ in _running_programs()}


def _program_path(process):
    """The .exe file of a running program, or "" if Windows doesn't tell."""
    kernel32, ONLY_ASK = ctypes.windll.kernel32, 0x1000
    handle = kernel32.OpenProcess(ONLY_ASK, False, process)
    if not handle:
        return ""
    path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
    found = kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return path.value if found else ""


def _of_the_game(programs, folder):
    """Which of the running programs belong to the game in folder: {process number: name}.
    Other programs can have the same file name. Some games come with their own python.exe, and Nova is one too!"""
    def real(path):
        return os.path.normcase(os.path.realpath(path))

    names, inside, ours = _game_exe_names(folder), os.path.join(real(folder), ""), {}
    for name, process in programs:
        if name in names:
            path = _program_path(process)
            if not path or real(path).startswith(inside):      # no path: the name is all there is to go by
                ours[process] = name
    return ours


_folder_cache = {}


def running_game(game_ids=None):
    """Which game from GAMES is running right now (its name, like "fc_27"), or None."""
    running = _running_programs()
    for name, app_id in GAMES.items():
        if game_ids is not None and name not in game_ids:
            continue
        if not os.path.isdir(_folder_cache.get(app_id) or ""):     # not installed (yet), or moved
            _folder_cache[app_id] = _steam_game_folder(app_id)
        folder = _folder_cache[app_id]
        if folder and os.path.isdir(folder) and _of_the_game(running, folder):
            return name
    return None


def _close_programs_in(folder):
    """Ask the game's programs to close; force them after 8 seconds. Returns what to say."""
    def still_open():
        return _of_the_game(_running_programs(), folder)

    running = still_open()
    if not running:
        return "That game isn't running."
    no_window = 0x08000000
    for process in running:                               # polite close, like clicking X
        subprocess.run(["taskkill", "/PID", str(process)], capture_output=True, creationflags=no_window)
    for _ in range(16):                                   # check every 0.5 s, up to 8 s
        time.sleep(0.5)
        running = still_open()
        if not running:
            return "Game closed."
    for process in running:                               # still open -> force it
        subprocess.run(["taskkill", "/F", "/PID", str(process)], capture_output=True, creationflags=no_window)
    time.sleep(1)
    return "I couldn't close the game." if still_open() else "Game closed."


def _make_game_closer(app_id):
    def close():
        folder = _steam_game_folder(app_id)
        if not folder:
            return "I couldn't find where that game is installed."
        return _close_programs_in(folder)
    return close


# Actions that ask "are you sure?" before running (wake.py handles the question)
NEEDS_CONFIRM = set()


def _make_game_launcher(app_id):
    def launch():
        os.startfile(f"steam://rungameid/{app_id}")
        return "Starting the game."
    return launch


for _name, _app_id in GAMES.items():
    if _app_id:  # skip games without an ID yet
        ACTIONS[f"open_game_{_name}"] = _make_game_launcher(_app_id)
        ACTIONS[f"close_game_{_name}"] = _make_game_closer(_app_id)
        NEEDS_CONFIRM.add(f"close_game_{_name}")


def run(name, minutes=None, query=None, data=None, ask=None):
    """Run an action only if it's on the list. ask: see cancel_alarm and delete_notes."""
    func = ACTIONS.get(name)
    if func is None:
        return None  # unknown action -> do nothing
    if name == "cancel_alarm":
        return func(data, ask)
    if name in ("set_reminder", "list_alarms"):
        return func(data)
    if name == "set_timer":
        return func(minutes)
    if name == "add_note":
        return func((data or {}).get("text") or query)
    if name == "delete_notes":
        return func(query, (data or {}).get("all") is not False, ask)
    if name in ("play_song", "open_app", "play_youtube", "change_voice", "change_personality"):
        return func(query)
    return func()


def _prepare_game_closers():
    """Look up each game's folder and .exe names in the background at startup,
    so "close <game>" is fast later."""
    for _app_id in GAMES.values():
        if _app_id:
            folder = _steam_game_folder(_app_id)
            if folder and os.path.isdir(folder):
                _game_exe_names(folder)


threading.Thread(target=_prepare_game_closers, daemon=True).start()
threading.Thread(target=_load_installed_apps, daemon=True).start()
try:
    load_saved_alarms()
except OSError as e:       # e.g. no access to the file: Nova still works, and _alarm_loop tries again
    print(f"(Could not load the saved timers and reminders: {e})")
threading.Thread(target=_alarm_loop, daemon=True).start()
