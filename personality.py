"""How Nova talks: its personality. Pick one by voice ("commentator mode")
or in the tray icon menu. Your choice is remembered in personality.txt.

To add your own, add a line to STYLES: the name, then how it should talk.
"""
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


def set_style(name):
    with open(CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(name)
