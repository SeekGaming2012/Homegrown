"""Instant commands: clear, simple sentences that run without the AI model.

match() returns the same kind of data as the model's JSON answer, or None. The WHOLE sentence has
to fit: anything extra ("what time is it in Tokyo") goes to the model, which understands it better.
All patterns are written without accents and punctuation, because language.plain() removes them.
"""
import datetime
import re

import actions
import coding
import gaming
import language

_A_BIT = re.compile(r"\b(a (little )?bit|a little|un (picut|pic)|putin|nitel|un (petit )?peu)\b ?")

_SONG = (r"(music|song|track|video|muzica|melodia|piesa|cantecul|videoclipul|clipul"
         r"|musique|chanson|piste|morceau|titre)")
_THE = r"(the |my |this |that |la |ma |le |mon |ce |cette )?"
_ASTA = r"( asta| aceasta| acesta)?"
_SOUND = r"(the )?(volume|sound|music|audio)"
_SUNET = r"(volumu?l?|sonorul?|sunetul?|muzica)"
_SON = r"(le son|le volume|la musique)"

# "The next song" etc. in Romanian and French, where "next" follows the noun and changes with it
_MELODIA, _CANTECUL = r"(melodia|piesa)", r"(cantecul|videoclipul|clipul)"
_LA_CHANSON, _LE_MORCEAU = r"(chanson|musique|piste|video)", r"(morceau|titre)"

_SIMPLE = [(action, re.compile("|".join(patterns))) for action, patterns in {
    "play_pause": [
        r"play|pause|resume|unpause|pauza|(pune|da) (i |l |o )?(pe )?(pauza|play|stop)"
        r"|(mets|remets|fais|appuie) (la |le )?(en |sur )?(pause|play)|lecture",
        rf"(pause|unpause|resume|stop) {_THE}{_SONG}|pause (it|spotify)",
        rf"pune {_SONG}{_ASTA} pe (pauza|stop)|(opreste|stop) {_SONG}{_ASTA}"
        rf"|(reia|continua) ({_MELODIA}|{_CANTECUL})",
        rf"(mets|remets) {_THE}{_SONG} (en|sur) pause|(arrete|coupe|stoppe) {_THE}{_SONG}|reprends la chanson"],
    "resume_spotify": [
        r"(play|continue|start|resume) (my |the )?music",
        r"(porneste|reporneste|pune|continua|reia) muzica( mea)?|da (i )?drumul la muzica",
        r"(mets|remets|lance|relance|continue|reprends|joue|rallume) (la |ma |de la |de )?musique"],
    "next_song": [
        r"next|(play |go to |skip to )?(the )?next (song|track)|skip|skip (it|(this |the )?(song|track))",
        rf"(pune |treci la |da |sari la )?(urmatoarea( melodie| piesa)?|urmatorul( cantec| videoclip| clip)?"
        rf"|{_MELODIA} urmatoare|{_CANTECUL} urmator)",
        rf"(sari|treci|schimba) (peste )?({_MELODIA}|{_CANTECUL}){_ASTA}|schimba muzica|sari peste asta"
        r"|(pune |da )(i )?skip|(pune |da )?(alta (melodie|piesa)|alt cantec)",
        rf"((mets|joue|passe a) )?(la )?({_LA_CHANSON} )?suivante|((mets|joue|passe au) )?(le )?({_LE_MORCEAU} )?suivant"
        rf"|(mets |joue |passe a )?(la )?prochaine {_LA_CHANSON}|(mets |joue |passe au )?(le )?prochain {_LE_MORCEAU}"
        rf"|(mets |joue )?une autre {_LA_CHANSON}|(mets |joue )?un autre {_LE_MORCEAU}"
        rf"|change de ({_LA_CHANSON}|{_LE_MORCEAU})|passe (la|cette) chanson|passe (le|ce) {_LE_MORCEAU}"
        rf"|(saute|zappe) (la|cette|le|ce) ({_LA_CHANSON}|{_LE_MORCEAU})"],
    "previous_song": [
        r"previous|(play |go back to |go to )?(the )?previous (song|track)|go back (a|one) (song|track)",
        rf"(pune |treci la |inapoi la |intoarce te la )?({_MELODIA} (precedenta|anterioara|de dinainte)"
        rf"|{_CANTECUL} (precedent|anterior|de dinainte)|precedenta|anterioara)|da inapoi o (melodie|piesa)",
        rf"((mets|remets|joue|reviens a|passe a) )?(la )?({_LA_CHANSON} )?precedente"
        rf"|((mets|remets|joue|reviens au|passe au) )?(le )?({_LE_MORCEAU} )?precedent"
        rf"|(mets |remets |reviens a |reviens au )?(la {_LA_CHANSON}|(le )?{_LE_MORCEAU}) d avant"],
    "volume_up": [
        rf"volume up|louder|(make|turn) it (louder|up)|turn {_SOUND} up|turn up {_SOUND}|(increase|raise) {_SOUND}",
        rf"((da|pune|fa|vreau) (l |o )?)?({_SUNET} )?mai tare( {_SUNET})?|(da |pune )?{_SUNET} mai sus|mai sus {_SUNET}"
        rf"|(mareste|creste|ridica) {_SUNET}",
        rf"((mets|remets) (la |le |{_SON} )?)?plus fort( {_SON})?|(monte|remonte|augmente|hausse) {_SON}"],
    "volume_down": [
        rf"volume down|quieter|(make it|turn it) (quieter|down)|turn {_SOUND} down|turn down {_SOUND}"
        rf"|(lower|decrease|reduce) {_SOUND}",
        rf"((da|pune|fa|vreau) (l |o )?)?({_SUNET} )?mai incet( {_SUNET})?|(da |pune )?{_SUNET} mai jos|mai jos {_SUNET}"
        rf"|(micsoreaza|scade|redu|reduce|coboara) {_SUNET}",
        rf"((mets|remets) (la |le |{_SON} )?)?moins fort( {_SON})?|(baisse|rebaisse|diminue|reduis) {_SON}"],
    "mute": [
        r"(mute|unmute)( it| the (sound|volume|audio|music|pc|computer))?|turn (off|on) the sound"
        r"|turn the sound (off|on)",
        r"fara (sunet|sonor)|(pune |da )?(pe )?(mut|mute|silentios)"
        r"|(opreste|taie|porneste|reporneste|inchide|deschide) (sunetul|sonorul)|da (i )?drumul la sunet",
        r"muet|sourdine|((mets|passe) )?(en|sur) (sourdine|muet|silencieux)|mode (muet|silencieux)"
        r"|(coupe|remets|arrete|enleve|active|desactive|rallume|eteins) le son"],
    "tell_time": [
        r"what time is it|what( s| is) the time( today)?|(do you know|tell me) what time it is|tell me the time",
        r"((spune|zi|stii) )?(cat (e|este|i|ii) (ceasul|ora)|ce ora (e|este|i|avem))|(spune|zi) ora",
        r"((dis|donne) |((est ce que )?tu sais|sais tu) )?(quelle heure (est il|il est)( la)?|il est quelle heure( la)?|l heure)"
        r"|c est quoi l heure|quelle est l heure|(est ce que )?(tu as|t as|as tu) l heure"],
}.items()]

_OPEN = re.compile(r"(open up|open|launch|start|run|deschide|porneste|lanseaza|da (i )?drumul la|intra (pe|in)"
                   r"|ouvre|lance|demarre) (the app |the |aplicatia |programul |jocul |un |l application |l appli |l app "
                   r"|le programme |le logiciel |le jeu |mon |le |la |les |l )?"
                   r"(?P<app>.+?)( app| application| ul)?")
_BROWSER = {"browser", "my browser", "browserul", "browserul meu", "broserul", "navigatorul", "navigateur", "navigateur web"}
_OWN_ACTION = {"steam": "open_steam", "spotify": "open_spotify"}

# ---- Timers and reminders ----
_TIMER = (r"(timer|taimer)(s|ul|e|ele|uri|urile)?|cro[nm]ometr(u|ul|e|ele)|temporizato(r|rul|are|arele)"
          r"|minuteurs?|minuteries?|chronometres?|chronos?")
_REMINDER = r"reminder(s|ul|e|ele|uri|urile)?|memento(ul|uri|urile)?|mement[uo]l|mementuri(le)?|rappels?"
_BOTH = (r"timers? (and|or) (my )?reminders?|cronometre(le)? (si|sau) memento(uri|urile)"
         r"|minuteurs? (et|ou) (mes |les )?rappels?|alarm(s|a|e|ele|es)?")
_KIND = rf"(?P<kind>{_BOTH}|{_TIMER}|{_REMINDER})"
_PLURAL = re.compile(r".*s|.*(ele|uri|urile|cronometre|temporizatoare|timere|remindere)")

_NUMBERS = {w: n for n, words in {
    1: "a an one un o une", 2: "two doua deux", 3: "three trei trois", 4: "four patru quatre",
    5: "five cinci cinq", 6: "six sase", 7: "seven sapte sept", 8: "eight opt huit", 9: "nine noua neuf",
    10: "ten zece dix", 15: "fifteen quinze", 20: "twenty vingt", 30: "thirty trente"}.items()
    for w in words.split()}
_NUMBER = r"\d+|" + "|".join(_NUMBERS)
_UNIT = r"seconds?|secund[ae]|secondes?|minut[ae]?|minutes?|hours?|or[ae]|heures?"


def _bigger_numbers():
    """The Romanian and French numbers from 11 to 99: {"douazeci si cinci": 25, "vingt cinq": 25}."""
    numbers = {word: n for n, words in enumerate((
        "unsprezece unspe onze", "douasprezece doisprezece douaspe doispe douze", "treisprezece treispe treize",
        "paisprezece patrusprezece paispe quatorze", "cincisprezece cinsprezece cinspe quinze",
        "saisprezece saispe seize", "saptesprezece saptespe", "optsprezece optispe", "nouasprezece nouaspe"), 11)
        for word in words.split()}
    numbers.update({"dix sept": 17, "dix huit": 18, "dix neuf": 19})
    ones = "un doi trei patru cinci sase sapte opt noua".split()
    for tens, word in enumerate("douazeci treizeci patruzeci cincizeci saizeci saptezeci optzeci nouazeci".split(), 2):
        numbers[word] = tens * 10
        numbers.update({f"{word} si {one}": tens * 10 + n for n, one in enumerate(ones, 1)})
        numbers.update({f"{word} si {one}": tens * 10 + n for one, n in (("unu", 1), ("una", 1), ("o", 1), ("doua", 2))})
    ones = ("un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split()
            + ["dix sept", "dix huit", "dix neuf"])
    for start, word, last in ((20, "vingt", 9), (30, "trente", 9), (40, "quarante", 9), (50, "cinquante", 9),
                              (60, "soixante", 19), (80, "quatre vingt", 19)):
        numbers[word] = start
        numbers.update({f"{word} {one}": start + n for n, one in enumerate(ones[:last], 1)})
        numbers.update({f"{word} {one}": start + n for one, n in (("et un", 1), ("et une", 1), ("une", 1))})
    numbers.update({"soixante et onze": 71, "quatre vingts": 80})
    return numbers


_BIGGER = _bigger_numbers()
_ANY_BIGGER = "|".join(sorted(_BIGGER, key=len, reverse=True))
_BEFORE_UNIT = re.compile(rf"\b({_ANY_BIGGER})(?= (de )?({_UNIT}|min|sec)\b)")
_AFTER_UNIT = re.compile(rf"\b((?:heures?|minutes?) (?:et )?)({_ANY_BIGGER}|dix|cinq)$")      # "une heure trente"
# Other ways to say how long, as (pattern, the same with numbers). In this order
_LENGTHS = [(re.compile(rf"\b{pattern}\b"), same) for pattern, same in (
    # What Whisper writes for a spoken "une heure trente" and "cinq minutes"
    (r"(\d+) ?h ?(\d\d?)( ?min(utes?)?)?", r"\1 heures \2 minutes"), (r"(\d+) ?h", r"\1 heures"),
    (rf"({_NUMBER}) ?min", r"\1 minutes"), (r"(\d+) ?(sec|s)", r"\1 secondes"),
    # Romanian
    (r"(cronometru|timer) de ora", r"\1 de 1 ora"),       # the "o" of "de o oră" is hard to hear
    (r"(o )?jumatate de ora", "30 minute"), (r"(o )?jumatate de minut", "30 secunde"),
    (r"trei sferturi de ora", "45 minute"), (r"(un )?sfert de ora", "15 minute"),
    (r"(ora|ore) (si jumatate|jumate|si jumate)", r"\1 30 minute"), (r"(ora|ore) si un sfert", r"\1 15 minute"),
    (r"(minut|minute) (si jumatate|jumate|si jumate)", r"\1 30 secunde"),
    # French
    (r"(une )?demi heure", "30 minutes"), (r"(une )?demi minute", "30 secondes"),
    (r"trois quarts d heure", "45 minutes"), (r"(un )?quart d heure", "15 minutes"),
    (r"(heures?) et demie?", r"\1 30 minutes"), (r"(heures?) et quart", r"\1 15 minutes"),
    (r"(minutes?) et demie?", r"\1 30 secondes"),
    (r"(heures?) (?:et )?(\d+)(?! (?:minutes?|heures?|secondes?))", r"\1 \2 minutes"),
    (r"(minutes?) (?:et )?(\d+)(?! (?:minutes?|heures?|secondes?))", r"\1 \2 secondes"))]


def _with_numbers(said):
    """"un minuteur d une heure et demie" -> "un minuteur d une heure 30 minutes". Only next to a time unit,
    so a reminder about "trei pastile" stays the same."""
    said = _BEFORE_UNIT.sub(lambda m: str(_BIGGER[m[1]]), said)
    said = _AFTER_UNIT.sub(lambda m: m[1] + str(_BIGGER.get(m[2]) or _NUMBERS[m[2]]), said)
    for pattern, same in _LENGTHS:
        said = pattern.sub(same, said)
    return said


_THIS = (rf"((the|my|that|this|le|la|les|l|mon|ma|mes|ce|cette|acest) )?((?P<n1>{_NUMBER}) (?P<u1>{_UNIT}) )?{_KIND}"
         r"( meu| mea| mele| asta| acesta)?"
         rf"( (of|for|de|d|pour|pentru) (?P<n2>{_NUMBER}) (de )?(?P<u2>{_UNIT}))?"
         r"( (about|to|for|despre|cu|sa|pentru|de|d|pour|du|des) (?P<text>.+))?")

_CANCEL = re.compile(r"(cancel|delete|remove|clear|stop|turn off|anuleaza|sterge|opreste|inchide|scoate|elimina"
                     r"|renunta la|annule|supprime|arrete|efface|enleve|stoppe|coupe|retire) "
                     rf"(?P<all>(all|all of|every|toate|tous|toutes) )?{_THIS}")
_LIST = re.compile("|".join(p.replace("KIND", "(" + _KIND.replace("?P<kind>", f"?P<kind{i}>") + ")")
                            for i, p in enumerate([
    r"(what|which)( are)?( the| my)? KIND( do i have| are there| are| is)?( set| running| active| on)?",
    r"(list|show|read|tell)( me)?( all)?( of)?( my| the)? KIND",
    r"(do i have|are there)( any| a)? KIND( set| running| active)?",
    r"how many KIND (do i have|are there)( set| running| active)?",
    r"((spune|zi|arata) )?(ce|cate) KIND (am|mai am|sunt|mai sunt)( setate| pornite| active)?",
    r"care sunt KIND( mele)?( setate| pornite| active)?",
    r"(arata|spune|zi|citeste|listeaza)( mi)?( toate)? KIND( mele)?",
    r"(mai )?am (vreun |vreo )?KIND( setate?| pornite?| active?| activ)?",
    r"((dis|montre) )?quel(le)?s( sont)?( mes| les)? KIND( est ce que)?( j ai| ai je)?( sont)?( actifs| actives| en cours)?",
    r"(liste|montre|lis|donne|dis)( moi)?( tous| toutes)?( mes| les) KIND",
    r"c est quoi mes KIND",
    r"(est ce que )?(j ai|ai je) (un|une|des) KIND( actifs?| actives?| en cours)?",
    r"combien de KIND (est ce que )?(j ai|ai je)( en cours)?"])))
_ENDS = r"(suna|se termina|sonne|se termine|finit)"
_LEFT = [re.compile(p.replace("THIS", _THIS).replace("ENDS", _ENDS)) for p in (
    r"how (much time|long|many minutes)( is| are| do i have)?( there)? (left|remaining)( (on|for|in|until) THIS)?",
    r"how (much time|long) (does|do) THIS have( left)?",
    r"(how much longer|how (much time|long)( is it)?) (on|until) THIS",
    r"when (does|will|do) THIS (go off|ring|end|finish)",
    r"((spune|zi) )?cat( timp)?( mai)?( e| este| are| am| dureaza| ramane| a ramas| a mai ramas)?"
    r"( pana la| pana ENDS| la| din| pe| pentru)? THIS",
    r"((spune|zi) )?(cat timp (mai am|mai e|mai este|a ramas|a mai ramas)|cat a mai ramas)",
    r"(cand|(peste|in) cat timp) ENDS THIS",
    r"(dis )?combien de temps( est ce qu)?( il)?( me)?( reste)?( t il)?( encore)?"
    r"( a| au| sur| pour| avant( la fin (du|de))?| dans)? THIS",
    r"(dis )?combien de temps( il)?( me)? reste( t il)?|il( me)? reste combien de temps( (a|au|sur|pour|avant) THIS)?",
    r"(il( me)? reste combien|combien il( me)? reste) (a|au|sur|pour) THIS",
    r"(quand|dans combien de temps) ENDS THIS", r"quand est ce que THIS ENDS",
    r"THIS ENDS (quand|dans combien de temps)")]


def _plain(text):
    """The sentence as in the patterns. Whisper writes "timer-ul" and "memento-urile" too."""
    return re.sub(r"\b(timer|reminder|memento|browser) (ul|uri|urile|ele)\b", r"\1\2",
                  language.command(re.sub(r"(?i)\b(timer|reminder|memento)-(?=\w)", r"\1", text)))


# "Delete the last note, that's all" is not about all notes, and "all right" not about all timers
_THAT_IS_ALL = re.compile(r"\b(that( s| is| ll be| will be| would be)? (all|everything)|all right|after all"
                          r"|(asta|aia|atata|atat) (e |este |i |a fost |ar fi )?tot"
                          r"|(c est|c etait|ce sera|ca sera|voila) tout|tout (de suite|a l heure))\b")


def says_all(text):
    """Did you really say "all" (or "my timers")? Otherwise only one may be cancelled."""
    return any(w in {"all", "every", "everything", "both", "toate", "tot", "amandoua", "tous", "toutes", "tout"}
               or re.fullmatch(_KIND, w) and _PLURAL.fullmatch(w)
               for w in _THAT_IS_ALL.sub("", _plain(text)).split())


def says_all_notes(text):
    """Did you say "all", with nothing after it? "All my notes about milk" are not all of them."""
    return bool(re.search(r"\b(all|every|everything|toate|tot|toutes|tous|tout)( of)?( my| the| mes| les)?"
                          r"( them| notes?| notitele| notele)?( mele)?$",
                          _THAT_IS_ALL.sub("", language.command(text)).strip()))


# Notes, timers and reminders are only deleted when you say so. The model sometimes picks a delete action for
# "forget it" or "how do I delete a file". Not "deleted" or "sters": those tell what happened.
_DELETE_VERB = (r"cancel|delete|remove|clear|wipe|goleste|stop|erase|drop|dismiss|anulea?z[ai]|anula|sterge|stergi|opreste|opresti|elimina"
                r"|annuler?|annulez|supprimer?|supprimez|effacer?|effacez|enlever?|enlevez|retirer?|arreter?")
_DELETE = re.compile(rf"\b({_DELETE_VERB}|get rid|turn off|take (it |that |this |them )?(off|out)|scoate( l| o| le)?"
                     r"|(don t|no longer|not) (need|want|remind)|no need|forget( about)? (the|my|that|remind\w*)|renunta"
                     r"|nu (imi |mi |ne )?mai (am nevoie|vreau|trebuie|aminti|aduce)\w*|uita de"
                     r"|(plus|pas) besoin|ne me rappelle|laisse tomber (le|la|mon|ma)|oublie (le|la|mon|ma))\b")
_DONT_DELETE = re.compile(rf"\b(don t|do not|dont|never|not|nu( mi| le| l| o| i| imi)?|ne( me| le| la| les)?|n)( \w+)?"
                          rf" ({_DELETE_VERB})\b")
_ABOUT_DELETING = re.compile(r"(how|should|why|did|does|when|what|who|cum|de ce|ai|ar trebui|comment|pourquoi|as tu"
                             r"|dois je|est ce que je|qui|cine|cand|quand)\b")
# "Remind me to delete the note about milk" is for later
_NOT_NOW = re.compile(r"(?<!don t )(?<!not )\bremind me\b|\b(aminteste mi|adu mi aminte|rappelle moi"
                      r"|(don t|do not|dont) forget|(sa )?nu (ma lasa sa )?uit[ai]?|n oublie[zr]? pas)\b")
_SAVED_THING = re.compile(rf"\b(notes?|notita|notitele|notite|notitei|nota|notele|remind\w*|aminti\w*|amintesti|aminte"
                          rf"|rappel\w*|{_KIND.replace('?P<kind>', '')})\b")


def delete_wish(text):
    """What you want with a note, timer or reminder: "yes" (delete it), "no" (don't), or "ask" if it isn't clear."""
    said = _plain(re.sub(r"(?i)^\W*(no|nu|non)\s*[,.!]", "", text))      # "No, delete the note"
    if _DONT_DELETE.search(said):
        return "no"
    clear = (_DELETE.search(said) and _SAVED_THING.search(said)
             and not _ABOUT_DELETING.match(said) and not _NOT_NOW.search(said))
    return "yes" if clear else "ask"


_EXCEPT = re.compile(r"\b(except|but|besides|apart|other than|without|only|just|in afara|cu exceptia|mai putin|fara|doar|numai"
                     r"|sauf|excepte|a part|hormis|seulement)\b")


def says_all_notes_first(text):
    """ "Delete all my notes, I don't need them": probably all, but Nova asks first, because more was said."""
    parts = re.split(r"[,.;:!?]\s", text)
    return (len(parts) > 1 and not _EXCEPT.search(language.plain(text))
            and any(says_all_notes(part) and _DELETE.search(_plain(part)) for part in parts))


# ---- The day of a reminder: the model sometimes leaves it out, and then it would ring today ----
_WEEKDAYS = {word: n % 7 for n, word in enumerate(
    "monday tuesday wednesday thursday friday saturday sunday luni marti miercuri joi vineri sambata duminica "
    "lundi mardi mercredi jeudi vendredi samedi dimanche".split())}
_DAYS = re.compile(r"\b(?:(?P<two>(?:the )?day after tomorrow|poimaine|apres demain)|(?P<one>tomorrow|maine|demain)"
                   rf"|(?P<weekday>{'|'.join(_WEEKDAYS)}))\b")
_HOUR = (r"(?:\d{1,2}(?:h\d*)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|midnight|unu|una|doua|trei"
         r"|patru|cinci|sase|sapte|opt|noua|zece|unsprezece|doisprezece|douasprezece|pranz|amiaza|miezul|une|deux|trois|quatre|cinq"
         r"|sept|huit|neuf|dix|onze|douze|midi|minuit)\b")
_TIME = re.compile(rf"\b(?:at|la|a|around|vers) (?:ora |about )?{_HOUR}")
_PART_OF_DAY = r"(?:morning|afternoon|evening|night|dimineata|dupa amiaza|dupa masa|seara|noaptea|matin|apres midi|soir)\b"
_AFTER_DAY = re.compile(rf"^(?: {_PART_OF_DAY})?(?P<hour> (?:at|la|a|around|vers) (?:ora |about )?{_HOUR})|^ {_PART_OF_DAY}")
_BEFORE_DAY = re.compile(rf"(?:{_TIME.pattern}(?: \d\d)?(?: (?:am|pm|a m|p m|o clock|heures?))? (?:on|pe)"
                         r"|\b(?:remind me|wake me(?: up)?|(?:re)?aminteste mi|trezeste ma|rappelle moi|reveille moi)(?: on| pe)?)$")
# With one of these the day may belong to something else: "remind me at six that tomorrow is a holiday"
_NOT_THAT_DAY = re.compile(
    r"\b(?:today|tonight|this (?:morning|afternoon|evening)|azi|astazi|diseara|deseara|(?:seara|dimineata|dupa amiaza) asta"
    r"|aujourd hui|ce (?:soir|matin|midi)|cet(?:te)? (?:apres midi|nuit)"
    r"|(?:in|within|peste|intr|dans) (?:\w+ ){1,5}?(?:sec\w*|min\w*|hours?|ora|ore|heures?))\b")
_ABOUT_IT = re.compile(r"\b(?:that|to|if|because|before|after|until|till|about|for|ca|sa|daca|inainte|dupa|pana|despre|pentru"
                       r"|que|qu|de|d|si|avant|apres|jusqu|pour)\b")


def day_said(text, now):
    """The day for a reminder if you said it clearly ("joi la trei", "remind me tomorrow"), as a date. None if in doubt:
    the model's own answer is then left alone."""
    said = language.plain(text)
    days = list(_DAYS.finditer(said))
    if len(days) != 1 or _NOT_THAT_DAY.search(said) or len(_TIME.findall(said)) > 1:
        return None
    found, before = days[0], said[:days[0].start()].strip()
    after = _AFTER_DAY.search(said[found.end():])
    # "Tomorrow morning I have a test, remind me at eight": at eight today, or tomorrow?
    loose = after and not after["hour"] and _TIME.search(said)
    if _ABOUT_IT.search(before) or not (after and not loose or _BEFORE_DAY.search(before)):
        return None
    ahead = 2 if found["two"] else 1 if found["one"] else (_WEEKDAYS[found["weekday"]] - now.weekday()) % 7
    return now.date() + datetime.timedelta(days=ahead)


_NOT_A_NAME = set("""please that this them last first from about with note list one only just want need could would
                  anymore more longer done ready already okay thanks asta aceasta acea ultima ultimul prima despre din
                  mele acum pentru multumesc deja gata cette derniere dernier premiere avec dans pour plait merci
                  maintenant peux every everything toate tous toutes tout""".split())


def names(text, thing):
    """False if you named another note, timer or reminder than thing: the model may have taken the wrong one.
    thing: the text of a note or reminder, or the minutes of a timer."""
    said = _in_minutes(_with_numbers(_plain(text)))
    if not isinstance(thing, str):
        lengths = [_minutes(n, unit) for n, unit in re.findall(rf"\b({_NUMBER}) (?:de )?({_UNIT})\b", said)]
        return not lengths or thing in lengths or abs(sum(lengths) - thing) < 0.01
    rest = _SAVED_THING.sub(" ", _DELETE.sub(" ", said)).split()
    rest = {w[:4] for w in rest if len(w) > 3 and w not in _NOT_A_NAME}       # [:4]: "laptele" is "lapte"
    return not rest or bool(rest & {w[:4] for w in language.plain(thing).split()})


def only_says_alarm(text):
    """ "Stop the alarm", and nothing about which one: it may be about one that just rang."""
    said = _plain(text)
    return (bool(re.search(r"\balarm(a|e)?\b", said)) and not says_all(text)
            and not re.search(rf"\b({_TIMER}|{_REMINDER})\b", said) and names(text, ""))


def _minutes(number, unit):
    n = int(number) if number.isdigit() else _NUMBERS[number]
    return n / 60 if unit.startswith("sec") else n * 60 if unit[0] in "ho" else n


_LENGTH = (rf"(?P<n1>{_NUMBER}) (de )?(?P<u1>{_UNIT})"
           rf"( (and |si |et )?(?P<n2>{_NUMBER}) (de )?(?P<u2>{_UNIT}))?")
_SET = [re.compile(p.replace("LENGTH", _LENGTH)) for p in (
    r"((set|start|make|create|put)( me)? )?((a|the|another) )?(new )?timer (for |of |to )?LENGTH",
    r"(set|start|make|create|put)( me)? ((a|the|another) )?(new )?LENGTH timer",
    r"((pune|seteaza|porneste|fa|da|lanseaza|programeaza|creeaza|vreau|da (i )?drumul la|am nevoie de) )?(un |inca un )?"
    r"(cro[nm]ometru|cro[nm]ometrul|timer|timerul|taimer|temporizator|temporizatorul) (nou )?(de |pentru |la |pe )?LENGTH",
    r"cronometreaza LENGTH", r"(pune|seteaza) LENGTH (pe|la) (cronometru|timer)",
    r"((mets|regle|lance|demarre|programme|fais|cree|declenche|je (veux|voudrais)) )?((un|une|le|la) )?"
    r"(nouveau |nouvelle )?(minuteur|minuterie|chronometre|chrono|timer) (de |d |pour |sur |a )?LENGTH",
    r"mets LENGTH (au|sur le) (minuteur|chronometre|chrono|timer)")]
_HOUR_AND = re.compile(rf"\b({_NUMBER}) (?:de )?(hours?|or[ae]|heures?) (?:and |si |et )?(\d+) (?:de )?minut(?:es?|e)\b")
# "Un minuteur à 5 heures" rings at five o'clock, not in five hours
_AT_A_TIME = re.compile(rf".*(minuteur|minuterie|chronometre|chrono|timer) a ({_NUMBER}) heures?( .*)?")


_OTHER_VOICE = re.compile(r"\b(another|other|different|new|change|switch|alta|schimba|schimbi|schimbati|autre|changer?)\b.*"
                          r"\b(voice|voce|vocea|voix)\b|\bchange\w* de voix\b")


def wants_other_voice(text):
    """ "Can you take another voice?" The model sometimes lists the voices then."""
    said = language.plain(text)
    return bool(_OTHER_VOICE.search(said)
                and not re.search(r"\b(which|what|how (?:do|can|to|would|could)|why|about|list|voices|ce|care|cum|despre|voci|vocile|quelles?|comment|pourquoi|liste)\b", said))


_IN_LENGTH = re.compile(rf"\b(?:in|within|peste|dans|intr) {_LENGTH}\b")
# With one of these, "in ten minutes" may be the length of something else: "remind me tonight to do the quiz in 10 minutes"
_OTHER_TIME = re.compile(rf"\b(?:{_PART_OF_DAY}|today|tonight|noon|midnight|azi|astazi|diseara|deseara|aujourd hui|midi|minuit"
                         r"|weeks?|months?|years?|saptaman\w*|lun[ai]|anul|semaines?|mois|annee|before|after|inainte|dupa|avant|apres)\b")
# Any of these can say when: "after lunch", "on Christmas", "cand ajung acasa". Then the model's time is left alone
_MAYBE_TIME = re.compile(
    r"\b(?:at|on|after|before|by|until|till|when|once|during|while|this|next|every|as soon as|pe|dupa|inainte|cand|pana"
    r"|asta|viitoare?|apres|avant|quand|pendant|ce|cet|cette|au|des que|prochaine?|christmas|easter|new year\w*|birthday"
    r"|craciun\w*|paste|revelion\w*|noel|paques|summer|winter|spring|autumn|vara|iarna|primavara|toamna|ete|hiver|printemps|automne"
    r"|la (?:cina|masa|culcare|noapte|apus|rasarit|plecare|intoarcere|trezire|sfarsit\w*|inceput\w*|micul dejun)"
    r"|jan\w*|feb\w*|march|april|may|june|july|august|sept\w*|oct\w*|nov\w*|dec\w*|ian\w*|martie|aprilie|mai|iunie|iulie"
    r"|fevrier|mars|avril|juin|juillet|aout)\b")
_ANY_TIME = re.compile(rf"\d|\b(?:{_NUMBER}|{_UNIT}|{_PART_OF_DAY}|noon|midnight|half|quarter|pranz\w*|amiaza|miezul|jumatate|sfert|midi"
                       r"|minuit|demie?|quart|later|soon|mai tarziu|curand|bientot|plus tard|week|month|saptamana|luna|semaine|mois)\b")


_ENGLISH = [(re.compile(rf"\b{pattern}\b"), same) for pattern, same in (      # Whisper usually writes "25", but not always
    (r"(twenty|thirty|forty|fifty)(?: (one|two|three|four|five|six|seven|eight|nine))?",
     lambda m: str({"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}[m[1]] + (_NUMBERS[m[2]] if m[2] else 0))),
    (r"half (?:an |a )?hour", "30 minutes"), (r"(?:a )?quarter of an hour", "15 minutes"),
    (rf"({_NUMBER}) and a half hours", r"\1 hours 30 minutes"), (r"(hours?) and a half", r"\1 30 minutes"),
    (r"(hours?) and a quarter", r"\1 15 minutes"))]


def length_said(text):
    """The minutes in "in twenty five minutes" or "peste o oră și jumătate". None if you didn't say it, or if in doubt."""
    said = language.plain(text)
    for pattern, same in _ENGLISH:
        said = pattern.sub(same, said)
    said = _with_numbers(said)
    found = list(_IN_LENGTH.finditer(said))
    if len(found) != 1 or _TIME.search(said) or _DAYS.search(said) or _OTHER_TIME.search(said):
        return None
    if re.search(r"\b(that|which|when|ca|care|cand|que|qui|quand)\b", said[:found[0].start()]):
        return None                              # "remind me that it starts in 40 minutes"
    if re.match(r" (?:and|si|et|jumate|\d)", said[found[0].end():]):       # "... and three quarters"
        return None
    n1, u1, n2, u2 = found[0].group("n1", "u1", "n2", "u2")
    return _minutes(n1, u1) + (_minutes(n2, u2) if n2 else 0)


def some_day(text):
    """Is there any day in what you said, like "tomorrow"?"""
    return bool(_DAYS.search(language.plain(text)))


def no_time_said(text):
    """Did you say nothing at all about when? False if in doubt."""
    said = _with_numbers(language.plain(text))
    return not (_ANY_TIME.search(said) or _DAYS.search(said) or _NOT_THAT_DAY.search(said) or _OTHER_TIME.search(said)
                or _MAYBE_TIME.search(said))


def _in_minutes(said):
    """"The timer of 1 hour 30 minutes" -> "the timer of 90 minutes"."""
    return _HOUR_AND.sub(lambda m: f"{_minutes(m[1], m[2]) + int(m[3])} minutes", said)


def _set_timer(said):
    """ "Set a timer for 1 hour and 30 minutes". Reminders go to the model."""
    if _AT_A_TIME.fullmatch(said):
        return None
    for pattern in _SET:
        found = pattern.fullmatch(said)
        if found:
            minutes = _minutes(found["n1"], found["u1"])
            if found["n2"]:
                if _minutes("1", found["u1"]) <= _minutes("1", found["u2"]):
                    return None              # "5 minutes and 10 minutes" are two timers
                minutes += _minutes(found["n2"], found["u2"])
            return {"action": "set_timer", "minutes": minutes}
    return None


def _which(found):
    """Which timers or reminders are meant, or None if that isn't clear."""
    kind = found.get("kind")
    data = {}
    if kind and re.fullmatch(_TIMER, kind):
        data["kind"] = "timer"
    elif kind and re.fullmatch(_REMINDER, kind):
        data["kind"] = "reminder"
    number, unit = found.get("n1") or found.get("n2"), found.get("u1") or found.get("u2")
    if number:
        if data.get("kind") == "reminder":
            return None
        data["minutes"] = _minutes(number, unit)
    if found.get("text"):
        data["text"] = found["text"]
        # "...about pills and set a new one" is more than one command: only accept words we know
        if data.get("kind") == "timer" or not actions.find_alarms(data):
            return None
    return data


def _alarms(said):
    found = _CANCEL.fullmatch(said)
    if found:
        found = found.groupdict()
        data = _which(found)
        if data is None:
            return None
        if found["all"] or (_PLURAL.fullmatch(found["kind"]) and len(data) <= 1):
            data["all"] = True
        return {"action": "cancel_alarm", **data}
    found = _LIST.fullmatch(said)
    if found:
        kind = next(v for k, v in found.groupdict().items() if k.startswith("kind") and v)
        return {"action": "list_alarms", **_which({"kind": kind})}
    for pattern in _LEFT:
        found = pattern.fullmatch(said)
        if found:
            data = _which(found.groupdict())
            return None if data is None else {"action": "list_alarms", **data}
    return None


def _open(said):
    """Only for a name we know exactly. The model gets the rest ("open the sniper game")."""
    found = _OPEN.fullmatch(said)
    if not found:
        return None
    app = found["app"]
    for game, app_id in actions.GAMES.items():
        if app_id and game.replace("_", "") == app.replace(" ", ""):
            return {"action": f"open_game_{game}"}
    if app in _BROWSER:
        return {"action": "open_browser"}
    if app in _OWN_ACTION:
        return {"action": _OWN_ACTION[app]}
    app = actions._APP_NICKNAMES.get(app, app)
    names = [real for name, (real, _) in list(actions._installed_apps.items()) if language.plain(name) == app]
    return {"action": "open_app", "app": names[0]} if len(names) == 1 else None


_PAUSE = re.compile(r"\b(pause|pauza|stop|opr[ie]\w*|arret\w*|coupe[rz]?|stoppe[rz]?)\b")
_NOT_PAUSE = re.compile(r"\b(play|unpause|resume|continu\w*|start|(re)?porn\w*|reia\w*|relance\w*|repren\w*|lecture"
                        r"|rallume\w*|don t|never|not|nu|pas)\b")


def wants_pause(text):
    """Did you ask to stop the music, not to start it? play_pause is both, because it is one key."""
    said = language.plain(text)
    return bool(_PAUSE.search(said)) and not _NOT_PAUSE.search(said)


def match(text):
    """The command as data, like {"action": "open_app", "app": "Discord"}, or None: ask the model."""
    mode = gaming.command(text)
    if mode:
        data = {"action": f"gaming_mode_{mode}"}
        _, start, stop = gaming.games_said(text)
        if start and mode == "off":              # gaming_mode_on finds the game to start by itself
            data["start"] = start[0]
        if stop:
            data["stop"] = stop[0]
        return data
    mode = coding.command(text)
    if mode:
        return {"action": f"coding_mode_{mode}"}
    said = _plain(text)
    short = _A_BIT.sub("", said).strip()
    for action, pattern in _SIMPLE:
        if pattern.fullmatch(short):
            return {"action": action}
    timed = _with_numbers(said)
    return _set_timer(timed) or _alarms(said) or _alarms(_in_minutes(timed)) or _open(said)
