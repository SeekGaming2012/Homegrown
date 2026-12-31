"""Game helper: Nova answers game questions from your own notes files.

Each game has a file in the gamehelp folder, like gamehelp/phasmophobia.md.
The first line lists the names you might call the game, e.g.
    names: phasmophobia, phasmo, ghost game

When you ask a question that mentions one of those names, or while that game is
running, Nova reads the file before answering. Edit the files to add your own tips.
If the file name matches a game in GAMES in actions.py (like fc_27.md), Nova also
knows the game is running without you naming it.
"""
import glob
import os
import re
import time

FOLDER = "gamehelp"
REMEMBER_FOR = 10 * 60      # a follow-up question within 10 minutes stays about the same game
MAX_CHARS = 12000           # longer files are cut, so they still fit in the model's memory

_last_game, _last_time = None, 0.0


def _games():
    """{game id: (names, text)} for every file in the gamehelp folder."""
    games = {}
    for path in sorted(glob.glob(os.path.join(FOLDER, "*.md"))):
        game_id = os.path.basename(path)[:-3]
        try:
            with open(path, encoding="utf-8-sig") as f:      # -sig: some editors put a hidden mark in front
                text = f.read()
        except (OSError, ValueError) as e:                   # ValueError: not saved as UTF-8
            print(f"(game helper: can't read {path}: {e} - save it as UTF-8)")
            continue
        first, _, rest = text.partition("\n")
        if first.lower().startswith("names:"):
            names = [n.strip().lower() for n in first[6:].split(",") if n.strip()]
        else:
            names, rest = [], text
        names.append(game_id.replace("_", " "))
        games[game_id] = (names, rest.strip()[:MAX_CHARS])
    return games


_running_cache = (0.0, None)


def _running_game(game_ids):
    """The game from GAMES in actions.py that is running right now, if any.
    Checked at most every 30 seconds, so normal commands don't get slower."""
    global _running_cache
    checked, game = _running_cache
    if time.time() - checked > 30:
        try:
            import actions
            game = actions.running_game(game_ids)
        except Exception:
            game = None
        _running_cache = (time.time(), game)
    return game


def notes_for(user_text):
    """The notes of the game the question is about, or None."""
    global _last_game, _last_time
    games = _games()
    if not games:
        return None
    said = user_text.lower()
    game = next((g for g, (names, _) in games.items()
                 if any(re.search(rf"\b{re.escape(name)}\b", said) for name in names)), None)
    if game:
        _last_game, _last_time = game, time.time()
    elif time.time() - _last_time < REMEMBER_FOR:
        game = _last_game                         # "and what about the Demon?"
    if game is None:
        game = _running_game(list(games))
    if game is None:
        return None
    print(f"(game helper: using {FOLDER}/{game}.md)")
    names, text = games[game]
    import actions
    start = f"open_game_{game}"
    to_play = f"If the user wants to play or start it, use {start} instead. " if start in actions.ACTIONS else ""
    return (f"Notes about the game {names[0]}, for questions about it. {to_play}Use them to answer "
            "game questions. If they don't cover the question, answer from what you know but "
            "say you're not sure it's right for the current version of the game. Never read "
            "out the whole notes, only what answers the question.\n\n" + text)
