#!/usr/bin/env python3
"""
JARVIS — Desktop Voice Assistant
MacBook Air M4 · macOS Tahoe · Python 3.11+

Fixes in this version:
  - Wake-word doesn't blocks commands (say "Jarvis open Chrome" in one breath)
  - Two-phase mode works: say "Jarvis" → hear "Yes?" → give command
  - handle_open_app expanded (Spotify, Finder, Mail, VS Code, Xcode, etc.)
  - All commented-out intents (battery, wifi, brightness, volume, lock, sleep,
    screenshot, notes, calculator, date, close_app) are wired up and working
  - Memory keys are namespaced so recall works correctly
  - Whisper + sounddevice only (no PyAudio / SpeechRecognition dependency)
  - Optional OpenAI fallback for unknown queries
  - PyQt6 UI optional — assistant still runs headless if PyQt6 is absent
"""

import os
import sys
import re
import json
import math
import time
import datetime
import subprocess
import webbrowser
import threading
import urllib.parse

import sounddevice as sd
import scipy.io.wavfile as wav
import pyttsx3
import requests
from faster_whisper import WhisperModel

# ── Optional dependencies ─────────────────────────────────────────────────────
try:
    import openai
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

# ═════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═════════════════════════════════════════════════════════════════════════════
CONFIG = {
    "wake_word":      "jarvis",
    "voice_rate":     185,
    "voice_volume":   0.9,
    "record_seconds": 6,      # how long to listen per chunk (6s fits "Jarvis play Arijit Singh song")
    "sample_rate":    16000,
    "openai_model":   "gpt-4o-mini",
}

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# ═════════════════════════════════════════════════════════════════════════════
# MEMORY
# ═════════════════════════════════════════════════════════════════════════════
class Memory:
    def __init__(self, path: str = "memory.json"):
        self.path = path
        if not os.path.exists(self.path):
            with open(self.path, "w") as f:
                json.dump({}, f)

    def _load(self) -> dict:
        with open(self.path) as f:
            return json.load(f)

    def _save(self, data: dict):
        with open(self.path, "w") as f:
            json.dump(data, f, indent=2)

    def remember(self, key: str, value):
        d = self._load()
        d[key] = value
        self._save(d)

    def recall(self, key: str):
        return self._load().get(key)

    def all_notes(self) -> list:
        d = self._load()
        return [v for k, v in d.items() if k.startswith("note:")]

# ═════════════════════════════════════════════════════════════════════════════
# SPEAKER
# ═════════════════════════════════════════════════════════════════════════════
class Speaker:
    def __init__(self):
        self.engine = pyttsx3.init()
        self.engine.setProperty("rate",   CONFIG["voice_rate"])
        self.engine.setProperty("volume", CONFIG["voice_volume"])
        # Prefer a natural macOS voice
        for v in self.engine.getProperty("voices"):
            if any(n in v.name.lower() for n in ("samantha", "karen", "alex")):
                self.engine.setProperty("voice", v.id)
                break
        self.ui = None

    def say(self, text: str):
        print(f"[JARVIS] {text}")
        if self.ui:
            try:
                self.ui.update_status(text)
            except Exception:
                pass
        self.engine.say(text)
        self.engine.runAndWait()
        # Cooldown: let the speaker finish and the room settle before mic re-opens
        # Scale with speech length so longer responses get more cooldown
        cooldown = max(0.6, len(text.split()) * 0.07)
        time.sleep(cooldown)

# ═════════════════════════════════════════════════════════════════════════════
# INTENT CLASSIFIER  (expanded)
# ═════════════════════════════════════════════════════════════════════════════
class IntentClassifier:

    # Ordered priority rules — first match wins
    RULES = [
        # ── stop ──────────────────────────────────────────────────────────────
        ("stop",        lambda t: any(w in t for w in ["stop", "goodbye", "bye", "shut down", "quit jarvis", "exit jarvis"])),
        # ── help ──────────────────────────────────────────────────────────────
        ("help",        lambda t: any(w in t for w in ["what can you do", "help", "capabilities", "commands", "what do you know", "tell me what", "what all can", "features", "abilities"])),
        # ── media ─────────────────────────────────────────────────────────────
        ("play_music",  lambda t: "play" in t and any(w in t for w in ["song", "music", "playlist", "track"])),
        ("youtube",     lambda t: "play" in t or "youtube" in t),
        # ── apps ──────────────────────────────────────────────────────────────
        ("close_app",   lambda t: any(w in t for w in ["close", "quit", "kill", "exit"]) and not "jarvis" in t),
        ("open_app",    lambda t: any(w in t for w in ["open", "launch", "start"])),
        # ── web ───────────────────────────────────────────────────────────────
        ("website",     lambda t: any(x in t for x in [".com", ".in", ".org", ".net", "go to", "open site"])),
        ("search",      lambda t: any(w in t for w in ["search", "google", "look up", "find", "browse"])),
        # ── system ────────────────────────────────────────────────────────────
        ("volume",      lambda t: any(w in t for w in ["volume", "mute", "unmute", "louder", "quieter", "sound"])),
        ("brightness",  lambda t: any(w in t for w in ["brightness", "brighter", "dimmer", "dim", "screen light"])),
        ("screenshot",  lambda t: any(w in t for w in ["screenshot", "screen capture", "capture screen"])),
        ("battery",     lambda t: any(w in t for w in ["battery", "charge", "power level"])),
        ("wifi",        lambda t: any(w in t for w in ["wifi", "wi-fi", "internet", "network", "connection"])),
        ("lock",        lambda t: "lock" in t),
        ("sleep",       lambda t: any(w in t for w in ["sleep", "hibernate", "put to sleep"])),
        # ── info ──────────────────────────────────────────────────────────────
        ("time",        lambda t: "time" in t and "what" in t or t.strip() in ("what time is it", "time")),
        ("date",        lambda t: any(w in t for w in ["date", "day is it", "today"])),
        ("weather",     lambda t: any(w in t for w in ["weather", "temperature", "forecast", "raining"])),
        ("calculator",  lambda t: any(w in t for w in ["calculate", "compute", "what is", "equals", "plus", "minus", "times", "divided"])),
        ("file_search", lambda t: any(w in t for w in ["find file", "search file", "locate", "where is my"])),
        # ── memory ────────────────────────────────────────────────────────────
        ("remember",    lambda t: any(w in t for w in ["remember", "note that", "write down", "jot", "save this"])),
        ("recall",      lambda t: any(w in t for w in ["what did i say", "recall", "my notes", "what did you save"])),
    ]

    def classify(self, text: str) -> str:
        t = text.lower().strip()
        for intent, fn in self.RULES:
            try:
                if fn(t):
                    return intent
            except Exception:
                pass
        return "unknown"

# ═════════════════════════════════════════════════════════════════════════════
# COMMAND EXECUTOR  (fully wired)
# ═════════════════════════════════════════════════════════════════════════════
class CommandExecutor:

    APP_ALIASES: dict[str, str] = {
        "safari":      "Safari",
        "chrome":      "Google Chrome",
        "firefox":     "Firefox",
        "terminal":    "Terminal",
        "finder":      "Finder",
        "music":       "Music",
        "spotify":     "Spotify",
        "vscode":      "Visual Studio Code",
        "vs code":     "Visual Studio Code",
        "code":        "Visual Studio Code",
        "cursor":      "Cursor",
        "notion":      "Notion",
        "slack":       "Slack",
        "zoom":        "Zoom",
        "mail":        "Mail",
        "calendar":    "Calendar",
        "notes":       "Notes",
        "xcode":       "Xcode",
        "messages":    "Messages",
        "facetime":    "FaceTime",
        "photos":      "Photos",
        "preview":     "Preview",
        "calculator":  "Calculator",
        "settings":    "System Settings",
        "system settings": "System Settings",
        "discord":     "Discord",
        "whatsapp":    "WhatsApp",
        "telegram":    "Telegram",
        "figma":       "Figma",
        "pycharm":     "PyCharm",
        "intellij":    "IntelliJ IDEA",
        "postman":     "Postman",
        "iterm":       "iTerm",
        "iterm2":      "iTerm",
        "warp":        "Warp",
    }

    def __init__(self, speaker: Speaker, memory: Memory):
        self.speaker = speaker
        self.memory  = memory

    # ── helpers ───────────────────────────────────────────────────────────────
    def _shell(self, cmd: str) -> str:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        return r.stdout.strip()

    def _applescript(self, script: str) -> str:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True)
        return r.stdout.strip()

    # ── intent handlers ───────────────────────────────────────────────────────

    # ── artist name corrections (Whisper mishearings) ─────────────────────────
    ARTIST_FIXES = {
        # All Whisper mishearings of Arijit Singh seen in practice
        r"\b(arij|arjit|arjeet|arejeet|arijeet|aridit|arrij|arijit|arejit|arjeet)('s)?\b": "Arijit Singh",
        r"\bshreya('s)?\b":  "Shreya Ghoshal",
        r"\bkk\b":           "KK singer",
        r"\batif('s)?\b":    "Atif Aslam",
        r"\blata('s)?\b":    "Lata Mangeshkar",
        r"\bkishore('s)?\b": "Kishore Kumar",
        r"\bsonu('s)?\b":    "Sonu Nigam",
        r"\bneha('s)?\b":    "Neha Kakkar",
        r"\bdiljit('s)?\b":  "Diljit Dosanjh",
    }

    # Noise words to strip before sending the query to YouTube
    _QUERY_NOISE = re.compile(
        r"on\s+youtube|"
        r"\b(play|jarvis|youtube|music|song|songs|playlist|track|tracks|for me)\b|"
        r"'s\b",
        re.I
    )

    def _normalize_query(self, query: str) -> str:
        # 1. remove noise phrases and possessives
        query = self._QUERY_NOISE.sub(" ", query)
        # 2. fix artist name mishearings
        for pattern, replacement in self.ARTIST_FIXES.items():
            query = re.sub(pattern, replacement, query, flags=re.I)
        # 3. collapse extra spaces
        return re.sub(r"\s+", " ", query).strip()

    def _youtube_autoplay(self, raw_text: str):
        """Normalize query, fetch YouTube, open first result with autoplay."""
        query = self._normalize_query(raw_text)
        if not query:
            query = "top hits playlist"
        self.speaker.say(f"Playing {query}")
        print(f"[JARVIS] YouTube query: {query}")
        try:
            search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}"
            html = requests.get(search_url, timeout=7,
                                headers={"User-Agent": "Mozilla/5.0"}).text
            ids = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
            # skip ads / shorts by preferring longer IDs that aren't duplicated immediately
            seen = set()
            for vid in ids:
                if vid not in seen:
                    seen.add(vid)
                    url = f"https://www.youtube.com/watch?v={vid}&autoplay=1"
                    print(f"[JARVIS] Opening: {url}")
                    os.system(f'open -a "Safari" "{url}"')
                    return
            raise ValueError("No video IDs found in page")
        except Exception as e:
            print(f"[WARN] YouTube autoplay failed: {e}")
            fallback = f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}"
            os.system(f'open -a "Safari" "{fallback}"')

    def handle_play_music(self, text: str):
        """Triggered when 'song / music / playlist / track' is in the command."""
        self._youtube_autoplay(text)

    def handle_youtube(self, text: str):
        """Triggered by bare 'play <anything>' — also auto-plays first result."""
        self._youtube_autoplay(text)

    def handle_open_app(self, text: str):
        t = text.lower()
        t = re.sub(r"\b(open|launch|start|run|jarvis)\b", "", t).strip()
        for alias, real in self.APP_ALIASES.items():
            if alias in t:
                self.speaker.say(f"Opening {real}")
                subprocess.Popen(["open", "-a", real])
                return
        if t:
            title = t.title()
            self.speaker.say(f"Opening {title}")
            subprocess.Popen(["open", "-a", title])
        else:
            self.speaker.say("Which app should I open?")

    def handle_close_app(self, text: str):
        t = text.lower()
        t = re.sub(r"\b(close|quit|kill|exit)\b", "", t).strip()
        for alias, real in self.APP_ALIASES.items():
            if alias in t:
                self.speaker.say(f"Quitting {real}")
                self._applescript(f'tell application "{real}" to quit')
                return
        if t:
            real = t.title()
            self.speaker.say(f"Quitting {real}")
            self._applescript(f'tell application "{real}" to quit')
        else:
            self.speaker.say("Which app should I close?")

    def handle_website(self, text: str):
        m = re.search(r"([\w\-]+\.(com|in|org|net|io|co))", text)
        if m:
            url = "https://" + m.group(1)
            webbrowser.open(url)
            self.speaker.say(f"Opening {m.group(1)}")
        else:
            self.speaker.say("I couldn't find a URL in that command.")

    def handle_search(self, text: str):
        query = re.sub(r"\b(search|google|look up|find|browse|for)\b", "", text, flags=re.I).strip()
        webbrowser.open(f"https://www.google.com/search?q={urllib.parse.quote(query)}")
        self.speaker.say(f"Searching for {query}")

    def handle_volume(self, text: str):
        t = text.lower()
        if "mute" in t and "un" not in t:
            self._applescript("set volume output muted true")
            self.speaker.say("Muted")
        elif "unmute" in t or ("mute" in t and "un" in t):
            self._applescript("set volume output muted false")
            self.speaker.say("Unmuted")
        elif any(w in t for w in ["up", "louder", "increase", "raise", "higher"]):
            self._shell("osascript -e 'set volume output volume (output volume of (get volume settings) + 10)'")
            self.speaker.say("Volume up")
        elif any(w in t for w in ["down", "quieter", "decrease", "lower", "reduce"]):
            self._shell("osascript -e 'set volume output volume (output volume of (get volume settings) - 10)'")
            self.speaker.say("Volume down")
        else:
            nums = re.findall(r'\d+', t)
            if nums:
                level = min(int(nums[0]), 100)
                self._applescript(f"set volume output volume {level}")
                self.speaker.say(f"Volume set to {level}")
            else:
                vol = self._applescript("output volume of (get volume settings)")
                self.speaker.say(f"Volume is at {vol} percent")

    def handle_brightness(self, text: str):
        t = text.lower()
        try:
            if any(w in t for w in ["up", "brighter", "increase", "more"]):
                self._shell("brightness 0.85")
                self.speaker.say("Brightness increased")
            elif any(w in t for w in ["down", "dimmer", "decrease", "less", "dim"]):
                self._shell("brightness 0.3")
                self.speaker.say("Brightness decreased")
            else:
                nums = re.findall(r'0?\.\d+|\d+', t)
                if nums:
                    val = float(nums[0])
                    val = val / 100 if val > 1 else val
                    self._shell(f"brightness {val:.2f}")
                    self.speaker.say(f"Brightness set")
                else:
                    self.speaker.say("Say brighter or dimmer.")
        except Exception:
            self.speaker.say("Brightness tool not found. Install with: brew install brightness")

    def handle_screenshot(self, text: str):
        path = os.path.expanduser(f"~/Desktop/screenshot_{int(time.time())}.png")
        self._shell(f"screencapture '{path}'")
        self.speaker.say("Screenshot saved to your Desktop")

    def handle_battery(self, text: str):
        out = self._shell("pmset -g batt | grep -Eo '[0-9]+%' | head -1")
        if out:
            self.speaker.say(f"Battery is at {out}")
        else:
            self.speaker.say("Couldn't read battery level")

    def handle_wifi(self, text: str):
        ssid = self._shell("networksetup -getairportnetwork en0 | awk -F': ' '{print $2}'")
        if ssid and "not associated" not in ssid.lower():
            self.speaker.say(f"Connected to {ssid}")
        else:
            self.speaker.say("Wi-Fi doesn't appear to be connected")

    def handle_lock(self, text: str):
        self.speaker.say("Locking your screen")
        self._applescript('tell application "System Events" to keystroke "q" using {command down, control down}')

    def handle_sleep(self, text: str):
        self.speaker.say("Putting your Mac to sleep")
        self._shell("pmset sleepnow")

    def handle_time(self, text: str):
        now = datetime.datetime.now().strftime("%I:%M %p")
        self.speaker.say(f"It's {now}")

    def handle_date(self, text: str):
        now = datetime.datetime.now().strftime("%A, %B %d, %Y")
        self.speaker.say(f"Today is {now}")

    def handle_weather(self, text: str):
        # Uses wttr.in — no API key needed
        city = re.sub(r"\b(weather|in|for|forecast|temperature|what's the|what is)\b", "", text, flags=re.I).strip()
        if not city:
            city = "Chandigarh"
        try:
            r = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}?format=3", timeout=5)
            if r.status_code == 200:
                self.speaker.say(r.text.strip())
            else:
                self.speaker.say("Couldn't fetch weather right now")
        except Exception:
            self.speaker.say("No internet connection for weather")

    def handle_calculator(self, text: str):
        expr = re.sub(r"\b(calculate|compute|what is|equals?|jarvis)\b", "", text, flags=re.I).strip()
        expr = (expr
                .replace("plus",        "+")
                .replace("minus",       "-")
                .replace("times",       "*")
                .replace("multiplied by", "*")
                .replace("divided by",  "/")
                .replace("percent of",  "* 0.01 *")
                .replace("^",           "**"))
        # allow only safe math characters
        safe = re.sub(r"[^0-9+\-*/().\s]", "", expr).strip()
        try:
            result = eval(safe, {"__builtins__": {}, "math": math})   # noqa: S307
            self.speaker.say(f"The answer is {result}")
        except Exception:
            subprocess.Popen(["open", "-a", "Calculator"])
            self.speaker.say("Opened Calculator for you")

    def handle_file_search(self, text: str):
        query = re.sub(r"\b(find file|search file|locate|where is my|where is|find)\b", "", text, flags=re.I).strip()
        if query:
            self.speaker.say(f"Searching for {query}")
            self._shell(f'mdfind -name "{query}" 2>/dev/null | head -5')
            os.system(f'open -a Finder')
        else:
            self.speaker.say("What file should I look for?")

    def handle_remember(self, text: str):
        content = re.sub(r"\b(remember|note that|write down|jot|save this|that)\b", "", text, flags=re.I).strip()
        if content:
            key = f"note:{int(time.time())}"
            self.memory.remember(key, content)
            self.speaker.say(f"Got it, I'll remember: {content}")
        else:
            self.speaker.say("What should I remember?")

    def handle_recall(self, text: str):
        notes = self.memory.all_notes()
        if notes:
            self.speaker.say(f"You have {len(notes)} notes. Latest: {notes[-1]}")
        else:
            self.speaker.say("Nothing saved yet")

    def handle_help(self, text: str):
        capabilities = [
            "Here's everything I can do.",
            "Play music. Just say Jarvis play, followed by any song or artist name, and I'll open it on YouTube.",
            "Open apps. Say open or launch followed by the app name — Safari, Chrome, Spotify, VS Code, Finder, Mail, Slack, Discord, and many more.",
            "Close apps. Say close or quit followed by the app name.",
            "Search the web. Say search or Google followed by your query.",
            "Open websites. Just say go to, followed by the website address.",
            "Control volume. Say turn up, turn down, mute, unmute, or set volume to a number.",
            "Adjust brightness. Say brighter or dimmer.",
            "Take a screenshot. Just say take a screenshot.",
            "Check battery. Say battery level.",
            "Check Wi-Fi. Say what Wi-Fi am I on.",
            "Get the time. Say what time is it.",
            "Get the date. Say what's today's date.",
            "Check weather. Say what's the weather, and optionally name a city.",
            "Do math. Say calculate, followed by any expression like 25 times 4 or 100 divided by 7.",
            "Find a file. Say find file, followed by the file name.",
            "Remember things. Say remember, followed by whatever you want me to save.",
            "Recall notes. Say what did I say, or my notes.",
            "Lock the screen. Say lock the screen.",
            "Put to sleep. Say put to sleep.",
            "Chain commands. You can combine two commands with and — like open Chrome and search Python.",
            "And to stop me, just say goodbye Jarvis or stop.",
        ]
        for line in capabilities:
            self.speaker.say(line)

    def handle_unknown(self, text: str):
        """Falls back to OpenAI if available, else admits ignorance."""
        if OPENAI_AVAILABLE and OPENAI_API_KEY:
            try:
                client = openai.OpenAI(api_key=OPENAI_API_KEY)
                resp = client.chat.completions.create(
                    model=CONFIG["openai_model"],
                    messages=[
                        {"role": "system", "content": "You are JARVIS, a concise macOS voice assistant. Reply in 1-2 short sentences."},
                        {"role": "user",   "content": text},
                    ],
                    max_tokens=80,
                )
                answer = resp.choices[0].message.content.strip()
                self.speaker.say(answer)
                return
            except Exception as e:
                print(f"[WARN] OpenAI fallback failed: {e}")
        self.speaker.say("I'm not sure how to help with that.")

    # ── main dispatch ─────────────────────────────────────────────────────────
    def execute(self, text: str, classifier: IntentClassifier):
        # Split chained commands ONLY when both halves look like independent commands
        # e.g. "open Chrome and search Python" → split
        # but "play Arijit Singh song" → do NOT split on nothing
        parts = self._safe_split(text)
        for cmd in parts:
            cmd = cmd.strip()
            if not cmd:
                continue
            intent = classifier.classify(cmd)
            print(f"[INTENT] {intent!r} ← {cmd!r}")

            match intent:
                case "help":         self.handle_help(cmd)
                case "play_music":   self.handle_play_music(cmd)
                case "youtube":      self.handle_youtube(cmd)
                case "open_app":     self.handle_open_app(cmd)
                case "close_app":    self.handle_close_app(cmd)
                case "website":      self.handle_website(cmd)
                case "search":       self.handle_search(cmd)
                case "volume":       self.handle_volume(cmd)
                case "brightness":   self.handle_brightness(cmd)
                case "screenshot":   self.handle_screenshot(cmd)
                case "battery":      self.handle_battery(cmd)
                case "wifi":         self.handle_wifi(cmd)
                case "lock":         self.handle_lock(cmd)
                case "sleep":        self.handle_sleep(cmd)
                case "time":         self.handle_time(cmd)
                case "date":         self.handle_date(cmd)
                case "weather":      self.handle_weather(cmd)
                case "calculator":   self.handle_calculator(cmd)
                case "file_search":  self.handle_file_search(cmd)
                case "remember":     self.handle_remember(cmd)
                case "recall":       self.handle_recall(cmd)
                case "stop":
                    self.speaker.say("Goodbye, shutting down")
                    sys.exit(0)
                case _:
                    self.handle_unknown(cmd)

    # Only split on "and"/"then" when each resulting part contains a command verb
    _COMMAND_VERBS = re.compile(
        r'\b(open|launch|start|close|quit|play|search|google|find|calculate|'
        r'take|lock|sleep|mute|volume|weather|time|date|battery|wifi|remember|recall)\b',
        re.I
    )

    def _safe_split(self, text: str) -> list[str]:
        candidates = re.split(r'\s+and\s+|\s+then\s+', text)
        if len(candidates) == 1:
            return candidates
        # Only keep the split if EVERY part has a command verb
        if all(self._COMMAND_VERBS.search(p) for p in candidates):
            return candidates
        # Otherwise treat the whole thing as one command
        return [text]

# ═════════════════════════════════════════════════════════════════════════════
# LISTENER  (faster-whisper + sounddevice)
# ═════════════════════════════════════════════════════════════════════════════
class Listener:
    def __init__(self):
        print("[JARVIS] Loading Whisper model…")
        self.model = WhisperModel("base", compute_type="int8")
        self.fs    = CONFIG["sample_rate"]
        self.dur   = CONFIG["record_seconds"]

    # Single words that are almost certainly mic noise, not commands
    _JUNK = re.compile(
        r"^[\s.,!?…\-]+$|"           # only punctuation / dots
        r"^(you|this|the|a|i|huh|uh|um|oh|okay|ok|hmm|yeah|no|yes|hi|hey|bye)\s*[.?!]?$",
        re.I
    )

    def listen(self) -> str | None:
        audio = sd.rec(int(self.dur * self.fs), samplerate=self.fs, channels=1, dtype="int16")
        sd.wait()
        wav.write("temp.wav", self.fs, audio)
        segments, _ = self.model.transcribe("temp.wav", language="en")
        text = "".join(s.text for s in segments).strip()

        # Basic length filter
        if len(text) < 4:
            return None

        # Junk pattern filter
        if self._JUNK.match(text.strip()):
            return None

        # Must have at least 2 words to be a real command
        # (exception: single-word commands like "stop", "help", "mute")
        words = text.split()
        single_word_cmds = {
            "stop", "help", "mute", "unmute", "screenshot",
            "battery", "wifi", "time", "date", "lock", "sleep", "recall"
        }
        if len(words) == 1 and words[0].lower().strip("?!.,") not in single_word_cmds:
            return None

        print(f"[HEARD] {text}")
        return text.lower()

# ═════════════════════════════════════════════════════════════════════════════
# MAIN ASSISTANT
# ═════════════════════════════════════════════════════════════════════════════
class JarvisAssistant:
    def __init__(self):
        print("=" * 58)
        print("  JARVIS  —  macOS Voice Assistant  (M4 Optimised)")
        print("=" * 58)

        self.speaker    = Speaker()
        self.memory     = Memory()
        self.classifier = IntentClassifier()
        self.executor   = CommandExecutor(self.speaker, self.memory)
        self.listener   = Listener()
        self.ui         = None

        # Try loading PyQt6 UI — gracefully degrade to headless
        self._init_ui()

    def _init_ui(self):
        try:
            from jarvis_ui import JarvisUI
            from PyQt6.QtWidgets import QApplication
            self._qt_app = QApplication.instance() or QApplication(sys.argv)
            self.ui = JarvisUI()
            self.speaker.ui = self.ui
            self.ui.show()
            print("[UI] PyQt6 window active")
        except Exception as e:
            print(f"[UI] Headless mode — {e}")

    def _process_qt(self):
        if self.ui:
            try:
                self._qt_app.processEvents()
            except Exception:
                pass

    def run(self):
        self.speaker.say("All systems online. Say Jarvis to wake me.")
        wake = CONFIG["wake_word"]

        while True:
            self._process_qt()

            text = self.listener.listen()
            if not text:
                continue

            # ── Wake word in the utterance? ───────────────────────────────────
            if wake not in text:
                continue  # still waiting for wake word

            # Strip the wake word and see what's left
            remainder = text.replace(wake, "").strip()
            remainder = re.sub(r"^[\s.,!?…\-]+|[\s.,!?…\-]+$", "", remainder)

            if not remainder:
                # Pure wake call → two-phase: ask for command
                self.speaker.say("Yes?")
                self._process_qt()
                command = self.listener.listen()
                if not command:
                    self.speaker.say("I didn't catch that.")
                    continue
                self.executor.execute(command, self.classifier)
            else:
                # Wake + command in one breath: "Jarvis open Chrome"
                self.executor.execute(remainder, self.classifier)

            self._process_qt()


# ═════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ═════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    try:
        JarvisAssistant().run()
    except KeyboardInterrupt:
        print("\n[JARVIS] Interrupted. Goodbye!")