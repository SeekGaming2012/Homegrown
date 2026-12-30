"""Instant commands: clear, simple sentences that run without the AI model.

match() returns the same kind of data as the model's JSON answer, or None. The WHOLE sentence has
to fit: anything extra ("what time is it in Tokyo") goes to the model, which understands it better.
All patterns are written without accents and punctuation, because language.plain() removes them.
"""
import re

import actions
import coding
import gaming
import language

# Polite words around a command don't change it
_BEFORE = re.compile(r"(hey nova|nova|hey|ok|okay|please|now|can you|could you|would you|te rog"
                     r"|s il te plait|est ce que tu peux|tu peux|peux tu) ")
_AFTER = re.compile(r" (please|right now|now|for me|nova|thanks|thank you|te rog|acum|multumesc"
                    r"|s il te plait|maintenant|merci)")
_A_BIT = re.compile(r"\b(a (little )?bit|a little|un pic|putin|un peu) ?")

_SONG = r"(music|song|track|video|muzica|melodia|piesa|musique|chanson)"
_THE = r"(the |my |this |that |la |ma |cette )?"
_SOUND = r"(the )?(volume|sound|music|audio)"
_SUNET = r"(volumul|sonorul|sunetul|muzica)"
_SON = r"(le son|le volume|la musique)"

_SIMPLE = [(action, re.compile("|".join(patterns))) for action, patterns in {
    "play_pause": [
        r"play|pause|resume|unpause|pauza|(pune|da) (pe )?(pauza|play)|(mets|met) (en |sur )?pause|lecture",
        rf"(pause|unpause|resume|stop) {_THE}{_SONG}|pause (it|spotify)",
        rf"pune {_SONG} pe pauza|opreste {_SONG}",
        rf"(mets|met) {_THE}{_SONG} (en|sur) pause|(arrete|coupe) {_THE}{_SONG}"],
    "resume_spotify": [
        r"(play|continue|start|resume) (my |the )?music",
        r"(porneste|pune|continua|reia) muzica( mea)?|da drumul la muzica",
        r"(mets|lance|relance|continue|reprends|joue) (la |ma |de la )?musique"],
    "next_song": [
        r"next|(play |go to |skip to )?(the )?next (song|track)|skip|skip (it|(this |the )?(song|track))",
        r"(pune |treci la |da )?(urmatoarea( melodie| piesa)?|(melodia|piesa) urmatoare)|sari (peste )?(melodia|piesa)( asta)?",
        r"suivante?|((mets|joue|passe a) )?(la )?((chanson|musique|piste) )?suivante|(le )?morceau suivant"
        r"|passe (la|cette) chanson"],
    "previous_song": [
        r"previous|(play |go back to |go to )?(the )?previous (song|track)|go back (a|one) (song|track)",
        r"(pune |treci la )?(melodia|piesa) (precedenta|anterioara|de dinainte)|precedenta|anterioara",
        r"precedente?|((mets|joue|reviens a|passe a) )?(la )?((chanson|musique|piste) )?precedente"
        r"|(le )?morceau precedent"],
    "volume_up": [
        rf"volume up|louder|(make|turn) it (louder|up)|turn {_SOUND} up|turn up {_SOUND}|(increase|raise) {_SOUND}",
        rf"((da|pune|fa) (l |o )?)?({_SUNET} )?mai tare|(mareste|creste|ridica) {_SUNET}",
        rf"plus fort|(mets|met) {_SON} plus fort|(monte|augmente) {_SON}"],
    "volume_down": [
        rf"volume down|quieter|(make it|turn it) (quieter|down)|turn {_SOUND} down|turn down {_SOUND}"
        rf"|(lower|decrease|reduce) {_SOUND}",
        rf"((da|pune|fa) (l |o )?)?({_SUNET} )?mai incet|(micsoreaza|scade|redu|coboara) {_SUNET}",
        rf"moins fort|(mets|met) {_SON} moins fort|(baisse|diminue|reduis) {_SON}"],
    "mute": [
        r"(mute|unmute)( it| the (sound|volume|audio|music|pc|computer))?|turn (off|on) the sound"
        r"|turn the sound (off|on)",
        r"fara sunet|(pune )?pe mut|(opreste|taie|porneste) (sunetul|sonorul)",
        r"muet|(mets |met )?en sourdine|(coupe|remets) le son"],
    "tell_time": [
        r"what time is it|what( s| is) the time( today)?|(do you know|tell me) what time it is|tell me the time",
        r"(spune mi )?(cat (e|este) (ceasul|ora)|ce ora (e|este))|spune mi ora",
        r"quelle heure (est il|il est)|il est quelle heure|(dis|donne) moi l heure|dis moi quelle heure il est"],
}.items()]

_OPEN = re.compile(r"(open up|open|launch|start|run|deschide mi|deschide|porneste|lanseaza|ouvre moi|ouvre"
                   r"|ouvrir|lance|lancer|demarre) (the app |the |aplicatia |l application |l app |le |la )?"
                   r"(?P<app>.+?)( app| application| ul)?")
_BROWSER = {"browser", "my browser", "browserul", "navigateur"}
_OWN_ACTION = {"steam": "open_steam", "spotify": "open_spotify"}

# ---- Timers and reminders ----
_TIMER = r"timer(s|ul|e|ele)?|cronometr(u|ul|e|ele)|minuteurs?|chronometres?"
_REMINDER = r"reminder(s|ul|e|ele)?|memento(ul|uri|urile)?|rappels?"
_BOTH = (r"timers? (and|or) (my )?reminders?|cronometre(le)? (si|sau) memento(uri|urile)"
         r"|minuteurs? (et|ou) (mes |les )?rappels?|alarm(s|a|e|ele|es)?")
_KIND = rf"(?P<kind>{_BOTH}|{_TIMER}|{_REMINDER})"
_PLURAL = re.compile(r".*s|.*(ele|urile|mementouri|cronometre|timere|remindere)")

_NUMBERS = {w: n for n, words in {
    1: "a an one un o une", 2: "two doua deux", 3: "three trei trois", 4: "four patru quatre",
    5: "five cinci cinq", 6: "six sase", 7: "seven sapte sept", 8: "eight opt huit", 9: "nine noua neuf",
    10: "ten zece dix", 15: "fifteen quinze", 20: "twenty vingt", 30: "thirty trente"}.items()
    for w in words.split()}
_NUMBER = r"\d+|" + "|".join(_NUMBERS)
_UNIT = r"seconds?|secund[ae]|secondes?|minut[ae]?|minutes?|hours?|or[ae]|heures?"
_THIS = (rf"((the|my|that|this|le|la|les|l|mon|ma|mes) )?((?P<n1>{_NUMBER}) (?P<u1>{_UNIT}) )?{_KIND}( meu| mea| mele)?"
         rf"( (of|for|de|pour|pentru) (?P<n2>{_NUMBER}) (de )?(?P<u2>{_UNIT}))?"
         r"( (about|to|for|despre|cu|sa|pentru|de|pour|du|des) (?P<text>.+))?")

_CANCEL = re.compile(r"(cancel|delete|remove|clear|stop|turn off|anuleaza|sterge|opreste|annule|supprime|arrete"
                     rf"|efface) (?P<all>(all|all of|every|toate|tous|toutes) )?{_THIS}")
_LIST = re.compile("|".join(p.replace("KIND", "(" + _KIND.replace("?P<kind>", f"?P<kind{i}>") + ")")
                            for i, p in enumerate([
    r"(what|which)( are)?( the| my)? KIND( do i have| are there| are| is)?( set| running| active| on)?",
    r"(list|show|read|tell)( me)?( all)?( of)?( my| the)? KIND",
    r"(do i have|are there)( any| a)? KIND( set| running| active)?",
    r"how many KIND (do i have|are there)( set| running| active)?",
    r"(ce|cate) KIND (am|mai am|sunt)( setate| pornite| active)?",
    r"(arata|spune|citeste|listeaza)( mi)?( toate)? KIND( mele)?",
    r"(mai )?am (vreun |vreo )?KIND( setat| pornit| activ)?",
    r"quel(le)?s( sont)?( mes| les)? KIND( est ce que)?( j ai| ai je| sont actifs)?",
    r"(liste|montre|lis|donne|dis)( moi)?( tous| toutes)?( mes| les) KIND",
    r"(est ce que )?(j ai|ai je) (un|une|des) KIND"])))
_LEFT = [re.compile(p.replace("THIS", _THIS)) for p in (
    r"how (much time|long|many minutes)( is| are| do i have)?( there)? (left|remaining)( (on|for|in|until) THIS)?",
    r"how (much time|long) (does|do) THIS have( left)?",
    r"(how much longer|how (much time|long)( is it)?) (on|until) THIS",
    r"when (does|will|do) THIS (go off|ring|end|finish)",
    r"cat( timp)?( mai)?( e| este| are| am| dureaza| ramane| a ramas| a mai ramas)?( pana la| la| din| pe| pentru)? THIS",
    r"cat timp (mai am|a ramas|a mai ramas)",
    r"combien de temps( il)?( me)?( reste)?( t il)?( encore)?( a| au| sur| pour| avant| dans)? THIS",
    r"combien de temps( il)?( me)? reste( t il)?|il( me)? reste combien de temps( (a|au|sur|pour|avant) THIS)?")]


def says_all(text):
    """Did you really say "all" (or "my timers")? Otherwise only one may be cancelled."""
    return any(w in {"all", "every", "everything", "both", "toate", "tot", "amandoua", "tous", "toutes", "tout"}
               or re.fullmatch(_KIND, w) and _PLURAL.fullmatch(w) for w in language.plain(text).split())


def says_all_notes(text):
    """Did you say "all", with nothing after it? "All my notes about milk" are not all of them."""
    return bool(re.search(r"\b(all|every|everything|toate|tot|toutes|tous|tout)( of)?( my| the| mes| les)?"
                          r"( them| notes?| notitele| notele)?( mele)?( please| te rog| s il te plait)?$",
                          language.plain(text)))


# Notes, timers and reminders are only deleted when you say so. The model sometimes picks a delete action for
# "forget it" or "how do I delete a file". Not "deleted" or "sters": those tell what happened.
_DELETE_VERB = (r"cancel|delete|remove|clear|stop|erase|drop|dismiss|anulea?z[ai]|anula|sterge|stergi|opreste|opresti|elimina"
                r"|annuler?|annulez|supprimer?|supprimez|effacer?|effacez|enlever?|enlevez|retirer?|arreter?")
_DELETE = re.compile(rf"\b({_DELETE_VERB}|get rid|turn off|take (it |that |this |them )?(off|out)|scoate( l| o| le)?"
                     r"|(don t|no longer|not) (need|want|remind)|no need|forget( about)? (the|my|that|remind\w*)|renunta"
                     r"|nu (imi |mi |ne )?mai (am nevoie|vreau|trebuie|aminti|aduce)\w*|uita de"
                     r"|(plus|pas) besoin|ne me rappelle|laisse tomber (le|la|mon|ma)|oublie (le|la|mon|ma))\b")
_DONT_DELETE = re.compile(rf"\b(don t|do not|dont|never|not|nu( mi| le| l| o| i| imi)?|ne( me| le| la| les)?|n)( \w+)?"
                          rf" ({_DELETE_VERB})\b")
_ABOUT_DELETING = re.compile(r"(how|should|why|did|does|when|what|who|cum|de ce|ai|ar trebui|comment|pourquoi|as tu"
                             r"|dois je|est ce que je|qui|cine|cand|quand)\b")
_SAVED_THING = re.compile(rf"\b(notes?|notita|notitele|notite|notitei|nota|notele|remind\w*|aminti\w*|amintesti|aminte"
                          rf"|rappel\w*|{_KIND.replace('?P<kind>', '')})\b")


def delete_wish(text):
    """What you want with a note, timer or reminder: "yes" (delete it), "no" (don't), or "ask" if it isn't clear."""
    said = language.plain(re.sub(r"^\W*(no|nu|non)\s*[,.!]", "", text.lower()))      # "No, delete the note"
    if _DONT_DELETE.search(said):
        return "no"
    while _BEFORE.match(said):
        said = said[_BEFORE.match(said).end():]
    clear = _DELETE.search(said) and _SAVED_THING.search(said) and not _ABOUT_DELETING.match(said)
    return "yes" if clear else "ask"


_NOT_A_NAME = set("""please that this them last first from about with note list one only just want need could would
                  anymore more longer done ready already okay thanks asta aceasta acea ultima ultimul prima despre din
                  mele acum pentru multumesc deja gata cette derniere dernier premiere avec dans pour plait merci
                  maintenant peux""".split())


def names(text, thing):
    """False if you named another note, timer or reminder than thing: the model may have taken the wrong one.
    thing: the text of a note or reminder, or the minutes of a timer."""
    said = language.plain(text)
    if not isinstance(thing, str):
        lengths = [_minutes(n, unit) for n, unit in re.findall(rf"\b({_NUMBER}) (?:de )?({_UNIT})\b", said)]
        return not lengths or thing in lengths or abs(sum(lengths) - thing) < 0.01
    rest = _SAVED_THING.sub(" ", _DELETE.sub(" ", said)).split()
    rest = {w[:4] for w in rest if len(w) > 3 and w not in _NOT_A_NAME}       # [:4]: "laptele" is "lapte"
    return not rest or bool(rest & {w[:4] for w in language.plain(thing).split()})


def _minutes(number, unit):
    n = int(number) if number.isdigit() else _NUMBERS[number]
    return n / 60 if unit.startswith("sec") else n * 60 if unit[0] in "ho" else n


_LENGTH = (rf"(?P<n1>{_NUMBER}) (de )?(?P<u1>{_UNIT})"
           rf"( (and |si |et )?(?P<n2>{_NUMBER}) (de )?(?P<u2>{_UNIT}))?")
_SET = [re.compile(p.replace("LENGTH", _LENGTH)) for p in (
    r"((set|start|make|create|put)( me)? )?((a|the|another) )?(new )?timer (for |of |to )?LENGTH",
    r"(set|start|make|create|put)( me)? ((a|the|another) )?(new )?LENGTH timer",
    r"((pune|seteaza|porneste|fa)( mi)? )?(un )?(cronometru|cronometrul|timer) (nou )?(de |pentru |la |pe )?LENGTH",
    r"((mets|met|regle|lance|demarre|programme)( moi)? )?((un|le) )?(nouveau )?(minuteur|chronometre|timer) "
    r"(de |pour |sur |a )?LENGTH")]


def _set_timer(said):
    """ "Set a timer for 1 hour and 30 minutes". Reminders go to the model."""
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


def match(text):
    """The command as data, like {"action": "open_app", "app": "Discord"}, or None: ask the model."""
    mode = gaming.command(text)
    if mode:
        return {"action": f"gaming_mode_{mode}"}
    mode = coding.command(text)
    if mode:
        return {"action": f"coding_mode_{mode}"}
    said = language.plain(text)
    while _BEFORE.match(said):
        said = said[_BEFORE.match(said).end():]
    while (end := re.search(_AFTER.pattern + "$", said)):
        said = said[:end.start()]
    short = _A_BIT.sub("", said).strip()
    for action, pattern in _SIMPLE:
        if pattern.fullmatch(short):
            return {"action": action}
    return _set_timer(said) or _alarms(said) or _open(said)
