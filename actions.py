"""The ONLY things the assistant is allowed to do on your PC.

The model never runs its own commands. It can only pick a name from this list.
To add a new action: write a small function and add it to ACTIONS.
"""
import ctypes
import datetime
import os
import threading
import time
import urllib.parse
import winsound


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


def resume_spotify():
    """Open Spotify and continue whatever was playing last."""
    os.startfile("spotify:")
    time.sleep(4)          # give Spotify time to open
    _media_key(0xB3)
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


# ---- Timer ----
def _timer_done(minutes):
    for _ in range(3):     # three double-beeps
        winsound.Beep(1000, 300)
        winsound.Beep(1300, 300)
        time.sleep(0.4)
    print(f"Timer for {minutes} minutes finished.")


def set_timer(minutes=None):
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return "How many minutes should the timer be?"
    if not 0 < minutes <= 600:
        return "I can only set timers up to 10 hours."
    t = threading.Timer(minutes * 60, _timer_done, args=[minutes])
    t.daemon = True
    t.start()
    shown = int(minutes) if minutes == int(minutes) else minutes
    return f"Timer set for {shown} minutes."


def tell_time():
    return "It's " + datetime.datetime.now().strftime("%H:%M") + "."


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
    "volume_up": volume_up,
    "volume_down": volume_down,
    "mute": mute,
    "set_timer": set_timer,
}


def _make_game_launcher(app_id):
    def launch():
        os.startfile(f"steam://rungameid/{app_id}")
        return "Starting the game."
    return launch


for _name, _app_id in GAMES.items():
    if _app_id:  # skip games without an ID yet
        ACTIONS[f"open_game_{_name}"] = _make_game_launcher(_app_id)


def run(name, minutes=None, query=None):
    """Run an action only if it's on the list."""
    func = ACTIONS.get(name)
    if func is None:
        return None  # unknown action -> do nothing
    if name == "set_timer":
        return func(minutes)
    if name == "play_song":
        return func(query)
    return func()
