"""Tests that Nova stays offline, private and careful. Run:  python -m unittest -v test_privacy

Uses the same fakes as test_nova.py.
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import requests

import test_nova
from test_nova import NovaTest


def setUpModule():
    global actions, brain, coding, config, gaming, wake
    test_nova.setUpModule()
    import actions, brain, coding, config, gaming  # noqa: E401
    wake = test_nova.wake


class _Server(BaseHTTPRequestHandler):
    """Answers like Ollama and LM Studio, and remembers that it was asked."""

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        self.server.asked.append(self.path)
        answer = '{"action": "none", "reply": "Hi."}'
        self._send({"message": {"content": answer}, "done": True, "choices": [{"message": {"content": answer}}]})

    def do_GET(self):
        self.server.asked.append(self.path)
        self._send({"models": []})

    def _send(self, data):
        body = json.dumps(data).encode() + b"\n"
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class StaysOnThisPc(unittest.TestCase):
    def server(self):
        server = HTTPServer(("127.0.0.1", 0), _Server)
        server.asked = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_questions_never_go_through_a_proxy(self):
        """Real requests, with a proxy set on the PC. The proxy must not see any of them."""
        model, proxy = self.server(), self.server()
        address = f"http://127.0.0.1:{proxy.server_port}"
        no_settings = {name: "" for name in ("NO_PROXY", "no_proxy")}
        with mock.patch.dict("os.environ", {"HTTP_PROXY": address, "http_proxy": address, "ALL_PROXY": address,
                                            **no_settings}), \
                mock.patch.object(config, "OLLAMA_URL", f"http://127.0.0.1:{model.server_port}/api/chat"), \
                mock.patch.object(coding, "_server", f"http://127.0.0.1:{model.server_port}/v1/chat/completions"), \
                mock.patch.object(coding, "_loaded", return_value={"identifier": "qwen"}), \
                mock.patch("builtins.print"):
            requests.post(config.OLLAMA_URL, json={}, timeout=5)
            self.assertEqual((len(proxy.asked), len(model.asked)), (1, 0))      # this is what Python does by itself
            proxy.asked.clear()
            brain.think_stream("Hello", lambda sentence: None)
            brain.warm_up()
            gaming.ask("Hello")
            coding.ask("Hello")
            coding._unload_ollama()
        self.assertEqual(proxy.asked, [])
        self.assertEqual(model.asked, ["/api/chat", "/api/generate", "/api/chat", "/v1/chat/completions",
                                       "/api/ps", "/api/ps"])


class Log(NovaTest):
    def test_no_screen_or_clipboard_in_the_log(self):
        """What you copied can be a password or a private message, and the log is kept for a long time."""
        self.model = {"Read what I copied": '{"action": "use_clipboard", "query": "read"}',
                      "Read my screen": '{"action": "look_at_screen", "query": "read"}',
                      "Hello": '{"action": "none", "reply": "Hi there."}'}
        self.replies = list(self.model)
        with mock.patch.object(brain.clipboard, "ask", return_value="It says swordfish."), \
                mock.patch.object(brain.screen, "look", return_value="It shows swordfish."):
            self.assertRaises(KeyboardInterrupt, wake.run_forever)
        self.assertEqual(self.said, ["It says swordfish.", "It shows swordfish.", "Hi there."])
        self.assertNotIn("swordfish", self.log.getvalue())
        self.assertIn("Hi there.", self.log.getvalue())

    def test_the_log_is_not_kept_forever(self):
        def start(text):
            with wake._open_log() as log:
                log.write(text)

        def read(name):
            with open(name, encoding="utf-8") as f:
                return f.read()

        start("first")
        start(", second")
        self.assertEqual(read("homegrown.log"), "first, second")        # small: just goes on
        with mock.patch.object(wake, "MAX_LOG", 5):
            start("third time")
            self.assertEqual((read("homegrown.old.log"), read("homegrown.log")), ("first, second", "third time"))
            start("fourth")
        self.assertEqual((read("homegrown.old.log"), read("homegrown.log")), ("third time", "fourth"))


class Careful(unittest.TestCase):
    def test_never_opens_an_uninstaller(self):
        apps = [{"Name": name, "AppID": name} for name in (
            "Uninstall Krita", "Dezinstalare Krita", "Dezinstalați Krita", "Désinstaller Krita",
            "Désinstallation de Krita", "Blender")]
        with mock.patch.dict(actions._installed_apps, clear=True), mock.patch("builtins.print"), \
                mock.patch("subprocess.run", return_value=mock.Mock(stdout=json.dumps(apps))):
            self.assertEqual(actions.open_app("Krita"), "I couldn't find an app called Krita.")
            self.assertEqual(actions.open_app("Blender"), "Opening Blender.")


if __name__ == "__main__":
    unittest.main()
