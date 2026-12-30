"""Record yourself saying "Hey Nova", to train and to test the wake word.

    python training/record.py train     about 20 minutes, used for training
    python training/record.py test      about 15 minutes, on ANOTHER day, only used for measuring

Quit Nova first, or it wakes up every time. It uses the same mic as Nova (INPUT_DEVICE in config.py).
Press Ctrl+C to stop. Start it again and it continues where you were.
"""
import os
import sys
import time

import numpy as np

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)

from audio import RATE, RECORDINGS, find_speech, save  # noqa: E402

# (name, what to do, how many times)
HEY = {
    "train": [("normal", "Sit where you always sit and say it the way you normally do", 25),
              ("far", "Stand 2 to 3 metres from the mic", 15),
              ("quiet", "Say it quietly, as if someone is asleep", 15),
              ("fast", "Say it quickly", 15),
              ("lazy", "Say it lazily, half mumbled, or while turned away from the mic", 10)],
    "test": [("normal", "Sit where you always sit and say it the way you normally do", 10),
             ("far", "Stand 2 to 3 metres from the mic", 10),
             ("quiet", "Say it quietly, as if someone is asleep", 5),
             ("fast", "Say it quickly", 5),
             ("music", "Turn on music or a game at your usual volume, on your speakers", 10)],
}

NEAR = ("Hey Nora. Hey Noah. Hey Nola. Hey, no. Hey, now. Nova. Hey, over there. Supernova. "
        "Hey Google. Hey Jarvis. Hello Nova. Nova is my assistant. Bossa nova. Casanova.")
# (name, what to do, minutes)
LONG = {
    "train": [("talk_near", "Read these out loud, again and again, in a different order: " + NEAR, 3),
              ("talk_free", "Talk or read something out loud, in all the languages you speak", 5),
              ("room_1", "Don't talk. Play a game, music or a video on your speakers", 5)],
    "test": [("talk_near", "Read these out loud, again and again, in a different order: " + NEAR, 2),
             ("talk_free", "Talk or read something else than last time, in all your languages", 5),
             ("room_1", "Don't talk. Play another game, music or video than last time", 5)],
}
SECONDS = 3       # per "Hey Nova"


def problem(audio, music=False):
    """What is wrong with this take, or None if it's good."""
    peak = np.abs(audio.astype(np.int32)).max()
    if peak >= 32700:
        return "too loud, the sound is distorted. Move back a little"
    if peak < 60:
        return "the mic heard nothing. Is it muted?"
    if music:                 # the speech can't be told apart from the music
        return None
    speech = find_speech(audio)
    if speech is None:
        return "I couldn't hear you"
    seconds = (speech[1] - speech[0]) / RATE
    if seconds < 0.3:
        return "that was too short"
    if seconds > 1.8:
        return "there was other noise, or you said more than Hey Nova"
    if speech[1] > len(audio) - RATE // 20:
        return "you were too late"
    return None


def main(session):
    import sounddevice as sd
    import ears
    import sounds

    device = ears._input_device()
    folder = os.path.join(RECORDINGS, session)

    def record(seconds):
        audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16", device=device)
        sd.wait()
        return audio[:, 0]

    print("After every beep, say \"Hey Nova\" once. Only that, nothing after it.")
    for name, how, count in HEY[session]:
        paths = [os.path.join(folder, f"hey_{name}_{i:02d}.wav") for i in range(count)]
        todo = [p for p in paths if not os.path.exists(p)]
        if not todo:
            continue
        input(f"\n{how}. {len(todo)} times.\nPress Enter, then you have 5 seconds to get ready. ")
        time.sleep(5)
        while todo:
            print(f"[{count - len(todo) + 1}/{count}] Hey Nova")
            sounds.beep((880, 100))
            audio = record(SECONDS)
            wrong = problem(audio, music=name == "music")
            if wrong:
                print(f"    Again: {wrong}.")
            else:
                save(todo.pop(0), audio)

    print("\nNow the sounds that must NOT wake Nova. Never say \"Hey Nova\" in this part.")
    for name, how, minutes in LONG[session]:
        path = os.path.join(folder, f"{name}.wav")
        if os.path.exists(path):
            continue
        input(f"\n{how}.\n{minutes} minutes. Press Enter to start. ")
        audio = record(minutes * 60)
        save(path, audio)
        print("Saved.")
    print(f"\nDone. Everything is in {folder}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in HEY:
        sys.exit(__doc__)
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue.")
