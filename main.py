"""Voice Bar — floating assistant bar (v6).

A FLOATING pill bar: borderless, semi-transparent dark glass, soft
shadow, rounded pill shape, draggable anywhere on screen, with a
subtle floating/breathing animation, neon accent glow and an animated
mic waveform. It is conversational now: talk to it ("hi", "how are
you", "tell me a joke", "what can you do") and it replies like an
assistant (Groq, with short conversation memory; built-in replies
when Groq is down) — replies show as text in the bar itself, in a
chat area in the panel.

Every action also gets a spoken-style confirmation FIRST ("Playing
that for you…", "Opening YouTube…") shown in the bar, and only then
does it run in the browser.

WhisperFlow-style: continuous Loop listening + session context, so
"open youtube" then "search arijit singh" searches ON YouTube.
Browser: your REAL Chrome via CDP (port 9222) — like Muse's browser.

    python main.py            # normal mode
    python main.py --loop     # start straight into continuous listening

Settings (accent, loop default) live in voice_bar_config.json next
to this file — a small local config, never .env, never in git.
The Groq key is optional: without it the bar still works for common
commands using its built-in local parser.
"""

import json
import math
import os
import random
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads GROQ_API_KEY from .env — never hardcoded
except ImportError:
    pass  # dotenv not installed yet; env vars still work if set directly

from actions import _current_page, execute, tab_status
from brain import (ConversationMemory, SessionContext, chat,
                   confirmation_for, parse_command, parse_local)

# Saying any of these while the loop is running stops the loop.
STOP_PHRASES = ("stop listening", "stop loop", "stop voice bar", "quit listening")

# Accent themes: (name, primary, secondary, glow). All neon-on-dark.
THEMES = {
    "aurora": ("#22d3ee", "#a855f7", "#7c3aed"),   # cyan + purple (default)
    "matrix": ("#22c55e", "#a3e635", "#16a34a"),   # green
    "ember": ("#fb923c", "#f43f5e", "#ea580c"),    # orange + pink
}
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "voice_bar_config.json")

BG = "#0b0f1e"        # deep space navy
PANEL_BG = "#121829"  # glassy panel
FIELD_BG = "#1a2340"
TEXT = "#e8ecf8"
MUTED = "#8b93b0"

STATUS_COLOURS = {
    "idle": MUTED,
    "listening": "#22d3ee",
    "thinking": "#a855f7",
    "success": "#22c55e",
    "error": "#ef4444",
}


def _load_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
        if isinstance(cfg, dict):
            return cfg
    except Exception:
        pass
    return {}


def _save_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


class VoiceBar(tk.Tk):
    def __init__(self, start_loop=False):
        super().__init__()
        self.cfg = _load_config()
        self.theme_name = self.cfg.get("accent", "aurora")
        if self.theme_name not in THEMES:
            self.theme_name = "aurora"
        self.accent, self.accent2, self.glow = THEMES[self.theme_name]
        self.voice_mode = self.cfg.get("voice_mode", True)  # False = typing only

        self.title("Voice Bar")
        self.configure(bg=BG)
        # Floating pill: borderless, semi-transparent, always on top.
        self.overrideredirect(True)  # no title bar / border = floating pill
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.96)  # semi-transparent glass
        except Exception:
            pass
        self.resizable(False, False)

        # One session context + one conversation memory for the run —
        # typing and voice share both, so chat and commands stay in
        # context ("open youtube" then "search X" still searches YouTube,
        # and "and what about tomorrow?" still makes sense).
        self.context = SessionContext()
        self.chat_memory = ConversationMemory()
        self.chat_messages = []  # {"time", "who", "text"} — shown in panel
        self.loop_running = False
        self._loop_stop = threading.Event()
        self._loop_thread = None
        self.history = []          # {"time", "command", "result"}
        self._history_filter = ""
        self._panel_open = False
        self._anim_phase = 0
        self._state = "idle"       # idle | listening | thinking | success | error
        self._timers = []
        self._drag = None          # (x, y) where a drag started, or None
        self._slide_done = False

        screen_w = self.winfo_screenwidth()
        self._bar_w, self._bar_h = 760, 88  # pill: bar row + reply bubble + status
        self._x = (screen_w - self._bar_w) // 2
        self._y = 24               # floating: 24px below the top edge
        self._float_base_y = 24
        # Slide-in on launch: start above the screen, glide down.
        self.geometry(f"{self._bar_w}x{self._bar_h}+{self._x}+-90")
        self._slide_y = -90
        self.after(15, self._slide_in)

        self._build_ui()
        self.entry.focus_set()
        self.bind("<Return>", lambda _e: self.run_command())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._anim_tick)  # waveform + glow animation loop

        if start_loop or self.cfg.get("loop_default", False) \
                or os.environ.get("VOICE_BAR_LOOP", "") == "1":
            self.after(600, self.start_loop)

    # --- theming / animation -------------------------------------------
    def apply_theme(self, name):
        if name not in THEMES:
            return
        self.theme_name = name
        self.accent, self.accent2, self.glow = THEMES[name]
        self.cfg["accent"] = name
        _save_config(self.cfg)
        self._glow_frame.config(bg=self.accent)
        self.reply.config(fg=self.accent)
        self.mic_btn.config(bg=self.accent, fg="#0b0f1e")
        self.loop_btn.config(bg=self.accent2 if self.loop_running else self.accent)
        self.go_btn.config(bg=self.glow)
        self._refresh_panel_colours()
        self.set_status(f"Theme: {name} — looking good ✨", "success")

    def _slide_in(self):
        """Glide the bar down from above the screen on launch."""
        if self._slide_y < self._float_base_y:
            self._slide_y += 9
            self._y = self._slide_y
            self.geometry(f"{self._bar_w}x{self._current_height()}+{self._x}+{self._slide_y}")
            self.after(15, self._slide_in)
        else:
            self._y = self._float_base_y
            self._slide_done = True
            self.geometry(f"{self._bar_w}x{self._current_height()}+{self._x}+{self._y}")

    def _current_height(self):
        return self._bar_h + (340 if self._panel_open else 0)

    # --- dragging the floating bar -------------------------------------
    def _start_drag(self, event):
        self._drag = (event.x_root, event.y_root, self._x, self._y)

    def _drag(self, event):
        if not self._drag:
            return
        dx = event.x_root - self._drag[0]
        dy = event.y_root - self._drag[1]
        self._x = max(0, self._drag[2] + dx)
        self._y = max(0, self._drag[3] + dy)
        self._float_base_y = self._y  # breathing floats around here now
        self.geometry(f"{self._bar_w}x{self._current_height()}+{self._x}+{self._y}")

    def _end_drag(self, _event=None):
        self._drag = None

    def _anim_tick(self):
        """Lightweight canvas animation: mic waveform + pulsing glow.
        Runs on after(), no new dependencies, ~12 fps."""
        self._anim_phase += 1
        phase = self._anim_phase
        # Waveform bars: lively while listening, gentle pulse while
        # thinking, flat line when idle.
        self.wave.delete("all")
        n = 24
        for i in range(n):
            if self._state == "listening":
                h = 4 + abs(math.sin(phase * 0.35 + i * 0.7)) * 20 \
                    + random.random() * 6
            elif self._state == "thinking":
                h = 6 + abs(math.sin(phase * 0.2 + i * 0.4)) * 10
            elif self._state == "success":
                h = 8 + abs(math.sin(i * 0.9)) * 6
            else:
                h = 3
            x0 = 4 + i * 5
            colour = self.accent if i % 2 == 0 else self.accent2
            self.wave.create_rectangle(x0, 14 - h / 2, x0 + 3, 14 + h / 2,
                                       fill=colour, outline="")
        # Pulsing glow border while listening / thinking.
        if self._state in ("listening", "thinking"):
            pulse = 0.55 + 0.45 * math.sin(phase * 0.25)
            self._glow_frame.config(
                bg=self.accent if self._state == "listening" else self.accent2)
            self._glow_frame.config(highlightthickness=0)
        # Breathing: the floating bar gently bobs ±2px once it has
        # slid in (not while the user is dragging it).
        if self._slide_done and not self._drag:
            bob = int(round(2 * math.sin(phase * 0.08)))
            new_y = self._float_base_y + bob
            if new_y != self._y:
                self._y = new_y
                self.geometry(f"{self._bar_w}x{self._current_height()}+{self._x}+{self._y}")
        self.after(80, self._anim_tick)

    # --- UI ------------------------------------------------------------
    def _build_ui(self):
        # Outer glow frame (the neon border) + inner glass frame.
        self._glow_frame = tk.Frame(self, bg=self.accent, bd=0)
        self._glow_frame.pack(fill="both", expand=True, padx=0, pady=0)
        self._inner = tk.Frame(self._glow_frame, bg=BG, bd=0)
        self._inner.pack(fill="both", expand=True, padx=2, pady=2)

        bar = tk.Frame(self._inner, bg=BG)
        bar.pack(fill="x", padx=6, pady=4)
        # Drag the floating bar anywhere: grab the bar, orb or waveform.
        for widget in (bar,):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)
            widget.bind("<ButtonRelease-1>", self._end_drag)
        self._drag_widgets = [bar]

        # Animated orb / logo.
        self.orb = tk.Canvas(bar, width=34, height=34, bg=BG,
                             highlightthickness=0)
        self.orb.pack(side="left", padx=(2, 6))
        self.orb.create_oval(4, 4, 30, 30, fill=self.accent, outline=self.accent2, width=2)
        self.orb.create_text(17, 18, text="✦", fill="#0b0f1e",
                             font=("Segoe UI", 13, "bold"))

        # Mic waveform (animated) — sits next to the entry.
        self.wave = tk.Canvas(bar, width=124, height=28, bg=BG,
                              highlightthickness=0)
        self.wave.pack(side="left", padx=2)

        self.entry = tk.Entry(bar, font=("Segoe UI", 12), bg=FIELD_BG,
                              fg=TEXT, insertbackground=self.accent,
                              relief="flat", bd=0)
        self.entry.pack(side="left", fill="x", expand=True, padx=4, ipady=7)
        self.entry.insert(0, "Type or speak a command…")
        self.entry.bind("<FocusIn>", self._clear_placeholder)

        self.mic_btn = tk.Button(bar, text="🎤", command=self.listen_once,
                                 bg=self.accent, fg="#0b0f1e",
                                 font=("Segoe UI", 11, "bold"),
                                 relief="flat", padx=9, bd=0,
                                 activebackground=self.accent2)
        self.mic_btn.pack(side="left", padx=2)

        self.loop_btn = tk.Button(bar, text="🔁 Loop", command=self.toggle_loop,
                                  bg="#1a2340", fg=TEXT,
                                  font=("Segoe UI", 10, "bold"),
                                  relief="flat", padx=8, bd=0)
        self.loop_btn.pack(side="left", padx=2)

        self.go_btn = tk.Button(bar, text="Go ▶", command=self.run_command,
                                bg=self.glow, fg="white",
                                font=("Segoe UI", 10, "bold"),
                                relief="flat", padx=10, bd=0)
        self.go_btn.pack(side="left", padx=2)

        self.panel_btn = tk.Button(bar, text="▾", command=self.toggle_panel,
                                   bg=BG, fg=MUTED, font=("Segoe UI", 11),
                                   relief="flat", padx=6, bd=0)
        self.panel_btn.pack(side="left", padx=2)

        tk.Button(bar, text="✕", command=self._on_close, bg=BG, fg=MUTED,
                  font=("Segoe UI", 11), relief="flat", bd=0).pack(side="left", padx=2)

        # Reply bubble — the assistant's reply as TEXT on the bar
        # itself (v6). Shown even when the panel is closed, so in text
        # mode you read the answer right here, not just in a status line.
        self.reply = tk.Label(self._inner,
                              text="👋 Hi! I'm Voice Bar — ask me anything, or tell me what to do.",
                              bg=BG, fg=self.accent, font=("Segoe UI", 10),
                              anchor="w", wraplength=730, justify="left")
        self.reply.pack(fill="x", padx=10, pady=(0, 2))

        self.status = tk.Label(self._inner, text="Ready — type, or click 🎤 / 🔁 Loop",
                               bg=BG, fg=MUTED, font=("Segoe UI", 9),
                               anchor="w")
        self.status.pack(side="bottom", fill="x", padx=10, pady=(0, 4))

        # --- Expandable panel (hidden until ▾) ---
        self.panel = tk.Frame(self._inner, bg=PANEL_BG)
        self._build_panel()
        # Dragging must work on the whole floating bar, not just one
        # handle: the borderless (overrideredirect) window has no title
        # bar to grab, so bind press-drag-release on the bar itself,
        # its glow frame, inner frame, orb, waveform, reply and status
        # labels. Entry/buttons are NOT draggable — they need clicks
        # and typing. The drag code is deliberately simple and robust:
        # press records the mouse + window position, motion moves the
        # window by the same delta, release clears the drag. It cannot
        # be visually tested on Linux (no display), so it uses only
        # x_root/y_root + geometry(), no platform tricks.
        for widget in (self._glow_frame, self._inner, self.orb, self.wave,
                       self.reply, self.status, *self._drag_widgets):
            try:
                widget.bind("<ButtonPress-1>", self._start_drag, add="+")
                widget.bind("<B1-Motion>", self._drag, add="+")
                widget.bind("<ButtonRelease-1>", self._end_drag, add="+")
            except Exception:
                pass

    def _build_panel(self):
        # Context + last heard.
        self.ctx_label = tk.Label(self.panel, text="Context: —", bg=PANEL_BG,
                                  fg=self.accent, font=("Segoe UI", 10, "bold"),
                                  anchor="w")
        self.ctx_label.pack(fill="x", padx=10, pady=(6, 0))
        self.last_label = tk.Label(self.panel, text="Last heard: —", bg=PANEL_BG,
                                   fg=TEXT, font=("Segoe UI", 9), anchor="w")
        self.last_label.pack(fill="x", padx=10)

        # Chat with Voice Bar (v6) — user messages + assistant replies,
        # with timestamps. This is the in-bar chat history for text mode.
        tk.Label(self.panel, text="💬 Chat with Voice Bar", bg=PANEL_BG,
                 fg=TEXT, font=("Segoe UI", 10, "bold"), anchor="w").pack(
                     fill="x", padx=10, pady=(6, 0))
        self.chat_box = tk.Text(self.panel, bg=FIELD_BG, fg=TEXT,
                                font=("Segoe UI", 9), relief="flat", bd=0,
                                height=6, wrap="word", state="disabled")
        self.chat_box.pack(fill="both", expand=True, padx=10, pady=4)
        self._render_chat()

        # Quick-action chips.
        chips = tk.Frame(self.panel, bg=PANEL_BG)
        chips.pack(fill="x", padx=10, pady=6)
        for label, cmd in (
            ("▶ YouTube", "open youtube"),
            ("🔍 Google", "open google"),
            ("⏸ Pause", "pause"),
            ("▶ Play", "play"),
            ("⛶ Fullscreen", "fullscreen"),
            ("⏭ Skip Ad", "skip ad"),
            ("👍 Like", "like"),
            ("💾 Save", "save this video"),
            ("＋ New Tab", "new tab"),
            ("✕ Close Tab", "close tab"),
            ("📸 Screenshot", "take a screenshot"),
            ("🔗 Copy Link", "copy this link"),
        ):
            tk.Button(chips, text=label, command=lambda c=cmd: self._quick(c),
                      bg=FIELD_BG, fg=TEXT, font=("Segoe UI", 9),
                      relief="flat", padx=7, pady=3, bd=0).pack(side="left", padx=2, pady=2)

        # History: search + list + clear.
        hist_bar = tk.Frame(self.panel, bg=PANEL_BG)
        hist_bar.pack(fill="x", padx=10, pady=(2, 0))
        tk.Label(hist_bar, text="History", bg=PANEL_BG, fg=TEXT,
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        self.hist_search = tk.Entry(hist_bar, font=("Segoe UI", 9),
                                    bg=FIELD_BG, fg=TEXT, relief="flat", bd=0,
                                    insertbackground=self.accent)
        self.hist_search.pack(side="left", fill="x", expand=True, padx=6)
        self.hist_search.insert(0, "Search history…")
        self.hist_search.bind("<FocusIn>", lambda e: self._clear_hist_placeholder())
        self.hist_search.bind("<KeyRelease>", lambda e: self._refresh_history())
        tk.Button(hist_bar, text="Clear", command=self._clear_history_ui,
                  bg=FIELD_BG, fg=MUTED, font=("Segoe UI", 9),
                  relief="flat", padx=7, bd=0).pack(side="left")

        self.hist_list = tk.Listbox(self.panel, bg=FIELD_BG, fg=TEXT,
                                    font=("Segoe UI", 9), relief="flat", bd=0,
                                    height=6, selectbackground=self.accent)
        self.hist_list.pack(fill="both", expand=True, padx=10, pady=4)

        # Settings row: voice/text mode + accent picker.
        settings = tk.Frame(self.panel, bg=PANEL_BG)
        settings.pack(fill="x", padx=10, pady=(0, 8))
        self.mode_btn = tk.Button(settings, text="Mode: 🎤 Voice",
                                  command=self.toggle_mode,
                                  bg=FIELD_BG, fg=TEXT, font=("Segoe UI", 9),
                                  relief="flat", padx=7, bd=0)
        self.mode_btn.pack(side="left", padx=2)
        tk.Label(settings, text="Accent:", bg=PANEL_BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 2))
        for name, (c1, _c2, _g) in THEMES.items():
            tk.Button(settings, text="●", fg=c1, bg=PANEL_BG,
                      font=("Segoe UI", 12), relief="flat", bd=0,
                      command=lambda n=name: self.apply_theme(n)).pack(side="left")
        tk.Label(settings, text="Drag the bar to move it  •  Loop = always listening",
                 bg=PANEL_BG, fg=MUTED, font=("Segoe UI", 8)).pack(side="right")
        self._refresh_panel_colours()
        self._refresh_history()

    def _refresh_panel_colours(self):
        # Keep the panel readable after a theme change.
        try:
            self.ctx_label.config(fg=self.accent)
        except Exception:
            pass

    def _clear_hist_placeholder(self):
        if self.hist_search.get() == "Search history…":
            self.hist_search.delete(0, tk.END)

    def toggle_panel(self):
        self._panel_open = not self._panel_open
        self.panel_btn.config(text="▴" if self._panel_open else "▾")
        if self._panel_open:
            self.panel.pack(fill="both", expand=True, padx=2, pady=(0, 2))
            self._refresh_history()
        else:
            self.panel.pack_forget()
        h = self._current_height()
        self.geometry(f"{self._bar_w}x{h}+{self._x}+{self._y}")

    def toggle_mode(self):
        self.voice_mode = not self.voice_mode
        self.cfg["voice_mode"] = self.voice_mode
        _save_config(self.cfg)
        self.mode_btn.config(text="Mode: 🎤 Voice" if self.voice_mode else "Mode: ⌨️ Text")
        self.mic_btn.config(state="normal" if self.voice_mode else "disabled")
        self.loop_btn.config(state="normal" if self.voice_mode else "disabled")
        if not self.voice_mode and self.loop_running:
            self.stop_loop()
        self.set_status("Voice mode on — mic + Loop work" if self.voice_mode
                        else "Text mode — type your commands", "idle")

    def _quick(self, command):
        """Run a quick-action chip command."""
        self.entry.delete(0, tk.END)
        self.entry.insert(0, command)
        self.run_command()

    # --- chat (v6) -----------------------------------------------------
    def _add_chat(self, who, text):
        """Add one line to the in-bar chat history (with timestamp)."""
        self.chat_messages.append({"time": time.strftime("%H:%M"),
                                   "who": who, "text": text})
        self.chat_messages = self.chat_messages[-50:]
        self._render_chat()

    def _render_chat(self):
        try:
            self.chat_box.config(state="normal")
            self.chat_box.delete("1.0", tk.END)
            if not self.chat_messages:
                self.chat_box.insert(tk.END,
                    "Say hi, ask me anything, or tell me what to do — "
                    "it shows up here. 👋\n")
            for m in self.chat_messages[-12:]:
                self.chat_box.insert(tk.END,
                    f"{m['time']}  {m['who']}: {m['text']}\n")
            self.chat_box.see(tk.END)
            self.chat_box.config(state="disabled")
        except Exception:
            pass

    def set_reply(self, text, state="success"):
        """Show the assistant's reply as text on the bar itself."""
        self.reply.config(text=text, fg=STATUS_COLOURS.get(state, self.accent))
        self.update_idletasks()

    # --- history -------------------------------------------------------
    def _add_history(self, command, result):
        self.history.append({"time": time.strftime("%H:%M"), "command": command,
                             "result": result})
        self.history = self.history[-50:]
        self.last_label.config(text=f"Last heard: {command}")
        self._refresh_history()

    def _refresh_history(self):
        try:
            filt = self.hist_search.get().strip().lower()
        except Exception:
            filt = ""
        if filt in ("", "search history…"):
            filt = ""
        self.hist_list.delete(0, tk.END)
        shown = [h for h in self.history
                 if not filt or filt in h["command"].lower()
                 or filt in h["result"].lower()]
        for h in shown[-8:]:
            self.hist_list.insert(tk.END,
                                  f"{h['time']}  {h['command']}  →  {h['result'][:70]}")
        if not shown:
            self.hist_list.insert(tk.END, "No history yet — try a command.")

    def _clear_history_ui(self):
        self.history.clear()
        self._refresh_history()
        self.set_status("History cleared", "success")

    # --- status --------------------------------------------------------
    def _clear_placeholder(self, _event=None):
        if self.entry.get() == "Type or speak a command…":
            self.entry.delete(0, tk.END)

    def set_status(self, text, state="idle"):
        self._state = state
        self.status.config(text=text, fg=STATUS_COLOURS.get(state, MUTED))
        self.update_idletasks()
        where = self.context.describe()
        tab = tab_status()
        bits = [b for b in (where, tab) if b]
        self.ctx_label.config(
            text="Context: " + (" • ".join(bits) if bits else "— (no site open yet)"))

    def _status_suffix(self, used_llm):
        parts = []
        where = self.context.describe()
        if where:
            parts.append(where)
        tab = tab_status()
        if tab:
            parts.append(tab)
        parts.append("Groq" if used_llm else "local parser")
        if self.loop_running:
            parts.append("Loop on")
        return "  •  " + "  •  ".join(parts) if parts else ""

    # --- one command, typed or heard: parse -> run -> update context ---
    def run_command(self):
        text = self.entry.get().strip()
        if not text or text == "Type or speak a command…":
            return
        self.set_status("Thinking…", "thinking")
        threading.Thread(target=self._run_text, args=(text,), daemon=True).start()

    def _say(self, text, state="thinking"):
        """Show a spoken-style line in the reply bubble + status."""
        self.after(0, lambda: self.set_reply(text, state))
        self.after(0, lambda: self.set_status(text, state))

    def _finish(self, text, result, used_llm, ok=True):
        """Show the final reply in the bar + chat + history, clear entry."""
        reply = result
        self.after(0, lambda: self._add_chat("You", text))
        self.after(0, lambda: self._add_chat("Voice Bar", reply))
        self.after(0, lambda: self.set_reply(reply, "success" if ok else "error"))
        self.after(0, lambda: self.set_status(
            f"🎙 '{text}' → {result}{self._status_suffix(used_llm)}",
            "success" if ok else "error"))
        self.after(0, lambda: self._add_history(text, result))
        self.after(0, lambda: self.entry.delete(0, tk.END))
        return reply

    def _run_text(self, text):
        """Run one message in a worker thread. Returns the reply string.

        v6 flow:
        1. CHAT first: greetings / small talk / plain questions get a
           conversational reply (Groq + memory, else built-in replies)
           shown as text in the bar and in the chat area.
        2. Otherwise say the spoken confirmation FIRST ("Playing that
           for you…") in the bar, THEN do the action in the browser.
        3. Main path (v5): the AGENTIC loop (agent.py). Fallback: the
           old fixed parse + execute path when Groq is unavailable.
           UI-owned commands (timer/history) and cheap no-browser ones
           (time/date/open_app) skip the agent and use the old path.
        """
        try:
            routed = parse_local(text, context=self.context)
            routed_name = routed.get("action")

            # --- 1. Conversational chat (v6) ---
            if routed_name == "chat":
                reply, used_llm = chat(text, memory=self.chat_memory)
                self.chat_memory.add(text, reply)
                return self._finish(text, reply, used_llm, ok=True)

            # --- 2. Spoken confirmation FIRST, then the action ---
            say = confirmation_for(routed)
            if say:
                self._say(say, "thinking")

            if routed_name in ("set_timer", "show_history", "search_history",
                               "clear_history", "tell_time", "tell_date",
                               "open_app", "open_browser", "browser_fullscreen",
                               "browser_exit_fullscreen", "new_tab"):
                action, used_llm = routed, False
                name = routed_name
            else:
                # Agent loop first, when a Groq key is available.
                if os.environ.get("GROQ_API_KEY", "").strip():
                    try:
                        from agent import run_command_agent
                        result, used_llm, steps = run_command_agent(
                            text, context=self.context)
                    except Exception:
                        result, used_llm = None, False
                    if result is not None:
                        ok = not result.startswith(("Sorry", "Couldn't", "No ",
                                                    "I can't", "Tried 8 steps"))
                        return self._finish(text, result, True, ok=ok)
                # Fallback: old fixed parse + execute.
                action, used_llm = parse_command(text, context=self.context)
                name = action.get("action")
                say = confirmation_for(action)
                if say and say != confirmation_for(routed):
                    self._say(say, "thinking")
            # UI-owned actions: timers, history show/search/clear.
            if name == "set_timer":
                self.after(0, lambda: self._set_timer_ui(action))
                result = (f"Timer set for {action.get('minutes')} minute(s)"
                          + (f" — {action.get('note')}" if action.get("note") else ""))
                return self._finish(text, f"⏰ {result}", used_llm, ok=True)
            if name == "show_history":
                self.after(0, lambda: self._open_panel_and_refresh())
                result = f"Showing {len(self.history)} recent command(s) in the panel"
                return self._finish(text, result, used_llm, ok=True)
            if name == "search_history":
                q = action.get("query", "")
                self.after(0, lambda: self._search_history_ui(q))
                matches = [h for h in self.history
                           if q.lower() in h["command"].lower()
                           or q.lower() in h["result"].lower()]
                result = f"Found {len(matches)} history match(es) for '{q}'"
                return self._finish(text, result, used_llm, ok=True)
            if name == "clear_history":
                self.after(0, lambda: self._clear_history_ui())
                return self._finish(text, "History cleared", used_llm, ok=True)
            result, _ctx = execute(action, context=self.context)
            # Copy-link: also put it on the Tk clipboard as a backup.
            if name == "copy_link":
                try:
                    page = _current_page()
                    url = page.url if page else ""
                    if url:
                        self.after(0, lambda u=url: (
                            self.clipboard_clear(), self.clipboard_append(u)))
                except Exception:
                    pass
            ok = not result.startswith(("Sorry", "Couldn't", "No ", "I can't"))
            return self._finish(text, result, used_llm, ok=ok)
        except Exception as exc:  # never crash the bar on a bad command
            self.after(0, lambda: self.set_status(f"Error: {exc}", "error"))
            self.after(0, lambda: self.set_reply(f"Oops — something went wrong: {exc}", "error"))
            return f"Error: {exc}"

    def _open_panel_and_refresh(self):
        if not self._panel_open:
            self.toggle_panel()
        self._refresh_history()

    def _search_history_ui(self, query):
        self._open_panel_and_refresh()
        self.hist_search.delete(0, tk.END)
        self.hist_search.insert(0, query)
        self._refresh_history()

    def _set_timer_ui(self, action):
        minutes = int(action.get("minutes", 5))
        note = (action.get("note") or "").strip()
        label = note or f"{minutes} minute timer"
        tid = self.after(minutes * 60000,
                         lambda: self._timer_done(label))
        self._timers.append(tid)
        self.set_status(f"⏰ Timer set: {label} — {minutes} min", "success")

    def _timer_done(self, label):
        self.set_status(f"⏰ Time's up: {label}!", "success")
        messagebox.showinfo("Voice Bar — Timer", f"Time's up: {label}")

    # --- one-shot mic (single click) ---
    def listen_once(self):
        if not self.voice_mode:
            self.set_status("Text mode is on — switch to Voice mode to use the mic", "error")
            return
        if self.loop_running:
            return  # the loop is already listening
        self.set_status("Listening… speak now", "listening")
        threading.Thread(target=self._do_listen_once, daemon=True).start()

    def _do_listen_once(self):
        try:
            from voice import listen

            text = listen()
            if text:
                self.after(0, lambda: self.entry.delete(0, tk.END))
                self.after(0, lambda: self.entry.insert(0, text))
                self.after(0, self.run_command)
            else:
                self.after(0, lambda: self.set_status("Didn't catch that — try typing", "error"))
        except RuntimeError as exc:
            self.after(0, lambda: messagebox.showwarning(
                "Microphone", str(exc) + "\n\nYou can still type commands."))
            self.after(0, lambda: self.set_status("Mic unavailable — type instead", "error"))
        except Exception as exc:
            self.after(0, lambda: self.set_status(f"Mic error: {exc}", "error"))

    # --- continuous listening loop (WhisperFlow-style) ---
    def toggle_loop(self):
        if self.loop_running:
            self.stop_loop()
        else:
            self.start_loop()

    def start_loop(self):
        if self.loop_running:
            return
        if not self.voice_mode:
            self.set_status("Text mode is on — switch to Voice mode for Loop", "error")
            return
        self.loop_running = True
        self._loop_stop.clear()
        self.loop_btn.config(text="■ Stop", bg="#ef4444")
        self.set_status("🎙 Listening… (Loop on — just speak, say 'stop listening' to end)",
                        "listening")
        self._loop_thread = threading.Thread(target=self._loop_worker, daemon=True)
        self._loop_thread.start()

    def stop_loop(self):
        self._loop_stop.set()
        self.loop_running = False
        self.loop_btn.config(text="🔁 Loop", bg="#1a2340")
        self.set_status("Loop stopped — type or click Mic for one command", "idle")

    def _loop_worker(self):
        """listen -> transcribe -> run -> listen again, until stopped."""
        try:
            from voice import ContinuousListener

            listener = ContinuousListener()
        except RuntimeError as exc:
            self.after(0, lambda: messagebox.showwarning(
                "Microphone", str(exc) + "\n\nLoop mode needs a mic. "
                "You can still type commands."))
            self.after(0, self.stop_loop)
            return
        try:
            while not self._loop_stop.is_set():
                self.after(0, lambda: self.set_status(
                    "🎙 Listening… (Loop on — say 'stop listening' to end)"
                    + (f"  •  {self.context.describe()}" if self.context.describe() else ""),
                    "listening"))
                text = listener.listen_once()
                if self._loop_stop.is_set():
                    break
                if not text:
                    continue  # silence — keep listening, don't stop
                heard = text.strip()
                if heard.lower() in STOP_PHRASES:
                    self.after(0, self.stop_loop)
                    break
                self.after(0, lambda t=heard: self.entry.delete(0, tk.END))
                self.after(0, lambda t=heard: self.entry.insert(0, t))
                # Run it here in the loop thread, then loop again.
                self._run_text(heard)
        except Exception as exc:
            self.after(0, lambda: self.set_status(f"Loop error: {exc}", "error"))
            self.after(0, self.stop_loop)
        finally:
            listener.close()

    def _on_close(self):
        self._loop_stop.set()
        self.loop_running = False
        for tid in self._timers:
            try:
                self.after_cancel(tid)
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    if not os.environ.get("GROQ_API_KEY"):
        print("Note: no GROQ_API_KEY found — running with the local parser only.")
        print("Put your free key in .env to enable the Groq brain (see README).")
    VoiceBar(start_loop="--loop" in sys.argv).mainloop()
