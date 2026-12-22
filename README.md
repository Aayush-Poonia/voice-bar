# Voice Bar 🎙️✨

A futuristic assistant bar pinned to the top of your Windows screen — dark glassy, neon glow, animated mic waveform. Type a command or press the mic and speak it — it does the thing. WhisperFlow-style: it can **listen in a continuous loop** and it **remembers context**, so a conversation flows instead of one command at a time.

> "open YouTube" → opens YouTube
> "search arijit singh" → searches **on YouTube** (not Google — it remembers you're on YouTube)
> "play the first one" → plays the first result of that search

## The new UI (v4) — futuristic

- **Dark glass bar, 720×64**, borderless, always on top, with a **neon gradient border** (cyan → purple by default) that pulses while listening or thinking.
- **Slide-in on launch** — the bar glides down from the top of the screen.
- **Animated mic waveform** — 24 equalizer bars that dance while you're speaking, pulse gently while it's thinking, and go flat when idle. Pure Tkinter canvas animation, no heavy libraries.
- **Status text with colour states:** grey = idle, cyan = listening, purple = thinking, green = done, red = error.
- **Expandable panel (click ▾):** shows your current context (site + tab), the last heard command, **command history (last 8, with time + result)**, a history search box, and **quick-action chips** — YouTube, Google, Pause, Play, Fullscreen, Skip Ad, Like, Save, New Tab, Close Tab, Screenshot, Copy Link — one click runs them.
- **Settings in the panel:** Voice/Text mode toggle (Text mode disables mic + Loop), and an **accent theme picker** — Aurora (cyan/purple), Matrix (green), Ember (orange/pink). Your choice is saved in `voice_bar_config.json` next to the app (local only, never in git, never your Groq key).

No new packages were needed for v4 — everything is Tkinter + the existing dependencies.

## How it works — v5: the agentic loop (like Muse's browser)

The old fixed parser is no longer the main path for browser commands.
Instead, Voice Bar runs an **agentic loop** (`agent.py`), the way
Muse itself drives a browser in real time:

```
You type / speak  ──►  Loop: listen → transcribe → run → listen again…
      ↓
1. OBSERVE — snapshot the page: URL, title, and a NUMBERED list of
   the visible links/buttons/inputs, e.g. [1] link "GitHub: Let's
   build from here"  [2] button "Like this video"  [3] textbox "Search"
2. THINK — Groq (Llama 3.3 70B) gets your command + the snapshot +
   what has been done so far, and returns the NEXT single action:
   click element 3, type into element 5, press "k", scroll, wait, DONE
3. ACT — Playwright does that one action on your real Chrome (CDP),
   then the loop re-observes the page
4. Repeat up to 8 steps until the LLM says DONE, or a step keeps
   failing — failures are fed back to the LLM so it tries another way,
   instead of silently reporting success
```

That is why "click on first website", "click second video", "play
first video", "pause", "like" and "fill the search box" all work
without a special case for each: the LLM sees what is actually on
screen and picks the right element, on any site. The old fixed parser
(`brain.py`) stays only as a fast offline fallback when Groq is
unavailable, and for no-browser commands (time, date, timers, history).

Safety stays: the agent only acts in its own CDP browser, and it must
refuse password / OTP / card / payment fields and logins / purchases —
enforced in the prompt AND in the executor (sensitive fields are
marked in the snapshot and refused even if the LLM asks for one).

```
You type / speak  ──►  Loop: listen → transcribe → run → listen again…
      ↓
SpeechRecognition (Google free STT, no key) — voice only
      ↓
Groq free API (llama-3.3-70b-versatile) — the agent loop above
      ↓  (falls back to a built-in local parser if there is no key / API fails)
Your REAL Chrome via CDP (remote debugging port 9222) — the browser
you already use, signed in as you — with real tabs. Playwright
connects to it, so like/save work with your YouTube sign-in.
PyAutoGUI / Windows startfile opens safe desktop apps
```

### The browser — Muse's approach (CDP, real Chrome)

Voice Bar does **not** launch a fresh anonymous Chromium. Like Muse's
own browser, it drives your **real Chrome** through CDP:

1. If Chrome is already running with `--remote-debugging-port=9222`,
   Voice Bar connects to it (`chromium.connect_over_cdp`) — your tabs,
   your sign-in, your profile.
2. If not, it launches your installed Chrome itself with
   `--remote-debugging-port=9222` and a persistent profile folder
   (`~/.voice-bar-chrome-profile`), so YouTube/Google stay signed in
   across restarts, then connects over CDP.
3. Only if no real Chrome is found does it fall back to Playwright's
   bundled Chromium (the status line says which one: "real Chrome" or
   "bundled Chromium") — and like/save will then ask you to sign in,
   because that browser is anonymous.

**Why this matters:** like and save on YouTube need a signed-in
account. In the old anonymous Chromium they could never work. In your
real Chrome they work, because you're already signed in there.

You can also start Chrome yourself first, if you prefer:
```bat
"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222
```
then run Voice Bar — it will connect to that Chrome instead of
launching its own.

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

A small dark bar appears at the top-centre of the screen, always on top — it slides in with a neon glow.

## More features (v4)

| Say / type | Does |
|---|---|
| take a screenshot | Screenshots the current browser page to `~/Pictures/voice-bar/voice-bar-YYYYMMDD-HHMMSS.png` and tells you the path |
| what's on screen / read this page | Reads the page title + main headings (+ video state, if a video is playing) and shows a short summary |
| copy this link / copy the link | Copies the current page URL to your clipboard (also via the bar's own clipboard as a backup) |
| set a timer for 5 minutes | In-app timer — pops up + shows in the status bar when done |
| remind me in 10 minutes to stretch | Timer with a note — pops up "Time's up: stretch" |
| show my history / open my history | Opens the panel with your recent commands |
| search my history for youtube | Filters the history panel to matching commands |
| clear history | Clears the history list |

Quick chips in the panel do the same things in one click: Pause, Play, Fullscreen, Skip Ad, Like, Save, New Tab, Close Tab, Screenshot, Copy Link, YouTube, Google.

## Using it

- **Text mode:** click the bar, type a command, press Enter or **Go ▶**
- **Voice mode (one command):** click **🎤 Mic**, speak, wait a second — it fills in what you said and runs it
- **Loop mode (continuous listening):** click **🔁 Loop** — it keeps listening, transcribing and running commands one after another until you click **■ Stop** or say *"stop listening"*. Silence is fine: it just keeps listening. Typing still works while the loop runs, and typed and spoken commands share the same context.
- **Panel (▾):** click ▾ to expand — context, last heard command, history (last 8), history search, quick-action chips, Voice/Text mode and accent themes.
- The status line shows what it heard, what it did, and where you are — e.g. `🎙 'search arijit singh' → Searching YouTube for 'arijit singh' • on YouTube • Groq` — in colour: cyan while listening, purple while thinking, green on success, red on error.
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
| pause / play / fullscreen / skip ad / like / save | YouTube player controls (see below) |
| new tab / close tab / switch to tab 2 / list tabs | Tab management (see below) |
| type *hello* in the search box / search *X* in the search box | Types into the search box and checks it (see below) |
| take a screenshot / what's on screen / copy this link | Page tools (see "More features (v4)") |
| set a timer for 5 minutes / remind me in 10 minutes to … | In-app timer with popup |
| show my history / search my history for *X* / clear history | History panel (click ▾) |

## YouTube player controls

On the video page (in your real Chrome):

| Say / type | Does |
|---|---|
| pause / pause the video | Pauses (verified — it checks the video is actually paused) |
| play / resume | Resumes the video |
| fullscreen / full screen | Fullscreen on, again to exit |
| skip ad / skip ads | Clicks Skip Ad, retries for a few seconds; if there's no skippable ad it says so |
| like / like this video | Clicks Like (needs your YouTube sign-in — works in real Chrome) |
| save / save this video | Saves to Watch Later via the "..." menu (needs sign-in) |
| next video / previous video | Next / previous video (Shift+N / Shift+P) |
| volume up / volume down | Volume ±10% |
| mute / unmute | Mutes / unmutes |
| skip forward / rewind | Skips ±10 seconds, reports the new time |

If no video is open, these say so clearly instead of silently doing
nothing — e.g. "No video is open right now — play a video first."

Example flow:
```
open youtube
search arijit singh
play the first one
pause
fullscreen
skip ad
like this video
save this video
```

## Tabs — a full browser

| Say / type | Does |
|---|---|
| new tab / open a new tab | Opens a new tab |
| open *github.com* in a new tab | New tab with that site |
| close this tab / close tab | Closes the current tab, switches to another |
| close the browser / close all tabs | Closes the whole browser |
| switch to tab 2 / go to tab 3 | Switches to that tab |
| next tab / previous tab | Cycles tabs |
| list tabs | Lists open tabs in the status line |
| go back / go forward / refresh | Navigation on the current tab |

The status line always shows the active tab, e.g.
`Tab 2 of 3 — YouTube • real Chrome`. Every command — search, play,
fill, click, player controls — acts on the **current** tab.

## Typing in search boxes

"Type X in the search box" was broken before — the text never landed
in the box. It now:

- Finds the search box by YouTube's `#search` input / `ytd-searchbox`,
  Google's `name=q`, `type=search`, `aria-label="Search"`, or
  placeholder — in that order, trying the next one if the first fails.
- Clicks the box first to focus it, clears it, types slowly, then
  **reads the value back** to verify the text is really there. If it
  isn't, it retries another selector and says so honestly if it fails.
- "search X in the search box" types it and presses Enter, so the
  search actually runs.

| Say / type | Does |
|---|---|
| type *arijit singh* in the search box | Types it, verified by reading it back |
| search *lofi* in the search box | Types it and presses Enter |
| type *hello* | Types into the focused field (focuses the search box first if nothing is focused) |

## Testing on this machine

On the Linux VM used to build this, the parser tests pass (`python test_parsing.py`, 196/196) and the agent-loop tests pass (`python test_agent.py`, 20/20 — snapshot numbering, agent JSON parsing, and the step loop on local pages with real Google/YouTube DOM structure, including Google click-first-website landing on the GitHub page, YouTube play-first-video and click-second-video, typing into the search box verified by reading the value back, and the password-field refusal).

The browser was also tested end-to-end with Playwright under Xvfb
against local pages that mimic YouTube/Google (search box, results
list, video page with a real 60s video, skip-ad button, Like/Save
buttons, Google results): **35/35 checks passed** — CDP connect,
typing in both search boxes (verified by reading the value back),
type-and-submit, open first/github result, pause/resume, skip
forward/back, volume, mute/unmute, skip ad, fullscreen on/off, like,
save, next video, 3 tabs open/switch/close, go back/forward/refresh,
close browser. One skip-forward check was flaky once (a seek racing
the video buffering) and passed on re-run.

**Honest limits of that test:** this VM has no system Chrome (only
Playwright's Chromium, used as the CDP binary — mode reported as
"bundled Chromium") and its egress proxy rejects Chromium's network
tunnels, so the **real** youtube.com / google.com pages could not be
loaded from here — the tests used local look-alike pages. On your
Windows laptop with real Chrome, the same code connects to your
signed-in Chrome, so like/save and the real YouTube/Google pages are
the parts to try there. The Tkinter UI and microphone loop also still
need a Windows desktop to test.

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
| `main.py` | The futuristic Tkinter UI — glass bar, neon glow, animated waveform, slide-in, expandable panel (history, chips, themes), Loop mode, timers |
| `agent.py` | **v5 agentic loop** — page snapshot (numbered elements), Groq picks the next action, Playwright acts, re-observe, up to 8 steps; safety enforced in prompt + executor |
| `brain.py` | Groq LLM parser + local fallback parser + SessionContext |
| `voice.py` | Microphone listening (ContinuousListener for the loop, one-shot `listen()`) |
| `actions.py` | CDP browser (real Chrome) + tabs + player controls + form filling/clicking + safe app opening + screenshot / read page / copy link |
| `voice_bar_config.json` | Local UI settings (accent theme, voice mode) — created on first run, git-ignored, not your Groq key |
| `requirements.txt` | Python dependencies (faster-whisper listed as optional only) |
| `.env.example` | Template for your Groq key (copy to `.env`) |
| `test_parsing.py` | Tests for the command parser, context, player controls, tabs, and browser commands (no key needed) |
| `test_agent.py` | Tests for the agentic loop: snapshot numbering, agent JSON parsing, step loop on realistic Google/YouTube pages (needs Playwright) |
