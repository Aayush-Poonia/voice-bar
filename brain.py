"""Voice Bar — the brain.

Turns a plain-English command into a small, safe action JSON using
Groq's free API (llama-3.3-70b-versatile, llama-3.1-8b-instant fallback).

The API key is read ONLY from the GROQ_API_KEY environment variable
(loaded from a .env file by main.py). It is never hardcoded and never
printed in logs.

If there is no key, the Groq package is missing, or the API call fails,
we fall back to a small local rule-based parser so the bar still works
for the most common commands.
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
"""

SAFE_APPS = {"calculator", "notepad", "chrome", "edge", "spotify", "whatsapp"}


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
    if name in ("tell_time", "tell_date"):
        return {"action": name}
    return {"action": "unknown", "text": str(action.get("text", ""))}


def parse_local(command):
    """Rule-based fallback parser — no API key needed. Covers the common cases."""
    text = command.strip()
    low = text.lower()

    if re.search(r"\b(what'?s the time|what time is it|tell me the time|time now)\b", low):
        return {"action": "tell_time"}
    if re.search(r"\b(what'?s the date|what is the date|what date is it|today'?s date|tell me the date)\b", low):
        return {"action": "tell_date"}

    m = re.search(r"play\s+(.+?)\s+on\s+youtube", low)
    if m:
        return {"action": "play_youtube", "query": m.group(1).strip()}
    m = re.search(r"^play\s+(.+)", low)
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

    m = re.search(r"open\s+(calculator|notepad|chrome|edge|spotify|whatsapp)\b", low)
    if m:
        return {"action": "open_app", "name": m.group(1)}

    m = re.search(r"open\s+([a-z0-9.-]+\.[a-z]{2,}(?:/\S*)?)", low)
    if m:
        return {"action": "open_website", "url": "https://" + m.group(1)}

    m = re.search(r"search\s+(?:the web|google)?\s*for\s+(.+)", low)
    if m:
        return {"action": "search_web", "query": m.group(1).strip()}
    m = re.search(r"(?:google|search)\s+(.+)", low)
    if m:
        return {"action": "search_web", "query": m.group(1).strip()}

    return {"action": "unknown", "text": text}


def parse_command(command, model=None):
    """Parse a command with Groq if possible, else the local parser.

    Returns (action_dict, used_llm: bool).
    """
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        return parse_local(command), False

    try:
        from groq import Groq
    except ImportError:
        return parse_local(command), False

    model = model or os.environ.get("GROQ_MODEL", MODEL_PRIMARY)
    client = Groq(api_key=key)
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": command},
            ],
            temperature=0,
            max_tokens=200,
        )
        raw = resp.choices[0].message.content or ""
        return _validate(_clean_json(raw)), True
    except Exception:
        # Fallback model, then local parser — never crash on an API error.
        if model != MODEL_FALLBACK:
            try:
                resp = client.chat.completions.create(
                    model=MODEL_FALLBACK,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": command},
                    ],
                    temperature=0,
                    max_tokens=200,
                )
                raw = resp.choices[0].message.content or ""
                return _validate(_clean_json(raw)), True
            except Exception:
                pass
        return parse_local(command), False
