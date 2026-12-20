"""Lets Nova look at your screen when you ask ("what does this error say?").

It takes ONE screenshot, only when you ask, and sends it to your local model.
Nothing leaves your PC. Needs a model that can see images (gemma4 can).
"""
import base64
import io

import requests

import config

MAX_SIZE = 1600     # the screenshot is shrunk to this width/height: faster, still readable


def _screenshot_jpeg():
    from PIL import ImageGrab
    image = ImageGrab.grab()                       # the main screen
    image.thumbnail((MAX_SIZE, MAX_SIZE))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def look(question, language_name="English", options=None, keep_alive="10m"):
    """Take a screenshot and answer the question about it, out loud-friendly."""
    try:
        image = _screenshot_jpeg()
    except Exception as e:
        print("(screenshot failed:", e, ")")
        return "I couldn't take a screenshot."
    question = question or "What is on my screen?"
    prompt = (f"This is a screenshot of the user's screen. {question}\n"
              f"Answer in {language_name}, in at most 4 short sentences, because it is read "
              "out loud. No lists, no markdown. If you can't read something, say so.")
    try:
        r = requests.post(config.OLLAMA_URL, timeout=120, json={
            "model": config.MODEL_NAME, "stream": False, "think": False,
            "keep_alive": keep_alive, "options": options or {},
            "messages": [{"role": "user", "content": prompt, "images": [image]}]})
        r.raise_for_status()
        return r.json()["message"]["content"].strip() or "I couldn't make sense of the screen."
    except Exception as e:
        print("(screen question failed:", e, ")")
        return "I couldn't look at the screen right now."
