"""Tests for Voice Bar's command parser — no Groq key needed.

Run:  python test_parsing.py
Covers the local fallback parser (used when there is no API key),
the context-aware parsing (YouTube vs Google), the browser-control
commands (fill/click/keys/scroll), and the action validator used on
LLM output.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from brain import SessionContext, _validate, parse_local

CASES = [
    ("open youtube and search lofi music",
     {"action": "open_youtube_search", "query": "lofi music"}),
    ("play arijit singh songs on youtube",
     {"action": "play_youtube", "query": "arijit singh songs"}),
    ("search youtube for python tutorials",
     {"action": "open_youtube_search", "query": "python tutorials"}),
    ("open youtube",
     {"action": "open_website", "url": "https://www.youtube.com"}),
    ("open github.com",
     {"action": "open_website", "url": "https://github.com"}),
    ("search the web for python tutorials",
     {"action": "search_web", "query": "python tutorials"}),
    ("google best laptop under 50000",
     {"action": "search_web", "query": "best laptop under 50000"}),
    ("open calculator",
     {"action": "open_app", "name": "calculator"}),
    ("open notepad",
     {"action": "open_app", "name": "notepad"}),
    ("what time is it",
     {"action": "tell_time"}),
    ("what is the date today",
     {"action": "tell_date"}),
    ("blah blah nonsense command",
     {"action": "unknown", "text": "blah blah nonsense command"}),
]

# Context cases: (command, last_site, last_query, expected)
# The key behaviour: "search arijit singh" after YouTube -> YouTube,
# the same words with no context -> Google.
CONTEXT_CASES = [
    ("search arijit singh", "youtube", None,
     {"action": "open_youtube_search", "query": "arijit singh"}),
    ("search arijit singh", None, None,
     {"action": "search_web", "query": "arijit singh"}),
    ("search arijit singh", "google", None,
     {"action": "search_web", "query": "arijit singh"}),
    ("search for lofi music", "youtube", None,
     {"action": "open_youtube_search", "query": "lofi music"}),
    ("play lofi", "youtube", None,
     {"action": "play_youtube", "query": "lofi"}),
    ("play lofi", None, None,
     {"action": "play_youtube", "query": "lofi"}),
    # "play the first one" reuses the last search query.
    ("play the first one", "youtube", "arijit singh songs",
     {"action": "play_youtube", "query": "arijit singh songs"}),
    ("play it", "youtube", "lofi music",
     {"action": "play_youtube", "query": "lofi music"}),
    # Explicit web mention beats the YouTube context.
    ("search the web for python tutorials", "youtube", None,
     {"action": "search_web", "query": "python tutorials"}),
    ("google best laptop", "youtube", None,
     {"action": "search_web", "query": "best laptop"}),
]

# Browser-control cases (no context needed).
BROWSER_CASES = [
    ("fill name with Aayush",
     {"action": "fill_form", "field": "name", "value": "aayush"}),
    ("fill email with aayush@example.com",
     {"action": "fill_form", "field": "email", "value": "aayush@example.com"}),
    ("type hello into the search box",
     {"action": "fill_form", "field": "search box", "value": "hello"}),
    ("click login",
     {"action": "click_text", "text": "login"}),
    ("click on submit",
     {"action": "click_text", "text": "submit"}),
    ("press enter",
     {"action": "press_key", "key": "enter"}),
    ("press tab",
     {"action": "press_key", "key": "tab"}),
    ("scroll down",
     {"action": "scroll", "direction": "down"}),
    ("scroll up",
     {"action": "scroll", "direction": "up"}),
    ("go back",
     {"action": "go_back"}),
    ("wait 3 seconds",
     {"action": "wait", "seconds": 3}),
    ("type hello world",
     {"action": "type_text", "text": "hello world"}),
]

# Context update: opening YouTube sets the site; a web search flips it.
CONTEXT_UPDATE_CASES = [
    ({"action": "open_website", "url": "https://www.youtube.com"}, "youtube"),
    ({"action": "open_youtube_search", "query": "lofi"}, "youtube"),
    ({"action": "play_youtube", "query": "lofi"}, "youtube"),
    ({"action": "search_web", "query": "python"}, "google"),
    ({"action": "open_website", "url": "https://www.google.com"}, "google"),
    ({"action": "open_website", "url": "https://github.com"}, None),
]

# Validator: an unsafe action must be rejected, a safe one kept.
VALIDATE_CASES = [
    ({"action": "open_app", "name": "calculator"}, {"action": "open_app", "name": "calculator"}),
    ({"action": "open_app", "name": "cmd"}, {"action": "unknown", "text": ""}),
    ({"action": "delete_file", "path": "C:/x"}, {"action": "unknown", "text": ""}),
    ({"action": "open_website", "url": "github.com"}, {"action": "open_website", "url": "https://github.com"}),
    ({"action": "fill_form", "field": "name", "value": "Aayush"},
     {"action": "fill_form", "field": "name", "value": "Aayush"}),
    ({"action": "fill_form", "field": "password", "value": "secret123"},
     {"action": "unknown", "text": "refused sensitive field"}),
    ({"action": "fill_form", "field": "card number", "value": "4111"},
     {"action": "unknown", "text": "refused sensitive field"}),
    ({"action": "click_text", "text": "login"},
     {"action": "click_text", "text": "login"}),
    ({"action": "press_key", "key": "Enter"},
     {"action": "press_key", "key": "Enter"}),
    ({"action": "press_key", "key": "F13"}, {"action": "unknown", "text": ""}),
    ({"action": "scroll", "direction": "down"},
     {"action": "scroll", "direction": "down"}),
    ({"action": "go_back"}, {"action": "go_back"}),
    ({"action": "wait", "seconds": 5}, {"action": "wait", "seconds": 5}),
    ({"action": "wait", "seconds": 99}, {"action": "wait", "seconds": 10}),
]


def main():
    passed = failed = 0

    def check(label, got, expected):
        nonlocal passed, failed
        if got == expected:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {label}\n  expected {expected}\n  got      {got}")

    for command, expected in CASES:
        check(f"local: {command!r}", parse_local(command), expected)
    for command, site, query, expected in CONTEXT_CASES:
        ctx = SessionContext(last_site=site, last_query=query)
        check(f"context({site}): {command!r}", parse_local(command, ctx), expected)
    for command, expected in BROWSER_CASES:
        check(f"browser: {command!r}", parse_local(command), expected)
    for action, expected_site in CONTEXT_UPDATE_CASES:
        ctx = SessionContext()
        ctx.update_from_action(action)
        check(f"ctx-update: {action}", ctx.last_site, expected_site)
    for raw, expected in VALIDATE_CASES:
        check(f"validate: {raw}", _validate(raw), expected)

    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
