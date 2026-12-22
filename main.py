"""Voice Bar — a small assistant bar pinned to the top of your Windows screen.

Type a command or press the mic and speak it, e.g.:
    "open YouTube and search lofi music"
    "play Arijit Singh songs on YouTube"
    "open calculator"  /  "what time is it"

Setup (Windows):
    pip install -r requirements.txt
    playwright install chromium
    copy .env.example to .env and put your free Groq API key in it
    python main.py

The Groq key is optional: without it the bar still works for common
commands using its built-in local parser.
"""

import os
import threading
import tkinter as tk
from tkinter import messagebox

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads GROQ_API_KEY from .env — never hardcoded
except ImportError:
    pass  # dotenv not installed yet; env vars still work if set directly

from actions import execute
from brain import parse_command


class VoiceBar(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Voice Bar")
        self.configure(bg="#1e1e2e")

        # Small bar, centred at the top of the screen, always on top.
        screen_w = self.winfo_screenwidth()
        width, height = 640, 56
        self.geometry(f"{width}x{height}+{(screen_w - width) // 2}+8")
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.overrideredirect(False)

        self.mode = tk.StringVar(value="text")  # "text" or "voice"
        self.listening = False

        self._build_ui()
        self.entry.focus_set()
        self.bind("<Return>", lambda _e: self.run_command())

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

        self.go_btn = tk.Button(self, text="Go ▶", command=self.run_command,
                                bg="#22c55e", fg="white", font=("Segoe UI", 10, "bold"),
                                relief="flat", padx=10)
        self.go_btn.pack(side="left", **pad)

        tk.Button(self, text="✕", command=self.destroy, bg="#1e1e2e",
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

    def run_command(self):
        text = self.entry.get().strip()
        if not text or text == "Type or speak a command…":
            return
        self.set_status("Thinking…")
        threading.Thread(target=self._do_command, args=(text,), daemon=True).start()

    def _do_command(self, text):
        try:
            action, used_llm = parse_command(text)
            result = execute(action)
            self.after(0, lambda: self.set_status(
                result + ("  •  Groq" if used_llm else "  •  local parser")))
        except Exception as exc:  # never crash the bar on a bad command
            self.after(0, lambda: self.set_status(f"Error: {exc}"))
        self.after(0, lambda: self.entry.delete(0, tk.END))

    def listen_once(self):
        if self.listening:
            return
        self.listening = True
        self.set_status("Listening… speak now")
        threading.Thread(target=self._do_listen, daemon=True).start()

    def _do_listen(self):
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
        finally:
            self.listening = False


if __name__ == "__main__":
    if not os.environ.get("GROQ_API_KEY"):
        print("Note: no GROQ_API_KEY found — running with the local parser only.")
        print("Put your free key in .env to enable the Groq brain (see README).")
    VoiceBar().mainloop()
