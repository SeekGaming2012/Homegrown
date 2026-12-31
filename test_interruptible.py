"""Tests for interrupting the AI model. Run:  python -m unittest -v test_interruptible

Uses the fakes from test_coding.py, but a real server on this PC, because hanging up has to work for real.
"""
import http.server
import json
import threading
import time
import unittest
from unittest import mock

import requests

import test_coding
import test_nova
from test_coding import QWEN

post, sleep = requests.post, time.sleep       # the other tests replace these by fakes


def setUpModule():
    global brain, clipboard, coding, config, gaming, interruptible, screen, wake
    test_coding.setUpModule()
    wake = test_coding.wake
    import brain, clipboard, coding, config, gaming, interruptible, screen  # noqa: E401


class SlowServer(http.server.ThreadingHTTPServer):
    """Ollama and LM Studio. After sending start, it only stops thinking when Nova hangs up."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), SlowServer.Handler)
        self.start = b""
        self.questions = 0
        self.thinking, self.hung_up = threading.Event(), threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.questions += 1
            if self.server.start:
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(self.server.start), self.server.start))
            self.close_connection = True
            self.server.thinking.set()
            self.connection.settimeout(10)
            try:
                self.connection.recv(1)          # waits until the other side closes the connection
                self.server.hung_up.set()
            except TimeoutError:
                pass
            except OSError:
                self.server.hung_up.set()

        def log_message(self, *args):
            pass


class HangingUp(test_coding.CodingTest):
    """You interrupt Nova while the model is thinking. It must notice at once, and so must the model."""

    def setUp(self):
        super().setUp()
        self.server = SlowServer()
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        url = f"http://127.0.0.1:{self.server.server_port}"
        self.lm.open, self.lm.loaded, self.lm.serving, self.lm.port = True, [QWEN], True, self.server.server_port
        for patch in (mock.patch.object(requests, "post", post),
                      mock.patch.object(config, "OLLAMA_URL", url + "/api/chat"),
                      mock.patch.object(wake, "speak", lambda text, lang="en": self.said.append(text)),
                      mock.patch.object(wake, "_InterruptWatcher", mock.MagicMock()),
                      mock.patch.object(wake, "_warm_up"),
                      mock.patch.object(wake, "listen", lambda *args, **kwargs: self.replies.pop(0)),
                      mock.patch.object(clipboard, "get_text", return_value="a + b"),
                      mock.patch.object(clipboard, "set_text"),
                      mock.patch.object(screen, "_screenshot_jpeg", return_value="jpg")):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(wake.mouth.STOP.clear)

    def interrupt(self, command):
        """Say a command, and "Hey Nova, stop" once the model is thinking about it."""
        self.server.thinking.clear()
        self.server.hung_up.clear()
        self.server.questions = 0
        self.said.clear()
        wake.mouth.STOP.clear()
        interrupted = []

        def hey_nova():
            self.server.thinking.wait(5)
            sleep(0.2)                      # time to say what it has already
            interrupted.append(time.monotonic())
            wake.mouth.STOP.set()

        threading.Thread(target=hey_nova, daemon=True).start()
        self.replies = [command, "stop"]
        with gaming.lock:
            wake.handle_command(test_nova.FakeStream())
        self.assertLess(time.monotonic() - interrupted[0], 2)
        self.assertEqual(self.replies, [])
        self.assertTrue(self.server.hung_up.wait(2), "the model is still thinking")
        sleep(0.1)
        self.assertEqual(self.server.questions, 1)          # it isn't asked again

    def model_says(self, action):
        def ask(extra=None):
            yield json.dumps(action)
        return ask

    def test_question(self):
        ollama = json.dumps({"message": {"content": '{"action": "none", "reply": "One. Tw'}}).encode() + b"\n"
        qwen = b"data: " + json.dumps({"choices": [{"delta": {"content": '{"action": "none", "reply": "One. Tw'}}]
                                       }).encode() + b"\n\n"
        for gaming.coding, start in ((False, ollama), (True, qwen)):
            with self.subTest("before the answer", coding=gaming.coding):
                self.server.start = b""
                before = list(brain.history)
                self.interrupt("Tell a story")
                self.assertEqual((self.said, brain.history), ([], before))
            with self.subTest("halfway", coding=gaming.coding):
                self.server.start = start
                self.interrupt("Tell a story")
                self.assertEqual(self.said, ["One."])
                self.assertEqual([m["role"] for m in brain.history[-2:]], ["user", "assistant"])

    def test_screen_and_clipboard(self):
        for gaming.coding in (False, True):
            for action in ("look_at_screen", "use_clipboard"):
                with self.subTest(action=action, coding=gaming.coding), \
                        mock.patch.object(brain, "_ask_model", self.model_says({"action": action})):
                    before = list(brain.history)
                    self.interrupt("Have a look")
                    self.assertEqual((self.said, brain.history), ([], before))
        clipboard.set_text.assert_not_called()             # you can still paste what you copied

    def test_what_is_done_stays_done(self):
        """Interrupted while the answer is being translated: the model must know that the timer is set."""
        wake.ears.last_language = "ro"
        with mock.patch.object(brain, "_ask_model", self.model_says({"action": "tell_time"})), \
                mock.patch.object(brain.actions, "run", return_value="Something not in phrases.py."):
            self.interrupt("Do it")
        self.assertEqual(json.loads(brain.history[-1]["content"])["result"], "Something not in phrases.py.")

    def test_lm_studio_does_not_react(self):
        """Before every question, Nova asks LM Studio which model is loaded. That can hang too."""
        gaming.coding, hangs = True, threading.Event()
        self.addCleanup(hangs.set)
        with mock.patch.object(coding, "_loaded", lambda: hangs.wait(5) and {"identifier": QWEN}):
            threading.Timer(0.2, wake.mouth.STOP.set).start()
            self.replies = ["Tell a story", "stop"]
            started = time.monotonic()
            with gaming.lock:
                wake.handle_command(test_nova.FakeStream())
            self.assertLess(time.monotonic() - started, 2)
            hangs.set()                                    # now it is too late to ask the question
            sleep(0.3)
        self.assertEqual((self.server.questions, self.said), (0, []))

    def test_server_address_is_kept(self):
        """Hanging up looks like a connection problem. If Nova looked the address up again, your next question would wait."""
        gaming.coding = True
        self.interrupt("Tell a story")
        self.assertIsNotNone(coding._server)


class Pieces(unittest.TestCase):
    def test_errors_and_answers(self):
        def broken():
            yield 1
            raise ValueError("no")

        got = []
        with self.assertRaisesRegex(ValueError, "no"):
            for piece in interruptible.pieces(broken()):
                got.append(piece)
        self.assertEqual(got, [1])
        self.assertIsNone(interruptible.wait(lambda: None))
        self.assertEqual(interruptible.wait(max, 1, 2), 2)
        self.assertFalse(interruptible.hung_up())


if __name__ == "__main__":
    unittest.main()
