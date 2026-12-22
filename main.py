"""Voice Bar — a small assistant bar pinned to the top of your Windows screen.

WhisperFlow-style: it can listen in a continuous loop — listen,
transcribe, do the thing, listen again — and it remembers context,
so "open youtube" then "search arijit singh" searches ON YouTube.

Examples:
    "open YouTube and search lofi music"
    "play Arijit Singh songs on YouTube"
    "open calculator"  /  "what time is it"
    "fill name with Aayush"  /  "click login"  /  "press enter"
    "scroll down"  /  "go back"

Setup (Windows):
    pip install -r requirements.txt
    playwright install chromium
    copy .env.example to .env and put your free Groq API key in it
    python main.py            # normal mode
    python main.py --loop     # start straight into continuous listening

The Groq key is optional: without it the bar still works for common
commands using its built-in local parser.
"""

import os
import sys
import threading
import tkinter as tk
from tkinter import messagebox

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads GROQ_API_KEY from .env — never hardcoded
except ImportError:
    pass  # dotenv not installed yet; env vars still work if set directly

from actions import execute, tab_status
from brain import SessionContext, parse_command

# Saying any of these while the loop is running stops the loop.
STOP_PHRASES = ("stop listening", "stop loop", "stop voice bar", "quit listening")


class VoiceBar(tk.Tk):
    def __init__(self, start_loop=False):
        super().__init__()
        self.title("Voice Bar")
        self.configure(bg="#1e1e2e")

        # Small bar, centred at the top of the screen, always on top.
        screen_w = self.winfo_screenwidth()
        width, height = 760, 64
        self.geometry(f"{width}x{height}+{(screen_w - width) // 2}+8")
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.overrideredirect(False)

        # One session context for the whole run — typing and voice
        # share it, so "open youtube" (typed) + "search X" (spoken)
        # still searches on YouTube.
        self.context = SessionContext()
        self.loop_running = False
        self._loop_stop = threading.Event()
        self._loop_thread = None

        self._build_ui()
        self.entry.focus_set()
        self.bind("<Return>", lambda _e: self.run_command())
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if start_loop or os.environ.get("VOICE_BAR_LOOP", "") == "1":
            self.after(500, self.start_loop)

    def _build_ui(self):
        pad = {"padx": 4, "pady": 12}
        tk.Label(self, text="🎙️", bg="#1e1e2e", fg="white",
                 font=("Segoe UI", 14)).pack(side="left", **pad)

        self.entry = tk.Entry(self, font=("Segoe UI", 12), bg="#2d2d44",
                              fg="white", insertbackground="white",
                              relief="flat")
        self.entry.pack(side="left", fill="x", expand=True, **pad)
        self.entry.insert(0, "Type or speak a command…")
        self.entry.bind("<FocusIn>", self._clear_placeholder)

        self.mic_btn = tk.Button(self, text="🎤 Mic", command=self.listen_once,
                                 bg="#7c3aed", fg="white", font=("Segoe UI", 10, "bold"),
                                 relief="flat", padx=10)
        self.mic_btn.pack(side="left", **pad)

        self.loop_btn = tk.Button(self, text="🔁 Loop", command=self.toggle_loop,
                                  bg="#0ea5e9", fg="white", font=("Segoe UI", 10, "bold"),
                                  relief="flat", padx=10)
        self.loop_btn.pack(side="left", **pad)

        self.go_btn = tk.Button(self, text="Go ▶", command=self.run_command,
                                bg="#22c55e", fg="white", font=("Segoe UI", 10, "bold"),
                                relief="flat", padx=10)
        self.go_btn.pack(side="left", **pad)

        tk.Button(self, text="✕", command=self._on_close, bg="#1e1e2e",
                  fg="#9ca3af", font=("Segoe UI", 10), relief="flat").pack(side="left", **pad)

        self.status = tk.Label(self, text="", bg="#1e1e2e", fg="#9ca3af",
                               font=("Segoe UI", 9))
        self.status.pack(side="bottom", fill="x")

    def _clear_placeholder(self, _event=None):
        if self.entry.get() == "Type or speak a command…":
            self.entry.delete(0, tk.END)

    def set_status(self, text):
        self.status.config(text=text)
        self.update_idletasks()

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
        self.set_status("Thinking…")
        threading.Thread(target=self._run_text, args=(text,), daemon=True).start()

    def _run_text(self, text):
        """Run one command in a worker thread. Returns the status string."""
        try:
            action, used_llm = parse_command(text, context=self.context)
            result, _ctx = execute(action, context=self.context)
            status = f"🎙 '{text}' → {result}{self._status_suffix(used_llm)}"
            self.after(0, lambda: self.set_status(status))
            self.after(0, lambda: self.entry.delete(0, tk.END))
            return status
        except Exception as exc:  # never crash the bar on a bad command
            self.after(0, lambda: self.set_status(f"Error: {exc}"))
            return f"Error: {exc}"

    # --- one-shot mic (single click) ---
    def listen_once(self):
        if self.loop_running:
            return  # the loop is already listening
        self.set_status("Listening… speak now")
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
                self.after(0, lambda: self.set_status("Didn't catch that — try typing"))
        except RuntimeError as exc:
            self.after(0, lambda: messagebox.showwarning(
                "Microphone", str(exc) + "\n\nYou can still type commands."))
            self.after(0, lambda: self.set_status("Mic unavailable — type instead"))
        except Exception as exc:
            self.after(0, lambda: self.set_status(f"Mic error: {exc}"))

    # --- continuous listening loop (WhisperFlow-style) ---
    def toggle_loop(self):
        if self.loop_running:
            self.stop_loop()
        else:
            self.start_loop()

    def start_loop(self):
        if self.loop_running:
            return
        self.loop_running = True
        self._loop_stop.clear()
        self.loop_btn.config(text="■ Stop", bg="#ef4444")
        self.set_status("🎙 Listening… (Loop on — just speak, say 'stop listening' to end)")
        self._loop_thread = threading.Thread(target=self._loop_worker, daemon=True)
        self._loop_thread.start()

    def stop_loop(self):
        self._loop_stop.set()
        self.loop_running = False
        self.loop_btn.config(text="🔁 Loop", bg="#0ea5e9")
        self.set_status("Loop stopped — type or click Mic for one command")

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
                    + (f"  •  {self.context.describe()}" if self.context.describe() else "")))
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
            self.after(0, lambda: self.set_status(f"Loop error: {exc}"))
            self.after(0, self.stop_loop)
        finally:
            listener.close()

    def _on_close(self):
        self._loop_stop.set()
        self.loop_running = False
        self.destroy()


if __name__ == "__main__":
    if not os.environ.get("GROQ_API_KEY"):
        print("Note: no GROQ_API_KEY found — running with the local parser only.")
        print("Put your free key in .env to enable the Groq brain (see README).")
    VoiceBar(start_loop="--loop" in sys.argv).mainloop()
