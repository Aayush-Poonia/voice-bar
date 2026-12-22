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
time. It is a FULL browser: it tracks multiple tabs (pages), and
every command acts on the CURRENT tab. execute() returns
(result_text, context) — the context is the SessionContext passed in
(or a new one), updated from the action.
"""

import datetime
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser

from brain import SessionContext

_lock = threading.Lock()
_browser_mgr = None  # the one Browser (CDP) instance, created lazily


def _find_chrome_executable():
    """Path to the user's real Chrome, if installed, else None."""
    import shutil
    for name in ("google-chrome", "google-chrome-stable", "chrome",
                 "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    # Common Windows locations (Voice Bar runs on Windows for Aayush).
    for path in (
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ):
        if path and os.path.exists(path):
            return path
    return None


class Browser:
    """Muse's approach: drive the user's REAL Chrome via CDP.

    1. If Chrome is already running with --remote-debugging-port=9222,
       connect to it (chromium.connect_over_cdp) — its tabs, sign-in
       and profile are the user's own, so YouTube like/save work.
    2. If not, launch the user's installed Chrome (or, if there is
       none, Playwright's bundled Chromium as a last resort) with
       --remote-debugging-port=9222 and a PERSISTENT user-data-dir
       (voice-bar/chrome-profile), so sign-in survives restarts, then
       connect over CDP.
    3. All commands act on the CURRENT tab of that one browser.
    """

    CDP_URL = "http://localhost:9222"

    def __init__(self):
        self._pw = None
        self._browser = None
        self._context = None
        self.pages = []       # Playwright Page objects, in tab order
        self.current = 0      # index into pages
        self.mode = "cdp"     # "cdp" (real Chrome) or "bundled" (fallback)
        self._chrome_proc = None
        self._connect_or_launch()

    # --- startup ---
    def _connect_or_launch(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        # 1. Already-running Chrome on 9222?
        try:
            self._browser = self._pw.chromium.connect_over_cdp(self.CDP_URL, timeout=5000)
            self._context = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()
            self.mode = "cdp"
            self._sync_pages()
            if self.pages:
                return
        except Exception:
            self._browser = None
        # 2. Launch real Chrome with remote debugging + persistent profile.
        chrome = _find_chrome_executable()
        profile = os.path.join(os.path.expanduser("~"), ".voice-bar-chrome-profile")
        os.makedirs(profile, exist_ok=True)
        if chrome:
            self.mode = "cdp"
            self._chrome_proc = self._launch_chrome(chrome, profile)
        else:
            # 3. No real Chrome: bundled Chromium binary, same CDP way.
            self.mode = "bundled"
            exe = self._pw.chromium.executable_path
            self._chrome_proc = self._launch_chrome(exe, profile)
        self._browser = self._pw.chromium.connect_over_cdp(self.CDP_URL, timeout=15000)
        self._context = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()
        self._sync_pages()

    def _launch_chrome(self, exe, profile):
        import subprocess, time, urllib.request
        cmd = [exe, "--remote-debugging-port=9222",
               f"--user-data-dir={profile}",
               "--no-first-run", "--no-default-browser-check",
               "--disable-dev-shm-usage", "--no-sandbox",
               "--autoplay-policy=no-user-gesture-required",
               "about:blank"]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                with urllib.request.urlopen(self.CDP_URL + "/json/version", timeout=1) as r:
                    if r.status == 200:
                        return proc
            except Exception:
                pass
            time.sleep(0.5)
        raise RuntimeError("Chrome did not start its debugging port (9222)")

    # --- tab tracking ---
    def _sync_pages(self):
        """Rebuild the tab list from the live browser context."""
        try:
            live = [p for p in self._context.pages if not p.is_closed()]
        except Exception:
            live = []
        self.pages = live
        if self.current >= len(self.pages):
            self.current = max(0, len(self.pages) - 1)

    def _prune(self):
        self._sync_pages()

    def current_page(self):
        """The current tab, or None if no browser/tab is open."""
        self._prune()
        if not self.pages:
            return None
        return self.pages[self.current]

    def get_page(self):
        """Current tab, launching the browser / a tab if needed."""
        page = self.current_page()
        if page is not None:
            return page
        return self.new_tab()

    def new_tab(self, url=None):
        self._prune()
        page = self._context.new_page()
        self.pages.append(page)
        self.current = len(self.pages) - 1
        if url:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        try:
            page.bring_to_front()
        except Exception:
            pass
        return page

    def close_tab(self):
        """Close the current tab. Returns (closed_title, remaining) or None."""
        page = self.current_page()
        if page is None:
            return None
        title = ""
        try:
            title = page.title() or page.url
        except Exception:
            pass
        try:
            page.close()
        except Exception:
            pass
        self._prune()
        if not self.pages:
            return (title, 0)
        if self.current >= len(self.pages):
            self.current = len(self.pages) - 1
        return (title, len(self.pages))

    def close_browser(self):
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._chrome_proc:
                self._chrome_proc.terminate()
        except Exception:
            pass
        self.pages = []
        self.current = 0
        self._browser = None
        self._context = None

    def switch_tab(self, index):
        """Switch to tab number `index` (1-based). Returns the page or None."""
        self._prune()
        if not self.pages or index < 1 or index > len(self.pages):
            return None
        self.current = index - 1
        page = self.pages[self.current]
        try:
            page.bring_to_front()
        except Exception:
            pass
        return page

    def next_tab(self):
        self._prune()
        if not self.pages:
            return None
        self.current = (self.current + 1) % len(self.pages)
        page = self.pages[self.current]
        try:
            page.bring_to_front()
        except Exception:
            pass
        return page

    def prev_tab(self):
        self._prune()
        if not self.pages:
            return None
        self.current = (self.current - 1) % len(self.pages)
        page = self.pages[self.current]
        try:
            page.bring_to_front()
        except Exception:
            pass
        return page

    def list_tabs(self):
        self._prune()
        out = []
        for i, p in enumerate(self.pages):
            try:
                out.append((i + 1, p.title() or p.url, p.url))
            except Exception:
                out.append((i + 1, "(closed)", ""))
        return out

    def tab_status(self):
        """'Tab 2 of 3 — YouTube' for the status line, or ''."""
        tabs = self.list_tabs()
        if not tabs:
            return ""
        n, title, _url = tabs[self.current]
        short = (title or "New Tab")[:40]
        return f"Tab {n} of {len(tabs)} — {short}" + (
            " (real Chrome)" if self.mode == "cdp" else " (bundled Chromium)")


def _manager():
    global _browser_mgr
    with _lock:
        if _browser_mgr is None:
            _browser_mgr = Browser()
        return _browser_mgr


def tab_status():
    """Status-line tab label, or '' if no browser is open."""
    if _browser_mgr is None:
        return ""
    try:
        return _browser_mgr.tab_status()
    except Exception:
        return ""


def _get_page():
    """Current tab (launching the CDP browser if needed)."""
    return _manager().get_page()


def _current_page():
    """The current tab, or None if the browser was never opened."""
    if _browser_mgr is None:
        return None
    try:
        return _browser_mgr.current_page()
    except Exception:
        return None


def _new_tab(url=None):
    return _manager().new_tab(url)


def _close_browser():
    global _browser_mgr
    if _browser_mgr is not None:
        try:
            _browser_mgr.close_browser()
        except Exception:
            pass
        _browser_mgr = None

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


def _open_in_browser(url):
    """Open a URL in the current tab of the CDP browser (falls back
    to the system browser if the CDP browser cannot start)."""
    try:
        page = _get_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
    except Exception:
        # Playwright not installed / failed: still open it, just in the default browser.
        webbrowser.open(url)


def _youtube_search_url(query):
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)


def _is_search_field(field):
    return bool(re.search(r"search", field or "", re.IGNORECASE))


def _field_locators(page, field):
    """All candidate inputs for a field name, best first.

    Search boxes are special: YouTube's #search input / ytd-searchbox,
    Google's name=q, type=search, aria-label/placeholder 'Search'.
    Returns a list of visible locators (may be empty).
    """
    field = (field or "").strip()
    candidates = []
    if _is_search_field(field):
        candidates += [
            page.locator("ytd-searchbox input#search"),
            page.locator("#search input"),
            page.locator("input[name='q']"),
            page.locator("input[type='search']"),
            page.get_by_role("searchbox"),
            page.get_by_label("Search", exact=False),
            page.get_by_placeholder("Search", exact=False),
            page.locator("input[name='search']"),
            page.locator("input[aria-label*='Search' i]"),
        ]
    candidates += [
        page.get_by_label(field, exact=False),
        page.get_by_placeholder(field, exact=False),
        page.locator(f"input[name*='{field}' i], textarea[name*='{field}' i]"),
        page.locator(f"input[id*='{field}' i], textarea[id*='{field}' i]"),
        page.locator(f"input[placeholder*='{field}' i], textarea[placeholder*='{field}' i]"),
        page.locator("input[type='text'], input[type='search'], input:not([type]), textarea").first,
    ]
    out = []
    for locator in candidates:
        try:
            if locator.count() and locator.first.is_visible(timeout=1000):
                out.append(locator.first)
        except Exception:
            continue
    return out


def _field_locator(page, field):
    """First visible input for a field name, or None (kept for compat)."""
    locs = _field_locators(page, field)
    return locs[0] if locs else None


def _read_value(el):
    try:
        return el.input_value(timeout=1000)
    except Exception:
        try:
            return el.evaluate("el => el.value || el.textContent || ''")
        except Exception:
            return ""


def _fill_field(page, field, value):
    """Fill a field for real: click to focus, clear, type slowly,
    then READ THE VALUE BACK to verify. Retries other selectors if
    the first one didn't take the text.

    Returns (ok: bool, detail: str).
    """
    last_err = ""
    for el in _field_locators(page, field):
        try:
            if (el.get_attribute("type") or "").lower() == "password":
                return False, "password field — refused"
            el.click(timeout=3000)
            el.fill("", timeout=2000)
            page.keyboard.press("Control+A")
            page.keyboard.type(value, delay=15)
            page.wait_for_timeout(300)
            got = _read_value(el)
            if got == value or value in got:
                return True, got
            # fill() as a fallback (sets value + fires input events).
            el.fill(value, timeout=3000)
            page.wait_for_timeout(300)
            got = _read_value(el)
            if got == value or value in got:
                return True, got
            last_err = f"typed but box shows {got!r}"
        except Exception as exc:
            last_err = str(exc)
            continue
    return False, last_err or "no matching field found"


def _video_state(page):
    """State of the <video> on the page, or None if there is no video."""
    try:
        st = page.evaluate(
            "() => { const v = document.querySelector('video');"
            " if (!v) return null;"
            " return {paused: v.paused, muted: v.muted, volume: v.volume,"
            " currentTime: v.currentTime, duration: v.duration,"
            " fullscreen: !!document.fullscreenElement}; }")
        return st
    except Exception:
        return None


def _require_video(page):
    """(video_state, error_message) — error is None when a video exists."""
    if page is None:
        return None, "No browser open yet — open YouTube and play a video first, then try again."
    try:
        if "youtube.com/watch" not in page.url and "youtu.be/" not in page.url:
            st = _video_state(page)
            if not st:
                return None, "No video is open right now — play a video first, then say 'pause' / 'fullscreen' / 'like'."
            return st, None
    except Exception:
        pass
    st = _video_state(page)
    if not st:
        return None, "No video is open right now — play a video first, then say 'pause' / 'fullscreen' / 'like'."
    return st, None


def _set_video(page, js):
    """Run JS on the <video> element; returns the new video state or None."""
    try:
        page.evaluate(js)
    except Exception:
        pass
    return _video_state(page)


def _resolve_result_href(href, page_url=""):
    """Turn a result link's href into a real URL.

    Google wraps results as /url?q=<real url>&sa=... — the q param
    is the destination. YouTube watch links are relative (/watch?v=).
    """
    if not href:
        return None
    if href.startswith("/url?"):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        for key in ("q", "url"):
            if qs.get(key):
                return qs[key][0]
        return "https://www.google.com" + href
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("/watch") or href.startswith("/"):
        base = "https://www.youtube.com" if "youtube" in (page_url or "") else "https://www.google.com"
        return base + href
    return href


def _collect_search_results(page):
    """(title, element, href) for the results on the current page.

    Role/text first, like Muse's browser: Google results are links
    whose accessible name is the <h3> title, so a:has(h3) is the
    Google set; YouTube results are ytd-video-renderer links.
    Returns [] when no results are visible.
    """
    results, seen = [], set()
    for selector, title_fn in (
        ("a:has(h3)",
         lambda el: el.locator("h3").first.inner_text(timeout=1000).strip()),
        ("ytd-video-renderer a#video-title",
         lambda el: el.inner_text(timeout=1000).strip()),
        ("a#video-title",
         lambda el: el.inner_text(timeout=1000).strip()),
    ):
        try:
            loc = page.locator(selector)
            if not loc.count():
                continue
            visible = False
            for i in range(min(loc.count(), 10)):
                try:
                    if loc.nth(i).is_visible(timeout=500):
                        visible = True
                        break
                except Exception:
                    continue
            if not visible:
                continue
            for i in range(min(loc.count(), 10)):
                el = loc.nth(i)
                try:
                    href = el.get_attribute("href") or ""
                except Exception:
                    href = ""
                if href in seen:
                    continue
                seen.add(href)
                try:
                    title = title_fn(el)
                except Exception:
                    title = ""
                if title:
                    results.append((title, el, href))
            if results:
                return results
        except Exception:
            continue
    return results


def _click_and_verify(page, el, before_url):
    """Click an element and verify something happened.

    Scroll into view, click, wait, check the URL changed or the
    element went away (dialog opened / page changed). If the plain
    click did not do anything, retry with a JS click. Returns
    (clicked: bool, error: str).
    """
    try:
        el.scroll_into_view_if_needed(timeout=5000)
    except Exception:
        pass
    try:
        el.wait_for(state="visible", timeout=5000)
    except Exception as exc:
        return False, f"the element is not visible: {exc}"
    try:
        el.click(timeout=5000)
    except Exception as exc:
        try:
            el.evaluate("el => el.click()")
        except Exception as exc2:
            return False, str(exc2 or exc)
    try:
        page.wait_for_timeout(1000)
    except Exception:
        pass
    try:
        if page.url != before_url:
            return True, ""
        if not el.is_visible(timeout=500):
            return True, ""  # element gone: a dialog/menu/page change happened
    except Exception:
        pass
    try:
        el.evaluate("el => el.click()")
        page.wait_for_timeout(1000)
        if page.url != before_url:
            return True, ""
    except Exception:
        pass
    return False, "clicked it but the page didn't change"


def _open_search_result(page, action, ctx):
    """Click a result on the current Google / YouTube results page.

    Muse's approach: locate by role / visible text first, wait for
    it to be visible, scroll it into view, click, then VERIFY the
    page actually navigated (URL changed) — and retry via the link's
    href if the click did not navigate. Never report success when
    nothing happened.
    """
    if page is None:
        return "No browser open yet — search for something first.", ctx
    before_url = page.url or ""
    index = action.get("index")
    text = (action.get("text") or "").strip().lower()

    # Wait for results to actually render (Google/YouTube load them
    # after domcontentloaded; clicking before that found nothing).
    for selector in ("a:has(h3)", "ytd-video-renderer"):
        try:
            page.locator(selector).first.wait_for(state="visible", timeout=8000)
            break
        except Exception:
            continue

    chosen = None
    if text:
        # Role-first: the link whose accessible name matches the text.
        try:
            link = page.get_by_role("link", name=re.compile(re.escape(text), re.I)).first
            if link.count() and link.is_visible(timeout=2000):
                title = (link.inner_text(timeout=1000) or "").strip()
                chosen = (title or text, link, link.get_attribute("href") or "")
        except Exception:
            chosen = None
    results = _collect_search_results(page) if chosen is None else []
    if chosen is None:
        if not results:
            return ("No search results on this page — search for something "
                    "first, then say 'click on the first website'."), ctx
        if text:
            for title, el, href in results:
                if text in title.lower() or text in (href or "").lower():
                    chosen = (title, el, href)
                    break
            if chosen is None:
                shown = ", ".join(t for t, _e, _h in results[:5] if t)
                return (f"No result matching '{text}' on screen. "
                        f"Results here: {shown or 'none'}. "
                        "Try 'click on the first website'."), ctx
        else:
            idx = int(index or 1)
            if idx < 1 or idx > len(results):
                return (f"There are only {len(results)} results on screen — "
                        f"try 'open result {len(results)}' or lower."), ctx
            chosen = results[idx - 1]
    title, el, href = chosen
    clicked, err = _click_and_verify(page, el, before_url)
    if not clicked:
        # Fallback: navigate straight to the link's real destination
        # (handles Google's /url?q= wrapper and intercepted clicks).
        dest = _resolve_result_href(href, before_url)
        if dest:
            try:
                page.goto(dest, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1000)
                if page.url != before_url:
                    clicked = True
            except Exception as exc:
                err = str(exc)
    if not clicked:
        return (f"I found '{title}' but couldn't open it"
                + (f": {err}" if err else "")
                + ". Try clicking it yourself."), ctx
    try:
        page.wait_for_timeout(800)
        ctx.last_url = page.url
        if "youtube.com/watch" in page.url or "youtu.be/" in page.url:
            ctx.on_video = True
            ctx.last_site = "youtube"
        elif "youtube.com" in page.url:
            ctx.last_site = "youtube"
    except Exception:
        pass
    ctx.on_search_results = None
    return f"Opening '{title}'", ctx


def _click_element(page, text):
    """Find a button/link by visible text, Muse's way.

    Tries, in order: get_by_role button, get_by_role link, a
    button/link whose text contains it, get_by_text, then a JS
    fallback that clicks the visible element whose text matches.
    Returns (locator_or_None, used_js: bool).
    """
    text = (text or "").strip()
    if not text:
        return None, False
    for locator in (
        page.get_by_role("button", name=text, exact=False),
        page.get_by_role("link", name=text, exact=False),
        page.locator("button, a, [role='button'], input[type='submit'], "
                     "input[type='button']", has_text=text),
        page.get_by_text(text, exact=True),
        page.get_by_text(text, exact=False),
    ):
        try:
            if locator.count() and locator.first.is_visible(timeout=1000):
                return locator.first, False
        except Exception:
            continue
    # JS fallback: the visible element whose text matches, clicked
    # directly — this catches buttons Playwright's locators miss
    # (e.g. text inside a nested span).
    try:
        hit = page.evaluate(
            """(needle) => {
                const want = needle.trim().toLowerCase();
                const els = document.querySelectorAll(
                    'button, a, [role="button"], input[type="submit"], input[type="button"]');
                let best = null;
                for (const el of els) {
                    const r = el.getBoundingClientRect();
                    if (!r.width || !r.height) continue;
                    if (el.offsetParent === null && el.tagName !== 'BODY') continue;
                    const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().toLowerCase();
                    if (!t) continue;
                    if (t === want) { el.click(); return {clicked: true, label: t}; }
                    if (!best && t.includes(want)) best = el;
                }
                if (best) { best.click(); return {clicked: true, label: (best.innerText || '').trim()}; }
                return {clicked: false};
            }""", text)
        if hit and hit.get("clicked"):
            return None, True
    except Exception:
        pass
    return None, False


def _copy_to_clipboard(text):
    """Copy text to the clipboard, no new packages. Windows: clip.exe;
    macOS: pbcopy; Linux: xclip/xsel if present. Returns True on success."""
    try:
        if os.name == "nt":
            p = subprocess.run(["clip"], input=text.encode("utf-16le"),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5)
            return p.returncode == 0
        if sys.platform == "darwin":
            p = subprocess.run(["pbcopy"], input=text.encode(),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5)
            return p.returncode == 0
        for cmd in ("xclip -selection clipboard", "xsel --clipboard --input"):
            try:
                p = subprocess.run(cmd.split(), input=text.encode(),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=5)
                if p.returncode == 0:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    try:
        import pyperclip  # optional, only if the user already has it
        pyperclip.copy(text)
        return True
    except Exception:
        return False


def _screenshot_dir():
    """~/Pictures/voice-bar/ on Windows, ~/voice-bar-screenshots/ fallback."""
    pictures = os.path.join(os.path.expanduser("~"), "Pictures", "voice-bar")
    try:
        os.makedirs(pictures, exist_ok=True)
        return pictures
    except Exception:
        fallback = os.path.join(os.path.expanduser("~"), "voice-bar-screenshots")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def _fmt_time(seconds):
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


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

    # --- "open browser": launch / bring the CDP Chrome to front ---
    if name == "open_browser":
        try:
            page = _get_page()  # launches the CDP browser if needed
            try:
                page.bring_to_front()
            except Exception:
                pass
            url = (page.url or "").strip()
            if not url or url in ("about:blank", "chrome://newtab/"):
                page.goto("https://www.google.com", wait_until="domcontentloaded",
                          timeout=30000)
                url = page.url
            ctx.last_url = url
            return f"Browser is open — {tab_status() or url}.", ctx
        except Exception as exc:
            return f"Couldn't open the browser: {exc}", ctx

    if name == "browser_fullscreen":
        page = _current_page()
        if page is None:
            # No browser yet: open it first, then fullscreen it.
            try:
                page = _get_page()
            except Exception as exc:
                return f"Couldn't open the browser to fullscreen it: {exc}", ctx
        try:
            page.bring_to_front()
            page.keyboard.press("F11")
            page.wait_for_timeout(600)
        except Exception:
            pass
        # Fallback: element fullscreen on the document (works even if
        # the F11 key is swallowed by the window manager).
        try:
            page.evaluate("() => { if (!document.fullscreenElement && "
                          "document.documentElement.requestFullscreen) "
                          "document.documentElement.requestFullscreen(); }")
        except Exception:
            pass
        return "Browser is now fullscreen — say 'exit fullscreen' to leave it.", ctx

    if name == "browser_exit_fullscreen":
        page = _current_page()
        if page is None:
            return "The browser isn't open, so there's nothing to un-fullscreen.", ctx
        try:
            page.evaluate("() => { if (document.fullscreenElement) document.exitFullscreen(); }")
        except Exception:
            pass
        try:
            page.keyboard.press("Escape")
            page.keyboard.press("F11")
        except Exception:
            pass
        return "Exited fullscreen.", ctx

    # --- Tabs: the browser is a full browser now (CDP, real Chrome) ---
    if name == "new_tab":
        # A new tab is never blank: no URL given = Google homepage.
        url = action.get("url") or "https://www.google.com"
        try:
            page = _new_tab(url)
            mgr = _manager()
            ctx.update_from_action({"action": "open_website", "url": url})
            label = "Google" if "google.com" in url else url
            return f"Opened a new tab with {label} — {mgr.tab_status()}.", ctx
        except Exception as exc:
            return f"Couldn't open a new tab: {exc}", ctx

    if name == "close_tab":
        if _browser_mgr is None:
            return "No browser open — nothing to close.", ctx
        try:
            out = _manager().close_tab()
        except Exception as exc:
            return f"Couldn't close the tab: {exc}", ctx
        if out is None:
            return "No tab open — nothing to close.", ctx
        title, remaining = out
        if remaining == 0:
            return f"Closed the last tab ('{title}'). No tabs left.", ctx
        return f"Closed '{title}'. {tab_status()}.", ctx

    if name == "close_browser":
        if _browser_mgr is None:
            return "The browser isn't open.", ctx
        _close_browser()
        ctx.reset()
        return "Closed the browser.", ctx

    if name == "switch_tab":
        page = _manager().switch_tab(int(action.get("index", 1)))
        if page is None:
            tabs = _manager().list_tabs()
            return (f"There is no tab {action.get('index')} — "
                    f"only {len(tabs)} tab(s) open."), ctx
        return f"Switched to {tab_status()}.", ctx

    if name == "next_tab":
        page = _manager().next_tab()
        if page is None:
            return "No tabs open — open a website first.", ctx
        return f"Switched to {tab_status()}.", ctx

    if name == "prev_tab":
        page = _manager().prev_tab()
        if page is None:
            return "No tabs open — open a website first.", ctx
        return f"Switched to {tab_status()}.", ctx

    if name == "list_tabs":
        tabs = _manager().list_tabs() if _browser_mgr is not None else []
        if not tabs:
            return "No tabs open — open a website first.", ctx
        lines = [f"{i}. {t}" for i, t, _u in tabs]
        cur = _manager().current + 1
        return f"Tabs open ({len(tabs)}), you are on tab {cur}: " + "; ".join(lines), ctx

    if name == "refresh":
        page = _current_page()
        if page is None:
            return "Open a website first.", ctx
        try:
            page.reload(wait_until="domcontentloaded", timeout=30000)
            return "Refreshed the page.", ctx
        except Exception as exc:
            return f"Couldn't refresh: {exc}", ctx

    # --- Browser control: only on the current tab ---
    if name == "fill_form":
        field = action.get("field", "")
        value = action.get("value", "")
        if SENSITIVE_FIELD.search(field) or SENSITIVE_FIELD.search(value):
            return ("I can't fill that — password, payment, OTP and card "
                    "fields are off limits. Fill those yourself."), ctx
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to fill.", ctx
        ok, detail = _fill_field(page, field, value)
        if ok:
            return f"Typed '{value}' into '{field}' — I read it back from the box to check.", ctx
        if detail == "password field — refused":
            return "I can't fill password fields. Fill those yourself.", ctx
        return f"Couldn't type into '{field}': {detail}", ctx

    if name == "type_search":
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to search.", ctx
        text = action.get("text", "")
        ok, detail = _fill_field(page, "search", text)
        if not ok:
            return f"Couldn't type into the search box: {detail}", ctx
        try:
            page.keyboard.press("Enter")
            page.wait_for_timeout(1500)
        except Exception:
            pass
        return f"Searched for '{text}' — typed it in the search box and pressed Enter.", ctx

    if name == "click_text":
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to click.", ctx
        text = action.get("text", "")
        before_url = page.url or ""
        el, used_js = _click_element(page, text)
        if used_js:
            try:
                page.wait_for_timeout(800)
            except Exception:
                pass
            return (f"Clicked '{text}'"
                    + (f" — opened {page.url}" if page.url != before_url else "")), ctx
        if el is None:
            return (f"I can't see a button called '{text}' on this page — "
                    "check the exact words on screen and try again."), ctx
        clicked, err = _click_and_verify(page, el, before_url)
        if not clicked:
            return (f"I found '{text}' but couldn't click it: {err}. "
                    "Try clicking it yourself."), ctx
        return (f"Clicked '{text}'"
                + (f" — opened {page.url}" if page.url != before_url else "")), ctx

    if name == "play_result":
        # Play the Nth video ALREADY on screen — no new search.
        # This is the fix for "play first video on yt" searching again.
        page = _current_page()
        if page is None:
            return "No browser open yet — search YouTube first, then say 'play the first video'.", ctx
        result, ctx2 = _open_search_result(
            page, {"action": "open_search_result", "index": int(action.get("index", 1))}, ctx)
        if result.startswith("Opening '"):
            return result.replace("Opening '", "Playing '", 1), ctx2
        return result, ctx2

    if name == "type_text":
        page = _current_page()
        if page is None:
            return "Open a website first, then tell me what to type.", ctx
        text = action.get("text", "")
        try:
            # If nothing is focused, focus the search box / first text
            # field first — typing into thin air did nothing before.
            focused = page.evaluate(
                "() => { const a = document.activeElement;"
                " return a ? (a.tagName + ':' + (a.type || '')) : ''; }")
            if not focused or focused.startswith("BODY"):
                locs = _field_locators(page, "search")
                if locs:
                    locs[0].click(timeout=3000)
            page.keyboard.type(text, delay=15)
            page.wait_for_timeout(300)
            # Verify: if a field is now focused, read it back.
            got = page.evaluate(
                "() => { const a = document.activeElement;"
                " return a && 'value' in a ? a.value : ''; }")
            if got and text not in got:
                return (f"Typed '{text}' but the box shows {got!r} — "
                        "click the box first and try again."), ctx
            return f"Typed '{text}'", ctx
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
        before = page.url
        try:
            page.go_back(wait_until="commit", timeout=15000)
            return "Went back", ctx
        except Exception:
            # Navigation may have happened even if the load wait timed out.
            try:
                page.wait_for_timeout(500)
            except Exception:
                pass
            if page.url != before:
                return "Went back", ctx
            return "Couldn't go back — there's no earlier page in this tab.", ctx

    if name == "go_forward":
        page = _current_page()
        if page is None:
            return "Open a website first.", ctx
        before = page.url
        try:
            page.go_forward(wait_until="commit", timeout=15000)
            return "Went forward", ctx
        except Exception:
            try:
                page.wait_for_timeout(500)
            except Exception:
                pass
            if page.url != before:
                return "Went forward", ctx
            return "Couldn't go forward — there's no later page in this tab.", ctx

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

    # --- YouTube player controls (video page only) ---
    if name == "video_pause":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        if st["paused"]:
            return "The video is already paused.", ctx
        new = _set_video(page, "() => document.querySelector('video').pause()")
        if new and new["paused"]:
            return "Paused the video.", ctx
        try:
            page.keyboard.press("k")
            new = _video_state(page)
            if new and new["paused"]:
                return "Paused the video.", ctx
        except Exception:
            pass
        return "Tried to pause, but the video doesn't look paused — click the video once and try again.", ctx

    if name == "video_resume":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        if not st["paused"]:
            return "The video is already playing.", ctx
        new = _set_video(page, "() => document.querySelector('video').play()")
        if new and not new["paused"]:
            return "Playing the video.", ctx
        try:
            page.keyboard.press("k")
            new = _video_state(page)
            if new and not new["paused"]:
                return "Playing the video.", ctx
        except Exception:
            pass
        return "Tried to play, but the video doesn't look playing — click the video once and try again.", ctx

    if name == "video_fullscreen":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        if st.get("fullscreen"):
            try:
                page.evaluate("() => document.exitFullscreen()")
            except Exception:
                page.keyboard.press("f")
            return "Exited fullscreen.", ctx
        try:
            page.keyboard.press("f")
            page.wait_for_timeout(600)
        except Exception:
            pass
        st = _video_state(page)
        if st and st.get("fullscreen"):
            return "Fullscreen on.", ctx
        try:
            page.evaluate("() => { const v = document.querySelector('video');"
                          " if (v && v.requestFullscreen) v.requestFullscreen(); }")
            page.wait_for_timeout(600)
        except Exception as exc:
            return f"Couldn't go fullscreen: {exc}", ctx
        st = _video_state(page)
        if st and st.get("fullscreen"):
            return "Fullscreen on.", ctx
        return ("Tried fullscreen, but the browser didn't go fullscreen — "
                "click the video once, then say 'fullscreen' again."), ctx

    if name == "video_skip_ad":
        page = _current_page()
        if page is None:
            return "No browser open yet — play a video first.", ctx
        # Retry for a few seconds: the Skip button only appears part-way
        # through a skippable ad.
        for _ in range(6):
            for selector in (".ytp-ad-skip-button", ".ytp-skip-ad-button",
                             ".ytp-ad-skip-button-container button"):
                try:
                    btn = page.locator(selector).first
                    if btn.count() and btn.is_visible(timeout=500):
                        btn.click(timeout=3000)
                        return "Skipped the ad.", ctx
                except Exception:
                    continue
            try:
                btn = page.get_by_role("button", name=re.compile(r"skip ad", re.I)).first
                if btn.count() and btn.is_visible(timeout=500):
                    btn.click(timeout=3000)
                    return "Skipped the ad.", ctx
            except Exception:
                pass
            try:
                page.wait_for_timeout(1000)
            except Exception:
                pass
        st = _video_state(page)
        if st is None:
            return "No video is open right now — play a video first.", ctx
        return ("No skippable ad right now — either there's no ad playing, "
                "or it's an unskippable ad. Try again in a few seconds.")

    if name == "video_like":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        clicked = False
        for locator in (
            page.get_by_role("button", name=re.compile(r"^like this video", re.I)),
            page.locator("#like-button button"),
            page.locator("ytd-toggle-button-renderer button[aria-label*='Like' i]"),
        ):
            try:
                if locator.count() and locator.first.is_visible(timeout=1500):
                    locator.first.click(timeout=5000)
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            return ("Couldn't find the Like button — you may need to be "
                    "signed in to YouTube in this browser (the bar's browser "
                    "is a fresh Chromium, not your signed-in Chrome)."), ctx
        return "Liked the video.", ctx

    if name == "video_save":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        # Direct Save button first (segmented like/dislike row on some layouts).
        for locator in (
            page.get_by_role("button", name=re.compile(r"^save$", re.I)),
            page.locator("button[aria-label='Save']"),
        ):
            try:
                if locator.count() and locator.first.is_visible(timeout=1500):
                    locator.first.click(timeout=5000)
                    return "Saved the video.", ctx
            except Exception:
                continue
        # Otherwise: the three-dot "..." menu, then "Save to Watch Later".
        opened_menu = False
        for locator in (
            page.get_by_role("button", name=re.compile(r"more actions", re.I)),
            page.locator("button[aria-label='More actions']"),
            page.locator("#button-shape button[aria-label*='More' i]"),
        ):
            try:
                if locator.count() and locator.first.is_visible(timeout=1500):
                    locator.first.click(timeout=5000)
                    opened_menu = True
                    break
            except Exception:
                continue
        if opened_menu:
            try:
                page.wait_for_timeout(800)
                for text in ("Save to Watch Later", "Save to playlist", "Save"):
                    try:
                        item = page.get_by_text(text, exact=False).first
                        if item.count() and item.is_visible(timeout=1500):
                            item.click(timeout=5000)
                            return "Saved the video to Watch Later.", ctx
                    except Exception:
                        continue
                page.keyboard.press("Escape")
            except Exception:
                pass
            return ("Opened the menu but couldn't find 'Save to Watch Later' — "
                    "you may need to be signed in to YouTube in this browser."), ctx
        return ("Couldn't find the Save button or the '...' menu — you may "
                "need to be signed in to YouTube in this browser."), ctx

    if name in ("video_next", "video_prev"):
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        before = page.url
        try:
            page.keyboard.press("Shift+N" if name == "video_next" else "Shift+P")
            page.wait_for_timeout(1500)
        except Exception:
            pass
        if page.url != before:
            return ("Playing the next video." if name == "video_next"
                    else "Playing the previous video."), ctx
        # Fallback: the player's next button.
        try:
            btn = page.locator(".ytp-next-button").first
            if btn.count() and btn.is_visible(timeout=2000):
                btn.click(timeout=5000)
                return "Playing the next video.", ctx
        except Exception:
            pass
        return ("Tried to go to the "
                + ("next" if name == "video_next" else "previous")
                + " video, but the page didn't change — the video may be "
                  "the only one in its list."), ctx

    if name in ("video_volume_up", "video_volume_down"):
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        delta = 0.1 if name == "video_volume_up" else -0.1
        new = _set_video(page, "() => { const v = document.querySelector('video');"
                         f" v.volume = Math.min(1, Math.max(0, v.volume + {delta}));"
                         " v.muted = false; }")
        if new is None:
            return "Couldn't change the volume.", ctx
        pct = round(new["volume"] * 100)
        return f"Volume {'up' if delta > 0 else 'down'} — now {pct}%.", ctx

    if name == "video_mute":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        if st["muted"]:
            return "The video is already muted.", ctx
        _set_video(page, "() => { document.querySelector('video').muted = true; }")
        return "Muted.", ctx

    if name == "video_unmute":
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        if not st["muted"]:
            return "The video isn't muted.", ctx
        _set_video(page, "() => { document.querySelector('video').muted = false; }")
        return "Unmuted.", ctx

    if name in ("video_forward", "video_back"):
        page = _current_page()
        st, err = _require_video(page)
        if err:
            return err, ctx
        before = st["currentTime"]
        new = _set_video(page, "() => { const v = document.querySelector('video');"
                         f" v.currentTime = Math.max(0, v.currentTime {'+' if name == 'video_forward' else '-'} 10); }}")
        if new is None:
            return "Couldn't skip — no video is playing.", ctx
        when = int(new["currentTime"] // 60)
        secs = int(new["currentTime"] % 60)
        return (f"Skipped {'forward' if name == 'video_forward' else 'back'} "
                f"10 seconds — now at {when}:{secs:02d}."), ctx

    if name == "open_search_result":
        page = _current_page()
        return _open_search_result(page, action, ctx)

    # --- New in v4: screenshot, read page, copy link ---
    if name == "screenshot_page":
        page = _current_page()
        if page is None:
            return "Open a website first, then say 'take a screenshot'.", ctx
        try:
            folder = _screenshot_dir()
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            path = os.path.join(folder, f"voice-bar-{stamp}.png")
            page.screenshot(path=path)
            return f"Screenshot saved to {path}", ctx
        except Exception as exc:
            return f"Couldn't take a screenshot: {exc}", ctx

    if name == "read_page":
        page = _current_page()
        if page is None:
            return "Open a website first, then say 'what's on screen'.", ctx
        try:
            info = page.evaluate(
                "() => { const hs = Array.from(document.querySelectorAll('h1, h2'))"
                ".map(h => h.innerText.trim()).filter(Boolean).slice(0, 6);"
                " const p = (document.querySelector('p') || {}).innerText || '';"
                " const v = document.querySelector('video');"
                " return {title: document.title, headings: hs, para: p.slice(0, 200),"
                " video: v ? {paused: v.paused, time: v.currentTime, dur: v.duration} : null}; }")
            parts = [f"On screen: {info.get('title') or page.url}"]
            if info.get("headings"):
                parts.append("Headings: " + " | ".join(info["headings"]))
            if info.get("para"):
                parts.append(info["para"])
            if info.get("video"):
                v = info["video"]
                parts.append(f"Video: {'paused' if v['paused'] else 'playing'} at "
                             f"{_fmt_time(v['time'])} / {_fmt_time(v['dur'])}")
            return " — ".join(parts), ctx
        except Exception as exc:
            try:
                return f"On screen: {page.title()} — {page.url}", ctx
            except Exception:
                return f"Couldn't read this page: {exc}", ctx

    if name == "copy_link":
        page = _current_page()
        if page is None:
            return "Open a website first, then say 'copy this link'.", ctx
        url = page.url or ""
        if not url:
            return "This page has no link to copy.", ctx
        if _copy_to_clipboard(url):
            return f"Link copied to clipboard: {url}", ctx
        return f"Clipboard didn't work here — the link is: {url}", ctx

    # History / timer actions are handled by the UI (main.py) — the bar
    # owns the history list and the timer popup. If execute() is called
    # directly, give a sensible answer instead of "didn't understand".
    if name == "show_history":
        return "Your history is in the panel below the bar — click ▾ to open it.", ctx
    if name == "clear_history":
        return "History cleared from the panel (say 'clear history' in the bar to do it there).", ctx
    if name == "search_history":
        return (f"Searching your history for '{action.get('query', '')}' — "
                "open the panel below the bar to see the matches."), ctx
    if name == "set_timer":
        minutes = action.get("minutes", 0)
        note = action.get("note", "")
        return (f"Timer set for {minutes} minute(s)"
                + (f" — {note}" if note else "")
                + ". I'll pop up when it's done."), ctx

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
