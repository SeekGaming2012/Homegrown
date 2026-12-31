"""Extra help for the small AI model of gaming mode (config.GAMING_MODEL). The big model doesn't need it.

The small model often answers in the wrong language, opens an app that you only talk about, or writes down a note
that you didn't ask for. So it gets examples, and wrong() spots answers that can't be right: then brain.py asks again.
"""
import re

import commands
import language
import personality

# Part of the instructions while gaming mode is on, so it is read only once
HELP = """
Examples of what the user says, and your whole answer:
"Put on some Coldplay" {"action": "play_song", "query": "Coldplay"}
"Not this song, another one" {"action": "next_song"}
"This is too quiet" {"action": "volume_up"}
"E cam încet muzica" {"action": "volume_up"}
"Mai încet, e târziu" {"action": "volume_down"}
"Pune altă piesă" {"action": "next_song"}
"Remets la chanson d'avant" {"action": "previous_song"}
"Volume to 70 percent" {"action": "none", "reply": "I can only turn the volume up or down."}
"Remind me in <a time> to call Ana" {"action": "set_reminder", "minutes": <that time in minutes>, "text": "call Ana"}
"Speak like a pirate" {"action": "change_personality", "query": "Pirate"}
"Get me another voice" {"action": "change_voice"}
"What is Chrome?" {"action": "none", "reply": "Chrome is a web browser made by Google."}
"My Steam is so slow" {"action": "none", "reply": "That's annoying. Restarting Steam often helps."}
"Yesterday I went to a concert" {"action": "none", "reply": "Nice! How was it?"}
"What's the date today?" {"action": "none", "reply": "<the day and date from the start of the message>"}
"What time is it in New York?" {"action": "none", "reply": "<the time there, worked out from the user's time>"}
"Close Chrome" {"action": "none", "reply": "I can't close apps."}
"Restart the PC" {"action": "none", "reply": "I can't do that."}
Use add_note only if the user asks to write something down."""

_OPEN = re.compile(r"\b(open(?!ed)\w*|start(?!ed)\w*|launch(?!ed)\w*|run|need|want|bring|get|fire|pull|use|show|let s|go|like|play(?= \w)|deschid\w*|porn\w*|hai\w*"
                   r"|lans\w*|vreau|nevoie|trebui\w*|arata\w*|intra|intram|baga|ouvr\w*|lance\w*|demarr\w*|besoin|faut|faudrait|veux"
                   r"|voudrais|aimerais|mets|montre)\b")
_CANT = re.compile(r"\b(close|quit|exit|kill|shut|restart|reboot|inchid\w*|opreste|reporn\w*|ferme\w*|quitte\w*|redemarr\w*|eteins"
                   r"|send|post|call|order|comanda|commande|trimite\w*|suna\w*|telefon|envoie\w*|appelle\w*)\b|^(text|message) ")
# "I opened Steam" and "am deschis Steam" are no commands
_PAST = re.compile(r"\b(?:i|we|he|she|they|it|am|ai|a|au|l am|j ai|tu as|il a|elle a|on a) (?:just |deja |tot |bien )?"
                   r"(?:opened|closed|started|launched|played|deschis|inchis|pornit|lansat|jucat|ouvert|ferme|lance|demarre|joue)\b")
_NOTE = re.compile(r"\b(not(e|es|ed|ez|eaza|eaz|ita|ite|itele|itei|er|ons)|writ\w+|remember|forget|jot|lists?|memo|save|add|put|scri\w+"
                   r"|mind|record|tine|retine|lista|adaug\w*|pune|uit\w*|tete|ecri\w+|retiens|ajoute\w*|liste|souviens|oublie\w*|mets)\b")
_PLAY = re.compile(r"\b(play|playing|game|juca|jucam|juc|joc|jocul|joaca|joue|jouer|jouons|jeu|partie)\b")
_QUESTION = re.compile(r"^(what(?! about)|who|how(?! about)|why|c est quoi|qu est ce|qui|comment|pourquoi|ce(?! zici)|cine|cum|de ce)\b")
_MUSIC = r"(song|track|tune|music|piesa|piese|melodi\w*|cantec\w*|muzic\w*|chanson|morceau|musique)"
# What you may want when the model only talks: (your words, its action, what that does)
_MISSED = [(re.compile(pattern), action, meaning) for pattern, action, meaning in (
    (r"\b(remind me|don t let me forget|amint\w+|aminte|sa nu uit|rappelle moi|fais moi penser)\b", "set_reminder", "a reminder"),
    (r"\b(too loud|drown\w* out|prea tare|acopera|mai incet|trop fort|moins fort|couvre)\b", "volume_down", "the sound softer"),
    (r"\b(too quiet|so quiet|(can t|cannot|can barely|barely|hardly) hear|abia (se )?aud\w*|nu (se |prea |se prea )?aud\w*"
     r"|(entends|entend) (a peine|rien|pas|presque)|pas assez fort)\b", "volume_up", "the sound louder"),
    (rf"\b(previous|before|last|dinainte|anterioara|inapoi|adineauri|precedente?|d avant)\b.*\b{_MUSIC}\b"
     rf"|\b{_MUSIC}\b.*\b(again|dinainte|inapoi|anterioara|adineauri|precedente?|d avant)\b", "previous_song", "the song before this one"),
    (rf"\b(another|sick of|tired of|bored|hate|alta|plictis\w*|satur\w*|autre|marre|trop entendue?)\b.*\b{_MUSIC}\b"
     rf"|\b{_MUSIC}\b.*\b(another|awful|boring|sucks|alta|plictis\w*|nulle?|change)\b|\btrop entendue?\b", "next_song", "another song"))]
_DATE = re.compile(r"\b(day|date|month|year|week|zi|ziua|data|luna|anul|saptamana|jour|mois|annee|semaine)\b")
_PLACE = re.compile(r"\b(?:time|late) .*\bin (?!(?:a|an|the|my) )\w|\b(?:ora|ceasul) .*\b(?:in|la) \w|\bheure .*\b(?:a|au|en) \w")


def reminder(lang):
    """Comes right before each question: otherwise it answers English in Romanian."""
    return f'The next message is in {language.name(lang)}, so write "reply" in {language.name(lang)}.'


def fill_in(action, data, text, now):
    """Add what the small model often leaves out, and remove a time that it made up. now: a datetime."""
    said = language.plain(text)
    if action == "change_personality" and not data.get("query"):
        data["query"] = personality.asked_for(text)
    if action in ("cancel_alarm", "list_alarms") and not data.get("kind"):
        timer = re.search(r"\b(timer|cronometru|temporizator|minut(eur|erie|or))", said)
        reminder_ = re.search(r"\b(remind|reminder|memento|aminti|reamint|rappel)", said)
        if bool(timer) != bool(reminder_):
            data["kind"] = "timer" if timer else "reminder"
    if action == "set_reminder":
        minutes = commands.length_said(text)     # it made 150 minutes of "in twenty five minutes"
        if minutes:
            data["minutes"] = minutes
        # "At this very minute" is made up too, but "this time tomorrow" isn't
        this_minute = (data.get("at") == f"{now:%H:%M}" and data.get("date") in (None, "", f"{now:%Y-%m-%d}")
                       and not commands.some_day(text))
        if minutes or this_minute or commands.no_time_said(text):                # then Nova asks when
            data.pop("at", None)
            data.pop("date", None)
        if commands.no_time_said(text):
            data.pop("minutes", None)


def is_reminder(action, text):
    """Did it write a note for "don't let me forget to call"?"""
    said = language.plain(text)
    return bool(action == "add_note" and _MISSED[0][0].search(said)
                and not re.search(r"\b(notes?|writ\w+|lists?|notez|noteaza|notita|scrie|lista|ecri\w+|liste)\b", said))


def missed(text):
    """What you probably want done, for the model, when it only wants to talk. Or None. It still decides itself."""
    said = language.plain(text)
    for pattern, action, meaning in _MISSED:
        if pattern.search(said):
            return (f'the user may want {meaning}. If so, answer with the action "{action}". '
                    'If the user only tells you something, use "none"')
    return None


_TALK = ', with "none" and a "reply"'


def wrong(action, data, text, again=False):
    """Why this action can't be what you want, for the model, or None. again: it chose it a second time. Then
    "Discord, please" can be right after all, but a question still isn't a command."""
    said = _PAST.sub(" ", language.plain(text))
    # Twice the same: that is probably right. (brain.py makes a reminder of a note for "don't let me forget")
    if again and (action == "add_note" or str(action).startswith("open_game_")) and not (
            _PAST.search(language.plain(text)) or _QUESTION.search(said) or action == "add_note" and _CANT.search(said)):
        return None
    app = language.plain(str(data.get("app") or data.get("query") or ""))
    if action == "open_app" and _CANT.search(said.replace(app, " ") if app else said) and not _OPEN.search(said):
        return "you can't close, restart, send or call anything. If the user wants that, say so" + _TALK
    if again and action == "open_app" and not _QUESTION.search(said):
        return None
    if str(action).startswith("open_game_") and len(language.plain(text).split()) > 3 and not (_PLAY.search(said) or _OPEN.search(said)):
        return "the user only talks about a game and didn't ask you to start it. Answer what they said" + _TALK
    if action in ("open_app", "open_steam") and not _OPEN.search(said) or action == "open_app" and not (
            data.get("app") or data.get("query")):
        return "the user only talks about an app and didn't ask you to open it. Answer what they said" + _TALK
    if is_reminder(action, text) or action == "add_note" and not _NOTE.search(said):
        return missed(text) or "the user didn't ask you to write anything down. Answer what they said" + _TALK
    if action == "tell_time" and re.search(r"\b(timer|cronometru\w*|temporizator\w*|minuteur|minuterie)\b", said):
        return 'the user asks about a timer. Use the action "list_alarms"'
    if action == "tell_time" and (_DATE.search(said) or _PLACE.search(said)):
        return ("tell_time only says what time it is here. The day, date and time are at the start of the user's message: "
                "answer the question from that" + _TALK)
    return None
