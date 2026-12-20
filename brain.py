"""STEP 1: the brain. Talks to your local model and decides: answer, or do an action.

Test it on its own:  python brain.py
"""
import json

import requests

import actions
import config

SYSTEM_PROMPT = f"""You are {config.ASSISTANT_NAME}, a friendly voice assistant on the user's PC.
Keep answers short (1-3 sentences) because they are read out loud.
You can do these actions: {", ".join(actions.ACTIONS)}.
Always reply with JSON only, in one of these two shapes:
{{"action": "<one action name from the list>"}}
{{"action": "set_timer", "minutes": <number>}}
{{"action": "play_song", "query": "<song name and artist, as the user said it>"}}
{{"action": "open_app", "app": "<app name as the user said it>"}}
Use open_app for any program that has no dedicated action in the list (for example Claude, Discord, Chrome, VS Code).
Use play_song when the user names a specific song or artist. Use resume_spotify only for "continue / play my music" without a song name.
{{"action": "none", "reply": "<your spoken answer>"}}
Never invent an action that is not in the list."""

history = [{"role": "system", "content": SYSTEM_PROMPT}]

# An action waiting for "yes" (e.g. closing a game). wake.py asks and runs it.
pending_action = None

# Keep the model in the graphics card for 10 minutes after the last use,
# then free the memory again (so games don't stutter).
KEEP_ALIVE = "10m"


def warm_up():
    """Start loading the model into the graphics card while you're still talking."""
    try:
        requests.post(config.OLLAMA_URL.replace("/api/chat", "/api/generate"),
                      json={"model": config.MODEL_NAME, "keep_alive": KEEP_ALIVE},
                      timeout=120)
    except requests.RequestException:
        pass  # not a big deal - think() will load it anyway


def think(user_text):
    """Send what the user said to the model and return what to say back."""
    history.append({"role": "user", "content": user_text})
    response = requests.post(
        config.OLLAMA_URL,
        json={"model": config.MODEL_NAME, "messages": history,
              "stream": False, "format": "json",
              "keep_alive": KEEP_ALIVE},
        timeout=120,
    )
    response.raise_for_status()
    raw = response.json()["message"]["content"]
    history.append({"role": "assistant", "content": raw})

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw  # model didn't give JSON, just say what it wrote

    global pending_action
    action = data.get("action", "none")
    if action in actions.NEEDS_CONFIRM:
        pending_action = action
        game = action.replace("close_game_", "").replace("_", " ")
        return f"Are you sure you want to close {game}? Anything not saved will be lost. Say yes or no."
    if action != "none":
        result = actions.run(action, data.get("minutes"), data.get("query") or data.get("app"))
        return result or "Sorry, I can't do that one."
    return data.get("reply", "Hmm, I'm not sure.")


if __name__ == "__main__":
    print(f"Type to {config.ASSISTANT_NAME} (Ctrl+C to quit)")
    while True:
        print(f"{config.ASSISTANT_NAME}:", think(input("You: ")))
