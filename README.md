# Voice Bar 🎙️

A small assistant bar pinned to the top of your Windows screen. Type a command or press the mic and speak it — it does the thing. WhisperFlow-style: it can **listen in a continuous loop** and it **remembers context**, so a conversation flows instead of one command at a time.

> "open YouTube" → opens YouTube
> "search arijit singh" → searches **on YouTube** (not Google — it remembers you're on YouTube)
> "play the first one" → plays the first result of that search

## How it works

```
You type / speak  ──►  Loop: listen → transcribe → run → listen again…
      ↓
SpeechRecognition (Google free STT, no key) — voice only
      ↓
Groq free API (llama-3.3-70b-versatile) parses the command into an action,
using the session context (which site you're on, last search)
      ↓  (falls back to a built-in local parser if there is no key / API fails)
Playwright (Chromium) opens YouTube / websites, fills forms and clicks
things for real — like Muse's own browser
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
   python main.py            # normal mode
   python main.py --loop     # start straight into continuous listening
   ```
   Or set `VOICE_BAR_LOOP=1` in `.env` to always start in loop mode.

A small dark bar appears at the top-centre of the screen, always on top.

## Using it

- **Text mode:** click the bar, type a command, press Enter or **Go ▶**
- **Voice mode (one command):** click **🎤 Mic**, speak, wait a second — it fills in what you said and runs it
- **Loop mode (continuous listening):** click **🔁 Loop** — it keeps listening, transcribing and running commands one after another until you click **■ Stop** or say *"stop listening"*. Silence is fine: it just keeps listening. Typing still works while the loop runs, and typed and spoken commands share the same context.
- The status line shows what it heard, what it did, and where you are — e.g. `🎙 'search arijit singh' → Searching YouTube for 'arijit singh' • on YouTube • Groq`
- Close it with the **✕** button

## Context — how it remembers

The bar keeps a session context: which site you're on, your last search, and your last action. A bare "search X" or "play X" goes to the site you're currently on.

| You say (in order) | What happens |
|---|---|
| open youtube | Opens YouTube — context is now "on YouTube" |
| search arijit singh | Searches **on YouTube**, not Google |
| play the first one | Plays the first result of that search |
| search lofi music | Still YouTube — context hasn't changed |
| search the web for python | Google search — context flips to "on Google" |
| search best laptop | Now a Google search (context is Google) |
| open youtube | Back to YouTube |

Saying a site explicitly always wins over context: "search youtube for X" searches YouTube even if you were on Google, and "search the web for X" searches Google even if you were on YouTube.

## Browser control — fill forms, click, scroll

Like Muse's own browser, Voice Bar drives the Chromium window **it opened itself** — it can do (almost) anything on a page you tell it to:

| Say / type | Does |
|---|---|
| fill name with Aayush | Fills the "name" field on the open page |
| type hello into the search box | Types into the search box |
| click login / click submit | Clicks the button/link with that text |
| press enter / press tab / press escape | Presses that key |
| scroll down / scroll up | Scrolls the page |
| go back | Goes back in the browser |
| wait 3 seconds | Waits |
| type hello world | Types into the focused field |

Example flow on a form page:

```
open example.com/form
fill name with Aayush
fill email with aayush@example.com
click submit
```

### Safety limits

- **No passwords, no payments, no OTPs, no logins.** Filling a password / card / OTP / PIN field is refused — by the parser *and* by the action runner — with a message telling you to fill it yourself. This is deliberate: those fields should never go through a voice assistant.
- **No checkouts or purchases, no sending messages as you.** Filling and clicking is for ordinary fields and buttons only.
- **Only its own browser.** It acts only on the Playwright Chromium window it opened — never on your own browser, other apps, or other windows.
- The LLM's output is validated against a fixed action list, and app names come from a whitelist. Anything it doesn't understand is ignored with a "didn't understand" message.

## What it can do

| Say / type | Does |
|---|---|
| open YouTube and search *lofi music* | YouTube search, in a real browser |
| play *Arijit Singh* on YouTube | Plays the first YouTube result |
| open *github.com* / open YouTube | Opens the site |
| search the web for *python tutorials* | Google search |
| open calculator / notepad / chrome / edge / spotify / whatsapp | Opens that app |
| what time is it / what is the date today | Answers in the status line |
| fill *name* with *Aayush* / click *login* / press *enter* | Browser control (see above) |

## Speech recognition — Google STT by default, Whisper optional

The default is **Google free speech-to-text** (via SpeechRecognition) — no key, no model download, nothing heavy. That is the whole point: the bar stays light and fast.

**Optional faster-whisper:** if you later want fully offline transcription, you can install it — it is never required and never used unless you ask:

```bat
pip install faster-whisper
set VOICE_BAR_STT=faster-whisper
python main.py
```

It downloads the tiny Whisper model on first use and runs on CPU. If faster-whisper isn't installed, the bar falls back to Google STT automatically. No heavy local model is the default, as requested.

## Files

| File | What it is |
|---|---|
| `main.py` | The Tkinter top bar UI (always on top, text + mic + Loop mode) |
| `brain.py` | Groq LLM parser + local fallback parser + SessionContext |
| `voice.py` | Microphone listening (ContinuousListener for the loop, one-shot `listen()`) |
| `actions.py` | Playwright browser automation + form filling/clicking + safe app opening |
| `requirements.txt` | Python dependencies (faster-whisper listed as optional only) |
| `.env.example` | Template for your Groq key (copy to `.env`) |
| `test_parsing.py` | Tests for the command parser, context, and browser commands (no key needed) |

## Testing on this machine

On the Linux VM used to build this, the parser tests pass (`python test_parsing.py`, 54/54 — plain commands, context cases, browser-control commands, context updates, and validator cases). The Tkinter UI, microphone loop and Playwright browser automation can't be tested here — they need a Windows desktop. Playwright browser automation was not run here either; it needs `playwright install chromium` on Windows first.
