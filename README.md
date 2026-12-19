# Local Voice Assistant

A voice assistant that runs 100% on your own PC. No internet, no cloud.

**Ears** (Whisper) → **Brain** (local LLM via Ollama) → **Mouth** (Piper)

It can answer questions and do a fixed list of things on your PC (open Steam, Spotify, your browser, tell the time).
It can only run actions from `actions.py` — it never runs its own commands.

> 🚧 Work in progress. Demo video coming when it works.

## How it's built
| File | What it does |
|---|---|
| `brain.py` | Sends your words to the local model, gets an answer or an action |
| `ears.py` | Records your mic, turns speech into text |
| `mouth.py` | Turns the answer into speech and plays it |
| `actions.py` | The allowed list of things it can do on your PC |
| `assistant.py` | Connects everything |
| `config.py` | Model name, voice, settings |

## Setup (Windows)
1. Run your model server in WSL (Ollama), and pull a ~12B model.
2. In **Windows** (not WSL), install Python 3.11+, then:
   ```
   pip install -r requirements.txt
   ```
3. Download a Piper voice (both the `.onnx` and `.onnx.json` file) from
   https://huggingface.co/rhasspy/piper-voices and put them in a `models/` folder.
4. Set `MODEL_NAME` in `config.py` to a model from `ollama list`.

## Build it step by step
Test each part on its own before the next:
1. `python brain.py` – type questions, check it answers
2. `python ears.py` – check it understands your voice
3. `python mouth.py` – check you hear it talk
4. `python assistant.py` – the full thing

## Troubleshooting
- **Can't reach the model from Windows:** start Ollama in WSL with `OLLAMA_HOST=0.0.0.0 ollama serve`.
- **Whisper GPU error:** it falls back to CPU automatically. Fine for testing.

## Models
Model files are NOT in this repo (they're gigabytes). Download them yourself as above.
