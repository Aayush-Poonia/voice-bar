# Voice Bar 🎙️

A small assistant bar pinned to the top of your Windows screen. Type a command or press the mic and speak it — it does the thing.

> "open YouTube and search lofi music" → opens YouTube and searches it
> "play Arijit Singh songs on YouTube" → plays the first result
> "open calculator" → opens Calculator
> "what time is it" → tells you the time

## How it works

```
You type / speak
      ↓
SpeechRecognition (Google free STT, no key) — voice only
      ↓
Groq free API (llama-3.3-70b-versatile) parses the command into an action
      ↓  (falls back to a built-in local parser if there is no key / API fails)
Playwright (Chromium) opens YouTube / websites for real
PyAutoGUI / Windows startfile opens safe desktop apps
```

## Setup (Windows)

1. Install Python 3.10+ from python.org (tick **"Add Python to PATH"**).
2. In a terminal, in this folder:
   ```bat
   pip install -r requirements.txt
   playwright install chromium
   ```
   If `PyAudio` fails to install, run:
   ```bat
   pip install pipwin
   pipwin install pyaudio
   ```
3. Get a **free Groq API key** (no card needed):
   - Go to https://console.groq.com/keys and sign in with Google
   - Create an API key, copy it
   - Copy `.env.example` to `.env` and paste the key after `GROQ_API_KEY=`
   - The `.env` file is git-ignored and the key is never printed in logs.
4. Run it:
   ```bat
   python main.py
   ```

A small dark bar appears at the top-centre of the screen, always on top.

## Using it

- **Text mode:** click the bar, type a command, press Enter or **Go ▶**
- **Voice mode:** click **🎤 Mic**, speak, wait a second — it fills in what you said and runs it
- Close it with the **✕** button

## What it can do

| Say / type | Does |
|---|---|
| open YouTube and search *lofi music* | YouTube search, in a real browser |
| play *Arijit Singh* on YouTube | Plays the first YouTube result |
| open *github.com* / open YouTube | Opens the site |
| search the web for *python tutorials* | Google search |
| open calculator / notepad / chrome / edge / spotify / whatsapp | Opens that app |
| what time is it / what is the date today | Answers in the status line |

## Safety

The assistant can only do the actions in the table above. It cannot delete files, change system settings, or run arbitrary commands — the LLM's output is validated against a fixed action list, and app names come from a whitelist. Anything it doesn't understand is ignored with a "didn't understand" message.

## Files

| File | What it is |
|---|---|
| `main.py` | The Tkinter top bar UI (always on top, text + mic) |
| `brain.py` | Groq LLM parser + local fallback parser |
| `voice.py` | Microphone listening (SpeechRecognition) |
| `actions.py` | Playwright browser automation + safe app opening |
| `requirements.txt` | Python dependencies |
| `.env.example` | Template for your Groq key (copy to `.env`) |
| `test_parsing.py` | Tests for the command parser (no key needed) |

## Testing on this machine

On the Linux VM used to build this, the parser tests pass (`python test_parsing.py`, 12/12). The Tkinter UI and microphone can't be tested here — they need a Windows desktop. Playwright browser automation was not run here either; it needs `playwright install chromium` on Windows first.
