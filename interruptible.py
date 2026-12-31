"""Lets "Hey Nova" and F9 interrupt the AI model while it hasn't answered yet.

Python can't stop waiting for an answer halfway. So another thread waits, and Nova only looks
now and then if that has something, or if you interrupted it. Then Nova hangs up, so the model stops
working on the old question and has time for your next one.
"""
import contextlib
import queue
import socket
import threading

import requests
from requests import RequestException  # noqa: F401 - for brain.py
from urllib3.connection import HTTPConnection
from urllib3.connectionpool import HTTPConnectionPool

import gaming

LOOK_EVERY = 0.1        # seconds

_this_thread = threading.local()        # .call: the _Call that this thread is waiting for


class HungUp(Exception):
    """You interrupted Nova, so nobody waits for this answer any more."""


class _Call:
    """A question to the model that Nova can hang up on, also while it is waiting for the answer."""

    def __init__(self):
        self.ended = threading.Event()
        self._sockets = []

    def connected(self, sock):
        self._sockets.append(sock)
        if self.ended.is_set():          # too late: don't ask it any more
            raise HungUp

    def hang_up(self):
        self.ended.set()
        for sock in self._sockets:
            with contextlib.suppress(OSError):       # closed already
                sock.shutdown(socket.SHUT_RDWR)


class _Connection(HTTPConnection):
    def connect(self):
        super().connect()
        if call := getattr(_this_thread, "call", None):
            call.connected(self.sock)


HTTPConnectionPool.ConnectionCls = _Connection       # requests uses it for every http:// address


def hung_up():
    """Did you interrupt Nova while this thread was waiting for the model? Then don't try again."""
    call = getattr(_this_thread, "call", None)
    return call is not None and call.ended.is_set()


def pieces(source):
    """Everything from source, a generator that asks the model, piece by piece. It runs in another
    thread, so this raises brain.Interrupted as soon as you interrupt Nova."""
    import brain                # imported here because brain.py imports this file
    call, items = _Call(), queue.Queue(maxsize=1)

    def put(kind, item=None):
        while not call.ended.is_set():
            with contextlib.suppress(queue.Full):
                return items.put((kind, item), timeout=LOOK_EVERY)
        raise HungUp

    def get():
        while not brain.interrupted():
            with contextlib.suppress(queue.Empty):
                return items.get(timeout=LOOK_EVERY)
        raise brain.Interrupted

    def ask():
        _this_thread.call = call
        try:
            with contextlib.closing(source):         # closing it stops the model too
                for piece in source:
                    put("piece", piece)
            put("end")
        except BaseException as e:
            with contextlib.suppress(HungUp):        # then nobody wants to know
                put("error", e)

    threading.Thread(target=ask, daemon=True).start()
    try:
        while True:
            kind, item = get()
            if kind == "error":
                raise item
            if kind == "end":
                return
            yield item
    finally:
        call.hang_up()


def wait(ask, *args, **kwargs):
    """What ask(*args) returns, but raises brain.Interrupted as soon as you interrupt Nova."""
    def answer():
        yield ask(*args, **kwargs)

    with contextlib.closing(pieces(answer())) as only_one:
        return next(only_one)


def _lines(url, options):
    # The first piece comes when the model has loaded. Gaming and coding mode wait for that with this
    # lock, or a question you interrupted could still load the big model after they unloaded it.
    with gaming.loading:
        if hung_up():
            return
        response = requests.post(url, **options)
    with response:
        response.raise_for_status()
        yield from response.iter_lines()


class _Answer:
    """The parts of a requests answer that Nova uses for an answer that comes in pieces."""

    def __init__(self, url, options):
        self._lines = pieces(_lines(url, options))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._lines.close()

    def raise_for_status(self):
        pass                        # _lines does it, and iter_lines passes the error on

    def iter_lines(self):
        return self._lines


def post(url, **options):
    return _Answer(url, options) if options.get("stream") else requests.post(url, **options)
