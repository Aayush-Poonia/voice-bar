"""Voice Bar — do the thing.

Executes the small, safe action list from brain.py:
- Browser work is REAL: Playwright (Chromium) actually opens YouTube /
  websites and types the search — it does not just print what it would do.
- Desktop apps are opened only from a safe whitelist, via Windows
  startfile / the app's own executable. No file deletion, no system
  changes, no shell commands built from user text.

A single Chromium browser is kept open and reused across commands so
each new search is fast instead of launching a fresh browser every time.
"""

import datetime
import os
import subprocess
import threading
import urllib.parse
import webbrowser

_lock = threading.Lock()
_browser = None
_page = None

# Safe Windows apps only. Values are the command Windows can launch.
SAFE_APP_COMMANDS = {
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "spotify": "spotify.exe",
    "whatsapp": "whatsapp.exe",
}


def _get_page():
    """Launch (once) and reuse a Playwright Chromium page."""
    global _browser, _page
    with _lock:
        if _page is not None:
            try:
                if not _page.is_closed():
                    return _page
            except Exception:
                _page = None
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        _browser = pw.chromium.launch(headless=False)
        _page = _browser.new_page()
        return _page


def _open_in_browser(url):
    """Open a URL in the Playwright browser (falls back to the system browser)."""
    try:
        page = _get_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
    except Exception:
        # Playwright not installed / failed: still open it, just in the default browser.
        webbrowser.open(url)


def _youtube_search_url(query):
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)


def execute(action):
    """Run one parsed action. Returns a short human-readable result string."""
    name = action.get("action")

    if name == "open_youtube_search":
        query = action["query"]
        _open_in_browser(_youtube_search_url(query))
        return f"Searching YouTube for '{query}'"

    if name == "play_youtube":
        query = action["query"]
        page = _get_page()
        page.goto(_youtube_search_url(query), wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
        # Click the first video result (a real click, not a fake one).
        try:
            page.locator("ytd-video-renderer a#video-title").first.click(timeout=8000)
        except Exception:
            pass  # search results are still showing even if the click misses
        return f"Playing '{query}' on YouTube"

    if name == "open_website":
        _open_in_browser(action["url"])
        return f"Opening {action['url']}"

    if name == "search_web":
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(action["query"])
        _open_in_browser(url)
        return f"Searching the web for '{action['query']}'"

    if name == "open_app":
        app = action["name"]
        cmd = SAFE_APP_COMMANDS.get(app)
        if not cmd:
            return f"Sorry, I can't open '{app}'"
        try:
            if os.name == "nt":
                os.startfile(cmd)  # noqa: S606 — cmd comes only from the whitelist above
            else:
                subprocess.Popen([cmd])  # noqa: S603 — same whitelist, no user input
        except Exception:
            # App not installed under that name — try the default browser instead.
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(app))
        return f"Opening {app}"

    if name == "tell_time":
        return "It's " + datetime.datetime.now().strftime("%I:%M %p")

    if name == "tell_date":
        return "Today is " + datetime.date.today().strftime("%A, %d %B %Y")

    return "Sorry, I didn't understand that. Try: 'open YouTube and search lofi music'"
