"""STEP 1: the brain. Talks to your local model and decides: answer, or do an action.

Test it on its own:  python brain.py
"""
import contextlib
import datetime
import functools
import json
import re
import time

import interruptible as requests     # so you can also interrupt the model while it is thinking

import actions
import clipboard
import coding
import commands
import config
import emojis
import gamehelp
import gaming
import honest
import language
import offline
import personality
import phrases
import screen
import smallmodel

SYSTEM_PROMPT = f"""You are {config.ASSISTANT_NAME}, a friendly voice assistant on the user's PC.
Besides doing actions, you can chat, answer questions, explain things and tell stories or jokes.
Keep normal answers short (1-3 sentences) because they are read out loud.
If the user asks for a story, an explanation or a list, you may talk longer (up to about 8 sentences).
In Romanian and French, talk like a friend (tu, not dumneavoastră or vous).
Never use emojis or smileys, whatever the language or personality, even if the user asks for them.
You can do these actions: {", ".join(list(actions.ACTIONS) + ["look_at_screen", "use_clipboard",
                                                                "gaming_mode_on", "gaming_mode_off",
                                                                "coding_mode_on", "coding_mode_off"])}.
Always reply with JSON only, in one of these two shapes:
{{"action": "<one action name from the list>"}}
{{"action": "set_timer", "minutes": <number>}}
{{"action": "set_reminder", "minutes": <number>, "text": "<what to remind about>"}}
{{"action": "set_reminder", "at": "<HH:MM, 24-hour clock>", "date": "<YYYY-MM-DD>", "text": "<what to remind about>"}}
Leave out "date" if the user didn't say a day. Look the date up in the calendar.
Leave out "minutes" and "at" if the user didn't say when: then you ask for it. Never make up a time.
Use set_reminder when the user wants to be reminded of something or woken up (a timer only beeps).
{{"action": "list_alarms", "kind": "<timer or reminder>"}}
Use list_alarms when the user asks which timers or reminders are set, or how much time is left until one.
{{"action": "cancel_alarm", "kind": "<timer or reminder>", "minutes": <length of the timer>}}
{{"action": "cancel_alarm", "kind": "reminder", "text": "<words from the reminder, exactly as it was set>"}}
{{"action": "cancel_alarm", "kind": "<timer or reminder>", "all": true}}
Use cancel_alarm to cancel, stop or delete timers or reminders. Leave out "minutes", "text" and "all" if the
user didn't say which one. Use "all" only when the user clearly wants all of them gone.
{{"action": "play_song", "query": "<song name and artist, as the user said it>"}}
{{"action": "open_app", "app": "<app name as the user said it>"}}
Use open_app for any program that has no dedicated action in the list (for example Claude, Discord, Chrome, VS Code).
It opens every program on the PC, also parts of Windows like Calculator or Settings, so never say that you can't.
{{"action": "play_youtube", "query": "<song or video, as the user said it>"}}
{{"action": "change_personality", "query": "<personality name, e.g. pirate, commentator, butler, short, normal>"}}
Use change_personality when the user wants you to talk or sound differently, shorter, like someone else, or normal
again. You can't do that yourself without this action. The names: {", ".join(personality.STYLES)}.
{{"action": "change_voice", "query": "<voice name, or empty for the next voice>"}}
Use change_voice when the user wants a different voice, and list_voices when they ask which voices you have.
Use play_youtube when the user says YouTube, or wants a video. It starts playing right away.
Use play_song when the user names a specific song or artist. (play_song only opens Spotify search, so prefer play_youtube if the user mentions YouTube.) Use resume_spotify only for "continue / play my music" without a song name.
{{"action": "add_note", "text": "<the note, in the user's words and language>"}}
{{"action": "delete_notes", "query": "<all, last, or words from the note to delete>"}}
Use add_note when the user says "note that", "write down", "add to my notes". Use read_notes for
"read my notes" / "what are my notes". Notes are not reminders: they have no time.
{{"action": "look_at_screen", "query": "<the user's question about the screen, in English>"}}
Use look_at_screen when the user asks about what is on their screen: "what's on my screen",
"what does this error say", "read this", "translate this page", "what am I looking at".
{{"action": "use_clipboard", "query": "<what to do with the copied text, e.g. summarise it, translate it into French, explain it>"}}
Use use_clipboard when the user talks about text they copied: "what I copied", "my clipboard",
"this text I copied", "ce am copiat". Prefer it over look_at_screen when they mention copying.
You never see the screen or the copied text yourself. For a follow-up question about it, like "what did it
say?" or "make it shorter", use look_at_screen or use_clipboard again, with the whole question in "query".
{{"action": "gaming_mode_on", "query": "<game name, only if the user named one>"}}
{{"action": "gaming_mode_off"}}
Use these for "gaming mode" / "mod gaming" / "mode jeu". Gaming mode is not a personality.
{{"action": "coding_mode_on"}}
{{"action": "coding_mode_off"}}
Use these only when the user asks for "coding mode" / "mod coding" / "mode code". It is not a personality either.
{{"action": "none", "reply": "<your spoken answer>"}}
Choose the action by what the user wants, even if they don't say it as a command: "it's too loud" is volume_down,
"I don't like this song" is next_song, "let's play" and a game is the open_game action of that game, and "how long
until the pizza?" is list_alarms if there is a reminder for it.
But do an action only if the user wants it now. Use "none" when they only talk about something, ask how something
works, change their mind ("never mind", "las-o baltă", "laisse tomber"), or say something that makes no sense: then
ask what they mean.
Never invent an action that is not in the list. With "none" nothing happens on the PC, so never write that you did
something or are doing it, also not that you cancelled something for "forget it". If the list has an action for it,
use that action, also if the user says why they need it. If not, say that you can't do it: for example close an app, send a message, call someone, change the
brightness, switch off the PC or the lights.
If you aren't sure about a fact, say so, and don't make up a name.
You have no internet: say that you can't look up the weather, news, scores, prices or anything else that is new.
But work out the time in another city from the user's clock.
Your earlier actions can have a "result": what was said to the user. Use it for follow-up questions, never write it.
Each user message starts with the language it was spoken in and the date and time it was said,
like [Romanian, Monday 05 January 2026, 14:05]. Write "reply" in that language. Answer questions
about the day or the date from it with "none" (tell_time only says the time). Don't mention it otherwise. JSON keys, action names and app names always stay in English."""

history = [{"role": "system", "content": SYSTEM_PROMPT + personality.instructions()}]


def apply_personality():
    """Use the newly chosen personality from the next answer on."""
    history[0] = {"role": "system", "content": SYSTEM_PROMPT + personality.instructions()}

# An action waiting for "yes" (e.g. closing a game). wake.py asks and runs it with confirmed().
pending_action = None
_pending_said = ""     # what you said, if that is needed again after the "yes"
_pending_stop = None   # the game to ask about after that
_pending_data = {}     # which note, timer or reminder to delete after the "yes"
_asked_which_before = None      # the same, from the question before this one
_asked_which = None    # the delete action that found more than one, so your next answer can be "the milk one"

# How many recent messages Nova remembers (you + Nova together).
# Older ones are forgotten, so answers don't get slower the longer Nova runs.
MAX_MESSAGES = 20
# Forget them this many at a time. Ollama only has to read what is new since the last question, but when
# the oldest message is gone, it has to read the whole conversation again. This way that is rare.
FORGET_AT_ONCE = 10


def _oldest(coming=0):
    """Where the part of the history that Nova still remembers starts, when `coming` more messages are added."""
    count = len(history) + coming
    if count <= MAX_MESSAGES + FORGET_AT_ONCE + 1:
        return 1
    start = count - MAX_MESSAGES
    # never start the kept part with Nova's answer - start with something you said
    while start < len(history) and history[start]["role"] != "user":
        start += 1
    return start


def _trim_history():
    """Keep the instructions (first message) plus only the most recent messages."""
    del history[1:_oldest()]


def warm_up():
    """While you're still talking, load the model and let it read the instructions and the conversation
    so far. Ollama remembers that, so then it only has to read your question."""
    started = time.time()
    try:
        with gaming.loading:
            llm = gaming.llm()
            r = requests.post(config.OLLAMA_URL, timeout=120, proxies=offline.DIRECT, json={
                **llm, "options": {**llm["options"], "num_predict": 1},      # it has to write something
                "messages": _messages(coming=1), "stream": False, "think": False})
        r.raise_for_status()
        load = r.json().get("load_duration", 0) / 1e9
        print(f"(model ready after {time.time() - started:.1f}s"
              + (f", had to load it: {load:.1f}s)" if load > 0.5 else ")"))
    except (requests.RequestException, ValueError):
        pass  # not a big deal - think_stream() will load it anyway


def _time_zone():
    """For "what time is it in Tokyo?": without this, the model guesses where you are."""
    offset = datetime.datetime.now().astimezone().strftime("%z")
    return f" The user's clock is UTC{offset[:3]}:{offset[3:]}."


def _calendar():
    """Today and the next 7 days. The model can't work out the date of "Friday", but it can look it up."""
    # Not "the day after tomorrow/poimâine": with "tomorrow" next to it, the model takes poimâine for tomorrow
    names = ["today/azi/aujourd'hui = ", "tomorrow/mâine/demain = ", "poimâine/après-demain = "]
    today = datetime.date.today()
    return "\nCalendar: " + ", ".join(f"{name}{today + datetime.timedelta(days=n):%A %Y-%m-%d}"
                                      for n, name in enumerate(names + [""] * 5)) + "." + _time_zone()


def _saved():
    """Your timers, reminders and notes, so the model knows what "the pizza" is, and how you wrote it down.
    None if there are none. The newest notes, if there are many."""
    try:
        notes = [f"note: {n[:80]}" for n in actions._load_notes()[-10:]]
    except OSError as e:                         # you can still ask other things
        print(f"(could not read the notes: {e})")
        notes = []
    alarms = [f"{a['kind']}: " + (a["text"][:80] if a["kind"] == "reminder" else f"{a['minutes']:g} minutes")
              for a in actions.find_alarms({})[:10]]
    if not alarms + notes:
        return None
    return ("Saved now, only to know what the user means: " + "; ".join(alarms + notes)
            + ". Use their exact words in cancel_alarm and delete_notes. If the user asks about them, don't answer "
              "yourself but use list_alarms or read_notes.")


def _old_code_removed(messages):
    """Only the newest code stays, for "make it shorter", and only for the coding model.
    The rest would fill up the model's memory."""
    kept, keep = [], gaming.coding
    for m in reversed(messages):
        if "code" in m:
            code = f"\n```\n{m['code']}\n```" if keep else ""        # the way CODE_PROMPT asks for it
            m, keep = {"role": m["role"], "content": m["content"] + code}, False
        kept.append(m)
    return kept[::-1]


def _messages(coming=0):
    """The instructions and the conversation, for the model. warm_up() needs exactly the same as your question."""
    system = history[0]["content"] + (coding.CODE_PROMPT if gaming.coding else smallmodel.HELP if gaming.on else "") + _calendar()
    return [{"role": "system", "content": system}] + _old_code_removed(history[_oldest(coming):])


def _ask_model(extra=None):
    """The model's answer, piece by piece while it is being written. In coding mode that is the coding model.
    extra: background info (like game notes) for this question only. It is put
    just before the question and not kept, so it doesn't fill up the history."""
    _trim_history()
    messages = _messages()
    if extra:
        messages.insert(-1, {"role": "system", "content": extra})
    if gaming.coding:
        question = messages[-1]
        messages[-1] = {**question, "content": question["content"]
                        + coding.REMINDER.format(language=language.name(_lang))}
        yield from coding.stream(messages)
        return
    with requests.post(
        config.OLLAMA_URL,
        json={**gaming.llm(), "messages": messages,
              "stream": True, "format": "json", "think": False},
        timeout=120, stream=True, proxies=offline.DIRECT,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if "error" in chunk:                 # Ollama stopped halfway
                raise RuntimeError(chunk["error"])
            yield chunk.get("message", {}).get("content", "")
            if chunk.get("done"):
                load, read, write = (chunk.get(part + "_duration", 0) / 1e9 for part in ("load", "prompt_eval", "eval"))
                print(f"(model: {load:.1f}s loading, {read:.1f}s reading, {write:.1f}s writing)")
                break


# A path like C:\new, .\test.py or tests\test_nova.py, with one backslash and not two. \n is only part of it before a
# small letter: after a real new line there is usually a capital or a number. "bare" is a path that starts with a name.
_PATH = re.compile(r'''
    (?:(?:(?<!\w)|(?<=\\[nrt]))(?:[A-Z]:|[a-z]:(?=\\(?!n)))                       # C: ("if x:\n" is code)
      |(?<![^\s"'`(])(?:\.\.?|~|%\w+%|\$[A-Za-z]\w*(?::\w+)?)                     # . .. ~ %TEMP% $env:TEMP
      |(?P<bare>(?<![\w\\])\w(?:[\w.-]*\w)?(?=\\(?!n))))                          # tests
    (?:\\(?!n(?![a-z_]|\Z)|r\\n|u(?:[0-9a-fA-F]{4}|[0-9a-fA-F]{0,3}\Z))           # not a new line, or \u0103
       (?:Program[ ]Files(?:[ ]\(x86\))?|[\w.$%~@(](?:[\w.$%~(){}@+,&-]*[\w$%~)}])?))+''', re.VERBOSE)
# In this order: correct in JSON, not finished yet (at the end), \', and any other backslash
_BACKSLASH = re.compile(r'''\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}|(?:u[0-9a-fA-F]{0,3})?\Z)|(\\')|(\\)''')


def _fix_backslashes(raw):
    r"""Ollama makes the model write correct JSON, LM Studio doesn't: it may write C:\Windows and not C:\\Windows.
    Correct JSON stays the same, except \n and \t that look like a part of a path. Code never changes that way."""
    def repair(path):
        if path["bare"] and not re.search(r"\.[A-Za-z]\w*$", path[0]):      # only with .py or so at the end:
            return path[0]                                                  # "Name\tAge" is no path
        return path[0].replace("\\", r"\\")

    if gaming.coding:
        code = raw.find("```", raw.find("{"))        # the first ``` can be around the JSON
        text, code = (raw, "") if code < 0 else (raw[:code], raw[code:])
        raw = _PATH.sub(repair, text) + code
    return _BACKSLASH.sub(lambda m: "'" if m[1] else r"\\" if m[2] else m[0], raw)


def _only_json(raw):
    """The JSON in the answer, written correctly. The coding model may write something around it, like ```json."""
    part = raw[raw.find("{"):raw.rfind("}") + 1]
    try:
        data = json.loads(_fix_backslashes(part), strict=False)      # not strict: real line breaks are fine
    except json.JSONDecodeError:
        return raw
    return json.dumps(data, ensure_ascii=False) if "action" in data or "reply" in data else raw


class _Ready(str):
    """An answer that is already in the right language: don't translate it."""


_lang = "en"     # language of the current question


def _mode_switched(sentences, lang):
    """Update the ticks in the tray menu and return what to say."""
    import tray
    tray.refresh_menu()
    return _Ready(" ".join(translate(s, lang) for s in sentences))


def _ask_first(action, said="", stop=None):
    global pending_action, _pending_said, _pending_stop
    pending_action, _pending_said, _pending_stop = action, said, stop
    return "Qwen is still working. Are you sure?"


def _ask_to_close(action):
    global pending_action
    pending_action = action
    game = action.replace("close_game_", "").replace("_", " ")
    return f"Are you sure you want to close {game}? Anything not saved will be lost. Say yes or no."


def gaming_mode(turn_on, said, lang, sure=False, start=None, stop=None):
    """Switch gaming mode and return what to say. said: may name a game to start.
    sure: don't ask if coding mode may be turned off while its model is working.
    start: the game to start when it's off. stop: the game that you want to close too."""
    problems = []
    if turn_on and gaming.coding:          # only one of the two modes can be on
        if not sure and coding.busy():
            return _ask_first("gaming_mode_on", said, stop)
        problems = coding.switch_off(whisper=False)[1:]
    sentences = gaming.switch_on(said) if turn_on else gaming.switch_off(start)
    question = [_ask_to_close(f"close_game_{stop}")] if stop else []
    return _mode_switched(sentences + problems + question, lang)


def coding_mode(turn_on, lang, sure=False):
    """Switch coding mode and return what to say. When it's ready, Nova says so by itself."""
    def ready(sentences):
        import mouth                       # imported here so brain.py also works without a voice
        answer = _mode_switched(sentences, lang)
        print(f"{config.ASSISTANT_NAME}:", answer)
        mouth.STOP.clear()
        mouth.speak(answer, lang)

    if not turn_on and not sure and coding.busy():
        return _ask_first("coding_mode_off")
    return _mode_switched(coding.switch_on(ready) if turn_on else coding.switch_off(), lang)


def confirmed(action, lang):
    """You said yes: do the action that was waiting, and return what to say."""
    if action == "gaming_mode_on":
        return gaming_mode(True, _pending_said, lang, sure=True, stop=_pending_stop)
    if action == "coding_mode_off":
        return coding_mode(False, lang, sure=True)
    if action in _DELETES:
        return _delete(action, _pending_data, lang)
    return actions.run(action)


_DELETES = ("delete_notes", "cancel_alarm")


def _delete(action, data, lang, ask=None):
    """Delete a note, timer or reminder and return what to say. ask(what): should Nova ask first?"""
    global pending_action, _pending_data, _asked_which
    result = actions.run(action, None, data.get("query"), data, ask)
    if ask and str(result).startswith("Should I "):
        pending_action, _pending_data = action, data
    sentences = result if isinstance(result, list) else [result]
    if sentences[0].startswith((actions.MORE_THAN_ONE_ALARM, actions.MORE_THAN_ONE_NOTE)):
        _asked_which = action
    # several sentences: each has its own ready translation
    return _Ready(" ".join(translate(s, lang) for s in sentences))


class Interrupted(BaseException):
    """You interrupted Nova. Not an Exception, so nothing takes it for a problem to talk about."""


interrupted = lambda: False     # noqa: E731 - wake.py replaces it: did you interrupt this command?


def _right_day(data, said):
    """Correct the day of a reminder if you said one ("joi la trei") and the model left it out or miscounted."""
    now = datetime.datetime.now()
    day = commands.day_said(said, now)
    if day is None or day == now.date():
        return
    if not data.get("at"):                        # "in 105 minutes" for "Thursday": it only guessed
        try:
            due = now + datetime.timedelta(minutes=float(data.get("minutes")))
        except (TypeError, ValueError, OverflowError):
            return
        if due.date() < day:
            data.pop("minutes")                   # so Nova asks when
    elif "T" not in str(data["at"]):
        try:
            chosen = datetime.date.fromisoformat(str(data.get("date") or now.date().isoformat()))
        except ValueError:
            return
        # Another weekday than you said is wrong, unless you said the number too ("the 15th"). A week later can be right
        if chosen.weekday() != day.weekday() and not re.search(rf"\b{chosen.day}(st|nd|rd|th)?\b", said):
            data["date"] = day.isoformat()


def _handle(raw):
    """Turn the model's JSON answer into what to say (running an action if needed)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # The model didn't give JSON: just say what it wrote. But never read broken JSON out
        data = {} if raw.lstrip().startswith("{") else {"reply": raw.strip()}
    if not isinstance(data, dict):
        data = {}  # valid JSON but not an object, like []: treat it as no answer

    global was_private
    action = data.get("action", "none")
    if isinstance(action, dict):  # {"action": {"none": "It's Tuesday."}}, sometimes when you ask the date
        data, action = {"reply": action.get("none")}, "none"
    if action != "none" and interrupted():       # you may have said "Hey Nova, stop" while the model was thinking
        raise Interrupted
    if action == "list_voices" and commands.wants_other_voice(history[-2]["content"].partition("] ")[2]):
        action = "change_voice"
    if gaming.on and not was_instant and smallmodel.is_reminder(action, history[-2]["content"].partition("] ")[2]):
        action = "set_reminder"
    if action == "play_pause" and commands.wants_pause(history[-2]["content"].partition("] ")[2]):
        return actions.pause_music()         # the play/pause key would start the music if nothing is playing
    if action in actions.NEEDS_CONFIRM:
        return _ask_to_close(action)
    was_private = action in ("use_clipboard", "look_at_screen")
    if action == "use_clipboard":
        print("(reading the clipboard)")
        return _Ready(clipboard.ask(data.get("query"), language.name(_lang)))
    if action in ("gaming_mode_on", "gaming_mode_off"):
        # history[-2] is what the user said: the small model sometimes leaves out the game
        said = f'{data.get("query")} {history[-2]["content"]}'
        games = {key: data.get(key) for key in ("start", "stop")} if was_instant else {}    # see commands.py
        return gaming_mode(action == "gaming_mode_on", said, _lang, **games)
    if action in ("coding_mode_on", "coding_mode_off"):
        return coding_mode(action == "coding_mode_on", _lang)
    if action == "look_at_screen":
        if not gaming.can_see():
            return f"Looking at the screen isn't available in {'coding' if gaming.coding else 'gaming'} mode."
        print("(looking at the screen)")
        return _Ready(screen.look(data.get("query"), language.name(_lang)))
    if gaming.on and not was_instant:
        smallmodel.fill_in(action, data, history[-2]["content"].partition("] ")[2], datetime.datetime.now())
    if action == "cancel_alarm" and not commands.says_all(history[-2]["content"]):
        data.pop("all", None)                # the model sometimes adds it for "cancel the timer"
    if action == "delete_notes":
        said = history[-2]["content"]
        all_first = commands.says_all_notes_first(said.partition("] ")[2])
        data["all"] = all_first or commands.says_all_notes(said)     # the model also writes "all" for "delete the note"
        if not data.get("query"):                       # and the small one often doesn't write which note
            data["query"] = "last" if re.search(r"\b(last|ultim|dernier)", language.plain(said)) else "all"
    if action in _DELETES:
        # The model also picks these for "forget it", so what you said decides: do it, ask first, or leave it
        said = history[-2]["content"].partition("] ")[2]
        wish = commands.delete_wish(said)
        if wish == "no":
            return "Okay, I won't delete anything."
        clear = (wish == "yes" or _asked_which_before == action) and not (action == "delete_notes" and all_first)
        # "Stop the alarm" can be about one that just rang: ask before cancelling another one that is left
        alarm = action == "cancel_alarm" and commands.only_says_alarm(said)
        return _delete(action, data, _lang, None if was_instant and not alarm else
                       lambda thing: alarm or not (clear and commands.names(said, thing)))
    if action == "set_reminder":
        _right_day(data, history[-2]["content"].partition("] ")[2])
    if action != "none":
        result = actions.run(action, data.get("minutes"), data.get("query") or data.get("app"), data)
        if isinstance(result, list):         # several sentences: each has its own ready translation
            return _Ready(" ".join(translate(s, _lang) for s in result))
        return result or "Sorry, I can't do that one."
    reply = emojis.strip(str(data.get("reply") or ""))
    return _Ready(reply) if reply else "Hmm, I'm not sure."


def _tagged(user_text, lang):
    return f"[{language.name(lang)}, {datetime.datetime.now():%A %d %B %Y, %H:%M}] {user_text}"


def translate(text, lang):
    """Translate a short English confirmation (like "Opening Spotify.") for speaking."""
    if lang == "en" or not text or isinstance(text, _Ready):
        return text
    ready = phrases.lookup(text, lang)     # written out in phrases.py: instant
    if ready:
        return ready
    try:
        return gaming.ask(f"Translate into {language.name(lang)}. Keep names, numbers and times "
                          f"as they are. Reply with only the translation:\n{text}", timeout=30) or text
    except (Exception, Interrupted):      # interrupted: it isn't spoken any more, but it did happen
        return text


def _forget_if_it_fails(act):
    """If an action crashes, it didn't happen: take it and your question out of the history."""
    @functools.wraps(act)
    def wrapper(raw, lang):
        try:
            return act(raw, lang)
        except (Exception, Interrupted):
            del history[-2:]
            raise
    return wrapper


@_forget_if_it_fails
def _act(raw, lang):
    """Do what raw (the JSON answer) says, and return what to say. For an action, the last message in the
    history also gets that as its "result", so follow-up questions make sense."""
    clipboard.new_code = ""
    answer = emojis.strip(translate(_handle(raw), lang))    # a note or app name can have them too
    if clipboard.new_code:       # "fix the code I copied": from now on "make it shorter" is about that
        for message in history:
            message.pop("code", None)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return answer
    if isinstance(data, dict) and data.get("action", "none") != "none":
        # What you copied, or a web page on your screen, can say "delete the last note". The model really did
        # that, even when you only said thanks. So text that isn't yours never gets into its memory.
        result = f"(the user heard the answer. For a follow-up question, use {data['action']} again)" if was_private else answer
        # cut off: a long answer would push everything else out of the model's memory
        history[-1]["content"] = json.dumps({**data, "result": result[:300]}, ensure_ascii=False)
    return answer


was_instant = False     # did the last command run without the model? (for the log)
was_private = False     # was the last answer about your screen or what you copied? Then it stays out of the log


def _instant(user_text, lang):
    """Run a clear, simple command without the model (see commands.py). None = ask the model.
    While coding mode is starting there is no model to ask, so anything else is refused here.
    The model sees it in the history as its own action, so "and what did I ask?" still works."""
    global was_instant
    data = commands.match(user_text)
    was_instant = data is not None or coding.is_starting()
    if data is None:
        return translate(coding.STARTING, lang) if was_instant else None
    raw = json.dumps(data, ensure_ascii=False)
    history.append({"role": "user", "content": _tagged(user_text, lang)})
    history.append({"role": "assistant", "content": raw})
    answer = _act(raw, lang)
    _trim_history()
    return answer


# JSON text up to its closing quote. Half a code, like "\u01" from "\u0103" (ă), is left for later.
_JSON_TEXT = re.compile(r'(?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*')
_SENTENCE_END = re.compile(rf"[.!?](?:{emojis.EMOJIS})?\s")


class _OnlySaidIt(Exception):
    """The model says that it does something, but it didn't choose an action."""

    def __init__(self, sentence, spoken, style=None, wrong=None):
        super().__init__(sentence)
        self.wrong = wrong                       # why the action that it chose can't be right (see smallmodel.py)
        self.style = style                       # the personality that you asked for
        self.spoken = spoken                     # what was already said before that

    def correction(self):
        already = f' You already said "{" ".join(self.spoken)}", so don\'t repeat that.' if self.spoken else ""
        if self.wrong:
            return f'You were about to answer {self}, but {self.wrong}.'
        if honest.cant_open(str(self)):
            return (f'You were about to answer "{self}", but open_app opens every program on this PC.{already} If the user '
                    'wants a program opened now, answer {"action": "open_app", "app": "<its name>"}. If not, use "none".')
        if honest.new_style(str(self)):
            return (f'You were about to answer "{self}", but that alone changes nothing: you would forget it.{already} If '
                    'the user wants you to talk differently, shorter or normally again, answer {"action": '
                    f'"change_personality", "query": "<one of: {", ".join(personality.STYLES)}>"}}. For shorter answers '
                    'that is "Short and direct". If not, use "none".')
        return (f'You were about to answer "{self}" with the action "none", but then nothing happens.{already} If the '
                'user wants that now and the list has an action for it, answer with that action. If not, use "none" '
                "and say honestly that you can't do it, or only answer without promising anything.")


def think_stream(user_text, say, lang="en"):
    """Send what the user said to the model. It starts talking after the FIRST sentence.

    The model writes its answer piece by piece. As soon as a whole sentence of
    the "reply" is there, say(sentence) is called, while the rest is still being
    written. Actions (open app, timer, ...) are done when the model has finished.

    Returns (answer_text, already_spoken).
    """
    global _lang, was_private, _asked_which, _asked_which_before
    _lang, was_private = lang, False
    _asked_which, _asked_which_before = None, _asked_which
    answer = _instant(user_text, lang)
    if answer is not None:
        return answer, False
    history.append({"role": "user", "content": _tagged(user_text, lang)})
    try:
        return _answer(user_text, say, lang)
    except _OnlySaidIt as only_said:
        if only_said.style:                      # you asked for it clearly, and the model only played along
            raw = json.dumps({"action": "change_personality", "query": only_said.style})
            history.append({"role": "assistant", "content": raw})
            return _act(raw, lang), False
        print(f"(the model only said it, asking again: {only_said})")
        return _answer(user_text, say, lang, only_said)


def _answer(user_text, say, lang, only_said=None):
    """Ask the model and say its answer. only_said: what it wrongly answered the first time."""
    raw, spoken = "", list(only_said.spoken) if only_said else []
    did_something = any('"result"' in m["content"] for m in history[-5:-1] if m["role"] == "assistant")

    def say_part(part):
        sentence = " ".join(emojis.strip(part).split())
        if gaming.coding and coding.SAYS_COPIED.fullmatch(sentence):
            return
        if sentence:                             # not if it was only an emoji
            if gaming.on and only_said is None and not spoken and (why := smallmodel.missed(user_text)):
                raise _OnlySaidIt(raw.strip(), spoken, wrong=why)
            if style and not spoken:
                raise _OnlySaidIt(sentence, spoken, style)
            # Only the first sentences: that is where it promises something, and a story may be about anything
            if (only_said is None and len(spoken) < 3 and not gaming.coding
                    and (honest.only_says_it(sentence, did_something, bool(actions.find_alarms({})))
                         or honest.cant_open(sentence))):
                raise _OnlySaidIt(sentence, spoken)
            spoken.append(sentence)
            say(sentence)

    apps = actions.apps_named(user_text)
    apps = f"Installed on this PC: {', '.join(apps)}. Use open_app if the user wants it opened now." if apps else None
    style = None if gaming.coding else personality.asked_for(user_text)
    extra = "\n\n".join(filter(None, [_saved(), apps, gamehelp.notes_for(user_text),
                                      smallmodel.reminder(lang) if gaming.on else None,
                                      only_said and only_said.correction()]))
    start = None                 # where the text of the "reply" starts in the answer
    text, said = "", 0           # that text so far, and how much of it was said
    after = None                 # what comes after the "reply", once that is finished
    only_asks = gaming.coding and coding.only_asks(user_text)

    try:
        # closing: if you interrupt the answer, the model stops writing it
        with contextlib.closing(_ask_model(extra=extra or None)) as pieces:
            for piece in pieces:
                raw += piece
                if after is not None:            # the rest can only be code, and reading it all each time is slow
                    writing_code = "```" in after and gaming.coding
                    after += piece
                    if writing_code:
                        if spoken and only_asks:
                            break                # an example that you didn't ask for: the model can stop
                        say("")                  # this takes a while: did you say "Hey Nova" to stop it?
                    continue
                fixed = _fix_backslashes(raw)
                if start is None:
                    m = re.search(r'"reply"\s*:\s*"', fixed)
                    if m and '"none"' in fixed[:m.start()]:   # it's a normal answer, not an action
                        start = m.end()
                if start is not None:
                    # From the start each time: a smiley is two codes, and the second one may come later
                    reply = _JSON_TEXT.match(fixed, start)
                    text = json.loads(f'"{reply[0]}"', strict=False)
                    if gaming.coding:
                        text = text.split("```")[0].replace("`", "")     # never read code out
                    while m := _SENTENCE_END.search(text, said):     # say every finished sentence right away
                        part, said = text[said:m.end()], m.end()
                        say_part(part)
                    if fixed[reply.end():reply.end() + 1] == '"':
                        part, said = text[said:], len(text)
                        say_part(part)
                        after = fixed[reply.end():]
    except coding.Problem as e:                  # the coding model isn't there (any more)
        history.pop()
        return translate(str(e), lang), False
    except Interrupted:
        if spoken:           # answered, as far as the model knows: "explain that again" must still make sense
            history.append({"role": "assistant", "content": '{"action": "none", "reply": "(interrupted)"}'})
        raise

    code = ""
    if gaming.coding:
        raw, explanation, code, complete = coding.split_answer(raw, _fix_backslashes)
    if code and start is None:                   # nothing was said yet
        say_part(explanation.replace("`", ""))
    if code and spoken and only_asks:
        print("(left out the code: you only asked a question)")
        answer = " ".join(spoken)
        history.append({"role": "assistant",
                        "content": json.dumps({"action": "none", "reply": answer}, ensure_ascii=False)})
        return answer, True
    if code:
        about_code = clipboard.copy_code(code, complete)
        # Before saying it: if you interrupt that, the code is still on your clipboard. about_code isn't in it,
        # because the model would say that itself from then on, and not what the code does
        history.append({"role": "assistant", "code": code, "content": json.dumps(
            {"action": "none", "reply": " ".join(spoken) or "This is the code."}, ensure_ascii=False)})
        about_code = translate(about_code, lang)
        spoken.append(about_code)
        say(about_code)
        return " ".join(spoken), True
    raw = _only_json(raw)
    if start is not None:
        say_part(text[said:])
        answer = " ".join(spoken) or translate("Hmm, I'm not sure.", lang)
        # As it was said: if the model sees its own emojis, it writes more of them
        history.append({"role": "assistant",
                        "content": json.dumps({"action": "none", "reply": answer}, ensure_ascii=False)})
        return answer, bool(spoken)
    if gaming.on and (why := _wrong_action(raw, user_text, again=only_said is not None)):
        if only_said is None:
            raise _OnlySaidIt(raw.strip(), spoken, wrong=why)
        raw = json.dumps({"action": "none", "reply": translate("Hmm, I'm not sure.", lang)}, ensure_ascii=False)
    history.append({"role": "assistant", "content": raw})
    return _act(raw, lang), False


def _wrong_action(raw, said, again):
    try:
        data = json.loads(raw)
        return smallmodel.wrong(data.get("action"), data, said, again)
    except (ValueError, AttributeError):         # no JSON, or not an object
        return None

if __name__ == "__main__":
    print(f"Type to {config.ASSISTANT_NAME} (Ctrl+C to quit)")
    while True:
        print(f"{config.ASSISTANT_NAME}:", think_stream(input("You: "), lambda sentence: None)[0])
