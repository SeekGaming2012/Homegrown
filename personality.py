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
_TALK = re.compile(r"\b(talk\w*|speak\w*|sound|act|be|become|answer|reply|respond|pretend|vorb\w+|raspun[dz]\w*|fii|esti"
                   r"|poarta te|(re)?parl\w+|repon\w+|sois|es|redeviens|redevenir)\b")
# What may come after it. Anything else ("... and tell me a joke") is more than a new style, so the model answers
_END = (r"(?: (?:please|again|now|from now on|for me|with me|to me|thing|stuff|act|mode|te rog|acum|iar|din nou|cu mine|meu"
        r"|de acum \w+|de fotbal|de foot(?:ball)?|englez|de a vorbi|avec moi|anglais|maintenant|desormais"
        r"|a partir de maintenant|s il te plait|(?:when|whenever|cand|quand) .*))*$")
_ROLE = r"(pirat\w*|butler|majordom\w*|valet|commentat\w*|comentator\w*)"
_LIKE = re.compile(r"\b(?:like|as|be|being|become|ca|esti|fii|comme|es|sois|deviens) (?:\w+ ){0,3}?" + _ROLE + _END)
_ENOUGH_OF = re.compile(r"\b(?:stop with|enough of|enough with|no more|gata cu|arrete avec) (?:\w+ )?" + _ROLE + _END)
_LIKE_THAT = re.compile(r"\b(?:stop|nu mai|arrete)\b.* (?:like that|asa|comme ca)$")
_NORMAL = re.compile(r"\b(?:normal(?:ly|a|e|ement)?|yourself|toi meme|tu insati|ca (?:inainte|de obicei)|comme (?:avant|d habitude)"
                     r"|like (?:before|you used to))" + _END)
_NOT_NORMAL = re.compile(r"\b(?:stop|quit|don t|nu|arrete|ne) (?:\w+ ){0,3}normal")
_NO_MORE = re.compile(r"\b(?:stop|quit|don t|no more|nu mai|termina|arrete|ne (?:re)?parle)\b")
_SHORT = r"(?:short(?:er)?|brief(?:er|ly)?|concise(?:ly)?|scurte?|courte?s?|bref|breve|brievement)"
_SHORT_ANSWERS = re.compile(rf"\b{_SHORT} (?:answers|replies|responses)\b|\b(?:your|tes) (?:answers|replies|responses|reponses)"
                            rf"(?: \w+){{0,2}} {_SHORT}\b|\b(?:raspunsuri\w*|reponses)(?: \w+){{0,2}} {_SHORT}\b")
_SHORT_TALK = re.compile(rf"\b(?:be|talk|speak|answer|reply|respond|vorbeste|vorbesti|raspunde|raspunzi|fii|sois|parle[rs]?"
                         rf"|repon\w+)(?: (?:me|mi|moi|more|mai|plus|very|really|a|bit|foarte|tres|un|peu))* {_SHORT}{_END}")
_TOO_MUCH = re.compile(r"\b(?:too (?:much|long)|less talking|prea (?:mult|lungi?)|trop(?: longues?)?)\b")


def _style_in(clause):
    """The personality that this part of what you said asks for, or None."""
    if re.search(r"\b(about|despre)\b", clause):
        return None
    if _ENOUGH_OF.search(clause):
        return "Normal"
    if not (_ASK.search(clause) and _TALK.search(clause)):
        return None
    if _NORMAL.search(clause):
        return None if _NOT_NORMAL.search(clause) else "Normal"
    if role := _LIKE.search(clause):
        return "Normal" if _NO_MORE.search(clause) else find(role[1])
    return "Short and direct" if _SHORT_TALK.search(clause) and not _NO_MORE.search(clause) else None


def asked_for(text):
    """The personality that you clearly ask for ("fii majordomul meu", "keep your answers short"), or None.
    Only if you ask for nothing else: "why is the sky blue? Answer briefly" needs an answer, not a new style."""
    style, others = None, []
    for part in re.split(r"(?<=[,.;:!?])\s+", text):
        clause = language.plain(part)
        short = _ASK.search(clause) and _SHORT_ANSWERS.search(clause) and not _NO_MORE.search(clause)
        found = "Short and direct" if short else _style_in(clause)
        if found:
            style = found
        elif not (re.fullmatch(_START, clause + " ") or _LIKE_THAT.search(clause) or _TOO_MUCH.search(clause) and "?" not in part):
            others.append(part)
    if others or "question" in text.lower() or style not in STYLES:
        return None
    return style


def set_style(name):
    with open(CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(name)
