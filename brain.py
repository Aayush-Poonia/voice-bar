"""Voice Bar — the brain.

Turns a plain-English command into a small, safe action JSON using
Groq's free API (llama-3.3-70b-versatile, llama-3.1-8b-instant fallback).

The API key is read ONLY from the GROQ_API_KEY environment variable
(loaded from a .env file by main.py). It is never hardcoded and never
printed in logs.

If there is no key, the Groq package is missing, or the API call fails,
we fall back to a small local rule-based parser so the bar still works
for the most common commands.

Context: the bar remembers where you are (a SessionContext). Say
"open youtube" and then just "search arijit singh" — the bare search
goes to YouTube, not Google — because the last site was YouTube.
Say "search the web for ..." or "open google" and the context flips
back to the web, so the next bare "search ..." goes to Google.
"""

import json
import os
import re

MODEL_PRIMARY = "llama-3.3-70b-versatile"
MODEL_FALLBACK = "llama-3.1-8b-instant"

SYSTEM_PROMPT = """You are the command parser for a Windows desktop voice assistant.
The user speaks or types a command. Reply with ONLY a JSON object, no other text.

Allowed actions (use exactly these names):
- {"action": "open_youtube_search", "query": "..."}  — search YouTube
- {"action": "play_youtube", "query": "..."}         — play the first YouTube result
- {"action": "open_website", "url": "..."}           — open a website (full URL, add https:// if missing)
- {"action": "search_web", "query": "..."}            — Google search
- {"action": "open_app", "name": "calculator"}       — open a safe app: calculator, notepad, chrome, edge, spotify, whatsapp
- {"action": "tell_time"}                             — tell the time
- {"action": "tell_date"}                             — tell the date
- {"action": "fill_form", "field": "...", "value": "..."} — fill a field on the open page (never passwords/payments/OTPs)
- {"action": "click_text", "text": "..."}             — click a button/link by its visible text
- {"action": "type_text", "text": "..."}              — type text into the focused field on the open page
- {"action": "press_key", "key": "Enter"}             — press a key: Enter, Tab, Escape, ArrowDown, ArrowUp, PageDown, PageUp
- {"action": "scroll", "direction": "down"}           — scroll the open page down or up
- {"action": "go_back"}                               — go back in the browser
- {"action": "wait", "seconds": 2}                    — wait a few seconds
- {"action": "unknown", "text": "..."}                — anything else / unclear

Examples:
"open youtube and search lofi music" -> {"action": "open_youtube_search", "query": "lofi music"}
"play arijit singh songs on youtube" -> {"action": "play_youtube", "query": "arijit singh songs"}
"open github" -> {"action": "open_website", "url": "https://github.com"}
"search for python tutorials" -> {"action": "search_web", "query": "python tutorials"}
"open calculator" -> {"action": "open_app", "name": "calculator"}
"what time is it" -> {"action": "tell_time"}
"what is the date today" -> {"action": "tell_date"}
"open youtube" -> {"action": "open_website", "url": "https://www.youtube.com"}
"fill name with Aayush" -> {"action": "fill_form", "field": "name", "value": "Aayush"}
"click login" -> {"action": "click_text", "text": "login"}
"press enter" -> {"action": "press_key", "key": "Enter"}
"scroll down" -> {"action": "scroll", "direction": "down"}
"go back" -> {"action": "go_back"}
"type hello into the search box" -> {"action": "fill_form", "field": "search box", "value": "hello"}

Browser control acts only on the page this assistant opened itself.
Never produce fill_form for a password, payment, card, OTP or PIN
field — if the user asks for one of those, reply with unknown.
A bare 'search <something>' or 'play <something>' with no site
named means search/play it ON THE CURRENT SITE (see context below).
"""

SAFE_APPS = {"calculator", "notepad", "chrome", "edge", "spotify", "whatsapp"}


class SessionContext:
    """What the assistant remembers between commands in one session.

    last_site: "youtube" | "google" | "web" | None — where the user
        currently is. Bare "search X" goes to that site.
    last_action: the action name of the previous command, or None.
    last_query: the last search/play query, or None — so "play the
        first one" / "play it" can reuse it.
    last_url: the last opened URL, or None.
    """

    def __init__(self, last_site=None, last_action=None, last_query=None, last_url=None):
        self.last_site = last_site
        self.last_action = last_action
        self.last_query = last_query
        self.last_url = last_url

    def describe(self):
        """Short human label for the status line, e.g. 'on YouTube'."""
        if self.last_site == "youtube":
            return "on YouTube"
        if self.last_site in ("google", "web"):
            return "on Google"
        return ""

    def reset(self):
        self.last_site = None
        self.last_action = None
        self.last_query = None
        self.last_url = None

    def update_from_action(self, action):
        """Advance the context from a parsed action. Returns self."""
        if not isinstance(action, dict):
            return self
        name = action.get("action")
        self.last_action = name
        if name in ("open_youtube_search", "play_youtube"):
            self.last_site = "youtube"
            self.last_query = action.get("query") or self.last_query
        elif name == "search_web":
            self.last_site = "google"
            self.last_query = action.get("query") or self.last_query
        elif name == "open_website":
            url = str(action.get("url", "")).lower()
            self.last_url = action.get("url")
            if "youtube.com" in url or "youtu.be" in url:
                self.last_site = "youtube"
            elif "google.com" in url:
                self.last_site = "google"
            # Any other site leaves last_site as-is: the browser is
            # still showing it, but a bare "search X" should not
            # silently become a search there.
        # open_app / tell_time / tell_date / unknown: context unchanged.
        return self


def _system_prompt(context=None):
    """The Groq system prompt, with the current context appended."""
    prompt = SYSTEM_PROMPT
    if context is not None:
        site = context.last_site or "nowhere yet"
        query = context.last_query or "none"
        prompt += (
            "\nCurrent context: the user is currently on "
            f"{site} (last search: {query}).\n"
            "A bare 'search <something>' or 'play <something>' with no site "
            "named means search/play it ON THE CURRENT SITE — on YouTube if "
            "the context is youtube, on Google if it is google/web. "
            "Only use search_web for a bare search when there is no context "
            "or the context is google/web. 'play the first one' / 'play it' "
            "means play_youtube with the last search query.\n"
        )
    return prompt


def _clean_json(text):
    """Pull a JSON object out of an LLM reply (it sometimes adds fences)."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text)
    text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return json.loads(text)


def _validate(action):
    """Keep only safe actions; anything odd becomes 'unknown'."""
    if not isinstance(action, dict):
        return {"action": "unknown", "text": ""}
    name = action.get("action")
    if name in ("open_youtube_search", "play_youtube", "search_web"):
        q = str(action.get("query", "")).strip()
        return {"action": name, "query": q} if q else {"action": "unknown", "text": ""}
    if name == "open_website":
        url = str(action.get("url", "")).strip()
        if not url:
            return {"action": "unknown", "text": ""}
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        return {"action": "open_website", "url": url}
    if name == "open_app":
        app = str(action.get("name", "")).strip().lower()
        return {"action": "open_app", "name": app} if app in SAFE_APPS else {"action": "unknown", "text": ""}
    if name in ("tell_time", "tell_date", "go_back"):
        return {"action": name}
    if name == "fill_form":
        field = str(action.get("field", "")).strip()
        value = str(action.get("value", "")).strip()
        if not field or not value:
            return {"action": "unknown", "text": ""}
        if re.search(r"pass(word)?|otp|pin|cvv|cvc|card|payment|bank|upi|secret",
                     field, re.IGNORECASE):
            return {"action": "unknown", "text": "refused sensitive field"}
        return {"action": "fill_form", "field": field, "value": value}
    if name in ("click_text", "type_text"):
        text = str(action.get("text", "")).strip()
        return {"action": name, "text": text} if text else {"action": "unknown", "text": ""}
    if name == "press_key":
        key = str(action.get("key", "")).strip()
        allowed = {"enter", "tab", "escape", "space", "backspace", "delete",
                   "arrowdown", "arrowup", "arrowleft", "arrowright",
                   "pagedown", "pageup", "home", "end", "esc", "return",
                   "down", "up", "left", "right"}
        return {"action": "press_key", "key": key} if key.lower() in allowed else {"action": "unknown", "text": ""}
    if name == "scroll":
        direction = str(action.get("direction", "down")).strip().lower()
        return {"action": "scroll", "direction": direction if direction in ("up", "down") else "down"}
    if name == "wait":
        try:
            seconds = int(action.get("seconds", 2))
        except (TypeError, ValueError):
            seconds = 2
        return {"action": "wait", "seconds": min(max(seconds, 1), 10)}
    return {"action": "unknown", "text": str(action.get("text", ""))}


def parse_local(command, context=None):
    """Rule-based fallback parser — no API key needed. Context-aware.

    Order matters: explicit site mentions win, then bare search/play
    follow the current context, then the no-context defaults.
    """
    text = command.strip()
    low = text.lower()
    ctx = context or SessionContext()
    on_youtube = ctx.last_site == "youtube"
    on_google = ctx.last_site in ("google", "web")

    if re.search(r"\b(what'?s the time|what time is it|tell me the time|time now)\b", low):
        return {"action": "tell_time"}
    if re.search(r"\b(what'?s the date|what is the date|what date is it|today'?s date|tell me the date)\b", low):
        return {"action": "tell_date"}

    # "play the first one" / "play it" — reuse the last search query.
    if re.search(r"\bplay\s+(the\s+)?(first\s+one|first\s+video|it|that)\b", low):
        if ctx.last_query:
            return {"action": "play_youtube", "query": ctx.last_query}
        return {"action": "unknown", "text": text}

    # Explicit YouTube mentions always win, whatever the context is.
    m = re.search(r"play\s+(.+?)\s+on\s+youtube", low)
    if m:
        return {"action": "play_youtube", "query": m.group(1).strip()}
    m = re.search(r"(?:play|search)\s+(.+?)\s+on\s+youtube", low)
    if m:
        return {"action": "open_youtube_search", "query": m.group(1).strip()}
    m = re.search(r"open\s+youtube\s+and\s+search\s+(.+)", low)
    if m:
        return {"action": "open_youtube_search", "query": m.group(1).strip()}
    m = re.search(r"search\s+youtube\s+for\s+(.+)", low)
    if m:
        return {"action": "open_youtube_search", "query": m.group(1).strip()}
    if low.strip() in ("open youtube", "go to youtube"):
        return {"action": "open_website", "url": "https://www.youtube.com"}

    # "play X" with no site named: on YouTube it is always a video.
    m = re.search(r"^play\s+(.+)", low)
    if m:
        return {"action": "play_youtube", "query": m.group(1).strip()}

    m = re.search(r"open\s+(calculator|notepad|chrome|edge|spotify|whatsapp)\b", low)
    if m:
        return {"action": "open_app", "name": m.group(1)}

    # --- Browser control (acts on the page already open) ---
    if low.strip() in ("go back", "go back please"):
        return {"action": "go_back"}
    m = re.search(r"scroll\s+(up|down)", low)
    if m:
        return {"action": "scroll", "direction": m.group(1)}
    m = re.search(r"press\s+(enter|tab|escape|esc|space|backspace|delete|"
                  r"arrow\s*down|arrow\s*up|arrow\s*left|arrow\s*right|"
                  r"page\s*down|page\s*up|home|end|down|up|left|right|return)", low)
    if m:
        key = m.group(1).replace(" ", "")
        return {"action": "press_key", "key": key}
    m = re.search(r"wait\s+(\d+)\s*(?:seconds?|secs?)?", low)
    if m:
        return {"action": "wait", "seconds": int(m.group(1))}
    # "fill name with Aayush" / "fill the email field with x@y.com"
    m = re.search(r"fill\s+(?:the\s+)?(.+?)\s+(?:field\s+)?with\s+(.+)", low)
    if m:
        return {"action": "fill_form", "field": m.group(1).strip(), "value": m.group(2).strip()}
    # "type hello into the search box" / "type hello in search"
    m = re.search(r"type\s+(.+?)\s+in(?:to)?\s+(?:the\s+)?(.+)", low)
    if m:
        return {"action": "fill_form", "field": m.group(2).strip(), "value": m.group(1).strip()}
    m = re.search(r"click\s+(?:on\s+)?(?:the\s+)?(.+)", low)
    if m:
        return {"action": "click_text", "text": m.group(1).strip()}
    m = re.search(r"^type\s+(.+)", low)
    if m:
        return {"action": "type_text", "text": m.group(1).strip()}

    # Explicit web mentions win over the YouTube context.
    if low.strip() in ("open google", "go to google"):
        return {"action": "open_website", "url": "https://www.google.com"}
    m = re.search(r"search\s+(?:the web|google)\s+for\s+(.+)", low)
    if m:
        return {"action": "search_web", "query": m.group(1).strip()}
    m = re.search(r"^google\s+(.+)", low)
    if m:
        return {"action": "search_web", "query": m.group(1).strip()}

    m = re.search(r"open\s+([a-z0-9.-]+\.[a-z]{2,}(?:/\S*)?)", low)
    if m:
        return {"action": "open_website", "url": "https://" + m.group(1)}

    # Bare "search X" / "search for X" — follow the context. This is the
    # fix for "open youtube" then "search arijit singh" going to Google.
    m = re.search(r"search\s+(?:for\s+)?(.+)", low)
    if m:
        query = m.group(1).strip()
        if on_youtube:
            return {"action": "open_youtube_search", "query": query}
        return {"action": "search_web", "query": query}

    return {"action": "unknown", "text": text}


def parse_command(command, context=None, model=None):
    """Parse a command with Groq if possible, else the local parser.

    context: a SessionContext (created if None). The Groq prompt
    includes it, and the local fallback is context-aware too.
    Returns (action_dict, used_llm: bool).
    """
    ctx = context if context is not None else SessionContext()
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        return parse_local(command, ctx), False

    try:
        from groq import Groq
    except ImportError:
        return parse_local(command, ctx), False

    model = model or os.environ.get("GROQ_MODEL", MODEL_PRIMARY)
    client = Groq(api_key=key)
    system = _system_prompt(ctx)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": command},
    ]
    try:
        resp = client.chat.completions.create(
            model=model, messages=messages, temperature=0, max_tokens=200,
        )
        raw = resp.choices[0].message.content or ""
        return _validate(_clean_json(raw)), True
    except Exception:
        # Fallback model, then local parser — never crash on an API error.
        if model != MODEL_FALLBACK:
            try:
                resp = client.chat.completions.create(
                    model=MODEL_FALLBACK, messages=messages,
                    temperature=0, max_tokens=200,
                )
                raw = resp.choices[0].message.content or ""
                return _validate(_clean_json(raw)), True
            except Exception:
                pass
        return parse_local(command, ctx), False
