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
- {"action": "video_pause"} / {"action": "video_resume"} — pause / resume the playing YouTube video
- {"action": "video_fullscreen"}                      — fullscreen the playing video
- {"action": "video_skip_ad"}                         — click Skip Ad on a YouTube ad
- {"action": "video_like"}                            — click Like on the playing video
- {"action": "video_save"}                            — save the playing video (Watch Later)
- {"action": "video_next"} / {"action": "video_prev"} — next / previous video
- {"action": "video_volume_up"} / {"action": "video_volume_down"} — volume up/down
- {"action": "video_mute"} / {"action": "video_unmute"} — mute / unmute
- {"action": "video_forward"} / {"action": "video_back"} — skip forward/back 10 seconds
- {"action": "open_search_result", "index": 1}        — open the Nth result on the current search page
- {"action": "open_search_result", "text": "github"}   — open the result whose title/link matches this text
- {"action": "play_result", "index": 1}                — play the Nth video ALREADY on screen (YouTube results page open, no new search)
- {"action": "type_search", "text": "..."}             — type into the search box on the open page and press Enter
- {"action": "new_tab"} / {"action": "new_tab", "url": "..."} — open a new tab (optionally with a site)
- {"action": "close_tab"} / {"action": "close_browser"} — close the current tab / the whole browser
- {"action": "switch_tab", "index": 2}                 — switch to tab 2
- {"action": "next_tab"} / {"action": "prev_tab"}      — next / previous tab
- {"action": "list_tabs"}                              — list open tabs
- {"action": "go_forward"} / {"action": "refresh"}     — go forward / reload the current tab
- {"action": "screenshot_page"}                       — screenshot the current page to ~/Pictures/voice-bar/
- {"action": "read_page"}                             — read the current page title + headings (what's on screen)
- {"action": "copy_link"}                             — copy the current page URL to the clipboard
- {"action": "show_history"}                          — show recent commands in the history panel
- {"action": "search_history", "query": "..."}        — search command history for ...
- {"action": "clear_history"}                         — clear command history
- {"action": "set_timer", "minutes": 5, "note": "..."} — in-app timer, pops up when done
- {"action": "unknown", "text": "..."}                — anything else / unclear

Examples:
"open youtube and search lofi music" -> {"action": "open_youtube_search", "query": "lofi music"}
"play arijit singh songs on youtube" -> {"action": "play_youtube", "query": "arijit singh songs"}
"pause" -> {"action": "video_pause"}
"fullscreen" -> {"action": "video_fullscreen"}
"skip ad" -> {"action": "video_skip_ad"}
"like this video" -> {"action": "video_like"}
"save this video" -> {"action": "video_save"}
"open the first result" -> {"action": "open_search_result", "index": 1}
"click on first website" -> {"action": "open_search_result", "index": 1}
"click on second video" -> {"action": "open_search_result", "index": 2}
"play first video on yt" (YouTube results already on screen) -> {"action": "play_result", "index": 1}
"play the second video" (results already on screen) -> {"action": "play_result", "index": 2}
"click the first website" -> {"action": "open_search_result", "index": 1}
"open first website" -> {"action": "open_search_result", "index": 1}
"click on the first result" -> {"action": "open_search_result", "index": 1}
"click on second website" -> {"action": "open_search_result", "index": 2}
"click on github" (after a Google search) -> {"action": "open_search_result", "text": "github"}
"open result 2" -> {"action": "open_search_result", "index": 2}
"open the github result" -> {"action": "open_search_result", "text": "github"}
"open it" (after a search) -> {"action": "open_search_result", "index": 1}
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
"take a screenshot" -> {"action": "screenshot_page"}
"what's on screen" -> {"action": "read_page"}
"copy this link" -> {"action": "copy_link"}
"set a timer for 5 minutes" -> {"action": "set_timer", "minutes": 5, "note": ""}
"remind me in 10 minutes to stretch" -> {"action": "set_timer", "minutes": 10, "note": "stretch"}
"show my history" -> {"action": "show_history"}
"search my history for youtube" -> {"action": "search_history", "query": "youtube"}
"clear history" -> {"action": "clear_history"}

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
    on_video: True when a YouTube video page is open (a video is
        playing / paused there) — "pause", "like", "fullscreen"
        only make sense then.
    on_search_results: "youtube" | "google" | None — a search results
        page is open, so "open the first result" has something to open.
    """

    def __init__(self, last_site=None, last_action=None, last_query=None,
                 last_url=None, on_video=False, on_search_results=None):
        self.last_site = last_site
        self.last_action = last_action
        self.last_query = last_query
        self.last_url = last_url
        self.on_video = on_video
        self.on_search_results = on_search_results

    def describe(self):
        """Short human label for the status line, e.g. 'on YouTube'."""
        if self.on_video:
            return "playing a video on YouTube"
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
        self.on_video = False
        self.on_search_results = None

    def update_from_action(self, action):
        """Advance the context from a parsed action. Returns self."""
        if not isinstance(action, dict):
            return self
        name = action.get("action")
        self.last_action = name
        if name in ("open_youtube_search", "play_youtube"):
            self.last_site = "youtube"
            self.last_query = action.get("query") or self.last_query
            self.on_search_results = "youtube" if name == "open_youtube_search" else None
            self.on_video = name == "play_youtube"
        elif name == "search_web":
            self.last_site = "google"
            self.last_query = action.get("query") or self.last_query
            self.on_search_results = "google"
            self.on_video = False
        elif name == "open_website":
            url = str(action.get("url", "")).lower()
            self.last_url = action.get("url")
            if "youtube.com" in url or "youtu.be" in url:
                self.last_site = "youtube"
                self.on_video = "watch" in url
                self.on_search_results = None if "watch" in url else "youtube"
            elif "google.com" in url:
                self.last_site = "google"
                self.on_video = False
            # Any other site leaves last_site as-is: the browser is
            # still showing it, but a bare "search X" should not
            # silently become a search there.
        elif name == "open_search_result":
            # The runner updates on_video / last_url from the real
            # page URL after opening it; here just clear the results
            # flag — we are no longer on the results list.
            self.on_search_results = None
        elif name == "play_result":
            # Clicking a video already on screen: we are now on a video.
            self.on_video = True
            self.last_site = "youtube"
            self.on_search_results = None
        elif name == "new_tab":
            url = str(action.get("url", "")).lower()
            if "youtube.com" in url:
                self.last_site = "youtube"
                self.on_video = "watch" in url
            elif "google.com" in url:
                self.last_site = "google"
                self.on_video = False
            self.last_url = action.get("url") or self.last_url
        elif name == "close_browser":
            self.reset()
            return self
        elif name.startswith("video_"):
            # Player commands keep the video context as-is.
            pass
        # open_app / tell_time / tell_date / unknown: context unchanged.
        return self


def _system_prompt(context=None):
    """The Groq system prompt, with the current context appended."""
    prompt = SYSTEM_PROMPT
    if context is not None:
        site = context.last_site or "nowhere yet"
        query = context.last_query or "none"
        video = "a video IS open" if context.on_video else "no video is open"
        results = context.on_search_results or "none"
        prompt += (
            "\nCurrent context: the user is currently on "
            f"{site} (last search: {query}); {video}; "
            f"search results page open: {results}.\n"
            "A bare 'search <something>' or 'play <something>' with no site "
            "named means search/play it ON THE CURRENT SITE — on YouTube if "
            "the context is youtube, on Google if it is google/web. "
            "Only use search_web for a bare search when there is no context "
            "or the context is google/web. 'play the first one' / 'play it' "
            "means play_youtube with the last search query.\n"
            "Player commands (video_pause, video_fullscreen, video_skip_ad, "
            "video_like, video_save, video_next, video_prev, video_mute, "
            "video_volume_up/down, video_forward/back) only make sense when "
            "a video IS open — if no video is open, reply unknown instead. "
            "'open the first result' / 'open result N' / 'open the <site> "
            "result' / 'open it' only make sense when a search results page "
            "is open — use open_search_result with index or text.\n"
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
    if name in ("go_forward", "refresh", "close_tab", "close_browser",
                "next_tab", "prev_tab", "list_tabs"):
        return {"action": name}
    if name == "new_tab":
        url = str(action.get("url", "")).strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        return {"action": "new_tab", "url": url} if url else {"action": "new_tab"}
    if name == "switch_tab":
        try:
            index = int(action.get("index", 1))
        except (TypeError, ValueError):
            return {"action": "unknown", "text": ""}
        return {"action": "switch_tab", "index": index} if index >= 1 else {"action": "unknown", "text": ""}
    if name == "type_search":
        text = str(action.get("text", "")).strip()
        return {"action": "type_search", "text": text} if text else {"action": "unknown", "text": ""}
    if name in ("screenshot_page", "read_page", "copy_link",
                "show_history", "clear_history"):
        return {"action": name}
    if name == "search_history":
        q = str(action.get("query", "")).strip()
        return {"action": "search_history", "query": q} if q else {"action": "unknown", "text": ""}
    if name == "set_timer":
        try:
            minutes = int(action.get("minutes", 0))
        except (TypeError, ValueError):
            minutes = 0
        if minutes < 1 or minutes > 180:
            return {"action": "unknown", "text": ""}
        note = str(action.get("note", "")).strip()
        return {"action": "set_timer", "minutes": minutes, "note": note}
    if name in ("video_pause", "video_resume", "video_fullscreen",
                "video_skip_ad", "video_like", "video_save", "video_next",
                "video_prev", "video_volume_up", "video_volume_down",
                "video_mute", "video_unmute", "video_forward", "video_back"):
        return {"action": name}
    if name == "open_search_result":
        text = str(action.get("text", "")).strip()
        try:
            index = int(action.get("index", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        if text:
            return {"action": "open_search_result", "text": text}
        if index >= 1:
            return {"action": "open_search_result", "index": index}
        return {"action": "unknown", "text": ""}
    if name == "play_result":
        try:
            index = int(action.get("index", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        return ({"action": "play_result", "index": index}
                if index >= 1 else {"action": "unknown", "text": ""})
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
    _ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
            "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}

    if re.search(r"\b(what'?s the time|what time is it|tell me the time|time now)\b", low):
        return {"action": "tell_time"}
    if re.search(r"\b(what'?s the date|what is the date|what date is it|today'?s date|tell me the date)\b", low):
        return {"action": "tell_date"}

    # --- New in v4: screenshots, page reading, link, timers, history ---
    # These must come before the generic search/open patterns below.
    m = re.search(r"set\s+(?:a\s+)?timer\s+for\s+(\d+)\s*(?:minutes?|mins?)\b", low)
    if m:
        return {"action": "set_timer", "minutes": int(m.group(1)), "note": ""}
    m = re.search(r"remind\s+me\s+in\s+(\d+)\s*(?:minutes?|mins?)\s*(?:to\s+(.+))?", low)
    if m:
        return {"action": "set_timer", "minutes": int(m.group(1)),
                "note": (m.group(2) or "").strip()}
    m = re.search(r"search\s+(?:my\s+)?history\s+for\s+(.+)", low)
    if m:
        return {"action": "search_history", "query": m.group(1).strip()}
    if low.strip() in ("clear history", "clear my history", "clear the history"):
        return {"action": "clear_history"}
    if low.strip() in ("show history", "show my history", "open my history",
                       "show the history", "history", "my history"):
        return {"action": "show_history"}
    if re.search(r"\b(take\s+a\s+)?screenshot\b", low):
        return {"action": "screenshot_page"}
    if re.search(r"\b((what'?s|what is) on (the )?screen|read (this|the) page|what'?s on this page|summari[sz]e (this|the) page|describe (this|the) page)\b", low):
        return {"action": "read_page"}
    if re.search(r"\bcopy\s+(this|the)?\s*(link|url)\b", low):
        return {"action": "copy_link"}

    # "play first/second/... video (on yt)" — play the video ALREADY on
    # screen, with NO new search. This is the fix for "play first video
    # on yt" searching again: if a YouTube results page is open, click
    # that video; only search first when no results page is open.
    m = re.search(r"\bplay\s+(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)(?:st|nd|rd|th)?\s+(?:video|one)\b(?:\s+on\s+(?:yt|youtube))?", low)
    if m:
        tok = m.group(1)
        idx = int(tok) if tok.isdigit() else _ORD[tok]
        if ctx.on_search_results == "youtube":
            return {"action": "play_result", "index": idx}
        if ctx.last_query:
            return {"action": "play_youtube", "query": ctx.last_query}
        return {"action": "unknown", "text": text}

    # "play the first one" / "play it" — reuse the last search query.
    if re.search(r"\bplay\s+(the\s+)?(first\s+one|first\s+video|it|that)\b", low):
        if ctx.last_query:
            return {"action": "play_youtube", "query": ctx.last_query}
        return {"action": "unknown", "text": text}

    # --- Tabs (full browser) ---
    m = re.search(r"open\s+(?:the\s+)?(.+?)\s+in\s+(?:a\s+)?new\s+tab\b", low)
    if m:
        site = m.group(1).strip()
        url = site if re.search(r"\.[a-z]{2,}", site) else site + ".com"
        return {"action": "new_tab", "url": url}
    if low.strip() in ("new tab", "open a new tab", "open new tab"):
        return {"action": "new_tab"}
    if low.strip() in ("close this tab", "close tab", "close current tab",
                       "close the tab"):
        return {"action": "close_tab"}
    if low.strip() in ("close the browser", "close browser", "close all tabs",
                       "close the whole browser"):
        return {"action": "close_browser"}
    if low.strip() in ("list tabs", "show tabs", "what tabs are open",
                       "list the tabs"):
        return {"action": "list_tabs"}
    m = re.search(r"(?:switch|go)\s+to\s+tab\s+(\d+)", low)
    if m:
        return {"action": "switch_tab", "index": int(m.group(1))}
    if low.strip() in ("switch to the next tab", "next tab", "go to next tab"):
        return {"action": "next_tab"}
    if low.strip() in ("switch to the previous tab", "previous tab",
                       "go to previous tab"):
        return {"action": "prev_tab"}
    if low.strip() in ("go forward", "go forwards", "forward"):
        return {"action": "go_forward"}
    if low.strip() in ("refresh", "reload", "reload the page",
                       "refresh the page", "reload page"):
        return {"action": "refresh"}

    # "type X in the search box and search" / "search X in the search box"
    m = re.search(r"search\s+(.+?)\s+in\s+(?:the\s+)?search\s*box\b", low)
    if m:
        return {"action": "type_search", "text": m.group(1).strip()}
    m = re.search(r"type\s+(.+?)\s+in(?:to)?\s+(?:the\s+)?search\s*box\s+and\s+search\b", low)
    if m:
        return {"action": "type_search", "text": m.group(1).strip()}

    # --- YouTube player controls (only meaningful on a video page;
    # the runner reports clearly if no video is open) ---
    if re.search(r"\b(full\s*screen|fullscreen)\b", low):
        return {"action": "video_fullscreen"}
    if re.search(r"\bskip\s+(the\s+)?ads?\b", low):
        return {"action": "video_skip_ad"}
    if re.search(r"\b(like(\s+(this|the)\s+video)?|thumbs\s*up)\b", low):
        return {"action": "video_like"}
    if re.search(r"\bsave(\s+(this|the)\s+video)?(\s+to\s+watch\s+later)?\b", low):
        return {"action": "video_save"}
    if re.search(r"\b(next\s+video|play\s+next|skip\s+to\s+next)\b", low):
        return {"action": "video_next"}
    if re.search(r"\b(previous\s+video|play\s+previous|go\s+to\s+previous)\b", low):
        return {"action": "video_prev"}
    if re.search(r"\b(volume\s+up|increase\s+(the\s+)?volume|turn\s+(the\s+)?volume\s+up)\b", low):
        return {"action": "video_volume_up"}
    if re.search(r"\b(volume\s+down|decrease\s+(the\s+)?volume|turn\s+(the\s+)?volume\s+down)\b", low):
        return {"action": "video_volume_down"}
    if re.search(r"\bunmute\b", low):
        return {"action": "video_unmute"}
    if re.search(r"\bmute(\s+(the\s+)?(video|sound|audio))?\b", low):
        return {"action": "video_mute"}
    if re.search(r"\b(skip\s+forward|forward\s+10|skip\s+10\s+seconds?\s+forward|fast\s*forward)\b", low):
        return {"action": "video_forward"}
    if re.search(r"\b(skip\s+back|rewind|back\s+10|skip\s+10\s+seconds?\s+back)\b", low):
        return {"action": "video_back"}
    if re.search(r"\bpause(\s+(the\s+)?video)?\b", low):
        return {"action": "video_pause"}
    # "play" / "resume" with no query: resume the open video.
    if low.strip() in ("play", "play the video", "resume", "resume the video",
                       "continue", "continue playing"):
        return {"action": "video_resume"}

    # --- Open a search result (Google or YouTube results page) ---
    # ROOT CAUSE (fixed here): "click on first website" used to fall
    # through to the generic click handler below and become
    # click_text "first website" — there is no button with that text,
    # so nothing happened. "open first website" matched nothing at
    # all and became unknown. Every "click/open <ordinal> website /
    # site / result / link / page" form must map to open_search_result,
    # and on a results page "click on <name>" must open the matching
    # result, not look for a button called <name>.
    _ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
            "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
    _ORD_WORDS = "|".join(_ORD)
    # "click on first website" / "open the second site" / "click first link"
    m = re.search(r"(?:open|click)(?:\s+on)?\s+(?:the\s+)?(" + _ORD_WORDS + r")\s+(?:website|site|result|link|page|video)\b", low)
    if m:
        return {"action": "open_search_result", "index": _ORD[m.group(1)]}
    m = re.search(r"(?:open|click)(?:\s+on)?\s+(?:the\s+)?(?:website|site|result|link|page)\s+(\d+|" + _ORD_WORDS + r")\b", low)
    if m:
        tok = m.group(1)
        return {"action": "open_search_result", "index": int(tok) if tok.isdigit() else _ORD[tok]}
    m = re.search(r"open\s+(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+(?:result|link)\b", low)
    if m:
        return {"action": "open_search_result", "index": _ORD[m.group(1)]}
    m = re.search(r"open\s+(?:the\s+)?(?:result|link)\s+(\d+|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\b", low)
    if m:
        tok = m.group(1)
        return {"action": "open_search_result", "index": int(tok) if tok.isdigit() else _ORD[tok]}
    if low.strip() in ("open it", "open the site", "open the site on screen",
                       "open the first one", "open this", "open that site"):
        return {"action": "open_search_result", "index": 1}
    m = re.search(r"open\s+(?:the\s+)?(.+?)\s+(?:result|website|site|link)\b", low)
    if m:
        target = m.group(1).strip()
        if target and target != "the":
            return {"action": "open_search_result", "text": target}
    # On a results page, "click on <name>" opens the matching result.
    # Common button words stay as clicks ("click login" must still be
    # click_text even on a results page).
    _BUTTON_WORDS = {"login", "log in", "sign in", "sign up", "submit",
                     "search", "next", "previous", "back", "home", "menu",
                     "close", "ok", "cancel", "save", "send", "play", "pause"}
    if ctx.on_search_results:
        m = re.search(r"click(?:\s+on)?\s+(?:the\s+)?(.+?)(?:\s+after\s+search)?$", low)
        if m:
            target = m.group(1).strip()
            if target and target not in _BUTTON_WORDS and "button" not in target:
                return {"action": "open_search_result", "text": target}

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
