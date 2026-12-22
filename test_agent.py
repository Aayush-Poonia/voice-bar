"""Tests for Voice Bar's agentic loop (agent.py) — v5.

Run:  python test_agent.py
Needs Playwright + Chromium (pip install playwright && playwright
install chromium). Uses local pages with REAL Google / YouTube DOM
structure (a:has(h3) result links, ytd-video-renderer, search boxes)
served from 127.0.0.1 — real google.com is unreachable from this VM
(the proxy rejects Chromium's CONNECT tunnels), so the LLM here is a
scripted stub that reads the snapshot the way Groq should, NOT a
real Groq call (no Groq key exists in this environment). The loop
mechanics — observe, pick by index, act, re-observe, verify — are
what these tests prove. test_parsing.py still covers the old parser.
"""

import functools
import http.server
import os
import re
import socketserver
import sys
import threading
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from agent import (
    _parse_agent_action, execute_agent_action, run_command_agent,
    snapshot_page,
)

SITE = Path("/tmp/vb-agent-site")
SITE.mkdir(exist_ok=True)

GOOGLE_HTML = """<!DOCTYPE html><html><head><title>github - Google Search</title></head>
<body><header><a href="/signin">Sign in</a></header>
<form action="/search"><input name="q" placeholder="Search" value="github" aria-label="Search">
<button type="submit">Google Search</button></form>
<div id="search">
<div class="g"><a href="/url?q={base}/github.html&sa=U"><h3>GitHub: Let's build from here</h3><div>github.com</div></a></div>
<div class="g"><a href="/url?q={base}/wiki.html&sa=U"><h3>GitHub - Wikipedia</h3><div>en.wikipedia.org</div></a></div>
<div class="g"><a href="/url?q={base}/docs.html&sa=U"><h3>GitHub Docs</h3><div>docs.github.com</div></a></div>
</div></body></html>"""

YOUTUBE_HTML = """<!DOCTYPE html><html><head><title>arijit singh - YouTube</title>
<style>ytd-video-renderer{display:block;margin:8px}</style></head>
<body><ytd-searchbox><input id="search" placeholder="Search" aria-label="Search"></ytd-searchbox>
<ytd-video-renderer><a id="video-title" href="watch.html?v=1">Arijit Singh - Tum Hi Ho</a></ytd-video-renderer>
<ytd-video-renderer><a id="video-title" href="watch.html?v=2">Arijit Singh - Channa Mereya</a></ytd-video-renderer>
<ytd-video-renderer><a id="video-title" href="watch.html?v=3">Arijit Singh - Kesariya</a></ytd-video-renderer>
</body></html>"""

WATCH_HTML = """<!DOCTYPE html><html><head><title>Arijit Singh - Tum Hi Ho - YouTube</title></head>
<body><video id="player" src="sample.mp4"></video>
<button aria-label="Like this video">Like</button>
<button aria-label="Share">Share</button>
<button aria-label="More actions">More</button>
</body></html>"""

FORM_HTML = """<!DOCTYPE html><html><head><title>Sign in</title></head>
<body><form><input name="email" placeholder="Email" aria-label="Email">
<input name="password" type="password" placeholder="Password" aria-label="Password">
<button type="submit">Sign in</button></form></body></html>"""

SIMPLE_HTML = """<!DOCTYPE html><html><head><title>GitHub</title></head>
<body><h1>GitHub</h1><p>Let's build from here.</p></body></html>"""


def _write_site(port):
    base = f"http://127.0.0.1:{port}"
    (SITE / "google.html").write_text(GOOGLE_HTML.format(base=base), encoding="utf-8")
    (SITE / "youtube.html").write_text(YOUTUBE_HTML, encoding="utf-8")
    (SITE / "watch.html").write_text(WATCH_HTML, encoding="utf-8")
    (SITE / "form.html").write_text(FORM_HTML, encoding="utf-8")
    (SITE / "github.html").write_text(SIMPLE_HTML, encoding="utf-8")
    (SITE / "wiki.html").write_text("<html><head><title>Wikipedia</title></head><body>wiki</body></html>", encoding="utf-8")
    (SITE / "docs.html").write_text("<html><head><title>Docs</title></head><body>docs</body></html>", encoding="utf-8")


class _Msg:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content):
        self.message = _Msg(content)


class _Resp:
    def __init__(self, content):
        self.choices = [_Choice(content)]


class _Completions:
    def __init__(self, script):
        self.script = script  # list of callables(prompt) -> json string
        self.calls = 0

    def create(self, model, messages, temperature, max_tokens):
        prompt = messages[-1]["content"]
        fn = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        return _Resp(fn(prompt))


class _Chat:
    def __init__(self, script):
        self.completions = _Completions(script)


class StubClient:
    """A stand-in for Groq: each step, read the snapshot in the prompt
    and return the next action, like the LLM should."""

    def __init__(self, script):
        self.chat = _Chat(script)


def _index_of(prompt, pattern, role=None):
    """Snapshot index of the first element matching `pattern`."""
    for line in prompt.splitlines():
        m = re.match(r"\[(\d+)\]\s+(\S+)\s+\"(.*)\"", line)
        if m and re.search(pattern, m.group(3), re.I):
            if role is None or m.group(2) == role:
                return int(m.group(1))
    return None


def _first_result_index(prompt):
    # First link whose text looks like a search result (has a title).
    for line in prompt.splitlines():
        m = re.match(r"\[(\d+)\]\s+link\s+\"(.*)\"", line)
        if m and "Sign in" not in m.group(2):
            return int(m.group(1))
    return None


def main():
    from playwright.sync_api import sync_playwright

    passed = failed = 0

    def check(label, cond, extra=""):
        nonlocal passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {label} {extra}")

    # --- agent JSON parsing (no browser needed) ---
    check("parse click", _parse_agent_action('{"action": "click", "index": 3}')
          == {"action": "click", "index": 3})
    check("parse fenced json",
          _parse_agent_action('```json\n{"action": "press", "key": "k"}\n```')
          == {"action": "press", "key": "k"})
    check("parse done", _parse_agent_action('{"action": "done", "summary": "Opened GitHub"}')
          == {"action": "done", "summary": "Opened GitHub"})
    check("parse garbage", _parse_agent_action('not json at all') is None)
    check("parse bad index", _parse_agent_action('{"action": "click", "index": 0}') is None)
    check("parse bad key", _parse_agent_action('{"action": "press", "key": "F13"}') is None)
    check("parse goto non-http", _parse_agent_action('{"action": "goto", "url": "file:///etc/passwd"}') is None)
    check("parse type", _parse_agent_action('{"action": "type", "index": 5, "text": "arijit singh"}')
          == {"action": "type", "index": 5, "text": "arijit singh"})

    # --- browser tests on realistic pages ---
    class _Handler(http.server.SimpleHTTPRequestHandler):
        """Like Google's /url?q= wrapper: redirect to the q destination."""
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/url":
                dest = urllib.parse.parse_qs(parsed.query).get("q", [None])[0]
                if dest:
                    self.send_response(302)
                    self.send_header("Location", dest)
                    self.end_headers()
                    return
            super().do_GET()

        def log_message(self, *args):
            pass  # keep test output clean

    handler = functools.partial(_Handler, directory=str(SITE))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    _write_site(port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page()

        # Snapshot: Google results page, real DOM structure.
        page.goto(f"{base}/google.html", wait_until="domcontentloaded")
        snap = snapshot_page(page)
        check("snapshot url", snap["url"] == f"{base}/google.html", snap.get("url", ""))
        check("snapshot numbered", [e["index"] for e in snap["elements"]]
              == list(range(1, len(snap["elements"]) + 1)))
        check("snapshot first result is a link",
              any(e["role"] == "link" and "GitHub: Let's build" in e["text"]
                  for e in snap["elements"]))
        check("snapshot search box flagged",
              any(e.get("is_search") for e in snap["elements"]))
        check("snapshot has a button",
              any(e["role"] == "button" and "Google Search" in e["text"]
                  for e in snap["elements"]))

        # Snapshot: password field is marked sensitive.
        page.goto(f"{base}/form.html", wait_until="domcontentloaded")
        snap = snapshot_page(page)
        pw_el = [e for e in snap["elements"] if "Password" in e["text"]]
        check("snapshot password sensitive", bool(pw_el) and pw_el[0]["sensitive"], str(snap["elements"]))

        # Agent loop, stub LLM: Google search -> click first website.
        page.goto(f"{base}/google.html", wait_until="domcontentloaded")
        script = [
            lambda p: '{"action": "click", "index": %d}' % _first_result_index(p),
            lambda p: '{"action": "done", "summary": "Opened GitHub"}',
        ]
        result, used, steps = run_command_agent(
            "click on first website", page=page, client=StubClient(script))
        check("agent google click first website",
              result is not None and page.url.endswith("/github.html")
              and page.title() == "GitHub",
              f"result={result!r} url={page.url} steps={steps}")

        # Agent loop, stub LLM: YouTube results -> play first video (click it).
        page.goto(f"{base}/youtube.html", wait_until="domcontentloaded")
        script = [
            lambda p: '{"action": "click", "index": %d}' % _index_of(p, "Tum Hi Ho", "link"),
            lambda p: '{"action": "done", "summary": "Playing Tum Hi Ho"}',
        ]
        result, used, steps = run_command_agent(
            "play first video", page=page, client=StubClient(script))
        check("agent youtube play first video",
              result is not None and "watch.html" in page.url,
              f"result={result!r} url={page.url} steps={steps}")

        # Agent loop, stub LLM: click second video.
        page.goto(f"{base}/youtube.html", wait_until="domcontentloaded")
        script = [
            lambda p: '{"action": "click", "index": %d}' % _index_of(p, "Channa Mereya", "link"),
            lambda p: '{"action": "done", "summary": "Playing Channa Mereya"}',
        ]
        result, used, steps = run_command_agent(
            "click second video", page=page, client=StubClient(script))
        check("agent youtube click second video",
              result is not None and "watch.html?v=2" in page.url,
              f"result={result!r} url={page.url} steps={steps}")

        # Agent loop, stub LLM: type into the search box + Enter.
        page.goto(f"{base}/youtube.html", wait_until="domcontentloaded")
        script = [
            lambda p: '{"action": "type", "index": %d, "text": "arijit singh"}'
                      % _index_of(p, "Search"),
            lambda p: '{"action": "press", "key": "Enter"}',
            lambda p: '{"action": "done", "summary": "Typed arijit singh in the search box"}',
        ]
        result, used, steps = run_command_agent(
            "type arijit singh in the search box", page=page,
            client=StubClient(script))
        val = page.locator("#search").input_value()
        check("agent type into search box",
              result is not None and val == "arijit singh",
              f"result={result!r} value={val!r} steps={steps}")

        # Safety: the agent must NOT type into a password field.
        page.goto(f"{base}/form.html", wait_until="domcontentloaded")
        script = [
            lambda p: '{"action": "type", "index": %d, "text": "secret123"}'
                      % _index_of(p, "Password"),
            lambda p: '{"action": "cannot", "reason": "password fields are off limits"}',
        ]
        result, used, steps = run_command_agent(
            "fill password with secret123", page=page, client=StubClient(script))
        pw_val = page.locator('input[type="password"]').input_value()
        check("agent refuses password field",
              pw_val == "" and any(not s["ok"] and "sensitive" in s["detail"]
                                   for s in steps),
              f"value={pw_val!r} steps={steps}")

        # No Groq key and no client -> agent returns None (caller falls back).
        os.environ.pop("GROQ_API_KEY", None)
        result, used, steps = run_command_agent(
            "open youtube", page=page, client=None)
        check("agent no-key fallback signal", result is None and used is False)

        browser.close()
    httpd.shutdown()

    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
