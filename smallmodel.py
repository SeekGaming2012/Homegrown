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

_OPEN = re.compile(r"\b(open\w*|start\w*|launch\w*|run|need|want|bring|get|fire|pull|use|show|let s|go|like|deschi\w*|deschid\w*|porn\w*"
                   r"|lans\w*|vreau|nevoie|trebui\w*|arata\w*|intra|baga|ouvr\w*|lance\w*|demarr\w*|besoin|faut|faudrait|veux"
                   r"|voudrais|aimerais|mets|montre)\b")
_CLOSE = re.compile(r"\b(close|quit|exit|kill|shut|inchid\w*|opreste|ferme\w*|quitte\w*)\b")
_NOTE = re.compile(r"\b(not(e|es|ed|ez|eaza|eaz|ita|ite|itele|itei|er|ons)|writ\w+|remember|forget|jot|lists?|memo|save|add|put|scri\w+"
                   r"|tine|retine|lista|adaug\w*|pune|uit|ecri\w+|retiens|ajoute\w*|liste|souviens|oublie\w*|mets)\b")
_PLAY = re.compile(r"\b(play|playing|game|juca|jucam|juc|joc|jocul|joaca|joue|jouer|jouons|jeu|partie)\b")
_QUESTION = re.compile(r"^(what|who|how|why|c est quoi|qu est ce|qui|comment|pourquoi|ce|cine|cum|de ce)\b")
_DATE = re.compile(r"\b(day|date|month|year|week|zi|ziua|data|luna|anul|saptamana|jour|mois|annee|semaine)\b")
_PLACE = re.compile(r"\b(?:time|late) .*\bin (?!(?:a|an|the|my) )\w|\b(?:ora|ceasul) .*\b(?:in|la) \w|\bheure .*\b(?:a|au|en) \w")


def reminder(lang):
    """Comes right before each question: otherwise it answers English in Romanian."""
    return f'The next message is in {language.name(lang)}, so write "reply" in {language.name(lang)}.'


def fill_in(action, data, text, now):
    """Add what the small model often leaves out, and remove a time that it made up. now: like "14:05"."""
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
        if minutes or data.get("at") == now or commands.no_time_said(text):      # made up: then Nova asks when
            data.pop("at", None)
            data.pop("date", None)
        if commands.no_time_said(text):
            data.pop("minutes", None)


def wrong(action, data, text, again=False):
    """Why this action can't be what you want, for the model, or None. again: it chose it a second time. Then
    "Discord, please" can be right after all, but a question still isn't a command."""
    said = language.plain(text)
    if again and action == "open_app" and not (_QUESTION.search(said) or _CLOSE.search(said)):
        return None
    if str(action).startswith("open_game_") and len(said.split()) > 3 and not (_PLAY.search(said) or _OPEN.search(said)):
        return "the user only talks about a game and didn't ask you to start it. Answer what they said"
    if action == "open_app":
        if _CLOSE.search(said) and not _OPEN.search(said):
            return "the user wants something closed, not opened, and you can't close apps. Say so"
        if not (data.get("app") or data.get("query")) or not _OPEN.search(said):
            return "the user only talks about an app and didn't ask you to open it. Answer what they said"
    if action == "add_note" and not _NOTE.search(said):
        return "the user didn't ask you to write anything down. Answer what they said"
    if action == "tell_time" and (_DATE.search(said) or _PLACE.search(said)):
        return ("tell_time only says what time it is here. The day, date and time are at the start of the user's message: "
                "answer the question from that")
    return None
