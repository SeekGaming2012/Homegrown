"""Where does the time go between your last word and Nova's first one? One line in the log for every answer:

(answered 1.9s after you stopped talking: silence 0.8, Whisper 0.3, thinking 0.6, voice 0.1, sound 0.1)
"""
import time

_steps = []      # (name, when it was done), the first one is when you stopped talking


def start(when):
    _steps[:] = [("", when)]


def done(step, extra=0.0):
    """This step is done now, or in `extra` seconds. Does nothing if you didn't ask anything."""
    if _steps:
        _steps.append((step, time.time() + extra))


def answered(extra=0.0):
    """The first word can be heard now, or in `extra` seconds: write the line."""
    done("sound", extra)
    steps = _steps[:]
    forget()
    if steps:
        print(f"(answered {steps[-1][1] - steps[0][1]:.1f}s after you stopped talking: "
              + ", ".join(f"{name} {now - before:.1f}" for (_, before), (name, now) in zip(steps, steps[1:])) + ")")


def forget():
    """There is no answer, or it is finished. A reminder that Nova says later has nothing to do with it."""
    _steps.clear()
