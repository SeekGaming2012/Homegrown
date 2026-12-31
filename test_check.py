"""Tests for check.py. Run:  python -m unittest -v test_check

Everything it looks at is faked: the libraries, the microphone, Ollama and LM Studio. Nothing is downloaded.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

import check
import config

VOICE = "models/en_US-lessac-medium.onnx"
MIC = {"name": "Microphone (HyperX SoloCast)", "hostapi": 0, "max_input_channels": 1, "max_output_channels": 0}
SPEAKER = {"name": "Speakers (Realtek)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2}
MIXER = {**MIC, "name": "Stereo Mix (Realtek)"}


class PortAudioError(Exception):
    pass


class CheckTest(unittest.TestCase):
    def setUp(self):
        check.missing.clear()
        check.offers.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.answers = []                      # what you type. After the last one: nobody is there
        self.questions = []
        self.patch("builtins.input", self.answer)
        self.patch("sys.argv", ["check.py"])

    def patch(self, target, new):
        patcher = mock.patch(target, new)
        patcher.start()
        self.addCleanup(patcher.stop)
        return new

    def fake(self, **modules):
        patcher = mock.patch.dict(sys.modules, {name: types.SimpleNamespace(**m) for name, m in modules.items()})
        patcher.start()
        self.addCleanup(patcher.stop)

    def answer(self, question):
        self.questions.append(question)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def report(self, func, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.result = func(*args)
        return out.getvalue()

    # ---- asking ----
    def test_only_a_clear_yes_counts(self):
        self.answers = ["y", "YES", " da ", "oui", "", "n", "maybe", "yes but not now"]
        with contextlib.redirect_stdout(io.StringIO()):
            said = [check.ask("Download it?") for _ in range(9)]          # the last time nobody is there
        self.assertEqual(said, [True] * 4 + [False] * 5)

    def test_nothing_is_done_without_a_yes(self):
        download = mock.Mock()
        check.offers += [("Download A?", download), ("Download B?", download)]
        self.report(check.fix_what_you_want)
        self.assertEqual(self.result, (False, ["Download A?", "Download B?"]))
        download.assert_not_called()

    def test_what_you_refused_or_what_failed_is_not_asked_again(self):
        works, fails = mock.Mock(return_value=True), mock.Mock(return_value=False)
        breaks = mock.Mock(side_effect=OSError("no net"))
        check.offers += [("Old?", works), ("A?", works), ("B?", fails), ("C?", breaks), ("D?", works)]
        sys.argv.append("Old?")
        self.answers = ["y", "y", "y", "n"]
        out = self.report(check.fix_what_you_want)
        self.assertEqual(self.result, (True, ["Old?", "B?", "C?", "D?"]))
        self.assertEqual(works.call_count, 1)
        self.assertIn("no net", out)

    # ---- Python and its libraries ----
    def test_python_version(self):
        for version, status in (((3, 14, 11), check.READY), ((3, 15, 3), check.NOTE), ((3, 11, 0), check.MISSING)):
            with mock.patch.object(sys, "version_info", version):
                self.assertIn(f"[{status}]", self.report(check.check_python))

    def libraries(self, versions, import_module=lambda name: None):
        def version(name):
            if name not in versions:
                raise check.importlib.metadata.PackageNotFoundError(name)
            return versions[name]
        with open("requirements.txt", "w") as f:
            f.write("# tested together\nrequests==2.0\npiper-tts==1.0\n")
        with (mock.patch.object(check.importlib.metadata, "version", version),
              mock.patch.object(check.importlib, "import_module", import_module)):
            return self.report(check.check_libraries)

    def test_libraries(self):
        imported = []
        out = self.libraries({"requests": "2.0", "piper-tts": "1.0"}, imported.append)
        self.assertTrue(self.result)
        self.assertEqual(imported, ["requests", "piper"])
        self.assertNotIn("tested", out)
        self.assertIn("requests 2.1 (tested: 2.0)", self.libraries({"requests": "2.1", "piper-tts": "1.0"}))
        self.assertTrue(self.result)

    def test_missing_libraries_are_offered(self):
        for version, offers in (((3, 14, 0), 1), ((3, 15, 0), 0)):       # they can't be installed on a newer Python
            check.offers.clear()
            with mock.patch.object(sys, "version_info", version):
                out = self.libraries({"requests": "2.0"})
            self.assertFalse(self.result)
            self.assertIn("Python libraries: piper-tts", out)
            self.assertEqual(len(check.offers), offers)
            self.assertEqual("py -V:3.14 check.py" in out, not offers)
            self.assertEqual("pip install" in out, bool(offers))

    def test_library_that_does_not_start(self):
        def broken(name):
            raise ImportError("DLL load failed while importing _ext: The specified module could not be found.")
        out = self.libraries({"requests": "2.0", "piper-tts": "1.0"}, broken)
        self.assertFalse(self.result)
        self.assertIn("vc_redist.x64.exe", out)
        self.assertEqual(check.offers, [])

    # ---- sound ----
    def sound(self, *devices, wanted="auto", **sd):
        def query_devices(device=None, kind=None):
            return next(d for d in devices if d["max_output_channels"]) if kind == "output" else \
                devices[device] if device is not None else list(devices)
        self.fake(sounddevice={"query_devices": query_devices, "default": types.SimpleNamespace(hostapi=-1),
                               "PortAudioError": PortAudioError, **sd},
                  ears={"_mic_score": lambda name: None if "Mix" in name else 1, "SAMPLE_RATE": 16000,
                        "_input_device": lambda: 0},
                  sounds={"beep": mock.Mock()})
        return types.SimpleNamespace(INPUT_DEVICE=wanted)

    def test_sound_devices(self):
        out = self.report(check.check_sound_devices, self.sound(MIC, SPEAKER, {**MIC, "name": "twice", "hostapi": 1}))
        self.assertTrue(self.result)
        self.assertIn("Microphone: Microphone (HyperX SoloCast)\n", out)
        self.assertIn("headphones: Speakers (Realtek)", out)
        self.assertIn('called "Yeti"', self.report(check.check_sound_devices, self.sound(MIC, SPEAKER, wanted="Yeti")))
        self.assertTrue(self.result)
        long = {**MIC, "name": "Microphone (HyperX SoloCast Wireless)", "hostapi": 1}      # cut off in the default one
        for wanted in ("solocast wireless", "AUTO", None):
            out = self.report(check.check_sound_devices, self.sound(MIC, SPEAKER, long, wanted=wanted))
            self.assertNotIn("[note]", out)

    def test_no_sound_devices(self):
        for devices, words in (([], "Windows doesn't see one"), ([MIXER, SPEAKER], "Windows only sees: Stereo Mix")):
            self.assertIn(words, self.report(check.check_sound_devices, self.sound(*devices)))
            self.assertFalse(self.result)

    def test_sound_test(self):
        for loudest, answer, words in ((0.0, "y", "only silence"), (0.005, "y", "almost nothing"),
                                       (0.3, "y", "The speaker works"), (0.3, "n", "The beep wasn't heard")):
            check.missing.clear()
            self.answers = [answer]
            self.sound(MIC, SPEAKER, rec=lambda *a, **k: np.full((9, 1), loudest, np.float32), wait=lambda: None)
            self.assertIn(words, self.report(check.test_sound))
            self.assertEqual(len(check.missing), (loudest == 0) + (answer == "n"))

    def test_sound_test_with_a_broken_microphone(self):
        self.answers = ["y"]
        self.sound(MIC, SPEAKER, rec=mock.Mock(side_effect=PortAudioError("Unanticipated host error")))
        self.assertIn("Privacy & security", self.report(check.test_sound))

    # ---- Ollama ----
    def ollama(self, models=None, sees=True, installed=True):
        def answer(config, path, body=None):
            if models is None:
                raise OSError("refused")
            return {"models": [{"name": m} for m in models]} if path == "/api/tags" else \
                {"capabilities": ["vision"] if sees else []}
        with (mock.patch.object(check, "ollama", answer),
              mock.patch.object(check, "ollama_program", lambda: "ollama.exe" if installed else None)):
            return self.report(check.check_ollama, config)

    def test_ollama(self):
        self.assertIn("[ready]", self.ollama([config.MODEL_NAME]))
        self.assertEqual((self.result, check.missing), ([config.MODEL_NAME], []))
        self.assertIn("can't see images", self.ollama([config.MODEL_NAME], sees=False))
        self.assertEqual(check.missing, [])

    def test_ollama_is_not_there(self):
        self.assertIn("isn't running", self.ollama())
        self.assertIn("ollama.com/download", self.ollama(installed=False))
        self.assertIsNone(self.result)
        self.assertEqual(check.offers, [])

    def test_ollama_without_the_model(self):
        self.assertIn("Or use one you have, as MODEL_NAME in config.py: other:4b", self.ollama(["other:4b"]))
        self.assertNotIn("Or use one", self.ollama([]))
        run = self.patch("check.run", mock.Mock())
        with mock.patch.object(check, "ollama_program", lambda: "ollama.exe"):
            check.offers[0][1]()
        run.assert_called_once_with("ollama.exe", "pull", config.MODEL_NAME)

    def test_model_name_without_a_tag(self):
        self.assertEqual(check.full_name("Gemma4"), check.full_name("gemma4:latest"))

    # ---- files ----
    def test_whisper(self):
        os.mkdir("whisper")
        self.fake(faster_whisper={"download_model": mock.Mock(side_effect=[OSError, "whisper", "whisper"])})
        self.assertFalse(check.whisper_is_here("small"))
        for name in ("model.bin", "config.json", "tokenizer.json"):
            open(os.path.join("whisper", name), "w").close()
        self.assertFalse(check.whisper_is_here("small"))         # the download stopped halfway
        open(os.path.join("whisper", "vocabulary.txt"), "w").close()
        self.assertTrue(check.whisper_is_here("small"))
        self.assertTrue(check.whisper_is_here("whisper"))        # a folder of your own
        for call in sys.modules["faster_whisper"].download_model.call_args_list:
            self.assertTrue(call.kwargs["local_files_only"])     # checking never downloads

    def voice(self, load=lambda path: None, path=VOICE):
        self.fake(piper={"PiperVoice": types.SimpleNamespace(load=load)}, mouth={"_chosen_voice_path": lambda: path})
        return self.report(check.check_voice, config)

    def test_voice(self):
        self.assertIn(f"{VOICE} and {VOICE}.json", self.voice())
        os.mkdir("models")
        open(VOICE, "w").close()
        self.assertIn(f"voice: {VOICE}.json", self.voice())      # you need both files
        run = self.patch("check.run", mock.Mock())
        check.offers[-1][1]()
        self.assertEqual(run.call_args[0][1:], ("-m", "piper_tts.download_voices", "--data-dir", "models",
                                                "en_US-lessac-medium"))
        open(VOICE + ".json", "w").close()
        self.assertIn("[ready]", self.voice())
        self.assertIn("damaged", self.voice(mock.Mock(side_effect=ValueError("not a model"))))

    def test_voice_outside_the_models_folder_is_not_offered(self):
        self.assertIn("Check PIPER_VOICE", self.voice(path="C:/voices/en_US-lessac-medium.onnx"))
        self.assertEqual(check.offers, [])

    def wake_word(self, model=mock.Mock()):
        def group(name):
            return {name: {"download_url": f"https://example.com/{name}.tflite"}}
        def download_file(url, folder):
            open(os.path.join(folder, url.split("/")[-1]), "w").close()
            self.downloaded.append(url.split("/")[-1])
        self.downloaded = []
        self.fake(openwakeword={"__file__": os.path.abspath("oww.py"), "FEATURE_MODELS": group("features"),
                                "VAD_MODELS": {}, "MODELS": group("hey_jarvis")})
        sys.modules["openwakeword.model"] = types.SimpleNamespace(Model=model)      # self.fake() puts these back
        sys.modules["openwakeword.utils"] = types.SimpleNamespace(download_file=download_file)
        return self.report(check.check_wake_word, config)

    def test_wake_word(self):
        os.mkdir("wakewords")
        open(config.WAKE_WORD, "w").close()
        self.assertIn("[MISSING]", self.wake_word())
        with contextlib.redirect_stdout(io.StringIO()):
            check.offers[0][1]()
        self.assertEqual(sorted(self.downloaded),
                         ["features.onnx", "features.tflite", "hey_jarvis.onnx", "hey_jarvis.tflite"])
        os.remove(os.path.join("resources", "models", "features.onnx"))     # stopped halfway
        self.assertIn("stopped halfway", self.wake_word())
        check.offers[0][1]()
        self.assertEqual(self.downloaded, ["features.onnx"])
        self.assertIn("Wake word: Hey Nova", self.wake_word())
        self.assertIn("can't be loaded", self.wake_word(mock.Mock(side_effect=ValueError("bad file"))))
        def no_jarvis(wakeword_models, **_):
            if "hey_jarvis" in wakeword_models:
                raise ValueError("wrong name")
        out = self.wake_word(no_jarvis)
        self.assertIn("Wake word: Hey Nova", out)
        self.assertIn("The backup wake word \"hey_jarvis\" can't be loaded", out)
        os.remove(config.WAKE_WORD)
        out = self.wake_word()
        self.assertIn("is missing, so Nova only listens to \"Hey Jarvis\"", out)
        self.assertIn("Wake word: Hey Jarvis", out)

    # ---- graphics card and LM Studio ----
    def test_graphics_card(self):
        card = types.SimpleNamespace(stdout="NVIDIA GeForce RTX 5070, 12227\n")
        self.patch("check.subprocess.run", lambda *a, **k: card)
        self.patch("check.site.getsitepackages", lambda: ["site"])
        self.assertIn("two NVIDIA files are missing", self.report(check.check_graphics_card, config))
        self.assertEqual(len(check.offers), 1)
        for package, dll in (("cublas", "cublas64_12.dll"), ("cudnn", "cudnn_ops64_9.dll")):
            os.makedirs(os.path.join("site", "nvidia", package, "bin"))
            open(os.path.join("site", "nvidia", package, "bin", dll), "w").close()
        out = self.report(check.check_graphics_card, config)
        self.assertIn("RTX 5070, 12 GB", out)
        self.assertNotIn("[note]", out)

    def test_no_graphics_card(self):
        self.patch("check.subprocess.run", mock.Mock(side_effect=FileNotFoundError))
        self.assertIn("[note]", self.report(check.check_graphics_card, config))
        self.assertEqual(check.missing, [])

    def lm_studio(self, is_open, models=()):
        self.commands = []

        def run(command, **kwargs):
            self.commands.append(command[-2])
            if command[0] == "tasklist":
                return types.SimpleNamespace(stdout=b'"LM Studio.exe","1"' if is_open else b"INFO: No tasks")
            return types.SimpleNamespace(stdout=json.dumps([{"modelKey": m} for m in models]).encode())
        os.makedirs(os.path.join("home", "bin"), exist_ok=True)
        open(os.path.join("home", "bin", "lms.exe"), "w").close()
        with (mock.patch.object(check.subprocess, "run", run),
              mock.patch.object(check.shutil, "which", lambda name: None),
              mock.patch.object(check.os.path, "expanduser", lambda path: "home")):
            return self.report(check.check_lm_studio, config)

    def test_lm_studio_is_open(self):
        self.assertIn("[ready]", self.lm_studio(True, [config.CODING_MODEL]))
        self.assertIn("isn't", self.lm_studio(True, ["other/model"]))
        self.assertEqual(check.missing, [])                      # coding mode is an extra

    def test_lm_studio_is_never_started(self):
        self.assertIn("while LM Studio is closed", self.lm_studio(False))
        self.assertNotIn("ls", self.commands)
        folder = os.path.join("home", "models", "lmstudio-community", "Qwen3.6-35B-A3B-GGUF")
        os.makedirs(folder)
        open(os.path.join(folder, "Qwen3.6-35B-A3B-Q4_K_M.gguf"), "w").close()
        self.assertIn("[ready]", self.lm_studio(False))

    def test_no_lm_studio(self):
        with mock.patch.object(check.shutil, "which", lambda name: None), \
                mock.patch.object(check.os.path, "expanduser", lambda path: "nothing here"):
            self.assertIn("https://lmstudio.ai", self.report(check.check_lm_studio, config))


    # ---- the whole check ----
    def whole(self, libraries=True, offer=None, missing=()):
        def look(status, text):
            return lambda *args: check.say(status, text)

        def check_libraries():
            if offer:
                check.offers.append(offer)
            return libraries
        check.missing.clear()
        check.offers.clear()
        self.process = mock.Mock(return_value=types.SimpleNamespace(returncode=7))
        fakes = {"check_python": look(check.READY, "Python"), "check_libraries": check_libraries,
                 "check_sound_devices": mock.Mock(return_value=True), "test_sound": mock.Mock(),
                 "check_ollama": look(check.MISSING if missing else check.READY, "Ollama")}
        for name in ("wake_word", "whisper", "voice", "graphics_card", "languages", "small_models", "lm_studio"):
            fakes["check_" + name] = mock.Mock()
        with (mock.patch.multiple(check, HERE=os.getcwd(), **fakes), mock.patch.object(sys, "platform", "win32"),
              mock.patch.object(check.subprocess, "run", self.process)):
            out = self.report(check.main)
            self.sound_tested = check.test_sound.called
            self.looked_at_voice = check.check_voice.called
        return out

    def test_ready(self):
        out = self.whole()
        self.assertEqual(self.result, 0)
        self.assertIn("python wake.py", out)
        self.assertEqual(len(self.questions), 1)
        self.assertFalse(self.sound_tested)                      # the microphone only after a yes
        self.answers = ["y"]
        self.whole()
        self.assertTrue(self.sound_tested)

    def test_not_ready(self):
        out = self.whole(missing=["Ollama"])
        self.assertEqual(self.result, 1)
        self.assertIn("  - Ollama", out)
        self.assertNotIn("python wake.py", out)

    def test_without_libraries_the_rest_waits(self):
        self.whole(libraries=False)
        self.assertFalse(self.looked_at_voice)
        self.assertEqual(self.questions, [])                     # no sound test either

    def test_it_looks_again_after_a_download(self):
        self.answers = ["y"]
        self.whole(offer=("Download A?", lambda: True))
        self.assertEqual(self.result, 7)
        self.assertEqual(self.process.call_args[0][0][0], sys.executable)
        self.answers = ["n"]
        self.whole(offer=("Download A?", lambda: True))
        self.process.assert_not_called()

    def everything(self, here):
        """main() with the real checks, on a PC that has everything, or nothing but Python and its libraries."""
        ollama_has = {"/api/tags": {"models": [{"name": config.MODEL_NAME}, {"name": config.GAMING_MODEL}]},
                      "/api/show": {"capabilities": ["vision"]}} if here else {}
        self.asked = []

        def open_url(request, timeout):
            self.asked.append((request.full_url, request.data))
            path = request.full_url.removeprefix("http://127.0.0.1:11434")
            if path not in ollama_has:
                raise OSError("refused")
            return io.BytesIO(json.dumps(ollama_has[path]).encode())

        def run(command, **kwargs):
            if command[0] == "nvidia-smi" and here:
                return types.SimpleNamespace(stdout="NVIDIA GeForce RTX 5070, 12227")
            if command[0] == "tasklist" and here:
                return types.SimpleNamespace(stdout=b'"LM Studio.exe","1"')
            if command[1:] == ["ls", "--json"]:
                return types.SimpleNamespace(stdout=json.dumps([{"modelKey": config.CODING_MODEL}]).encode())
            raise FileNotFoundError(command[0])
        with open("requirements.txt", "w") as f:
            f.write("requests==2.0")
        for name in ("whisper", "models", "wakewords", "home/bin", "resources/models", "nvidia/x/bin") if here else ():
            os.makedirs(name)
        for name in ("whisper/model.bin", "whisper/config.json", "whisper/tokenizer.json", "whisper/vocabulary.txt",
                     VOICE, VOICE + ".json", config.WAKE_WORD, "home/bin/lms.exe", "nvidia/x/bin/cublas64_12.dll",
                     "nvidia/x/bin/cudnn_ops64_9.dll", "resources/models/hey_jarvis.onnx",
                     "resources/models/hey_jarvis.tflite") if here else ():
            open(name, "w").close()
        self.sound(*([MIC, SPEAKER] if here else []))
        self.fake(piper={"PiperVoice": types.SimpleNamespace(load=lambda path: None)},
                  mouth={"_chosen_voice_path": lambda: VOICE,
                         "available_voices": lambda lang: {"A": "a"} if here else {}},
                  faster_whisper={"download_model": mock.Mock(side_effect=None if here else OSError,
                                                              return_value="whisper")},
                  openwakeword={"__file__": os.path.abspath("oww.py"), "FEATURE_MODELS": {}, "VAD_MODELS": {},
                                "MODELS": {"hey_jarvis": {"download_url": "https://example.com/hey_jarvis.tflite"}}})
        sys.modules["openwakeword.model"] = types.SimpleNamespace(Model=mock.Mock())       # self.fake() puts it back
        with (mock.patch.object(check, "HERE", os.getcwd()), mock.patch.object(sys, "platform", "win32"),
              mock.patch.object(sys, "version_info", (3, 14, 11)), mock.patch.object(check.subprocess, "run", run),
              mock.patch.object(check.shutil, "which", lambda name: None),
              mock.patch.object(check.importlib.metadata, "version", lambda name: "2.0"),
              mock.patch.object(check.importlib, "import_module"),
              mock.patch.object(check.site, "getsitepackages", lambda: [os.getcwd()]),
              mock.patch.object(check.urllib.request, "build_opener",
                                lambda proxy: types.SimpleNamespace(open=open_url if not proxy.proxies else None)),
              mock.patch.object(check.os.path, "expanduser", lambda path: "home")):
            return self.report(check.main)

    def test_everything_is_here(self):
        out = self.everything(True)
        self.assertEqual(self.result, 0)
        self.assertNotIn("[MISSING]", out)
        self.assertNotIn("[note]", out)
        for words in ("Python 3.14.11", "Python libraries", "Microphone: ", "Speaker or", "Wake word: Hey Nova",
                      "Whisper " + config.WHISPER_SIZE, "Nova's voice", "Ollama, with", "RTX 5070", "NVIDIA files",
                      "Romanian voice", "French voice", "the small AI model", "coding mode: Whisper small",
                      "LM Studio, with"):
            self.assertIn(words, out)
        self.assertEqual(check.offers, [])
        base = "http://127.0.0.1:11434/api/"
        self.assertEqual(self.asked, [(base + "tags", None),
                                      (base + "show", json.dumps({"model": config.MODEL_NAME}).encode())])

    def test_nothing_is_here(self):
        out = self.everything(False)
        self.assertEqual(self.result, 1)
        self.assertEqual(len(check.missing), 6)       # microphone, speaker, wake word, Whisper, voice, Ollama
        for words in ("No NVIDIA", "No Romanian voice", "No French voice", "need Whisper small", "without LM Studio"):
            self.assertIn(words, out)
        self.assertEqual(len(check.offers), 6)        # wake word, Whisper, voice, two languages, small Whisper
        self.assertEqual(len(self.questions), 6)

    def test_small_model_is_missing(self):
        self.fake(faster_whisper={"download_model": mock.Mock(side_effect=OSError)})
        out = self.report(check.check_small_models, config, [config.MODEL_NAME], False)
        self.assertIn(f"without the small AI model {config.GAMING_MODEL}", out)
        run = self.patch("check.run", mock.Mock())
        check.offers[0][1]()
        self.assertEqual(run.call_args[0][1:], ("pull", config.GAMING_MODEL))
        self.assertEqual(self.report(check.check_small_models, config, None, False), "")     # nothing to look at

    def test_whisper_download(self):
        download = mock.Mock(side_effect=OSError)
        self.fake(faster_whisper={"download_model": download, "utils": types.SimpleNamespace()}, tqdm={})
        sys.modules["tqdm.auto"] = types.SimpleNamespace(tqdm="a progress bar")
        with self.assertRaises(OSError):
            check.get_whisper("small")()
        self.assertEqual(sys.modules["faster_whisper"].utils.disabled_tqdm, "a progress bar")
        download.assert_called_once_with("small")     # and not only from this PC

    def test_mistake_in_config(self):
        with mock.patch.dict(sys.modules, {"config": None}):
            self.assertIn("config.py has a mistake", self.whole())
        self.assertEqual(self.result, 1)


if __name__ == "__main__":
    unittest.main()
