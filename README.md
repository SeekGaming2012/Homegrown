# Homegrown

Your own offline voice assistant for Windows. Local AI, no cloud.

Say "Hey Nova", give a command, and it answers out loud. Everything runs on your own PC: the speech recognition, the AI model and the voice. Nothing you say is sent to the internet.

https://github.com/user-attachments/assets/3ce1812d-eb7a-459b-854a-74f783d613d4

## What it can do

| Say something like | What happens |
|---|---|
| "Open Spotify" / "Open Steam" / "Open the browser" | Opens the app |
| "Play Just Give Me a Reason by Pink" | Opens Spotify on the search results for that song |
| "Play my music" | Opens Spotify and continues what you listened to last |
| "Pause" / "Next song" / "Previous song" | Controls music (works with Spotify, YouTube and other players) |
| "Turn it up" / "Turn it down" / "Mute" | Changes the Windows volume |
| "Set a timer for 10 minutes" | Beeps when the time is up |
| "Open FC 27" / "Open Phasmophobia" | Launches the game through Steam |
| "Close FC 27" | Asks "are you sure?" first. Say yes and it closes the game (unsaved progress is lost) |
| "What time is it?" | Tells the time |
| Any question | Answers it with the local AI model |

It can only run the actions listed in `actions.py`. The AI never runs its own commands on your PC.

## How it works

```
Wake word (openWakeWord) -> Ears (Whisper) -> Brain (local LLM via Ollama) -> Actions -> Mouth (Piper)
```

| File | What it does |
|---|---|
| `wake.py` | The main program. Waits for "Hey Nova", then handles your command |
| `ears.py` | Records your mic until you stop talking and turns speech into text |
| `brain.py` | Sends the text to the local model, which answers or picks an action |
| `actions.py` | The list of things it is allowed to do on your PC, including your games |
| `mouth.py` | Turns the answer into speech and plays it |
| `config.py` | Settings: model, mic, voice, assistant name |
| `assistant.py` | Simple version without a wake word (press Enter to talk) |

## Sounds

| Sound | Meaning |
|---|---|
| High beep | It heard "Hey Nova". Say your command |
| Low "bloop" | It got your command and is thinking |
| Short beep after the answer | You can say another command without "Hey Nova" (5 seconds) |
| Falling tone | Done. Back to waiting for "Hey Nova" |

## Requirements

- Windows 10 or 11
- Python 3.14 (tested). Do not use a brand-new Python version, the AI libraries often need months to support it
- [Ollama](https://ollama.com) with a model of about 12B parameters, for example `gemma4:12b`. Bigger models are too slow to talk to
- A microphone. A USB or wired mic works much better than a Bluetooth headset (see Troubleshooting)

## Setup

1. Install Ollama and download a model:
   ```
   ollama pull gemma4:12b
   ```
2. Install Python from python.org. Tick "Add python.exe to PATH" in the installer.
3. Download this repo and open a terminal in its folder. Install the libraries:
   ```
   pip install -r requirements.txt
   ```
4. Download a Piper voice from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium). You need both `en_US-lessac-medium.onnx` and `en_US-lessac-medium.onnx.json`. Put them in a folder called `models` inside the project folder.
5. Open `config.py` and set `MODEL_NAME` to the name that `ollama list` shows.

The models are not included in this repo because they are several gigabytes. The Whisper and wake word models download automatically the first time you run it.

## Running it

```
python wake.py
```

Wait until it says it is waiting, then say "Hey Nova".

To test the parts one by one:

```
python brain.py    # type to the AI, no voice
python ears.py     # check that it understands you
python mouth.py    # check that you hear it talk
```

### Start it automatically with Windows

1. Press Windows key + R, type `shell:startup` and press Enter.
2. Right-click in the folder, choose New, then Shortcut.
3. As the location, use `pythonw.exe` followed by the path to `wake.py`, both in quotes, for example:
   ```
   "C:\Users\YOU\AppData\Local\Programs\Python\Python314\pythonw.exe" "C:\path\to\Homegrown\wake.py"
   ```
4. Name it Homegrown.

`pythonw` runs it without a terminal window. Messages and errors are written to `homegrown.log` in the project folder. To stop it, end `pythonw.exe` (shown as "Python") in Task Manager. Only one copy can run at a time.

## Settings (config.py)

| Setting | What it does |
|---|---|
| `MODEL_NAME` | The Ollama model to use |
| `INPUT_DEVICE` | `"auto"` picks the best real mic by itself (USB mics first, Bluetooth headsets last). Or put part of a mic's name, like `"HyperX"` |
| `WHISPER_SIZE` | `"base"` is faster, `"small"` understands you better |
| `WHISPER_DEVICE` | `"auto"` uses the graphics card if it works, otherwise the CPU. Or force `"gpu"` / `"cpu"` |
| `WAKE_WORD` | `"wakewords/hey_nova.onnx"` (default, included), `"hey_jarvis"` (built in), or your own trained model |
| `WAKE_PHRASE` | How the wake word is written in messages, like `"Hey Nova"` |
| `PIPER_VOICE` | Path to the Piper voice file |
| `ASSISTANT_NAME` | What the assistant calls itself |

### Adding your games

Open `actions.py` and add a line to the `GAMES` list at the top:

```python
GAMES = {
    "phasmophobia": 739630,
    "fc_27": 4080220,
    "your_game": 123456,
}
```

The number is the game's Steam App ID. You can find it in the game's Steam store link (`store.steampowered.com/app/<number>/`), or in Steam by right-clicking the game, then Properties, then Updates.

## Your own wake word

Homegrown comes with "Hey Nova" (`wakewords/hey_nova.onnx`), trained with the notebook below. In tests it caught about 6 out of 10 wake words and almost never woke up by accident. "Hey Jarvis" is also built in and is more reliable: set `WAKE_WORD = "hey_jarvis"` and `WAKE_PHRASE = "Hey Jarvis"` in `config.py`.

To train your own, for example "Hey Atlas":

1. Open the notebook at [alfiedennen/openwakeword-colab-2026](https://github.com/alfiedennen/openwakeword-colab-2026) in Google Colab (free).
2. Choose a GPU runtime (Runtime, Change runtime type, T4 GPU).
3. In the settings cell, set for example `TARGET_PHRASE = ['hey atlas']` and `MODEL_NAME = 'hey_atlas'`.
4. Run all cells and keep the tab open. On the free GPU this takes about 2.5 hours.
5. Put the downloaded `.onnx` file in the `wakewords` folder and set in `config.py`:
   ```python
   WAKE_WORD = "wakewords/hey_atlas.onnx"
   WAKE_PHRASE = "Hey Atlas"
   ```

The notebook needed four fixes in December 2026, because Colab's software had moved on:

- Runtime, Change runtime type: set "Runtime version" to `2026.01` (it needs Python 3.12).
- Add `!apt-get update -qq` as the first line of cell 1.
- Add a cell `!pip install -q "datasets<4"` before cell 6, run it, then Runtime, Restart session.
- Add a cell `!pip install -q "torchcodec==0.8.*"` before cell 13.

If the file is missing or can't be loaded, Homegrown falls back to "Hey Jarvis" and writes why in `homegrown.log`.

## Troubleshooting

- **It does not react to the wake word.** Check `homegrown.log`. It shows which mic it is listening on and lists all mics it found. If it says "almost: wake word score", it heard you but not clearly enough: speak a bit louder and closer to the mic.
- **The sound in a Bluetooth headset cuts out or sounds like a phone call.** That is how Bluetooth works: when the mic is in use, the headset switches to call mode. Use a separate USB or wired mic and it stays in normal mode.
- **It misunderstands words.** Bluetooth mics are the most common cause. A wired mic helps a lot. You can also set `WHISPER_SIZE` to `"small"` if it is on `"base"`.
- **The first answer is slow.** The model has to load into your graphics card first. After that it stays loaded for 10 minutes.
- **Whisper runs on the CPU.** The log says which one it uses. To use an NVIDIA graphics card, install the extra NVIDIA files: `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`. Without them it still works, just slower.

## Known limits

- "Hey Nova" misses more often than "Hey Jarvis". If that bothers you, switch to "Hey Jarvis" (see Your own wake word).
- Without Spotify Premium it cannot start a specific song by itself. It opens the search results and you click play.
- Timers are lost if Homegrown is restarted.

## License

MIT
