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
{{"action": "none", "reply": "<your spoken answer>"}}
Never invent an action that is not in the list."""

history = [{"role": "system", "content": SYSTEM_PROMPT}]


def think(user_text):
    """Send what the user said to the model and return what to say back."""
    history.append({"role": "user", "content": user_text})
    response = requests.post(
        config.OLLAMA_URL,
        json={"model": config.MODEL_NAME, "messages": history,
              "stream": False, "format": "json"},
        timeout=120,
    )
    response.raise_for_status()
    raw = response.json()["message"]["content"]
    history.append({"role": "assistant", "content": raw})

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw  # model didn't give JSON, just say what it wrote

    action = data.get("action", "none")
    if action != "none":
        result = actions.run(action, data.get("minutes"))
        return result or "Sorry, I can't do that one."
    return data.get("reply", "Hmm, I'm not sure.")


if __name__ == "__main__":
    print(f"Type to {config.ASSISTANT_NAME} (Ctrl+C to quit)")
    while True:
        print(f"{config.ASSISTANT_NAME}:", think(input("You: ")))
