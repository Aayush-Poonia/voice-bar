"""Tests for Voice Bar's command parser — no Groq key needed.

Run:  python test_parsing.py
Covers the local fallback parser (used when there is no API key) and
the action validator used on LLM output.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from brain import _validate, parse_local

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

# Validator: an unsafe action must be rejected, a safe one kept.
VALIDATE_CASES = [
    ({"action": "open_app", "name": "calculator"}, {"action": "open_app", "name": "calculator"}),
    ({"action": "open_app", "name": "cmd"}, {"action": "unknown", "text": ""}),
    ({"action": "delete_file", "path": "C:/x"}, {"action": "unknown", "text": ""}),
    ({"action": "open_website", "url": "github.com"}, {"action": "open_website", "url": "https://github.com"}),
]


def main():
    passed = failed = 0
    for command, expected in CASES:
        got = parse_local(command)
        if got == expected:
            passed += 1
        else:
            failed += 1
            print(f"FAIL local: {command!r}\n  expected {expected}\n  got      {got}")
    for raw, expected in VALIDATE_CASES:
        got = _validate(raw)
        if got == expected:
            passed += 1
        else:
            failed += 1
            print(f"FAIL validate: {raw!r}\n  expected {expected}\n  got      {got}")
    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
