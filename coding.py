"""Coding mode: gives the graphics card to a big coding model in LM Studio.

On:  Nova's own AI models are unloaded, Whisper runs on the processor, and LM Studio opens and loads the model.
     From then on that model answers your questions too (see "Asking the model" below).
Off: the model is unloaded, LM Studio closes, and the normal Whisper comes back.
The settings are in config.py (CODING_...). If the model is still loaded when Nova starts, it is on again.

Whether it is on is kept in gaming.coding, because gaming.llm() has to keep Ollama out then.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import threading
import time

import requests

import actions
import config
import emojis
import gaming
import interruptible
import language
import offline

OPEN_TIMEOUT = 90              # seconds
LOAD_TIMEOUT = 600             # seconds. Loading 22 GB from a slow disk takes minutes
APPEAR_TIMEOUT = 10            # seconds for Windows to start LM Studio, after Nova opened it
TRY_AGAIN = 1                  # seconds between looks, while LM Studio is opening

_job = None                    # set while coding mode is starting: job.set() cancels it
_work = threading.Lock()       # held while something is done with LM Studio
NEVER = float("-inf")
_launched = NEVER              # when Nova opened LM Studio, until lms can reach it
_server = None                 # the address of LM Studio's server, once it is known
CHECK_IS_GOOD_FOR = 30         # seconds
_checking = threading.Lock()   # held while warm_up() looks if the model is loaded
_checked = 0.0, None           # when that was, and the model


class Problem(Exception):
    """A step failed. The text is what Nova says."""


class _Cancelled(Exception):
    """You said "coding mode off" while it was still starting."""


# ---- LM Studio ----
def _lms(*args, job=None, timeout=60):
    """Run LM Studio's command line tool and return what it wrote. Stops early if job is cancelled."""
    if job and job.is_set():
        raise _Cancelled
    path = shutil.which("lms") or os.path.expanduser(r"~\.lmstudio\bin\lms.exe")
    # A file and not a pipe: if lms starts LM Studio, that would keep the pipe open and Nova waiting
    with tempfile.TemporaryFile() as out:
        try:
            process = subprocess.Popen(
                [path, *args], stdin=subprocess.DEVNULL, stdout=out, creationflags=0x08000000,
                stderr=subprocess.DEVNULL if "--json" in args else subprocess.STDOUT)
        except FileNotFoundError:
            raise Problem("I couldn't find the lms program from LM Studio.") from None
        end = time.time() + timeout
        while True:
            try:
                process.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                cancelled = job and job.is_set()
                if cancelled or time.time() > end:
                    process.kill()
                    process.wait()
                    raise _Cancelled if cancelled else RuntimeError(f"lms {args[0]} took too long")
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    if process.returncode:
        raise RuntimeError(f"lms {args[0]}: {text.strip()}")
    return text


def _json(*args, job=None, timeout=60):
    return json.loads(_lms(*args, "--json", job=job, timeout=timeout))


def _try_lms(*args):
    """For cleaning up: if this fails, carry on with the rest."""
    try:
        _lms(*args)
    except Exception as e:
        print(f"(coding mode: {e})")


def _is_open():
    return "lm studio.exe" in actions._running_exes()


def _has_appeared():
    """Is LM Studio running? If Nova has only just opened it, wait for it: Windows takes a moment to start it,
    and LM Studio would stay open if you turn coding mode off in that moment."""
    global _launched
    while not _is_open():
        if time.monotonic() > _launched + APPEAR_TIMEOUT:
            return False
        time.sleep(0.2)
    _launched = NEVER
    return True


def _close():
    """Close LM Studio. Everything it had loaded is gone then too."""
    for force in ([], ["/F", "/T"]):       # after a polite close it usually hides in the tray
        if _is_open():
            subprocess.run(["taskkill", *force, "/IM", "LM Studio.exe"],
                           capture_output=True, creationflags=0x08000000)
            time.sleep(1.5)
    if _is_open():
        raise RuntimeError("LM Studio is still running")


def is_starting():
    return _job is not None


def _is_ours():
    """Is LM Studio open for coding mode? If Nova was restarted, coding mode can look off while its
    model is still loaded. With anything else in it, LM Studio is yours and stays open."""
    if gaming.coding or not _is_open():
        return _is_open()
    try:
        if _json("daemon", "status", timeout=10)["status"] != "running":
            return False
        loaded = _json("ps", timeout=15)
        return bool(loaded) and all(map(_is_wanted, loaded))
    except Exception as e:
        print(f"(coding mode: can't see what LM Studio has loaded, so it stays open: {e})")
        return False


def busy():
    """Is the model that "coding mode off" would stop working on an answer right now?"""
    if _job or not _is_ours():
        return False
    try:
        return any(m.get("status", "idle") != "idle" or m.get("queued") for m in _json("ps"))
    except Exception as e:
        print(f"(coding mode: can't see if the model is working: {e})")
        return True                # better one question too many than losing its work


def _open(job, notes):
    """Open LM Studio's window (it may already run hidden) and wait until lms can reach it.
    Any other lms command would start LM Studio too, but without a window."""
    global _launched
    if job.is_set():
        raise _Cancelled           # switch_off() may be done already, so nothing would close it
    if gaming._try(notes, "I couldn't open LM Studio.", gaming._open_app, "LM Studio"):
        _launched = time.monotonic()
        end = time.time() + OPEN_TIMEOUT
        while _json("daemon", "status", job=job)["status"] != "running":
            if time.time() > end:
                raise RuntimeError("LM Studio takes too long to open")
            job.wait(TRY_AGAIN)
        _launched = NEVER


def _is_wanted(model):
    return model["modelKey"] == config.CODING_MODEL


def _load_model(job):
    """Load the model from config.py, and nothing next to it."""
    if not any(map(_is_wanted, _json("ls", job=job))):
        raise Problem("I couldn't find the coding model in LM Studio.")
    loaded = _json("ps", job=job)
    for model in loaded:
        if not _is_wanted(model):
            _lms("unload", model["identifier"], job=job)
    if any(map(_is_wanted, loaded)):
        return                     # a second copy would never fit
    try:
        _lms("load", config.CODING_MODEL, "--context-length", str(config.CODING_CONTEXT),
             "--gpu", str(config.CODING_GPU), "--yes", job=job, timeout=LOAD_TIMEOUT)
        if not any(map(_is_wanted, _json("ps", job=job))):
            raise RuntimeError("the model isn't in lms ps")
    except RuntimeError as e:
        no_room = re.search(r"memory|guardrail|insufficient|resources", str(e), re.I)
        raise Problem("There isn't enough memory for the coding model." if no_room
                      else "I couldn't load the coding model.") from e


def _start_lm_studio(job, notes):
    """Open LM Studio, start its server and load the model. If that fails, undo only what was done here."""
    was_open = _is_open()
    was_loaded, was_serving = None, True
    try:
        _open(job, notes)
        was_loaded = [m["identifier"] for m in _json("ps", job=job)]
        was_serving = _json("server", "status", job=job).get("running")
        if not was_serving:        # LM Studio usually does this by itself, with your own server settings
            _lms("server", "start", job=job)
        _load_model(job)
    except Exception:
        if not job.is_set():       # cancelled: switch_off() cleans up
            try:
                _undo(was_open, was_loaded, was_serving)
            except Exception as e:
                print(f"(coding mode: {e})")
        raise


def _undo(was_open, was_loaded, was_serving):
    if not was_open:
        if _has_appeared():
            _close()
    elif was_loaded is not None:
        for model in _json("ps"):
            if model["identifier"] not in was_loaded:
                _try_lms("unload", model["identifier"])
        if not was_serving:
            _try_lms("server", "stop")


# ---- Asking the model ----
STARTING = "I can't answer questions while coding mode is starting."
NOT_THERE = "I can't reach Qwen. Say coding mode off to go back to normal."


def _loaded():
    """The coding model as lms ps shows it, or None if it isn't loaded. Never opens LM Studio."""
    if not _is_open():
        return None
    return next(filter(_is_wanted, _json("ps", timeout=15)), None)


def warm_up():
    """While you're still talking: look if the model is loaded, so your question doesn't have to wait for lms."""
    global _checked
    if _job:
        return
    with _checking:
        try:
            _checked = time.monotonic(), _loaded()
        except Exception:
            _checked = 0.0, None   # _post() looks again


def _loaded_now():
    """What warm_up() just found, but only for one question. Otherwise look now."""
    global _checked
    with _checking:                # if warm_up() is still looking, wait for that
        (when, model), _checked = _checked, (0.0, None)
    return model if model and time.monotonic() - when < CHECK_IS_GOOD_FOR else _loaded()


def _url():
    """Always this PC (127.0.0.1), so nothing you say leaves it."""
    global _server
    if not _server:
        status = _json("server", "status", timeout=15)
        if not status.get("running"):
            _lms("server", "start", timeout=30)
            status = _json("server", "status", timeout=15)
        _server = f"http://127.0.0.1:{status.get('port') or 1234}/v1/chat/completions"
    return _server


def _one_system_message(messages):
    """Qwen only accepts one, at the start. What belongs to one question (game notes, your reminders) goes in front of
    that question: if it changed the start, LM Studio would have to read everything after it again."""
    result, extra = messages[:1], []
    for m in messages[1:]:
        if m["role"] == "system":
            extra.append(m["content"])
        else:
            if extra and isinstance(m["content"], str):
                m, extra = {**m, "content": "\n\n".join(extra + [m["content"]])}, []
            result.append(m)
    return result


def _post(messages, stream, timeout, starting=False, **options):
    global _server
    if _job and not starting:
        raise Problem(STARTING)
    try:
        model = _loaded_now()      # asking for a model that isn't loaded would load it, with the wrong settings
    except Exception as e:
        print(f"(coding mode: can't see if the model is loaded: {e})")
        model = None
    if not model:
        raise Problem(NOT_THERE)
    body = {"model": model["identifier"], "messages": _one_system_message(messages), "stream": stream,
            "reasoning_effort": "none", **options}        # answer right away, without thinking first
    for _ in range(3):
        try:
            r = requests.post(_url(), json=body, timeout=timeout, stream=stream, proxies=offline.DIRECT)
        except (requests.ConnectionError, RuntimeError, ValueError) as e:     # ValueError: lms didn't write JSON
            if interruptible.hung_up():
                raise
            print(f"(coding mode: {e})")
            _server = None         # the server was stopped, or has another port now
            continue
        if r.status_code == 400 and "reasoning_effort" in body:
            print("(coding mode: this model can't turn off thinking, so answers take longer)")
            r.close()
            del body["reasoning_effort"]
            continue
        r.raise_for_status()
        return r
    raise Problem(NOT_THERE)


def _read_instructions():
    """Let the model read Nova's instructions while coding mode is starting. They are long, and LM Studio remembers
    them, so your first question doesn't have to wait for that (on Leo's PC it took 23 seconds)."""
    import brain                   # imported here because brain.py imports this file
    started = time.monotonic()
    try:
        _post(brain._messages() + [{"role": "user", "content": "Hi"}], False, 120, starting=True, max_tokens=1).close()
        print(f"(the coding model read the instructions in {time.monotonic() - started:.1f}s)")
    except Exception as e:         # then it reads them with your first question
        print(f"(coding mode: the model couldn't read the instructions yet: {e})")


def _without_thinking(text):
    """Some LM Studio settings put the model's thoughts in the answer, as <think>...</think>."""
    text = text.lstrip()
    if text.startswith("<think>"):
        return text.partition("</think>")[2].lstrip()
    return "" if "<think>".startswith(text) else text        # "<thi": wait for the rest


def stream(messages):
    """The model's answer, piece by piece while it is being written. You can interrupt it."""
    return interruptible.pieces(_stream(messages))


def _stream(messages):
    with _post(messages, True, 120) as response:
        text, sent = "", 0
        for line in response.iter_lines():
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                break
            chunk = json.loads(data)
            if "error" in chunk:                 # LM Studio stopped halfway
                raise RuntimeError(chunk["error"])
            for choice in chunk.get("choices", []):
                text += choice.get("delta", {}).get("content") or ""
            answer = _without_thinking(text)
            if len(answer) > sent:
                yield answer[sent:]
                sent = len(answer)


def ask(prompt, timeout=120, images=()):
    """One question that isn't part of the conversation. Returns the whole answer."""
    content = prompt
    if images:
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}} for image in images]
    with _post([{"role": "user", "content": content}], False, timeout) as response:
        return _without_thinking(response.json()["choices"][0]["message"]["content"] or "").strip()


# ---- Code in the answer ----
# Added to Nova's normal instructions while coding mode is on
CODE_PROMPT = """
Coding mode is on. "Write a script that opens Spotify" asks for code, so that is never an action from the list.
When the user asks you to write, change or fix code, or for a command, never put the code in "reply". Always
write the JSON first, in every language, and after it the complete code in ONE block. This is the only answer with
something after the JSON:
{"action": "none", "reply": "<one or two spoken sentences in the user's language: what the code does>"}
```
<the code>
```
Nova puts the code on the user's clipboard and says so itself, so never mention the clipboard in "reply".
You can't run code or change files, so never say you did.
Do the same to change code from earlier in the conversation. If the user means code they copied, use use_clipboard.
If the code has ``` in it, like a Markdown file, put ```` around it instead of ```.
If the user asks what something is, how it works, why, or which to use, write only the JSON and explain it in
plain words, without an example in code.
Never put emojis in code. If the code needs one, write its escape code, like "\\U0001F600"."""
# Added to your newest question only: without it, Qwen often forgets the JSON and starts with the code
REMINDER = """
(Write the JSON first, with "reply" in {language}. If I want code or a command, the action is "none", and the code
comes after the JSON in a ``` block. For any other question, no ``` block, not even as an example.)"""
# The model says it too, now and then. Nova only wants to say it once, and only when it's true
# (so not "The script is a loop that reads your clipboard")
_THING = r"(?:code|script|command|function|query|file|program|page|app|class|regex|version|result)"
_LUCRU = r"(?:codul|scriptul|comanda|funcția|interogarea|fișierul|programul|pagina|versiunea|clasa)"
_CHOSE = r"(?:code|script|commande|fonction|requête|fichier|programme|page|version|classe)"
SAYS_COPIED = re.compile(
    rf"(?:(?:(?:it|(?:(?:the|your) )?(?:[\w-]+ ){{0,2}}{_THING}(?: with (?:\w+ ){{0,2}}\w+)?) (?:is|has been)|it's)"
    r" (?:(?:now|already|also|ready|copied|put|placed|saved) )*"
    rf"|i(?:'ve| have)? (?:(?:also|just|already) )?(?:put|copied|placed|saved) (?:it|the (?:[\w-]+ ){{0,2}}{_THING}) )"
    r"(?:on|in|to|onto) (?:your|the) clipboard(?:,? (?:now|already|(?:and )?ready to paste|so you can paste it))?[.!]*"
    rf"|(?:(?:{_LUCRU}(?: \w+)? )?(?:este|e|a fost) (?:(?:acum|deja|gata|copiată?|pusă?) )*"
    rf"|(?:l-|o )?am (?:pus|copiat)(?:-o)? (?:{_LUCRU} )?)(?:în|pe) clipboard(?:-ul)?(?: tău)?(?: acum)?[.!]*"
    rf"|(?:(?:il|elle|(?:le|la|votre|ton|ta) (?:[\w-]+ )?{_CHOSE}(?: \w+)?) (?:est|a été)"
    r" (?:(?:maintenant|déjà|aussi|bien|prête?|copiée?|mise?) )*"
    rf"|(?:j'ai|je l'ai) (?:mis|copié|placé)e? (?:(?:le|la) {_CHOSE} )?)"
    r"(?:dans|sur) (?:le|votre|ton) presse-papiers(?: maintenant)?[.!]*", re.I)
COPIED = "The code is on your clipboard."
CUT_OFF = "The code isn't complete. What I have is on your clipboard."
NOT_COPIED = "I couldn't put the code on your clipboard."

# ```code``` on one line, or ```python and a new line. Then the block goes on until its closing line
_OPENING = re.compile(r"(^[ \t]*)?(?<!`)(`{3,})([^`\n]*)(\2|\n|\Z)", re.M)
_FLAT_JSON = re.compile(r'\{(?:[^{}"]|"(?:[^"\\]|\\.)*")*\}', re.S)
_OTHER_ACTIONS = {"none", "look_at_screen", "use_clipboard", "gaming_mode_on", "gaming_mode_off",
                  "coding_mode_on", "coding_mode_off"}         # the rest is in actions.py


def _end_of_block(text, start, indent, fence):
    """Where the code ends that begins at start, where the block itself ends, and if the model finished it."""
    # Comments in the code can have ``` too. Those have something before them, or are further to the right
    line = re.compile(rf"^(?:{indent})? {{0,3}}(`{{{len(fence)},}})[ \t]*([^`\s]*)[ \t\r]*$", re.M)
    open_fences, last = [fence], None
    for last in line.finditer(text, start):
        if last[2]:                          # ```bash inside a Markdown file: that one is closed first
            open_fences.append(last[1])
        elif len(last[1]) >= len(open_fences[-1]):
            open_fences.pop()
            if not open_fences:
                return last.start(), last.end(), True
    if last and not last[2] and not text[last.end():].strip():
        return last.start(), len(text), True             # the last line closes it, whatever was in between
    code = text[start:].rstrip()
    if code.endswith(fence):                             # x = 1```
        return start + len(code) - len(fence), len(text), True
    return len(text), len(text), False


def code_blocks(text):
    """Returns (the text before the first ``` block, the code in all blocks, are they all finished)."""
    blocks, before, complete, position = [], text, True, 0
    while opening := _OPENING.search(text, position):
        if opening[4] == opening[2]:
            code, position = opening[3], opening.end()
        else:
            end, position, finished = _end_of_block(text, opening.end(), opening[1] or "", opening[2])
            code, complete = text[opening.end():end], complete and finished
        # No new line at the end: in a terminal, pasting that would run the command right away
        code = textwrap.dedent(code.rstrip()).strip("\n")
        if code:
            before = text[:opening.start()].strip() if not blocks else before
            blocks.append(code)
        if position >= len(text):
            break
    code = emojis.from_code("\n\n".join(blocks))
    return (before, code, complete) if code.strip() else (text, "", True)


def _find_json(raw, fix_json):
    """Nova's own JSON in the model's answer: (where it is, what is in it), or (None, {})."""
    for found in _FLAT_JSON.finditer(raw):
        try:
            data = json.loads(fix_json(found[0]), strict=False)
        except json.JSONDecodeError:
            continue
        if "action" in data or "reply" in data:
            action = str(data.get("action", "none"))
            in_block = re.search(r"```\w*\s*$", raw[:found.start()])
            if in_block and not (action in _OTHER_ACTIONS or action in actions.ACTIONS):
                break                        # code that you asked for, like {"action": "send"}
            return found, data
    return None, {}


def split_answer(raw, fix_json):
    """Take the code out of the model's answer. Returns (the answer without it, the explanation, the code or "",
    is it complete). The model doesn't always write it the way CODE_PROMPT asks, so code inside "reply" and an
    answer without any JSON work too. fix_json repairs the JSON, and must not touch the code after it."""
    found, data = _find_json(raw, fix_json)
    if not found:
        return raw, *code_blocks(raw)
    if data.get("action", "none") != "none":
        return found[0], "", "", True
    reply, after = str(data.get("reply") or ""), raw[found.end():]
    if re.search(r"```\w*\s*$", raw[:found.start()]):      # the JSON has its own ```json around it
        after = after.lstrip().removeprefix("```")
    _, code, complete = code_blocks(after)
    return found[0], *((reply, code, complete) if code else code_blocks(reply))


# ---- Did you ask for code? ----
# The model likes to add an example to "what is a decorator?", also when CODE_PROMPT says no. That would replace
# what you copied. So these questions (English, Romanian, French) never put code on the clipboard.
# Without accents and signs, because language.plain() removes them: "what's" is "what s" here.
_ASKS = re.compile(r"""(?:(?:and|so|ok|okay|hey|well|but|now|then|please|nova|thanks|si|deci|bine|dar|acum|te\ rog|et|donc
        |alors|bon|mais|maintenant|s\ il\ te\ plait|can\ you|could\ you|would\ you|do\ you\ know|i\ want\ to\ know
        |tell\ me|i\ wonder|poti\ sa|ai\ putea\ sa|stii|vreau\ sa\ stiu|(?:imi\ |sa\ mi\ |mi\ )?spui|spune\ mi
        |(?:est\ ce\ que\ )?tu\ (?:peux|pourrais)|(?:peux|pourrais)\ tu|(?:tu\ )?sais(?:\ tu)?|dis\ moi|me\ dire)\ )*
    (?:what\ (?:is|s|are|was|were|does|do|did|happens|happened|makes|kind)|why|who|whose|explain|describe|about
      |when\ (?:is|are|do|does|did|should|would|was)|where\ (?:is|are|does|do)|which\ (?:is|one|are)|should\ i|does
      |is(?!\ (?:there|it\ possible))|are(?!\ (?:there|you))
      |(?:is|are)\ there\ (?:an?\ |any\ )?(?:\w+\ )?(?:differences?|reasons?|limits?)|how\ (?:\w+\ ){1,4}works?
      |how\ (?:far|many|much|long|old|fast|big|good|come|is|are|(?:do|does|did)(?!\ (?:i|you|we|one)\b))
      |ce\ (?:este|e|i|sunt|inseamna|face|fac|rol|diferenta|se|s|ai|am|a)|care\ (?:este|e|i|sunt)|de\ ce|cine|unde|cat
      |cati|cate|cand|la\ ce|pentru\ ce|cum\ (?:functioneaza|merge|lucreaza|e|este|se\ numeste|de)|(?:imi\ |mi\ )?explici
      |explica|descrie|despre|este(?!\ posibil)
      |c\ est\ quoi|est\ ce\ que\ (?!tu|je|on)\w+|qu\ est\ ce|qu\ (?:est|a|ont|en)|que\ (?:fait|font|veut|signifie|sont|se|sait)|ce\ que|pourquoi
      |quel(?:le)?s?\ (?:est|sont|difference)|quand|a\ quoi|combien|qui|ou\ (?:est|sont)|explique|(?:m\ )?expliquer|decris
      |comment\ (?:\w+\ ){0,4}(?:marche|fonctionne|s\ appelle)(?:nt)?)\b""", re.VERBOSE)
_CODE_WORDS = (r"(?:commands?|regex|query|syntax|formula|snippet|one liner|code|script|expression|function|method|line"
               r"|comanda|sintaxa|interogarea|formula|codul|scriptul|expresia|functia|metoda|linia"
               r"|commande|syntaxe|requete|formule|fonction|methode|ligne)")
_WANTS_CODE = re.compile(
    # "what's the git command to undo that", "care e comanda", "c'est quoi la commande"
    rf"(?:what|which) (?:is|s|are|would be) (?:the|an?) (?:(?!of |in |on |with |between )\w+ ){{0,3}}{_CODE_WORDS} (?:to|for|that|which|i)\b"
    rf"|(?:care (?:e|este|i)|quel(?:le)? est|c est quoi) (?:la |le |l )?(?:\w+ )?{_CODE_WORDS}\b"
    # "does Python have a function for that", "describe a class for a bank account"
    rf"|\b(?:have|has|got) (?:an?|any) (?:\w+ ){{0,3}}{_CODE_WORDS} (?:to|for|that|which)\b"
    rf"|\bdescribe an? (?:\w+ ){{0,2}}(?:class|program|table|{_CODE_WORDS}) (?:to|for|that|which|with)\b"
    # "the best way to read a file", "what does a loop look like", "in one line"
    r"|\bways? (?:to|of)\b|\blooks? like\b|\bpossible to\b|\bin (?:one|a single) line\b"
    r"|\b(?:mod|metoda|cale) (?:de|sa|prin|pentru)\b|\bposibil sa\b|\bcum arata\b|\bintr o (?:singura )?linie\b"
    r"|\b(?:facon|maniere|moyen|methode) (?:de|d|pour)\b|\bressemble(?:nt)?\b|\bpossible de\b|\ben une (?:seule )?ligne\b"
    # "what is recursion, with an example"
    r"|(?<!for )(?<!this )(?<!that )(?<!par )(?<!cet )(?<!de )\b(?:examples?|exemples?|exemplu|exemple)\b"
    r"|\b(?:with|in|cu|avec du|en) (?:some )?(?:code|cod)\b|\bsnippet"
    # "explain it and then write it in Rust", "what does it do, and can you fix it"
    r"|(?:^|\b(?:and|then|please|can you|could you|just|should i|able to|why not|si|apoi|te rog|poti sa|sa mi|et|puis|peux|pourrais|tu|pourquoi ne pas) )"
    r"(?:(?:also|me|mi|o|le|la|l|les|moi) )?"
    r"(?:write|give|show|make|create|generate|fix|correct|repair|rewrite|refactor|shorten|simplify|add|change|convert|turn"
    r"|replace|implement|build|code|finish|complete|remove|optimi[sz]e|improve"
    r"|scrie|scrii|fa|faci|da mi|dai|dea|arata|arati|repara|repari|corecteaza|corectezi|modifica|modifici|schimba|schimbi"
    r"|adauga|adaugi|creeaza|creezi|genereaza|generezi|rescrie|rescrii|scurteaza|simplifica|transforma"
    r"|ecris|ecrire|donne|donner|montre|montrer|fais|faire|corrige|corriger|repare|reparer|modifie|modifier|change|changer"
    r"|ajoute|ajouter|cree|creer|genere|generer|reecris|reecrire|raccourcis|raccourcir|simplifie|simplifier|transforme"
    r"|transformer|convertis|convertir|remplace|remplacer)\b"
    # "explain how to undo a commit"
    r"|\bhow (?:to|do (?:i|we|you)|does one|can (?:i|we|you)|would (?:i|you)|should i)\b|\bcum (?:sa|fac|pot|se face)\b|\bcomment (?:faire|on|je)\b")


def only_asks(text):
    """Is this clearly a question to explain something, and not for code or a command? If in doubt: no."""
    sentences = [language.plain(sentence) for sentence in re.split(r"[.!?;:]+(?:\s|$)|\n", text)]
    return any(map(_ASKS.match, sentences)) and not any(map(_WANTS_CODE.search, sentences))


def can_see():
    """False if LM Studio says that the model can't look at pictures."""
    try:
        return (_loaded() or {}).get("vision") is not False
    except Exception:
        return False


# ---- Ollama ----
def _unload_ollama():
    """Unload Nova's own models and wait until they have really left the graphics card."""
    url = config.OLLAMA_URL.replace("/api/chat", "/api/ps")
    ours = {m if ":" in m else m + ":latest" for m in (config.MODEL_NAME, config.GAMING_MODEL)}

    def loaded():
        r = requests.get(url, timeout=10, proxies=offline.DIRECT)
        r.raise_for_status()
        return ours & {m["name"] for m in r.json().get("models", [])}

    try:
        with gaming.loading:       # wait for a warm-up that is still busy
            for model in loaded():
                gaming._ollama("/api/generate", model=model, keep_alive=0)
            end = time.time() + 30
            while loaded():
                if time.time() > end:
                    raise RuntimeError("the model is still loaded")
                time.sleep(0.5)
    except requests.ConnectionError:
        pass                       # Ollama isn't running, so nothing is loaded
    except Exception as e:
        raise Problem("I couldn't unload the normal model.") from e


# ---- On and off ----
def resume():
    """When Nova starts: is the coding model still loaded from before? Then coding mode is still on.
    Otherwise Nova's own model would be loaded next to it, and they don't fit together."""
    try:
        if (not _is_open() or _json("daemon", "status", timeout=10)["status"] != "running"
                or not _loaded()):
            return False
    except Exception as e:
        print(f"(coding mode: can't see if the model is still loaded: {e})")
        return False
    gaming.coding = True
    print("(the coding model is still loaded, so coding mode is on)")
    try:
        _unload_ollama()
    except Problem as e:
        print(f"(coding mode: {e} {e.__cause__ or ''})")
    return True


def _start(job, say):
    """The slow part of turning it on, in the background. say(sentences) is called at the end."""
    problem, notes = None, []
    try:
        with gaming.lock:          # not while you're talking to Nova
            if job.is_set():
                return
            _unload_ollama()
            try:
                gaming._switch_whisper(True)
            except Exception as e:
                raise Problem("I couldn't switch Whisper, so I'm keeping the one I had.") from e
        with _work:
            for app in config.CODING_APPS:
                if job.is_set():
                    return
                gaming._try(notes, f"I couldn't open {app}.", gaming._open_app, app)
            _start_lm_studio(job, notes)
        if not job.is_set():       # not with _work: "coding mode off" doesn't have to wait for this
            _read_instructions()
    except _Cancelled:
        return
    except Problem as e:
        print(f"(coding mode: {e} {e.__cause__ or ''})")
        problem = str(e)
    except Exception as e:
        print(f"(coding mode: {e!r})")
        problem = "I couldn't start LM Studio."

    global _job
    with gaming.lock:
        if job.is_set():
            return
        _job = None
        if problem:
            gaming.coding = False
            notes.insert(0, problem)
            gaming._try(notes, "I couldn't switch Whisper, so I'm keeping the one I had.",
                        gaming._switch_whisper, False)
        say([f"Coding mode is {'on' if gaming.coding else 'off'}."] + list(dict.fromkeys(notes)))


def switch_on(say):
    """Start coding mode. Returns the sentences to say now; say(sentences) is called when it's ready."""
    global _job
    with gaming.lock:
        if gaming.coding:
            return ["Starting coding mode." if _job else "Coding mode is on."]
        gaming.on = False          # without loading the normal model
        gaming.coding = True
        _job = threading.Event()
        threading.Thread(target=_start, args=(_job, say), daemon=True).start()
        return ["Starting coding mode."]


def switch_off(whisper=True):
    """Free everything again. Returns the sentences to say. The normal AI model isn't loaded: that
    happens the next time you use Nova. whisper=False leaves Whisper alone (for gaming mode)."""
    global _job, _server, _checked
    problems = []
    with gaming.lock:
        if _job:
            _job.set()
            _job = None
        with _work:
            if _has_appeared() and _is_ours():
                _try_lms("unload", "--all")
                _try_lms("server", "stop")
                gaming._try(problems, "I couldn't close LM Studio.", _close)
        gaming.coding, _server, _checked = False, None, (0.0, None)
        if whisper and not gaming.on:
            gaming._try(problems, "I couldn't switch Whisper, so I'm keeping the one I had.",
                        gaming._switch_whisper, False)
        return ["Coding mode is off."] + problems


# ---- Recognising the command without the AI model ----
# With what Whisper may write instead of "coding". Without accents, because language.plain() removes them.
_CODING = r"(coding|codding|coating|coting|codin|koding|colding|quoting|cody|codeine|code|codes)"
_MODE = (rf"\b({_CODING} (mode|mod|mood)|mod(ul)? (de )?({_CODING}|codare|codat|cod|programare)"
         rf"|mode (de )?({_CODING}|codage|coder|programmation|developpement))\b")


def command(text):
    """ "on" or "off" for a clear "coding mode" command (English, Romanian, French), or None."""
    return gaming.mode_command(text, _MODE, gaming.coding, {"own"})      # "coding mode own" = on
