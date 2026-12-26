"""Which language Nova listens and talks in.

"auto" (default): Nova hears which language you speak and answers in it.
Or lock it to one language in the tray icon menu. The choice is kept in language.txt.
"""
import re
import unicodedata

import config

LANGUAGES = {"en": "English", "ro": "Romanian", "fr": "French"}   # what Nova supports
CHOICE_FILE = "language.txt"

# Example sentences that help Whisper spell each language properly (with ă, î, ș, ț, é...)
HINTS = {"ro": "Salut, Nova. Deschide Spotify. Spune-mi o glumă. Pune o melodie pe YouTube. "
               "Setează un cronometru de cinci minute. Cât e ceasul? Mulțumesc! Oprește modul gaming. "
               "Pornește modul coding.",
         "fr": "Salut, Nova. Ouvre Spotify. Raconte-moi une blague. Mets une chanson sur YouTube. "
               "Règle un minuteur de cinq minutes. Quelle heure est-il ? Merci ! Arrête le mode jeu. "
               "Active le mode code."}


def plain(text):
    """Only lowercase words without accents: "Oprește, te rog!" -> "opreste te rog"."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def setting():
    """ "auto" or a language code like "ro"."""
    try:
        with open(CHOICE_FILE, encoding="utf-8") as f:
            value = f.read().strip()
        if value == "auto" or value in LANGUAGES:
            return value
    except OSError:
        pass
    value = str(getattr(config, "LANGUAGE", "auto"))
    return value if value == "auto" or value in LANGUAGES else "auto"


def set_setting(value):
    with open(CHOICE_FILE, "w", encoding="utf-8") as f:
        f.write(value)


def name(code):
    return LANGUAGES.get(code, "English")


SORRY = {"en": "Sorry, I didn't catch that.",
         "ro": "Scuze, nu am înțeles.",
         "fr": "Désolé, je n'ai pas compris."}


def sorry():
    """ "I didn't catch that" in the locked language (English when automatic)."""
    chosen = setting()
    return SORRY.get(chosen, SORRY["en"])
