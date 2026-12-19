"""The ONLY things the assistant is allowed to do on your PC.

The model never runs its own commands. It can only pick a name from this list.
To add a new action: write a small function and add it to ACTIONS.
"""
import datetime
import os


def open_steam():
    os.startfile("steam://open/main")
    return "Opening Steam."


def open_spotify():
    os.startfile("spotify:")
    return "Opening Spotify."


def open_browser():
    os.startfile("https://www.google.com")
    return "Opening your browser."


def tell_time():
    return "It's " + datetime.datetime.now().strftime("%H:%M") + "."


ACTIONS = {
    "open_steam": open_steam,
    "open_spotify": open_spotify,
    "open_browser": open_browser,
    "tell_time": tell_time,
}


def run(name):
    """Run an action only if it's on the list."""
    func = ACTIONS.get(name)
    if func is None:
        return None  # unknown action -> do nothing
    return func()
