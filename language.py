"""Which language Nova listens and talks in.

"auto" (default): Nova hears which language you speak and answers in it.
Or lock it to one language in the tray icon menu. The choice is kept in language.txt.
"""
import re
import unicodedata

import config

LANGUAGES = {"en": "English", "ro": "Romanian", "fr": "French"}   # what Nova supports
CHOICE_FILE = "language.txt"

# Whisper gets these to spell names right ("FC 27" instead of "AC27"), and each language (with ă, î, ș, ț, é...).
# They look like real commands, because it then expects one. No "thank you": it repeats that when it hears noise.
_WAKE = getattr(config, "WAKE_PHRASE", "Hey Jarvis")
HINTS = {"en": f"{_WAKE}. Open Spotify. Open Claude. Launch FC 27. Close Phasmophobia. What time is it? "
               "Set a timer for five minutes. Turn it up. Gaming mode off. Coding mode on. "
               "Discord, Steam, Obsidian, Chrome, YouTube, LM Studio.",
         "ro": f"{_WAKE}. Deschide Spotify. Deschide Claude. Pornește FC 27. Închide Phasmophobia. Cât e ceasul? "
               "Setează un cronometru de cinci minute. Mai tare. Pune o melodie pe YouTube. Oprește modul gaming. "
               "Pornește modul coding. Discord, Steam, Obsidian, Chrome, LM Studio.",
         "fr": f"{_WAKE}. Ouvre Spotify. Ouvre Claude. Lance FC 27. Ferme Phasmophobia. Quelle heure est-il ? "
               "Mets un minuteur de cinq minutes. Plus fort. Mets une chanson sur YouTube. Arrête le mode jeu. "
               "Active le mode code. Discord, Steam, Obsidian, Chrome, LM Studio."}


def plain(text):
    """Only lowercase words without accents: "Oprește, te rog!" -> "opreste te rog"."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def setting():
    """ "auto" or a language code like "ro"."""
    try:
        with open(CHOICE_FILE, encoding="utf-8-sig") as f:
            value = f.read().strip()
        if value == "auto" or value in LANGUAGES:
            return value
    except (OSError, ValueError):     # ValueError: the file is damaged
        pass
    value = str(getattr(config, "LANGUAGE", "auto"))
    return value if value == "auto" or value in LANGUAGES else "auto"


def set_setting(value):
    with open(CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(value)


def name(code):
    return LANGUAGES.get(code, "English")
