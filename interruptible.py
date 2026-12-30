"""Like requests, but "Hey Nova" and F9 also work while the AI model hasn't answered yet.

Python can't stop waiting for an answer halfway. So another thread waits, and Nova only looks
now and then if that has something, or if you interrupted it.
"""
import queue
import threading

import requests
from requests import RequestException  # noqa: F401 - for brain.py

import gaming

LOOK_EVERY = 0.1        # seconds


class _Answer:
    """The parts of a requests answer that Nova uses for an answer that comes in pieces."""

    def __init__(self, url, options):
        self._lines = queue.Queue(maxsize=1)
        self._stopped = threading.Event()
        threading.Thread(target=self._wait, args=(url, options), daemon=True).start()

    def _wait(self, url, options):
        try:
            # The first piece comes when the model has loaded. Gaming and coding mode wait for that with this
            # lock, or a question you interrupted could still load the big model after they unloaded it.
            with gaming.loading:
                if self._stopped.is_set():
                    return
                response = requests.post(url, **options)
            with response:                              # leaving this stops the model too
                response.raise_for_status()
                for line in response.iter_lines():
                    if not self._put(line):
                        return
            self._put(None)
        except Exception as e:
            self._put(e)

    def _put(self, item):
        """Hand over a line, an error, or None for the end. False if nobody is waiting any more."""
        while not self._stopped.is_set():
            try:
                self._lines.put(item, timeout=LOOK_EVERY)
                return True
            except queue.Full:
                pass
        return False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._stopped.set()

    def raise_for_status(self):
        pass                        # _wait does it, and iter_lines passes the error on

    def iter_lines(self):
        import brain                # imported here because brain.py imports this file
        while True:
            try:
                item = self._lines.get(timeout=LOOK_EVERY)
            except queue.Empty:
                if brain.interrupted():
                    raise brain.Interrupted from None
                continue
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item


def post(url, **options):
    return _Answer(url, options) if options.get("stream") else requests.post(url, **options)
