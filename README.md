# Homegrown

Your own offline voice assistant for Windows. Local AI, no cloud AI.

Say "Hey Nova" (or press F9), give a command, and it answers out loud. Everything runs on your own PC: the speech recognition, the AI model and the voice. Your voice never leaves your PC. Only song searches go online: Nova sends the song name to YouTube, or opens it as a search in Spotify.

https://github.com/user-attachments/assets/3ce1812d-eb7a-459b-854a-74f783d613d4

## What it can do

| Say something like | What happens |
|---|---|
| "Open Claude" / "Open Discord" / "Open Obsidian" | Opens any app from your Start menu, found automatically |
| "Play Just Give Me a Reason by Pink" | Opens Spotify on the search results for that song |
| "Play Just Give Me a Reason on YouTube" | Finds the song on YouTube and starts playing it in your browser (no account needed) |
| "Play my music" | Opens Spotify and continues what you listened to last |
| "Pause" / "Next song" / "Previous song" | Controls music (works with Spotify, YouTube and other players) |
| "Turn it up" / "Turn it down" / "Mute" | Changes the Windows volume |
| "Set a timer for 10 minutes" | Beeps when the time is up |
| "What timers do I have?" / "How long is left on my timer?" / "What reminders do I have?" | Lists them with the time left |
| "Cancel the 10 minute timer" / "Cancel the reminder about pills" / "Cancel all timers" | Cancels them and says which ones |
| "Remind me in 20 minutes to take out the trash" / "Remind me at 17:30 to call grandma" / "Remind me on Friday at 9 to pay the rent" | Beeps and says the reminder out loud |
| "Open FC 27" / "Open Phasmophobia" | Launches the game through Steam |
| "Close FC 27" | Asks "are you sure?" first. Say yes and it closes the game (unsaved progress is lost) |
| "What time is it?" | Tells the time |
| Any question, "tell me a story", "explain..." | Answers with the local AI model and starts talking after the first sentence |
| "Hey Nova" (or F9) while it is talking or thinking, then "stop" | Interrupts it |
| "Change your voice" / "Use Amy's voice" / "Which voices do you have?" | Switches between the voices you downloaded |
| "Pirate mode" / "Commentator mode" / "Butler mode" / "Back to normal" | Changes how Nova talks |
| "Gaming mode" / "Gaming mode for Phasmophobia" / "Gaming mode off" | Keeps the graphics card free for your game (see "Gaming mode") |
| "Coding mode on" / "Coding mode off" | Gives the graphics card to a big coding model in LM Studio (see "Coding mode") |
| "Deschide Spotify" / "Ouvre Spotify" | Speaks Romanian and French too: answers in the language you use |
| "Note that I need to buy milk" / "Read my notes" / "Delete the note about milk" | Keeps notes for you, saved on your PC |
| "In Phasmophobia, which ghost has orbs, spirit box and D.O.T.S.?" | Answers game questions from your own notes files (see "Game helper") |
| "What's on my screen?" / "What does this error say?" | Takes one screenshot and answers about it |
| "Write a Python function that..." (in coding mode) | Says what the code does and puts the code on your clipboard |
| "Summarise what I copied" / "Translate what I copied into French" | Works with the text you copied (Ctrl+C) and puts the answer back on your clipboard |

It can only run the actions listed in `actions.py`. The AI never runs its own commands on your PC.

## How it works

```
Wake word (openWakeWord) -> Ears (Whisper) -> Brain (local LLM via Ollama) -> Actions -> Mouth (Piper)
```

| File | What it does |
|---|---|
| `wake.py` | The main program. Waits for "Hey Nova", then handles your command |
| `wakescore.py` | Boosts a quiet mic and scores how much the sound is like the wake word |
| `wake_tune.py` | Finds a good `WAKE_THRESHOLD` from recordings of your own voice |
| `training/` | Trains and measures a "Hey Nova" model on your own voice |
| `ears.py` | Records your mic until you stop talking and turns speech into text |
| `brain.py` | Sends the text to the local model, which answers or picks an action |
| `interruptible.py` | Lets you interrupt the model while it is still thinking |
| `commands.py` | Recognises simple commands, so they run instantly without the AI model |
| `actions.py` | The list of things it is allowed to do on your PC, including your games |
| `mouth.py` | Turns the answer into speech and plays it |
| `sounds.py` | Beeps and speech playback (also wakes up sleeping Bluetooth headphones) |
| `timing.py` | Writes in the log how long each answer took, and which part of it was slow |
| `tray.py` | The coloured icon next to the clock |
| `taskbar_dot.py` | The same dot on your other monitors' taskbars, or next to Smooth's bar |
| `hotkey.py` | The F9 key that works like the wake word |
| `personality.py` | The personalities (how Nova talks). Add your own here |
| `language.py` | Which languages Nova speaks, and the automatic language detection |
| `emojis.py` | Takes emojis out of everything Nova says, shows or puts on the clipboard |
| `phrases.py` | Nova's short confirmations written out in Romanian and French, so they are said instantly |
| `aloud.py` | How the Romanian and French voices read numbers and times ("două minute", "neuf heures") |
| `gamehelp.py` + `gamehelp/` | The game helper and one notes file per game |
| `gaming.py` | Gaming mode, and which AI model every request uses |
| `smallmodel.py` | Extra help for the small AI model of gaming mode: examples, and asking again if its answer can't be right |
| `coding.py` | Coding mode: starts and stops the coding model in LM Studio |
| `screen.py` | Takes a screenshot when you ask about your screen |
| `clipboard.py` | Reads the text you copied and puts the answer back |
| `offline.py` | Keeps your questions on your own PC, also when Windows uses a proxy, and turns off usage reports to Microsoft |
| `check.py` | Says what is ready and what is missing, and can download it for you |
| `config.py` | Settings: model, mic, voice, wake word, hotkey, assistant name |

## Sounds

| Sound | Meaning |
|---|---|
| High beep | It heard "Hey Nova". Say your command. You don't have to wait for the beep: "Hey Nova, open Spotify" in one breath works too |
| Low "bloop" | It got your command and is thinking |
| Short beep after the answer | You can say another command without "Hey Nova". Off by default, turn it on with `FOLLOW_UP_SECONDS` in `config.py` |
| Falling tone | Done. Back to waiting for "Hey Nova" |
| Three beeps | A timer or reminder went off |

## Tray icon

A small round icon next to the clock shows what Nova is doing:

| Colour | Meaning |
|---|---|
| Grey | Waiting for the wake word |
| Green | Listening |
| Yellow | Thinking |
| Blue | Talking |

Right-click it to change the voice, personality or language, switch gaming mode or coding mode, open the log or quit Nova. If you don't see it, click the small arrow (^) next to the clock. To always show it: Taskbar settings, Other system tray icons, turn on Python.

Windows only shows tray icons on the main monitor, so Nova draws the same dot on the taskbar of your other monitors. Left-click it to talk, right-click it for the menu.

**With [Smooth](https://github.com/fursonek/smooth) instead of the Windows taskbar**, Nova notices by itself and puts the dot left of Smooth's bar, on every monitor, in a bubble that looks like the rest of the bar. It glides along when the bar moves, and it leaves and comes back together with the bar. Close Smooth and everything is back on the normal taskbar. To turn these dots off, set `SECOND_TASKBAR_DOT = False` in `config.py`.

## Requirements

- Windows 10 or 11
- Python 3.14, 64-bit (tested). Not 3.15: some of the AI libraries can't be installed on it yet (December 2026)
- [Ollama](https://ollama.com) with a model of about 12B parameters, for example `gemma4:12b`. Bigger models are too slow to talk to
- A microphone. A USB or wired mic works much better than a Bluetooth headset (see Troubleshooting)
- An NVIDIA graphics card. **12 GB of VRAM is recommended** (for example RTX 3060 12 GB, RTX 4070 or RTX 5070)

### How much VRAM it needs

The AI model and Whisper both run on the graphics card. The wake word and the voice run on the processor and need no VRAM.

| Part | VRAM |
|---|---|
| `gemma4:12b` in Ollama, with Nova's `CONTEXT_SIZE` of 8192 | about 8 to 9 GB |
| Whisper `large-v3-turbo` (default, needed for Romanian and French) | about 2 GB |
| Whisper `small` (English only) | about 1 GB |
| **Total with the default settings** | **about 10 to 11 GB** |

Tested on an RTX 5070 (12 GB): the model runs 100% on the graphics card.

- **12 GB or more:** everything fits, use the settings as they are.
- **10 GB:** set `WHISPER_SIZE = "small"` (English only) and `CONTEXT_SIZE = 4096` in `config.py`.
- **8 GB:** also use a smaller model (about 4B parameters) in Ollama. Answers will be a bit less smart.
- **No NVIDIA card:** it still works, because Whisper falls back to the processor by itself, but every answer takes several seconds longer.

**Check if it fits:** while Nova is answering, run `ollama ps` in PowerShell. The PROCESSOR column should say `100% GPU`. If it shows some CPU, the model does not fit and part of it runs in normal RAM, which is much slower. Lower `CONTEXT_SIZE` or use a smaller model.

Nova asks Ollama for a context of 8192. Ollama's own default can be much bigger (65536 on our test PC), which fills the graphics card for no reason. If you use the same model in other apps, they may still load it with the bigger context.

## Setup

1. Install [Ollama](https://ollama.com/download). Then open PowerShell and download the AI model (about 8 GB):
   ```
   ollama pull gemma4:12b
   ```
2. Install Python 3.14. On [python.org/downloads/windows](https://www.python.org/downloads/windows/), look for the newest version that starts with 3.14 and choose "Windows installer (64-bit)". The big download button at the top of that site gives a newer Python, which doesn't work yet. In the installer, tick "Add python.exe to PATH".
3. Download this repo: the green Code button, then Download ZIP. Extract it to a folder where it can stay.
4. Open the folder with `wake.py` in it, right-click an empty spot and choose "Open in Terminal" (Windows 10: hold Shift, right-click and choose "Open PowerShell window here"). Type:
   ```
   python check.py
   ```
   It says what is ready and what is missing, and asks if it may download or install it: the Python libraries (about 190 MB), the wake word files, Whisper (about 1.6 GB) and a voice (about 63 MB). Type `y` for yes. Nothing is installed or changed without a yes.
5. When it says that everything is here, start Nova (see "Running it").
6. Optional: more voices and languages (see "Voices and personalities" and "Languages"), gaming mode and coding mode. `check.py` shows what those need too.

The models are not included in this repo because they are several gigabytes. After the setup, Nova works without internet, except for song searches.

You can run `python check.py` again whenever something stops working. It can also test your microphone and speaker.

**Another AI model?** Set `MODEL_NAME` in `config.py` to a name that `ollama list` shows.

**Without the check.** These two commands do the same by hand. Whisper and the wake word files are downloaded the first time Nova starts.

```
python -m pip install -r requirements.txt
python -m piper_tts.download_voices --data-dir models en_US-lessac-medium
```

## Running it

```
python wake.py
```

Wait until it says it is waiting, then say "Hey Nova" or press F9.

To test the parts one by one, quit Nova first (otherwise your timers and reminders go off twice):

```
python brain.py    # type to the AI, no voice
python ears.py     # check that it understands you
python mouth.py    # check that you hear it talk
```

To run the automatic tests (they use fakes, so nothing is opened, played or deleted):

```
python -m unittest
```

### Start it automatically with Windows

1. Press Windows key + R, type `shell:startup` and press Enter.
2. Right-click in the folder, choose New, then Shortcut.
3. As the location, use `pythonw.exe` followed by the path to `wake.py`, both in quotes. When everything is ready, `python check.py` shows this line for your PC, to copy. It looks like this:
   ```
   "C:\Users\YOU\AppData\Local\Programs\Python\Python314\pythonw.exe" "C:\path\to\Homegrown\wake.py"
   ```
4. Name it Homegrown.

`pythonw` runs it without a terminal window. Messages and errors are written to `homegrown.log` in the project folder. That includes what you say and what Nova answers, except answers about your screen or what you copied. The file stays on your PC. When it is bigger than 1 MB, the next start makes it `homegrown.old.log` and deletes the one before that. To clear everything, quit Nova and delete both files. To stop it, right-click the tray icon and choose Quit. Only one copy can run at a time.

## Settings (config.py)

| Setting | What it does |
|---|---|
| `MODEL_NAME` | The Ollama model to use |
| `INPUT_DEVICE` | `"auto"` picks the best real mic by itself (USB mics first, Bluetooth headsets last). Or put part of a mic's name, like `"HyperX"` |
| `WHISPER_SIZE` | `"large-v3-turbo"` (default) understands Romanian and French well. `"small"` is fine for English only and uses less VRAM |
| `LANGUAGE` | `"auto"` answers in the language you speak. `"en"`, `"ro"` or `"fr"` always uses that one |
| `FOLLOW_UP_SECONDS` | After an answer, keep listening this many seconds without the wake word. `0` (default) = only after "Hey Nova" |
| `CONTEXT_SIZE` | How much text the AI model keeps in mind (default `8192`). Bigger uses more VRAM and is slower |
| `WHISPER_DEVICE` | `"auto"` uses the graphics card if it works, otherwise the CPU. Or force `"gpu"` / `"cpu"` |
| `GAMING_MODEL` | The small Ollama model for gaming mode (default `"gemma4:e2b"`) |
| `GAMING_CPU_THREADS` | How many processor threads gaming mode may use (default `4`) |
| `GAMING_WHISPER_SIZE` | Whisper size in gaming mode (default `"small"`) |
| `GAMING_OPEN_DISCORD` | `True` opens Discord when gaming mode starts |
| `GAMING_VOLUME` | Windows volume when gaming mode starts, `0` to `100`. `None` (default) = don't change it |
| `CODING_MODEL` | The LM Studio model for coding mode, exactly as `lms ls` shows it (default `"qwen/qwen3.6-35b-a3b"`) |
| `CODING_CONTEXT` | How much code the coding model keeps in mind (default `65536`). Bigger uses more memory |
| `CODING_GPU` | Part of the coding model on the graphics card, `0` to `1` (default `0.4`) |
| `CODING_APPS` | Other apps to open with coding mode, by their Start menu names, like `["Visual Studio Code"]`. `[]` (default) = only LM Studio |
| `WAKE_WORD` | `"wakewords/hey_nova.onnx"` (default, included), `"hey_jarvis"` (built in), or your own trained model |
| `WAKE_PHRASE` | How the wake word is written in messages, like `"Hey Nova"` |
| `EXTRA_WAKE_WORDS` | Backup wake words that also work, default `["hey_jarvis"]`. `[]` turns them off. One that can't be loaded is left out, and the log says so |
| `WAKE_THRESHOLD` | How sure Nova must be that it heard the wake word, `0` to `1` (default `0.3`). Lower it if Nova misses you, raise it if it wakes up by accident (see "Tuning the wake word") |
| `HOTKEY` | Key that works like the wake word, `"F1"` to `"F12"` (default `"F9"`). `None` turns it off |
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

## Voices and personalities

**Voices** (how Nova sounds). Every Piper voice in the `models` folder shows up automatically. Each voice needs two files: the `.onnx` and the `.onnx.json`. Some good ones from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/en) (about 63 MB each):

| Voice | Sounds like | Name |
|---|---|---|
| Lessac | American woman (default) | `en_US-lessac-medium` |
| Amy | American woman | `en_US-amy-medium` |
| Ryan | American man | `en_US-ryan-medium` |
| Alan | British man | `en_GB-alan-medium` |

To download one, open a terminal in Nova's folder and use its name:

```
python -m piper_tts.download_voices --data-dir models en_US-ryan-medium
```

Switch by saying "change your voice" or "use Ryan's voice", or in the tray icon under Voice. Your choice is remembered in `voice.txt`.

**Personalities** (how Nova talks): Normal, Football commentator, Pirate, Butler, Short and direct. Switch by saying for example "pirate mode", or in the tray icon under Personality. The facts stay correct, only the style changes. To add your own, add a line to `STYLES` in `personality.py`. Your choice is remembered in `personality.txt`.

## Notes, screen and clipboard

**Notes.** "Note that...", "read my notes", "delete the last note", "delete the note about milk", "delete all my notes". If several notes match, Nova lists them and deletes nothing. If it isn't clear that you want to delete something ("forget it"), or Nova finds another note than you named, it asks "should I delete it?" first and only does it after a yes. They are saved in `notes.json` on your PC (never uploaded to GitHub) and survive a restart. After "delete all my notes", the old ones are still in `notes.old.json`, in case Nova misunderstood you.

**Screen.** "What's on my screen?", "what does this error say?", "translate this page". Nova takes one screenshot, only when you ask, and sends it to your local model. It is not saved. This needs a model that can see images: run `ollama show <your model>` and look for `vision` under Capabilities (`gemma4:12b` has it). Small text is sometimes misread, and games in exclusive fullscreen can give a black screenshot (borderless windowed works).

**Clipboard.** Copy text with Ctrl+C, then say "summarise what I copied", "translate what I copied into Romanian" or "explain this code I copied". The answer is also put back on your clipboard, so you can paste it with Ctrl+V. Up to about 3 pages of text; longer text is cut off.

## Game helper

Ask about a game and Nova reads your notes about it first. Each game has a file in the `gamehelp` folder. The first line lists the names you might call the game:

```
names: phasmophobia, phasmo, ghost, ghosts
```

Nova uses the file when your question contains one of those names, when you ask a follow-up within 10 minutes ("and the Demon?"), or when the game is running (if the file name matches a game in `GAMES` in `actions.py`, like `fc_27.md`). If the notes don't cover your question, Nova answers from what it knows and says it is not sure.

Included:
- `phasmophobia.md`: all ghosts with their evidence and how to tell them apart, from the [Phasmophobia wiki](https://phasmophobia.fandom.com/wiki/Ghost). Game updates can change things.
- `fc_27.md`: an empty starter. Add your own tips.

To add a game, make a new `.md` file in `gamehelp` with a `names:` line and your notes. Keep it under about 12,000 characters.

## How fast is Nova?

For every answer there is a line in `homegrown.log`, from your last word to Nova's first one:

```
(answered 1.8s after you stopped talking: silence 0.7, Whisper 0.1, thinking 0.7, voice 0.2, sound 0.1)
```

- **silence**: Nova waits this long to know that you're done (`SILENCE_TO_STOP` in `ears.py`). If you go on talking while Whisper is still busy, up to 1 second later, Nova takes it as one command.
- **Whisper**: turning your speech into text.
- **thinking**: the AI model until its first whole sentence, or doing the action. The line `(model: ...)` shows how much of that was loading, reading and writing.
- **voice**: Piper makes the first sentence.
- **sound**: waiting for the speaker. If the headphones may be asleep, that includes 0.8 seconds to wake them up.

## Instant commands

Clear, simple commands run without the AI model, so they are fast and also work when Ollama is off: pause, play, next, previous, volume, mute, the time, "open <app>", gaming mode, coding mode, setting a timer, and listing or cancelling timers and reminders. They work in English, Romanian and French, also as a question ("Poți să oprești muzica?", "Tu peux arrêter la musique ?").

The whole sentence has to be the command (a "please" is fine). "Pause the music" is instant, but "pause the music in ten minutes" goes to the AI model. "Open <app>" is instant when you say the app's exact Start menu name, one of the short names in `actions.py`, or a game from `GAMES`.

The log shows how long each command took, counted from when you stopped talking: `(end of speech to action: 1.2s, instant)`. That includes the 0.7 seconds of silence Nova waits for to know that you're done. See also "How fast is Nova?".

"Pause" and "stop the music" only pause what is playing, and never start the music. "Play" presses the play/pause key, so it pauses if something is already playing. "Mute" and "unmute" also share one key.

If several timers or reminders match, Nova lists them and cancels nothing. If it isn't clear that you want to cancel one, it asks first, like with notes. "Cancel all timers" doesn't ask "are you sure?" and leaves your reminders alone.

## Gaming mode

Say "gaming mode" and Nova moves to the processor, so the graphics card is free for your game. It uses a small AI model and a small Whisper, unloads the big ones, and opens Discord. "Gaming mode for Phasmophobia" also starts the game, if it is in `GAMES` in `actions.py`. Say "gaming mode off" or "stop gaming mode" to go back. That does not close the game or Discord. You can add a game with its own verb: "stop Phasmophobia and turn on gaming mode" (Nova asks before it closes the game) or "turn off gaming mode and open FC 27".

It also works in Romanian ("modul gaming", "oprește modul gaming") and French ("mode jeu", "arrête le mode jeu"), and in the tray menu, where a tick shows that it is on. After a restart it is always off.

Download the small model first (5 to 8 GB):

```
ollama pull gemma4:e2b
```

The small Whisper (about 0.5 GB) is downloaded the first time you turn on gaming mode or coding mode. To have it before that, for example if you'll be without internet, run `python check.py`.

To use another one, change `GAMING_MODEL` in `config.py`. If it can't see images, questions about your screen don't work in gaming mode.

**Check it:** ask Nova something in gaming mode, then run `ollama ps` in PowerShell. It should show only the small model, with `100% CPU`.

The small model makes more mistakes than the big one, especially with game questions and with the day of a reminder ("on Monday"). Nova says the day back, so check that it's right. Whisper `small` also understands Romanian and French less well. If a step fails, Nova says which one and keeps using what still works.

## Coding mode

Say "coding mode on" and Nova gets the PC ready for coding with a big local model in [LM Studio](https://lmstudio.ai). It turns gaming mode off, unloads its own AI models, moves Whisper to the processor, opens LM Studio with its server on, and loads the model. Nova says "Starting coding mode" right away and "Coding mode is on" when the model has really loaded and has read Nova's instructions, which can take a few minutes.

While it is on, the coding model (Qwen) also answers what you say after "Hey Nova", so you can ask it anything, set reminders or say "explain this code I copied". Nova's own AI model stays unloaded. Qwen answers without thinking first, to keep it quick, and may be slower while it is also working for your editor. While the model is still loading, only instant commands work, including timers.

**Code by voice.** Ask for code, like "write a Python function that finds duplicate files". Nova says in a sentence or two what it does and puts the code itself on your clipboard, so you can paste it with Ctrl+V. This replaces what you had copied (Windows key + V shows older copies, if you turned that on). Then you can say "make it shorter" or "add comments". It also works with code you copied: "fix the bug in the code I copied". "Explain the code I copied" leaves that code on your clipboard, so you can go on with "now make it shorter". That can be about four times as long as in normal mode. If you only ask something, like "what is a decorator?", your clipboard stays as it was: say "give me an example" if you want code. Nova never runs code and never changes your files. Long code can take a minute or more: say "Hey Nova" to stop it, and your clipboard stays as it was.

Questions go to LM Studio's server on your own PC (`127.0.0.1`), never to the internet. If you turned on API tokens in LM Studio's server settings, Nova can't ask it anything. "What's on my screen?" only works if the coding model can see images.

Say "coding mode off" to unload the model, stop the server and close LM Studio, even if you opened LM Studio yourself. Your other programs stay open. Nova's own model loads again the next time you use it. If the model is still working on an answer, Nova first asks "Qwen is still working. Are you sure?" and only goes on after a clear yes. Turning on gaming mode also turns coding mode off, with the same question.

It also works in Romanian ("modul coding", "oprește modul coding") and French ("mode code", "arrête le mode code"), and in the tray menu. If the model is still loaded in LM Studio when Nova starts, coding mode is on again right away, so Nova's own model doesn't compete for the graphics card. That also happens if you loaded that model yourself. Otherwise it is off after a restart.

To set it up, install LM Studio and open it once: that also installs its `lms` command line tool. Press Ctrl+2 in LM Studio, search for `qwen/qwen3.6-35b-a3b` (the model from `CODING_MODEL`) and download it (about 22 GB). `python check.py` shows if both are there. If that model is already loaded, Nova uses it as it is, with the context it was loaded with. Other models in LM Studio are unloaded.

The default settings are for a 12 GB graphics card and 32 GB of memory. On our test PC (RTX 5070) they use 11.4 of 12.2 GB on the graphics card, Windows included, and 12 GB of normal memory. Lower `CODING_GPU` if your other programs need the graphics card. To see an estimate for other numbers without loading the model:

```
lms load qwen/qwen3.6-35b-a3b --estimate-only --context-length 65536 --gpu 0.4
```

If a step fails, Nova says what went wrong, unloads what it had loaded and works normally again. The details are in `homegrown.log`.

## Languages

Nova speaks **English, Romanian and French**. By default it hears which language you speak and answers in it, with a voice for that language. You can also lock it to one language in the tray icon under Language, which helps if it keeps guessing wrong on short commands.

Each language needs its own Piper voice in the `models` folder. `python check.py` offers to download these two, or do it yourself in a terminal in Nova's folder:

| Language | Voice | Download it |
|---|---|---|
| Romanian | Mihai (man) | `python -m piper_tts.download_voices --data-dir models ro_RO-mihai-medium` |
| French | Siwis (woman) | `python -m piper_tts.download_voices --data-dir models fr_FR-siwis-medium` |

Without a voice for a language, Nova reads that language with the English voice, which sounds wrong.

The wake word stays "Hey Nova" in every language. "Stop", "yes" and "no" also work as "gata", "da", "nu" (Romanian) and "arrête", "oui", "non" (French), and in other natural ways, like "las-o baltă", "bineînțeles", "laisse tomber" and "bien sûr".

To add another language: add it to `LANGUAGES` in `language.py`, download a Piper voice for it, and optionally add its confirmations to `phrases.py` (without them, the AI model translates them, which takes about a second longer).

## Your own wake word

Homegrown comes with "Hey Nova" (`wakewords/hey_nova.onnx`), trained on about 1,400 computer voices in many accents. In a test with 75 other computer voices it caught 89% of the wake words in a quiet room and 75% in echoing, noisy rooms. It woke up by accident 8 times in 5 hours of other people's speech, music and noise. No real person has tested it yet, and a real voice is harder. That is why "Hey Jarvis", which is built in, also works as a backup by default (`EXTRA_WAKE_WORDS`).

The computer voices are the openly licensed [Piper voices](https://huggingface.co/rhasspy/piper-voices) (LibriTTS-R, MLS and others, CC BY 4.0, CC0, Apache 2.0 or public domain). The other sounds are from the [AMI meetings](https://huggingface.co/datasets/edinburghcstr/ami) (CC BY 4.0), [MUSAN](https://www.openslr.org/17/), the MIT room recordings and the openWakeWord features.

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

### Make "Hey Nova" recognise your voice

The included model was trained on computer voices only, so it has never heard you. The `training` folder teaches it your own voice, while it keeps what it learned from the computer voices. Everything runs on your PC, without Colab, and your recordings never leave it.

1. Quit Nova (right-click the tray icon, Quit) and install two extra libraries: `python -m pip install torch onnx`
2. `python training/record.py train` (about 20 minutes). You say "Hey Nova" 80 times: normally, from far away, quietly, quickly and lazily. Then you talk about other things for 8 minutes, and let a game or music play for 5.
3. `python training/record.py test` (about 15 minutes), on another day. That is 40 times "Hey Nova" and 12 minutes of other sound. Training never uses these, so they show how good the model really is.
4. `python training/train.py`. The first time it downloads about 1.3 GB.
5. `python training/measure.py` shows the current and the new model side by side: how many it catches, and how often it wakes up by accident on your recordings and on 11 hours of other people's sound.
6. Only if the new one is better: copy `training/data/hey_nova_new.onnx` to the `models` folder, set `WAKE_WORD = "models/hey_nova_new.onnx"` in `config.py` and restart Nova.

Don't put it in the `wakewords` folder. That folder is part of the project on GitHub, so a model made from your voice would go online with your next upload. The `models` folder is never uploaded.

The new model is made for you: it can be worse for other people's voices. The training itself takes about 20 to 30 minutes.

You can stop recording with Ctrl+C. The same command continues where you were. Recordings from `wake_tune.py` are used for training too.

## Tuning the wake word

1. Quit Nova (right-click the tray icon, Quit) and open a terminal in its folder.
2. Run `python wake_tune.py record`. Say "Hey Nova" once after each of the 10 beeps, from where you normally sit. After that it records one minute of anything else: talk, type, play a video.
3. Run `python wake_tune.py`. It shows how many of your "Hey Nova"s every threshold catches and how often it would wake up by accident, and suggests a number.
4. Put that number in `config.py` as `WAKE_THRESHOLD` and start Nova again.

The more you record, the better the suggestion: new recordings are added to the old ones. They stay in the `recordings` folder on your PC and are never uploaded to GitHub. Delete the folder to start over.

## Troubleshooting

First run `python check.py` in Nova's folder. It finds most problems with the setup and says what to do.

- **`python` isn't recognised, or opens the Microsoft Store.** Python isn't installed, or "Add python.exe to PATH" wasn't ticked. Run the Python installer again, choose Modify and tick "Add Python to environment variables", then open a new terminal.
- **Installing the libraries gives a page of errors.** Type `python --version`. If that isn't 3.14, install Python 3.14 (see "Setup") and use `py -V:3.14` instead of `python` in every command.
- **"DLL load failed" when Nova starts.** Usually a part of Windows is missing. Install the [Visual C++ Redistributable](https://aka.ms/vc14/vc_redist.x64.exe) from Microsoft and restart the PC.
- **It hears nothing at all.** If the log says `loudest 0.000`, the mic is muted (for example the mute button on top of a HyperX), or another app has taken it over. In the mic's Windows sound properties, under Advanced, turn off "Allow applications to take exclusive control".
- **It does not react to the wake word.** Press F9 instead. Check `homegrown.log`. It shows which mic it is listening on and lists all mics it found. If it says "almost: Hey Nova score", it heard you but not clearly enough: speak a bit louder and closer to the mic, or see "Tuning the wake word".
- **It wakes up by accident.** Look for "woke up" in `homegrown.log`. It shows which phrase it thought it heard, the score and the time. See "Tuning the wake word".
- **The sound in a Bluetooth headset cuts out or sounds like a phone call.** That is how Bluetooth works: when the mic is in use, the headset switches to call mode. Use a separate USB or wired mic and it stays in normal mode.
- **It misunderstands words.** Bluetooth mics are the most common cause. A wired mic helps a lot. For Romanian and French, use `WHISPER_SIZE = "large-v3-turbo"`.
- **It says "Sorry, I didn't catch that" although you said something.** Look in `homegrown.log`. `speech heard: False` means the microphone gave nothing that sounds like a voice. `Whisper only guessed` and `Whisper repeated its hint words` mean that Whisper made something up, and Nova ignored it to be safe. If that happens with clear commands, lower `DOUBT` and `DOUBT_HINTS` in `ears.py`.
- **It stops listening while you think.** Raise `SILENCE_TO_STOP` in `ears.py`, for example to `1.2`. Every answer then comes half a second later.
- **You don't hear the first beep on Bluetooth headphones.** Headphones go to sleep when nothing plays. Homegrown plays a moment of inaudible sound first to wake them up. If you still miss it, raise `WAKE_UP_SILENCE` in `sounds.py`.
- **Answers get slower over time.** They shouldn't: Nova only remembers the last 20 messages.
- **The first answer is slow.** The model has to load into your graphics card first. Nova starts loading it at the beep, while you talk. After that it stays loaded for 2 minutes. In gaming mode, or while a game from `GAMES` is running, it only loads when a sentence needs it, so the first question takes a bit longer then. Instant commands never wait for it.
- **The tray menu opens behind the hidden icons window.** Drag Nova's icon out of the ^ area onto the taskbar, or turn on Python under Taskbar settings, Other system tray icons.
- **Whisper runs on the CPU.** The log says which one it uses. To use an NVIDIA graphics card, install the extra NVIDIA files (about 1.3 GB, `python check.py` offers it too): `python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`. Without them it still works, just slower.

## Known limits

- "Hey Nova" can still miss you, mostly in noise. "Hey Jarvis" and F9 always work as a backup.
- Without Spotify Premium it cannot start a specific song by itself. It opens the search results and you click play.
- Reminders can be set up to a year ahead, timers up to 10 hours.
- Timers and reminders are saved in `alarms.json` and survive a restart. If one went off while Nova was closed, it is said right after starting. Only a timer that is more than 12 hours late is dropped. If one goes off while the PC sleeps, it is said when the PC wakes up. If one goes off while you're talking to Nova, it comes right after the answer. F9 (or a click on the dot) stops a reminder that Nova is saying. "Hey Nova" doesn't, because the mic may be hearing the reminder: Nova finishes it and then listens.
- Interrupting while it talks works best with headphones. With speakers, the mic can hear Nova's own voice, so Nova ignores the wake word while it says a sentence with "Hey Nova" in it, and for a second after that. F9 still interrupts then.
- It can open apps, but not click or type inside them. It can read your screen, but not control it.
- Romanian and French work, but not as well as English. The Romanian voice sounds a bit robotic, and a 12B model makes small grammar mistakes in Romanian. Very short commands can be detected as the wrong language.
- The first question after Nova has been idle for 2 minutes is slow (10 to 20 seconds), because the AI model has to load into the graphics card again. Loading starts when you say "Hey Nova", and the model also reads its instructions then, while you are still talking. It unloads so your games get the VRAM back. Instant commands are not affected.
- Song searches use the internet: the song name goes to YouTube or Spotify. The setup, or else the first start, also downloads the Whisper and wake word models. Your voice, questions, notes, screenshots and clipboard stay on your PC.

## License

MIT
