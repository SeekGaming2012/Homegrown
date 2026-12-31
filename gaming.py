"""Gaming mode: keeps the graphics card free for your game.

On:  a small AI model and a small Whisper, both on the processor (CPU).
Off: the normal ones again.
The settings are in config.py (GAMING_...). After a restart it is always off.
"""
import re
import threading

import requests

import actions
import config
import emojis
import interruptible
import language
import offline

on = False
coding = False                 # coding mode (coding.py): then no AI model may be loaded here

lock = threading.RLock()       # held during a whole voice command, so the tray can't switch halfway
loading = threading.Lock()     # held while a model loads, so a late warm-up can't bring the 12B back


class NoModel(requests.RequestException):
    """Coding mode is on: the graphics card and the memory belong to LM Studio, so Ollama loads nothing."""


def llm():
    """Which model to use and how. EVERY request to Ollama must include this.
    In coding mode it refuses, so nothing can load a model then."""
    if coding:
        raise NoModel("no AI model in coding mode")
    # Ollama's default num_ctx here was 65536, which fills the graphics card and makes every
    # answer slower. All requests must use the same options, or Ollama reloads the model.
    # temperature: Gemma's own setting is 1, and then it sometimes picks another action for the same words.
    options = {"num_ctx": getattr(config, "CONTEXT_SIZE", 8192), "temperature": 0.3}
    if on:
        options.update(num_gpu=0, num_thread=config.GAMING_CPU_THREADS)
    # Unloaded 2 minutes after the last use, so the memory is free again.
    return {"model": config.GAMING_MODEL if on else config.MODEL_NAME,
            "options": options, "keep_alive": "2m"}


def _ollama(path, timeout=120, **body):
    r = requests.post(config.OLLAMA_URL.replace("/api/chat", path), json=body, timeout=timeout,
                      proxies=offline.DIRECT)
    r.raise_for_status()
    return r.json()


def ollama_is_off(error):
    """Did this go wrong because Ollama isn't running? Not if another program or website couldn't be reached."""
    url = getattr(getattr(error, "request", None), "url", None) or ""
    return isinstance(error, requests.ConnectionError) and url.startswith(config.OLLAMA_URL.replace("/api/chat", "/"))


def ask(prompt, timeout=120, **extra):
    """One question that isn't part of the conversation. Returns the whole answer, without emojis.
    Raises brain.Interrupted if you interrupt Nova."""
    if coding:
        import coding as coding_mode    # imported here because coding.py imports this file
        answer = interruptible.wait(coding_mode.ask, prompt, timeout, **extra)
    else:
        answer = interruptible.wait(_ollama, "/api/chat", timeout, **llm(), stream=False, think=False,
                                    messages=[{"role": "user", "content": prompt, **extra}])["message"]["content"]
    return emojis.strip(answer).strip()


def can_see():
    """False if the small model (gaming mode) or the coding model can't look at pictures."""
    if coding:
        import coding as coding_mode
        return interruptible.wait(coding_mode.can_see)
    if not on:
        return True
    try:
        return "vision" in interruptible.wait(_ollama, "/api/show",
                                              model=config.GAMING_MODEL).get("capabilities", [])
    except (requests.RequestException, ValueError):
        return False


def _switch_model(gaming):
    """Load the other model. If that fails, keep using the one that works."""
    global on
    before = on
    on = gaming
    try:
        _ollama("/api/generate", think=False, **llm())
    except Exception:
        on = before
        raise


def _switch_whisper(gaming):
    import ears                 # imported here so brain.py also works without a microphone
    ears.switch(gaming)


def _open_app(name):
    answer = actions.open_app(name)
    if not answer.startswith("Opening"):
        raise RuntimeError(answer)


def _set_volume(percent):
    actions._volume_key(0xAE, 50)                       # all the way down (2% per press)...
    actions._volume_key(0xAF, round(percent / 2))       # ...and up to the chosen volume


def _game_in(text):
    """The game from GAMES that is named in the text ("FC 27" -> "fc_27"), or None."""
    said = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    return next((g for g, app_id in actions.GAMES.items()
                 if app_id and g.replace("_", "") in said), None)


def _try(problems, problem, func, *args):
    """Do one step. If it fails, remember what to say and carry on."""
    try:
        func(*args)
        return True
    except Exception as e:
        print(f"({problem} {e})")
        problems.append(problem)
        return False


def _start_game(game, problems):
    if game and _try(problems, "I couldn't start the game.", actions.ACTIONS[f"open_game_{game}"]):
        problems.append("Starting the game.")


def switch_on(said=""):
    """Turn gaming mode on. Returns the sentences to say."""
    problems = []
    with lock:
        was_on = on
        with loading:
            if _try(problems, "I couldn't load the small model.", _switch_model, True):
                _try(problems, "I couldn't unload the normal model.",
                     lambda: _ollama("/api/generate", model=config.MODEL_NAME, keep_alive=0))
        if on:
            _try(problems, "I couldn't switch Whisper, so I'm keeping the one I had.",
                 _switch_whisper, True)
        elif not coding:           # it failed. After coding mode the small Whisper is still loaded
            _try(problems, "I couldn't switch Whisper, so I'm keeping the one I had.",
                 _switch_whisper, False)
        if not was_on:
            if config.GAMING_OPEN_DISCORD:
                _try(problems, "I couldn't open Discord.", _open_app, "Discord")
            if config.GAMING_VOLUME is not None:
                _try(problems, "I couldn't set the volume.", _set_volume, config.GAMING_VOLUME)
        _start_game(_game_in(games_said(said)[0]), problems)      # not a game that you want to stop
        return [f"Gaming mode is {'on' if on else 'off'}."] + problems


def switch_off(game=None):
    """Back to the normal model and Whisper. game: start this one after that. Returns the sentences to say."""
    problems = []
    with lock:
        with loading:
            if on and _try(problems, "I couldn't load the normal model.", _switch_model, False):
                _try(problems, "I couldn't unload the small model.",
                     lambda: _ollama("/api/generate", model=config.GAMING_MODEL, keep_alive=0))
        if not on and not coding:
            _try(problems, "I couldn't switch Whisper, so I'm keeping the one I had.",
                 _switch_whisper, False)
        _start_game(game, problems)
        return [f"Gaming mode is {'on' if on else 'off'}."] + problems


# ---- Recognising the command without the AI model ----
# The small model sometimes forgot the "off", and this also works when Ollama is down.
# Written without accents, because language.plain() removes them.
_MODE = r"\b(gamm?ing mode|game mode|mod(ul)? (de )?(gaming|joc|jocuri)|mode (de )?(gaming|jeux?))\b"
_OFF_WORDS = set("off stop disable deactivate end exit quit leave "
                 "opreste oprit opri dezactiveaza dezactivat inchide iesi "
                 "scoate renunta stinge "
                 "arrete arreter desactive desactiver coupe quitte stoppe sors ferme eteins enleve fin".split())
# What the small Whisper wrote for "gaming mode off" (seen in the log: "gaming mode open", "...up")
_SOUNDS_LIKE_OFF = {"open", "up", "of"}
_OTHER_WORDS = set("open up of i said on turn start enable activate switch to please the now for with and nova hey "
                   "porneste pornit activeaza activat pune intra in din pentru cu te rog acum si "
                   "vreau treci deschide da drumul pe lanseaza "
                   "active activer lance mets passe demarre en le la du pour avec s il te plait "
                   "allume ouvre toi je veux voudrais "
                   "maintenant et then also apoi puis".split())

# "Stop Phasmophobia and turn on gaming mode": these are about the game, and not about the mode
_STOP = (r"(?:stop|close|quit|exit|end|kill|shut down|turn off|switch off|opreste|inchide|iesi|scoate|stinge"
         r"|arreter?|quitter?|fermer?|couper?|stopper?|sors|eteins|enleve)")
_START = (r"(?:open|start|launch|play|turn on|switch on|porneste|deschide|lanseaza|activeaza|intra|pune|da drumul"
          r"|ouvre|lancer?|demarrer?|allumer?|active|mets|joue)")
_AND = r"(?:and|si|et)"
_THE = r"(?:(?:up|the|game|la|in|pe|din|jocul|le|les|jeu|de|du|a) )*"


def _game_names():
    """The games from GAMES, as a pattern."""
    names = [re.escape(g).replace("_", " ?") for g, app_id in actions.GAMES.items() if app_id]
    return rf"\b(?:{'|'.join(names) or '(?!)'})\b"


def games_said(text):
    """The games that have their own verb: "stop Phasmophobia", "open FC 27".
    Returns (the rest of the text, the games to start, the games to stop). The rest still names those to start."""
    name = _game_names()
    some = rf"{_THE}{name}(?: (?:{_AND} )?{_THE}{name})*"
    start, stop = [], []

    def take(games, keep):
        def without(found):
            names = re.findall(name, found[0])
            games.extend(map(_game_in, names))
            return " ".join(names) if keep else ""
        return without

    rest = language.command(text)
    rest = re.sub(rf"\b(?:{_STOP} {some}|(?:turn|switch|shut) {some} (?:off|down))\b", take(stop, False), rest)
    rest = re.sub(rf"\b(?:{_START} {some}|(?:turn|switch) {some} on)\b", take(start, True), rest)
    return " ".join(rest.split()), start, stop


def command(text):
    """ "on" or "off" for a clear "gaming mode" command (English, Romanian, French), or
    None for anything else: then the AI model decides, like for any other sentence.
    It can also start or stop a game in the same sentence: see games_said()."""
    rest, _, stop = games_said(text)
    if len(stop) > 1 or re.search(rf"\bleave {_THE}{_game_names()}", rest):
        return None                                     # Nova can only ask about closing one game
    if stop and re.fullmatch(_MODE, rest):
        return None                                     # "Stop Phasmophobia, gaming mode": on or off?
    if stop and re.fullmatch(rf"{_AND} (?:the )?{_MODE}", rest):
        return "off"                                    # "stop Phasmophobia and gaming mode"
    games = {w for g in actions.GAMES for w in g.split("_") + [g.replace("_", "")]}
    return mode_command(rest, _MODE, on, games)


def mode_command(text, mode, is_on, extra_words):
    """The same for any mode. mode: its names, as a pattern. extra_words: also fine in the sentence."""
    plain = language.command(text)
    rest, found = re.subn(mode, " ", plain)
    words = set(rest.split())
    if not found or not words <= _OFF_WORDS | _OTHER_WORDS | extra_words:
        return None
    if re.search(rf"\bleave (the )?{mode} on\b|\bleave on (the )?{mode}", plain):      # not "leave gaming mode"
        return "on" if is_on else None
    misheard_off = is_on and plain.split()[-1] in _SOUNDS_LIKE_OFF     # it's already on, so not "on"
    return "off" if words & _OFF_WORDS or misheard_off else "on"
