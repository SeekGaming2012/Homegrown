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
# In silence it sometimes writes a hint as if you said it (ears.py ignores most of those), so nothing here may cancel
# or delete anything. Closing a game is fine: Nova asks "are you sure?" first.
_WAKE = getattr(config, "WAKE_PHRASE", "Hey Jarvis")
HINTS = {"en": f"{_WAKE}. Open Spotify. Open Claude. Launch FC 27. Close Phasmophobia. What time is it? "
               "Set a timer for five minutes. Turn it up. Gaming mode off. Coding mode on. "
               "Discord, Steam, Obsidian, Chrome, YouTube, LM Studio.",
         "ro": f"{_WAKE}. Deschide Spotify. Deschide Claude. Pornește FC 27. Închide Phasmophobia. Cât e ceasul? "
               "Setează un cronometru de cinci minute. Mai tare. Pune o melodie pe YouTube. Oprește modul gaming. "
               "Pornește modul coding. Ce mementouri am? Ce timere am? Discord, Steam, Obsidian, Chrome, LM Studio.",
         "fr": f"{_WAKE}. Ouvre Spotify. Ouvre Claude. Lance FC 27. Ferme Phasmophobia. Quelle heure est-il ? "
               "Mets un minuteur de cinq minutes. Plus fort. Mets une chanson sur YouTube. Arrête le mode jeu. "
               "Active le mode code. Quels sont mes rappels ? Discord, Steam, Obsidian, Chrome, LM Studio."}


# Words that are only used in one of the languages. Told that you speak Romanian, Whisper still writes
# "Set a timer" when it hears that, so the words show that it was English after all: see not_in().
_ONLY_IN = {"en": "the is it what how you your my and for of to on off up down open close set turn stop start this that i "
                  "can please with one ten minutes hours today",
            "ro": "si e ce cum cat imi mi o la cu din nu sa peste deschide inchide porneste opreste pune seteaza ore "
                  "azi mai tare incet",
            "fr": "le les une des du et est il elle je tu vous mon mes que quel quelle dans pour sur ouvre ferme mets lance "
                  "arrete active plus heure heures rappelle moi musique"}
_ONLY_IN = {code: set(words.split()) for code, words in _ONLY_IN.items()}


def plain(text):
    """Only lowercase words without accents: "Oprește, te rog!" -> "opreste te rog"."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text))


# ---- Polite questions ----
# "Can you stop the music?" has the same verb as "Stop the music", but Romanian and French change it:
# "Poți să oprești muzica?", "Tu peux arrêter la musique ?". command() makes one sentence of them.
_POLITE_START = re.compile(
    r"(hey nova|hei nova|he nova|nova|hey|ok|okay|please|now|can you|could you|would you"
    r"|(te|va) rog( frumos)?( sa)?|(ai|ati) putea( te rog)? sa|(imi |mi )?(poti|puteti)( te rog)?( sa)?|pot sa"
    r"|(as )?(vrea|vreau|vrei) sa|hai( sa)?"
    r"|s il (te|vous) plait|stp|(est ce que )?(tu peux|tu pourrais|vous pouvez|vous pourriez)"
    r"|peux tu|pourrais tu|pouvez vous|je (veux|voudrais)( que tu)?|j aimerais( que tu)?|euh) ")
_POLITE_END = re.compile(
    r" (please|right now|now|for me|nova|thanks|thank you|(te|va) rog( frumos| mult)?|chiar acum|acum|imediat"
    r"|multumesc( frumos| mult)?|mersi|s il (te|vous) plait|stp|maintenant|tout de suite|merci( beaucoup)?)$")
_SMALL_WORD = re.compile(r"(imi|mi|me|m|il|i|l|o|le|la) (?=\S)")      # "să-MI spui", "tu peux ME dire", "să-L dai"


def _verbs():
    """{another form: the form in a command}, like {"opresti": "opreste", "arreter": "arrete"}.
    With "mais", because that sounds the same as "mets"."""
    forms = {form: words.split()[0] for words in """
        opreste opresti opresc opri opriti, porneste pornesti pornesc porni porniti,
        reporneste repornesti repornesc reporni, pune pui pun puneti,
        da dai dau dati, mareste maresti maresc mari, creste cresti cresc, ridica ridici ridic, scade scazi scad scadea,
        redu reduci reduc, micsoreaza micsorezi micsorez micsora, coboara cobori cobor,
        deschide deschizi deschid deschideti, inchide inchizi inchid inchideti,
        lanseaza lansezi lansez lansa, seteaza setezi setez seta, programeaza programezi programez programa, taie tai,
        continua continui,
        reia reiei reiau relua, treci trec trece, schimba schimbi schimb, sari sar sare, spune spui spuneti, zi zici zice, arata arati,
        citeste citesti citi, listeaza listezi lista, anuleaza anulezi anulez anula anulati, sterge stergi sterg stergeti,
        scoate scoti, renunta renunti, elimina elimini, activeaza activezi activez activa activati,
        dezactiveaza dezactivezi dezactivez dezactiva dezactivati, intra intri intru, iesi ies iasa, stinge stingi, fa faci face,
        intoarce intorci,
        mets mettre mettez mettes met mais mes, remets remettre remettez remettes remet, ouvre ouvrir ouvrez ouvres,
        dis dire dites dises, reprends reprendre reprenez reprennes, reviens revenir revenez reviennes,
        reduis reduire reduisez reduises, eteins eteindre eteignez eteignes, lis lire lisez lises,
        sors sortir sortez sortes, fais faire faites fasses, appuie appuyer appuyez appuies, tais taire taisez
        """.split(",") for form in words.split()[1:]}
    for verb in """monte remonte baisse rebaisse augmente diminue hausse coupe arrete stoppe annule supprime efface lance
            relance demarre ferme passe saute zappe change active desactive allume rallume enleve retire continue joue
            regle programme donne montre liste cree declenche quitte laisse oublie""".split():
        forms.update({verb[:-1] + end: verb for end in ("er", "ez", "es")})
    return forms


_VERBS = _verbs()


def command(text):
    """plain(), without polite words, and with the verb as in a command:
    "Poți să oprești muzica, te rog?" -> "opreste muzica", "Tu peux me dire l'heure ?" -> "dis l heure"."""
    said = plain(text)
    while start := _POLITE_START.match(said):
        said = said[start.end():]
    while end := _POLITE_END.search(said):
        said = said[:end.start()]
    first = said.split(" ")[0]
    if small := _SMALL_WORD.match(said):
        after = said[small.end():].split(" ")[0]
        if after in _VERBS:
            said, first = said[small.end():], after
    said = _VERBS.get(first, first) + said[len(first):]
    return re.sub(rf"^({'|'.join(sorted(set(_VERBS.values())))}) (mi|moi)(?= )", r"\1", said)     # "pune-MI", "mets-MOI"


def not_in(text, code):
    """Does this text have more words from another language than from this one?"""
    said = plain(text).split()
    count = {c: sum(word in words for word in said) for c, words in _ONLY_IN.items()}
    return max(count.values()) > count[code]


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
