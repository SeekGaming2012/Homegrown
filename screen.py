"""Lets Nova look at your screen when you ask ("what does this error say?").

It takes ONE screenshot, only when you ask, and sends it to your local model.
Nothing leaves your PC. Needs a model that can see images (gemma4 can).
"""
import base64
import io

import gaming

MAX_SIZE = 1600     # the screenshot is shrunk to this width/height: faster, still readable


def _screenshot_jpeg():
    from PIL import ImageGrab
    image = ImageGrab.grab()                       # the main screen
    image.thumbnail((MAX_SIZE, MAX_SIZE))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def _say(text):
    """One of Nova's own sentences, in the language you speak."""
    import brain            # imported here because brain.py imports this file
    return brain.translate(text, brain._lang)


def look(question, language_name="English"):
    """Take a screenshot and answer the question about it, out loud-friendly."""
    try:
        image = _screenshot_jpeg()
    except Exception as e:
        print("(screenshot failed:", e, ")")
        return _say("I couldn't take a screenshot.")
    question = question or "What is on my screen?"
    prompt = (f"This is a screenshot of the user's screen. {question}\n"
              f"Answer in {language_name}, in at most 4 short sentences, because it is read "
              "out loud. No lists, no markdown, no emojis. If you can't read something, say so.")
    try:
        return gaming.ask(prompt, images=[image]) or _say("I couldn't make sense of the screen.")
    except Exception as e:
        print("(screen question failed:", e, ")")
        return _say("I couldn't look at the screen right now.")
