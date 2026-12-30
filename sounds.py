"""Everything Nova plays: beeps and speech. Works well with Bluetooth headphones.

Bluetooth headphones go to sleep when nothing is playing and need a moment to
wake up, so the start of a sound gets swallowed. If nothing was played for a
while, a little silence is played first to wake them up.
All sound goes through one place, so a beep never cuts off speech.
"""
import threading
import time

import numpy as np
import sounddevice as sd

RATE = 22050
WAKE_UP_SILENCE = 0.8   # seconds of near-silence before a sound if the headphones may be asleep
TAIL_SILENCE = 0.5      # seconds of silence after a sound, so the next one doesn't cut it off
ASLEEP_AFTER = 2.0      # headphones may be asleep after this many seconds of quiet
VOLUME = 0.35
STUCK_AFTER = 10        # a speaker that needs this many seconds more than the sound is long, has stopped working

_lock = threading.Lock()
_last_end = 0.0
_cache = {}


def play(audio, rate, stop_event=None, tail=TAIL_SILENCE):
    """Play float audio (-1..1) and `tail` seconds of silence. Waits until done.
    Returns False if stop_event cut it off."""
    global _last_end
    with _lock:
        if time.time() - _last_end > ASLEEP_AFTER:
            # Not pure digital silence: some headphones ignore that and stay asleep.
            # A tiny bit of noise (far too quiet to hear) wakes them up reliably.
            lead = (np.random.randn(int(rate * WAKE_UP_SILENCE)) * 0.0005).astype(np.float32)
            audio = np.concatenate([lead, audio.astype(np.float32)])
        # A short quiet tail: Windows still has the last bit of sound in its buffers when
        # playback "ends", and the next sound would cut it off. Now it only cuts the tail.
        silence = np.zeros(int(rate * tail), dtype=np.float32)
        audio = np.concatenate([audio.astype(np.float32), silence])
        sd.play(audio, rate)
        give_up = time.monotonic() + len(audio) / rate + STUCK_AFTER
        finished = True
        while sd.get_stream().active:
            if stop_event is not None and stop_event.is_set():
                sd.stop()
                finished = False
                break
            if time.monotonic() > give_up:      # unplugged halfway: Windows may never say that it's done
                sd.stop()
                raise sd.PortAudioError("the speaker stopped working")
            time.sleep(0.03)
        _last_end = time.time()
        return finished


def _make_tones(tones):
    parts = []
    for freq, ms in tones:
        t = np.arange(int(RATE * ms / 1000)) / RATE
        tone = np.sin(2 * np.pi * freq * t) * VOLUME
        fade = min(len(tone) // 4, int(RATE * 0.01))        # 10 ms fade in/out, no clicks
        if fade:
            ramp = np.linspace(0, 1, fade)
            tone[:fade] *= ramp
            tone[-fade:] *= ramp[::-1]
        parts.append(tone)
    return np.concatenate(parts).astype(np.float32)


def beep(*tones, tail=TAIL_SILENCE):
    """Play one or more (frequency, milliseconds) tones, e.g. beep((880, 150))."""
    key = tuple(tones)
    if key not in _cache:
        _cache[key] = _make_tones(tones)
    play(_cache[key], RATE, tail=tail)
