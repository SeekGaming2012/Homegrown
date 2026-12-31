"""How Nova's Romanian and French voices should read numbers and times.

Piper reads "2 minute" as "doi minute", "9:00" as "nouă zero zero" or "neuf heures zéro zéro", "14h30" as
"quatorze hache trente", and a Romanian "Hmm" as the names of the letters. for_voice() writes those out the way you say them. Only the voice gets this text:
the log still shows the numbers. English is fine as it is.
"""
import re

_RO_TENS = "douăzeci treizeci patruzeci cincizeci șaizeci șaptezeci optzeci nouăzeci".split()
_FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}

# Words that need "două" and "una" (Romanian) or "une" (French). Other words, like "2 pași", stay as they are.
_RO_WORDS = r"(?=(?: de)? (?:minute|ore|secunde|zile|săptămâni|luni|notițe|cronometre|mementouri|melodii|aplicații)\b)"
_FR_WORDS = r"(?= (?:minutes?|heures?|secondes?|notes?|semaines?|chansons?)\b)"
_RO_ONE = {"un": r"\b1 (?=(?:minut|cronometru|memento)\b)", "o": r"\b1 (?=(?:oră|secundă|zi|săptămână|lună|notiță)\b)"}
_FR_H = re.compile(r"(?<![\d:.,])([01]?\d|2[0-3]) ?h(?: ?([0-5]\d))?\b")      # "14h30"
_TIME = re.compile(r"(?<![\d:.,])([01]?\d|2[0-3]):([0-5]\d)(?![\d:]|[.,]\d)")


def _ro(n, one="una"):
    """2 -> "două", 22 -> "douăzeci și două". Only 1 and 2 change with the word, so 5 stays "5"."""
    if n in (2, 12):
        return "două" if n == 2 else "douăsprezece"
    if 20 < n < 100 and n % 10 in (1, 2):
        return f"{_RO_TENS[n // 10 - 2]} și {'două' if n % 10 == 2 else one}"
    return str(n)


def _fr(n):
    if n == 1:
        return "une"
    return f"{_FR_TENS[n // 10]} et une" if n % 10 == 1 and n // 10 in _FR_TENS else str(n)


def _ro_time(match):
    hour, minutes = int(match[1]), int(match[2])
    return _ro(hour, "unu") + (f" și {_ro(minutes, 'unu')}" if minutes else "")


def _fr_time(match):
    hour, minutes = int(match[1]), int(match[2] or 0)
    return f"{_fr(hour)} heure{'s' if hour > 1 else ''}" + (f" {_fr(minutes)}" if minutes else "")


def for_voice(text, lang):
    """The text as the voice for this language should get it."""
    if lang == "ro":
        text = re.sub(r"\b[Hh]mm+\b[,.!… ]*", "", text) or text
        text = _TIME.sub(_ro_time, text)
        for one, pattern in _RO_ONE.items():
            text = re.sub(r"(?<![\d.,:])" + pattern, one + " ", text)
        return re.sub(rf"(?<![\d.,:])(\d\d?){_RO_WORDS}", lambda m: _ro(int(m[1])), text)
    if lang == "fr":
        text = _FR_H.sub(_fr_time, _TIME.sub(_fr_time, text))
        return re.sub(rf"(?<![\d.,:])(\d\d?){_FR_WORDS}", lambda m: _fr(int(m[1])), text)
    return text
