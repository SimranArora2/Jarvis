# JARVIS MARK 3

AI-powered voice assistant built with Python for macOS.

## Features
- Offline speech recognition
- YouTube autoplay
- Voice commands
- Memory system
- Smart intent classification
- Desktop automation

## Installation

```bash
pip install -r requirements.txt
python assistant.py
```

## Author
Simran Arora

# JARVIS — macOS Voice Assistant
### MacBook Air M4 · macOS Tahoe · Python 3.11+

---

## Quick Start

```bash
# 1. Run setup (once)
chmod +x setup.sh && ./setup.sh

# 2. Activate venv & launch
source ~/.jarvis_venv/bin/activate
python assistant.py
```

Then say **"Jarvis open Chrome"** — or say **"Jarvis"** alone, wait for "Yes?", then give your command.

---

## What Changed in This Version

| Area | Before | After |
|---|---|---|
| Wake word | blocked commands; "Jarvis" alone | say "Jarvis open Chrome" in one breath OR two-phase |
| App opening | only Chrome | 25+ apps including Spotify, VS Code, Finder, Mail, Xcode, Discord, Warp … |
| Missing intents | battery, wifi, volume, brightness, screenshot, lock, sleep, date, notes, calculator all commented out | all fully wired and working |
| Memory | broken keys | namespaced `note:<timestamp>` keys; `recall` lists all notes |
| Noise filter | none | whisper garbage filter (`<3 chars`, `%`, `…`) |
| UI | basic blink | floating frameless card, pulse ring, scrolling log, draggable |
| Requirements | PyAudio + SpeechRecognition | sounddevice only (no PortAudio compile needed on M4) |

---

## Voice Commands

| Category | Example |
|---|---|
| **Wake** | *"Jarvis"* → hear "Yes?" → give command |
| **One-breath** | *"Jarvis open Safari"* |
| **Open app** | *"Open VS Code"*, *"Launch Spotify"*, *"Start Finder"* |
| **Close app** | *"Close Chrome"*, *"Quit Slack"* |
| **Play music** | *"Play Arijit Singh songs"*, *"Play lo-fi playlist"* |
| **YouTube** | *"Play Python tutorial"* |
| **Web search** | *"Search Python decorators"*, *"Google weather Chandigarh"* |
| **Website** | *"Go to github.com"*, *"Open youtube.com"* |
| **Volume** | *"Turn up the volume"*, *"Mute"*, *"Set volume 60"* |
| **Brightness** | *"Make it brighter"*, *"Dim the screen"* |
| **Time** | *"What time is it?"* |
| **Date** | *"What's today's date?"* |
| **Weather** | *"What's the weather in Chandigarh?"* |
| **Screenshot** | *"Take a screenshot"* |
| **Battery** | *"Battery level"* |
| **Wi-Fi** | *"What Wi-Fi am I on?"* |
| **Remember** | *"Remember call dentist tomorrow"* |
| **Recall** | *"What did I say?"*, *"My notes"* |
| **Calculate** | *"Calculate 235 times 4"*, *"What is 100 divided by 7"* |
| **Find file** | *"Find file resume"* |
| **Lock** | *"Lock the screen"* |
| **Sleep** | *"Put to sleep"* |
| **Stop** | *"Goodbye Jarvis"*, *"Stop"* |

---

## Optional: OpenAI Fallback

For unknown questions, JARVIS can fall back to GPT-4o-mini:

```bash
pip install openai
export OPENAI_API_KEY="sk-..."
```

Then uncomment the `openai` line in `requirements.txt`.

---

## Configuration

Edit the `CONFIG` dict at the top of `assistant.py`:

| Key | Default | Description |
|---|---|---|
| `wake_word` | `"jarvis"` | Change to any word |
| `voice_rate` | `185` | TTS speed (words per minute) |
| `record_seconds` | `4` | Mic recording window per chunk |
| `openai_model` | `"gpt-4o-mini"` | Model for AI fallback |

---

## Troubleshooting

**Microphone not working**
→ System Settings → Privacy & Security → Microphone → enable Terminal

**Lock / sleep not working**
→ System Settings → Privacy & Security → Accessibility → enable Terminal

**Brightness not working**
```bash
brew install brightness
```

**PyQt6 window missing**
```bash
pip install PyQt6
```

**Whisper taking too long** — switch to `"tiny"` model in `assistant.py`:
```python
self.model = WhisperModel("tiny", compute_type="int8")
```

---

## Architecture

```
Microphone (sounddevice)
    → faster-whisper (local, M4 int8)
        → Wake-word check ("jarvis" in text)
            → Two-phase OR one-breath command
                → IntentClassifier (rule-based, priority ordered)
                    → CommandExecutor (25+ handlers)
                        → osascript / shell / webbrowser / requests
                            → pyttsx3 TTS + PyQt6 UI
```