"""How Nova talks: its personality. Pick one by voice ("commentator mode")
or in the tray icon menu. Your choice is remembered in personality.txt.

To add your own, add a line to STYLES: the name, then how it should talk.
"""
import re

import language

CHOICE_FILE = "personality.txt"

STYLES = {
    "Normal": "",
    "Football commentator": "Talk like an excited football commentator: lots of energy, "
                            "football phrases and drama, but still give the correct information.",
    "Pirate": "Talk like a friendly pirate (arr, matey, ahoy), but still give the correct information.",
    "Butler": "Talk like a polite, slightly posh British butler who calls the user 'sir'.",
    "Short and direct": "Answer as briefly as possible, a few words when you can. No small talk.",
}


def current():
    """The name of the chosen personality (Normal if none was chosen yet)."""
    try:
        with open(CHOICE_FILE, encoding="utf-8-sig") as f:
            name = f.read().strip()
        if name in STYLES:
            return name
    except (OSError, ValueError):     # ValueError: the file is damaged
        pass
    return "Normal"


def instructions():
    """The extra instruction for the model, or "" for Normal."""
    style = STYLES[current()]
    return f"\nYour personality: {style} Keep the JSON format exactly the same." if style else ""


# Romanian and French names, without accents
_OTHER_NAMES = {"comentator": "Football commentator", "commentateur": "Football commentator",
                "pirat": "Pirate", "majordom": "Butler", "valet": "Butler", "scurt": "Short and direct",
                "court": "Short and direct", "bref": "Short and direct", "direct": "Short and direct"}


def find(wanted):
    """Match what the user said ("commentator", "pirate mode", "majordome") to a personality name."""
    for word in language.plain(str(wanted or "")).split():
        for start, name in _OTHER_NAMES.items():
            if word.startswith(start) and name in STYLES:
                return name
    w = str(wanted or "").lower().replace(" mode", "").strip()
    for name in STYLES:
        if w and (w in name.lower() or name.lower().split()[0] in w):
            return name
    return None


# ---- Did you ask Nova to talk differently? The model often only plays along, without changing anything ----
_START = (r"^(?:(?:ok|okay|now|please|just|and|so|then|hey|nova|from now on|gata|acum|si|te rog|hai|de acum \w+|maintenant|alors"
          r"|et|bon|s il te plait) )*")
_ASK = re.compile(
    _START + r"(?:(?:can|could|will|would) you |i(?: d| would)? (?:want|like|love) you to |you (?:can|should) |try to )?(?:please |just )?"
    r"(?:talk|speak|sound|act|be|become|answer|reply|respond|pretend|stop|quit|go back|keep|make|give me|don t)\b"
    r"|" + _START + r"(?:(?:poti|ai putea|as vrea|vreau|mi ar placea|incearca) (?:te rog )?sa (?:imi |mi )?)?"
    r"(?:vorbeste|vorbesti|raspunde|raspunzi|fii|poarta te|prefa te|revino|revii|intoarce te|da mi|nu mai|termina)\b"
    r"|" + _START + r"(?:(?:tu peux|peux tu|tu pourrais|pourrais tu|(?:je veux|j aimerais|je voudrais) que tu) (?:me )?)?"
    r"(?:re)?(?:parle[rs]?|repond\w*|sois|deviens|devenir|viens|arrete|fais moi|ne parle)\b")
_TALK = re.compile(r"\b(talk\w*|speak\w*|sound|act|be|become|answer\w*|repl(y|ies)|respon\w+|pretend|thing|stuff|vorb\w+|raspun\w+"
                   r"|fii|esti|poarta te|(re)?parl\w+|repon\w+|sois|es|redeviens|redevenir)\b")
_ANSWERS = re.compile(r"\b(your|give me|tes|des|mi) .*\b(answers|replies|responses|reponses)\b|\braspunsuri\w*\b")
_ROLE = re.compile(r"\b(pirat\w*|butler|majordom\w*|valet|commentat\w*|comentator\w*)\b")
_SHORT = re.compile(r"\b(short(er)?|brief(er|ly)?|concise(ly)?|scurte?|courte?s?|bref|breve|brievement)\b")
_NORMAL = re.compile(r"\b(normal(ly|a|e|ement)?|yourself|toi meme|tu insati|ca (inainte|de obicei)|comme (avant|d habitude)"
                     r"|like (before|you used to))\b")
_NO_MORE = re.compile(r"\b(stop|quit|don t|no more|nu mai|termina|gata cu|arrete|ne parle)\b")


def asked_for(text):
    """The personality that you clearly ask for ("fii majordomul meu", "keep your answers short"), or None.
    Not for "my brother talks like a pirate" or "tell me a short story"."""
    clauses = [language.plain(part) for part in re.split(r"[,.;:!?]\s*", text)]
    clauses = [clause for clause in clauses if clause]
    for n, clause in enumerate(clauses):
        stop = _NO_MORE.search(clause)
        if not (_ASK.search(clause) or stop):
            continue
        # "Be brief: what is a black hole?" is only about this one answer
        about_all = _ANSWERS.search(clause) or n == len(clauses) - 1
        if _NORMAL.search(clause) and _TALK.search(clause):
            return "Normal"
        role = _ROLE.search(clause)
        if role and _TALK.search(clause):
            return "Normal" if stop else find(role[0])
        if _SHORT.search(clause) and about_all and not stop and (_ANSWERS.search(clause) or _TALK.search(clause)):
            return "Short and direct" if "Short and direct" in STYLES else None
    return None


def set_style(name):
    with open(CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(name)
