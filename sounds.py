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

import timing

RATE = 22050
WAKE_UP_SILENCE = 0.8   # seconds of near-silence before a sound if the headphones may be asleep
TAIL_SILENCE = 0.5      # seconds of silence after a sound, so the next one doesn't cut it off
ASLEEP_AFTER = 2.0      # headphones may be asleep after this many seconds of quiet
STAY_AWAKE = 30         # with awake=True: keep them awake this many seconds, so the next sound can start at once
VOLUME = 0.35
STUCK_AFTER = 10        # a speaker that needs this many seconds more than the sound is long, has stopped working

_lock = threading.Lock()
_last_end = 0.0         # in the future while the headphones are being kept awake
_cache = {}
speaking = False        # is a voice playing right now, and not a beep?


def _almost_silence(rate, seconds):
    """Not pure digital silence: some headphones ignore that and stay asleep.
    A tiny bit of noise (far too quiet to hear) wakes them up reliably."""
    return (np.random.randn(int(rate * seconds)) * 0.0005).astype(np.float32)


def play(audio, rate, stop_event=None, tail=TAIL_SILENCE, awake=False):
    """Play float audio (-1..1) and `tail` seconds of silence. Waits until done.
    awake: afterwards, keep the headphones awake in the background until the next sound.
    Returns False if stop_event cut it off."""
    global _last_end, speaking
    with _lock:
        kept_awake = _last_end > time.time()
        if kept_awake and not sd.get_stream().active:       # not any more: they were disconnected
            kept_awake, _last_end = False, 0.0
        lead = 0.0
        if time.time() - _last_end > ASLEEP_AFTER:
            lead = WAKE_UP_SILENCE
            audio = np.concatenate([_almost_silence(rate, lead), audio.astype(np.float32)])
        # A short quiet tail: Windows still has the last bit of sound in its buffers when
        # playback "ends", and the next sound would cut it off. Now it only cuts the tail.
        silence = np.zeros(int(rate * tail), dtype=np.float32)
        audio = np.concatenate([audio.astype(np.float32), silence])
        seconds = len(audio) / rate
        if awake:
            audio = np.concatenate([audio, _almost_silence(rate, STAY_AWAKE)])
        if kept_awake:
            sd.get_stream().abort()     # that silence is still playing. Without this, play() waits for its last bit
        sd.play(audio, rate)
        if stop_event is not None:      # speech
            timing.answered(lead)
        end = time.monotonic() + seconds
        give_up = end + STUCK_AFTER
        finished = True
        speaking = stop_event is not None
        try:
            while sd.get_stream().active and not (awake and time.monotonic() >= end):
                if stop_event is not None and stop_event.is_set():
                    sd.stop()
                    finished = False
                    break
                if time.monotonic() > give_up:      # unplugged halfway: Windows may never say that it's done
                    sd.stop()
                    raise sd.PortAudioError("the speaker stopped working")
                time.sleep(0.03)
        finally:
            speaking = False
        _last_end = time.time() + (STAY_AWAKE if awake else 0)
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


def beep(*tones, tail=TAIL_SILENCE, awake=False):
    """Play one or more (frequency, milliseconds) tones, e.g. beep((880, 150))."""
    key = tuple(tones)
    if key not in _cache:
        _cache[key] = _make_tones(tones)
    play(_cache[key], RATE, tail=tail, awake=awake)
