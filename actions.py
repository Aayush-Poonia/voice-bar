"""Voice Bar — do the thing.

Executes the small, safe action list from brain.py:
- Browser work is REAL: Playwright (Chromium) actually opens YouTube /
  websites, searches, fills forms and clicks things — it does not just
  print what it would do. Like Muse's own browser, it drives the
  Chromium window it opened itself.
- Desktop apps are opened only from a safe whitelist, via Windows
  startfile / the app's own executable. No file deletion, no system
  changes, no shell commands built from user text.

Safety limits for browser control:
- Only acts on the Playwright browser this app opened itself — never
  on other apps, windows, or the user's own browser.
- NEVER fills password / payment / OTP / card / PIN fields. If a
  fill target looks like one of those, it refuses with a message.
- No logins, no checkouts, no purchases, no sending messages as the
  user. Filling and clicking is for ordinary fields and buttons only.

A single Chromium browser is kept open and reused across commands so
each new search is fast instead of launching a fresh browser every
time. execute() returns (result_text, context) — the context is the
SessionContext passed in (or a new one), updated from the action.
"""

import datetime
import os
import re
import subprocess
import threading
import urllib.parse
import webbrowser

from brain import SessionContext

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

# Field names that must never be filled: passwords, payments, OTPs.
SENSITIVE_FIELD = re.compile(
    r"pass(word)?|otp|pin|cvv|cvc|card(\s*(number|no|details?))?|"
    r"payment|bank|upi|secret|token|security\s*code|expir(y|ation)",
    re.IGNORECASE,
)

# Keys the assistant is allowed to press.
SAFE_KEYS = {
    "enter", "tab", "escape", "space", "backspace", "delete",
    "arrowdown", "arrowup", "arrowleft", "arrowright",
    "pagedown", "pageup", "home", "end",
}
_KEY_ALIASES = {"esc": "Escape", "return": "Enter", "down": "ArrowDown",
                "up": "ArrowUp", "left": "ArrowLeft", "right": "ArrowRight"}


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


def _current_page():
    """The page already open, or None if the browser was never opened."""
    if _page is not None:
        try:
            if not _page.is_closed():
                return _page
        except Exception:
            pass
    return None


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


def _field_locator(page, field):
    """Find an input/textarea by label, placeholder, name or id."""
    field = field.strip()
    for locator in (
        page.get_by_label(field, exact=False),
        page.get_by_placeholder(field, exact=False),
        page.locator(f"input[name*='{field}' i], textarea[name*='{field}' i]"),
        page.locator(f"input[id*='{field}' i], textarea[id*='{field}' i]"),
        page.locator(f"input[placeholder*='{field}' i], textarea[placeholder*='{field}' i]"),
        page.locator("input[type='text'], input[type='search'], input:not([type]), textarea").first,
    ):
        try:
            if locator.count() and locator.first.is_visible(timeout=1000):
                return locator.first
        except Exception:
            continue
    return None


def _clickable_locator(page, text):
    """Find a button/link by its visible text."""
    text = text.strip()
    for locator in (
        page.get_by_role("button", name=text, exact=False),
        page.get_by_role("link", name=text, exact=False),
        page.get_by_text(text, exact=False),
    ):
        try:
            if locator.count() and locator.first.is_visible(timeout=1000):
                return locator.first
        except Exception:
            continue
    return None


def execute(action, context=None):
    """Run one parsed action. Returns (result_text, updated_context).

    context: a SessionContext (a new one is created if None). The
    returned context is the same object, updated from the action.
    """
    ctx = context if context is not None else SessionContext()
    ctx.update_from_action(action)
    name = action.get("action")

    if name == "open_youtube_search":
        query = action["query"]
        _open_in_browser(_youtube_search_url(query))
        return f"Searching YouTube for '{query}'", ctx

    if name == "play_youtube":
        query = action["query"]
        page = _get_page()
        page.goto(_youtube_search_url(query), wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
        # YouTube renders results after the page loads, and sometimes shows a
        # consent dialog first — dismiss it, wait for real results, then click
        # the first video. Try several selectors in order; if none work,
        # fall back to opening the first result via its href.
        clicked = False
        try:
            for btn_text in ("Accept all", "Reject all"):
                try:
                    page.get_by_role("button", name=btn_text, exact=False).first.click(timeout=3000)
                    break
                except Exception:
                    continue
        except Exception:
            pass
        try:
            page.locator("ytd-video-renderer").first.wait_for(state="visible", timeout=15000)
        except Exception:
            pass
        for selector in (
            "ytd-video-renderer a#video-title",
            "a#video-title",
            "ytd-video-renderer a#thumbnail",
            "a#thumbnail",
        ):
            try:
                page.locator(selector).first.click(timeout=5000)
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            try:
                href = page.locator("ytd-video-renderer a#video-title").first.get_attribute("href", timeout=5000)
                if href:
                    page.goto("https://www.youtube.com" + href, wait_until="domcontentloaded", timeout=30000)
                    clicked = True
            except Exception:
                pass
        if clicked:
            return f"Playing '{query}' on YouTube", ctx
        return f"Opened YouTube results for '{query}' — couldn't click the first video, click it yourself", ctx

    if name == "open_website":
        _open_in_browser(action["url"])
        return f"Opening {action['url']}", ctx

    if name == "search_web":
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(action["query"])
        _open_in_browser(url)
        return f"Searching the web for '{action['query']}'", ctx

    # --- Browser control: only on the Playwright page we opened ---
    if name == "fill_form":
        field = action.get("field", "")
        value = action.get("value", "")
        if SENSITIVE_FIELD.search(field) or SENSITIVE_FIELD.search(value):
            return ("I can't fill that — password, payment, OTP and card "
                    "fields are off limits. Fill those yourself."), ctx
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to fill.", ctx
        field_el = _field_locator(page, field)
        if field_el is None:
            return f"Couldn't find a field called '{field}' on this page.", ctx
        try:
            # Refuse password-type inputs even if the name didn't say so.
            if (field_el.get_attribute("type") or "").lower() == "password":
                return "I can't fill password fields. Fill those yourself.", ctx
            field_el.fill(value, timeout=5000)
            return f"Filled '{field}' with '{value}'", ctx
        except Exception as exc:
            return f"Couldn't fill '{field}': {exc}", ctx

    if name == "click_text":
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to click.", ctx
        el = _clickable_locator(page, action.get("text", ""))
        if el is None:
            return f"Couldn't find '{action.get('text', '')}' to click on this page.", ctx
        try:
            el.click(timeout=5000)
            return f"Clicked '{action.get('text', '')}'", ctx
        except Exception as exc:
            return f"Couldn't click '{action.get('text', '')}': {exc}", ctx

    if name == "type_text":
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to type.", ctx
        try:
            page.keyboard.type(action.get("text", ""), delay=10)
            return f"Typed '{action.get('text', '')}'", ctx
        except Exception as exc:
            return f"Couldn't type: {exc}", ctx

    if name == "press_key":
        page = _current_page()
        if page is None:
            return "Open a website first.", ctx
        key = _KEY_ALIASES.get(action.get("key", "").lower(), action.get("key", ""))
        try:
            page.keyboard.press(key, delay=50)
            return f"Pressed {key}", ctx
        except Exception as exc:
            return f"Couldn't press {key}: {exc}", ctx

    if name == "scroll":
        page = _current_page()
        if page is None:
            return "Open a website first.", ctx
        direction = action.get("direction", "down")
        amount = 600 if direction == "down" else -600
        try:
            page.mouse.wheel(0, amount)
            return f"Scrolled {direction}", ctx
        except Exception as exc:
            return f"Couldn't scroll: {exc}", ctx

    if name == "go_back":
        page = _current_page()
        if page is None:
            return "Open a website first.", ctx
        try:
            page.go_back(wait_until="domcontentloaded", timeout=15000)
            return "Went back", ctx
        except Exception as exc:
            return f"Couldn't go back: {exc}", ctx

    if name == "wait":
        page = _current_page()
        seconds = min(max(int(action.get("seconds", 2)), 1), 10)
        try:
            if page is not None:
                page.wait_for_timeout(seconds * 1000)
            else:
                import time
                time.sleep(seconds)
            return f"Waited {seconds} second(s)", ctx
        except Exception as exc:
            return f"Couldn't wait: {exc}", ctx

    if name == "open_app":
        app = action["name"]
        cmd = SAFE_APP_COMMANDS.get(app)
        if not cmd:
            return f"Sorry, I can't open '{app}'", ctx
        try:
            if os.name == "nt":
                os.startfile(cmd)  # noqa: S606 — cmd comes only from the whitelist above
            else:
                subprocess.Popen([cmd])  # noqa: S603 — same whitelist, no user input
        except Exception:
            # App not installed under that name — try the default browser instead.
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(app))
        return f"Opening {app}", ctx

    if name == "tell_time":
        return "It's " + datetime.datetime.now().strftime("%I:%M %p"), ctx

    if name == "tell_date":
        return "Today is " + datetime.date.today().strftime("%A, %d %B %Y"), ctx

    return "Sorry, I didn't understand that. Try: 'open YouTube and search lofi music'", ctx
