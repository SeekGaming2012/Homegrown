"""STEP 4: everything together. Ears -> brain -> mouth.

Run:  python assistant.py
"""
import brain
import config
from ears import listen
from mouth import speak

print(f"{config.ASSISTANT_NAME} is ready. Press Enter to talk, Ctrl+C to quit.")
while True:
    input()
    heard = listen()
    if not heard:
        print("(didn't catch that)")
        continue
    print("You:", heard)
    answer = brain.think(heard)
    print(f"{config.ASSISTANT_NAME}:", answer)
    speak(answer)
