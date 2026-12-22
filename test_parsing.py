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

# Tab / browser-navigation cases.
TAB_CASES = [
    ("new tab", {"action": "new_tab"}),
    ("open a new tab", {"action": "new_tab"}),
    ("open youtube in a new tab", {"action": "new_tab", "url": "youtube.com"}),
    ("open github.com in a new tab", {"action": "new_tab", "url": "github.com"}),
    ("close this tab", {"action": "close_tab"}),
    ("close tab", {"action": "close_tab"}),
    ("close the browser", {"action": "close_browser"}),
    ("close all tabs", {"action": "close_browser"}),
    ("switch to tab 2", {"action": "switch_tab", "index": 2}),
    ("go to tab 3", {"action": "switch_tab", "index": 3}),
    ("next tab", {"action": "next_tab"}),
    ("previous tab", {"action": "prev_tab"}),
    ("list tabs", {"action": "list_tabs"}),
    ("show tabs", {"action": "list_tabs"}),
    ("go forward", {"action": "go_forward"}),
    ("refresh", {"action": "refresh"}),
    ("reload the page", {"action": "refresh"}),
    ("search arijit singh in the search box",
     {"action": "type_search", "text": "arijit singh"}),
    ("type lofi in the search box and search",
     {"action": "type_search", "text": "lofi"}),
]

# YouTube player-control cases (no context needed — the runner
# reports clearly if no video is open).
PLAYER_CASES = [
    ("pause", {"action": "video_pause"}),
    ("pause the video", {"action": "video_pause"}),
    ("play", {"action": "video_resume"}),
    ("resume", {"action": "video_resume"}),
    ("resume the video", {"action": "video_resume"}),
    ("fullscreen", {"action": "video_fullscreen"}),
    ("full screen", {"action": "video_fullscreen"}),
    ("make it fullscreen", {"action": "video_fullscreen"}),
    ("skip ad", {"action": "video_skip_ad"}),
    ("skip ads", {"action": "video_skip_ad"}),
    ("skip the ad", {"action": "video_skip_ad"}),
    ("like", {"action": "video_like"}),
    ("like this video", {"action": "video_like"}),
    ("like the video", {"action": "video_like"}),
    ("save", {"action": "video_save"}),
    ("save this video", {"action": "video_save"}),
    ("save to watch later", {"action": "video_save"}),
    ("next video", {"action": "video_next"}),
    ("play next", {"action": "video_next"}),
    ("previous video", {"action": "video_prev"}),
    ("volume up", {"action": "video_volume_up"}),
    ("increase volume", {"action": "video_volume_up"}),
    ("volume down", {"action": "video_volume_down"}),
    ("mute", {"action": "video_mute"}),
    ("mute the video", {"action": "video_mute"}),
    ("unmute", {"action": "video_unmute"}),
    ("skip forward", {"action": "video_forward"}),
    ("forward 10 seconds", {"action": "video_forward"}),
    ("skip back", {"action": "video_back"}),
    ("rewind", {"action": "video_back"}),
]

# Click / play by ordinal — the two new bugs.
# (command, last_site, on_search_results, last_query, expected)
CLICK_PLAY_CASES = [
    # "click on first website" etc. — was click_text "first website".
    ("click on first website", "google", "google", "github",
     {"action": "open_search_result", "index": 1}),
    ("click the first website", "google", "google", "github",
     {"action": "open_search_result", "index": 1}),
    ("open first website", "google", "google", "github",
     {"action": "open_search_result", "index": 1}),
    ("click on github", "google", "google", "github",
     {"action": "open_search_result", "text": "github"}),
    ("click login", "google", "google", "github",
     {"action": "click_text", "text": "login"}),
    ("click the search button", "google", "google", "github",
     {"action": "click_text", "text": "search button"}),
    ("click on the first result", "google", "google", "github",
     {"action": "open_search_result", "index": 1}),
    ("click first link", "google", "google", "github",
     {"action": "open_search_result", "index": 1}),
    ("click on second website", "google", "google", "github",
     {"action": "open_search_result", "index": 2}),
    ("click on third result", "google", "google", "github",
     {"action": "open_search_result", "index": 3}),
    # Click a video on screen — was click_text "second video" / unknown.
    ("click on second video", "youtube", "youtube", "arijit singh",
     {"action": "open_search_result", "index": 2}),
    ("click second video", "youtube", "youtube", "arijit singh",
     {"action": "open_search_result", "index": 2}),
    ("click on first video", "youtube", "youtube", "arijit singh",
     {"action": "open_search_result", "index": 1}),
    ("click the third video", "youtube", "youtube", "arijit singh",
     {"action": "open_search_result", "index": 3}),
    # Play the video already on screen — NO new search.
    ("play first video on yt", "youtube", "youtube", "arijit singh",
     {"action": "play_result", "index": 1}),
    ("play the first video", "youtube", "youtube", "arijit singh",
     {"action": "play_result", "index": 1}),
    ("play second video", "youtube", "youtube", "arijit singh",
     {"action": "play_result", "index": 2}),
    ("play the third video", "youtube", "youtube", "arijit singh",
     {"action": "play_result", "index": 3}),
    # No results page open: play first video falls back to searching
    # the last query, it must not crash or go unknown.
    ("play first video", "youtube", None, "arijit singh",
     {"action": "play_youtube", "query": "arijit singh"}),
    ("play first video", None, None, None,
     {"action": "unknown", "text": "play first video"}),
]

# Open-a-search-result cases.
RESULT_CASES = [
    ("open the first result", {"action": "open_search_result", "index": 1}),
    ("open result 2", {"action": "open_search_result", "index": 2}),
    ("open the second result", {"action": "open_search_result", "index": 2}),
    ("open the github result", {"action": "open_search_result", "text": "github"}),
    ("open the youtube result", {"action": "open_search_result", "text": "youtube"}),
    ("open it", {"action": "open_search_result", "index": 1}),
    ("open the site on screen", {"action": "open_search_result", "index": 1}),
    ("open the site", {"action": "open_search_result", "index": 1}),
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
    ({"action": "video_pause"}, {"action": "video_pause"}),
    ({"action": "video_fullscreen"}, {"action": "video_fullscreen"}),
    ({"action": "video_skip_ad"}, {"action": "video_skip_ad"}),
    ({"action": "video_like"}, {"action": "video_like"}),
    ({"action": "video_save"}, {"action": "video_save"}),
    ({"action": "video_next"}, {"action": "video_next"}),
    ({"action": "video_mute"}, {"action": "video_mute"}),
    ({"action": "video_forward"}, {"action": "video_forward"}),
    ({"action": "open_search_result", "index": 1},
     {"action": "open_search_result", "index": 1}),
    ({"action": "open_search_result", "index": 0},
     {"action": "unknown", "text": ""}),
    ({"action": "open_search_result", "text": "github"},
     {"action": "open_search_result", "text": "github"}),
    ({"action": "open_search_result"},
     {"action": "unknown", "text": ""}),
    ({"action": "play_result", "index": 1},
     {"action": "play_result", "index": 1}),
    ({"action": "play_result", "index": 3},
     {"action": "play_result", "index": 3}),
    ({"action": "play_result", "index": 0},
     {"action": "unknown", "text": ""}),
    ({"action": "new_tab"}, {"action": "new_tab"}),
    ({"action": "new_tab", "url": "youtube.com"},
     {"action": "new_tab", "url": "https://youtube.com"}),
    ({"action": "switch_tab", "index": 2},
     {"action": "switch_tab", "index": 2}),
    ({"action": "switch_tab", "index": 0},
     {"action": "unknown", "text": ""}),
    ({"action": "close_tab"}, {"action": "close_tab"}),
    ({"action": "close_browser"}, {"action": "close_browser"}),
    ({"action": "list_tabs"}, {"action": "list_tabs"}),
    ({"action": "go_forward"}, {"action": "go_forward"}),
    ({"action": "refresh"}, {"action": "refresh"}),
    ({"action": "type_search", "text": "lofi"},
     {"action": "type_search", "text": "lofi"}),
    ({"action": "type_search", "text": ""},
     {"action": "unknown", "text": ""}),
]

# New in v4: screenshot, read page, copy link, timers, history.
NEW_CASES = [
    ("take a screenshot", {"action": "screenshot_page"}),
    ("screenshot", {"action": "screenshot_page"}),
    ("take a screenshot of this page", {"action": "screenshot_page"}),
    ("what's on screen", {"action": "read_page"}),
    ("what is on screen", {"action": "read_page"}),
    ("read this page", {"action": "read_page"}),
    ("read the page", {"action": "read_page"}),
    ("summarise this page", {"action": "read_page"}),
    ("copy this link", {"action": "copy_link"}),
    ("copy the link", {"action": "copy_link"}),
    ("copy link", {"action": "copy_link"}),
    ("copy the url", {"action": "copy_link"}),
    ("set a timer for 5 minutes", {"action": "set_timer", "minutes": 5, "note": ""}),
    ("set timer for 10 minutes", {"action": "set_timer", "minutes": 10, "note": ""}),
    ("remind me in 10 minutes to stretch",
     {"action": "set_timer", "minutes": 10, "note": "stretch"}),
    ("remind me in 5 minutes", {"action": "set_timer", "minutes": 5, "note": ""}),
    ("show my history", {"action": "show_history"}),
    ("open my history", {"action": "show_history"}),
    ("show history", {"action": "show_history"}),
    ("search my history for youtube",
     {"action": "search_history", "query": "youtube"}),
    ("search history for lofi", {"action": "search_history", "query": "lofi"}),
    ("clear history", {"action": "clear_history"}),
    ("clear my history", {"action": "clear_history"}),
]

NEW_VALIDATE_CASES = [
    ({"action": "screenshot_page"}, {"action": "screenshot_page"}),
    ({"action": "read_page"}, {"action": "read_page"}),
    ({"action": "copy_link"}, {"action": "copy_link"}),
    ({"action": "show_history"}, {"action": "show_history"}),
    ({"action": "clear_history"}, {"action": "clear_history"}),
    ({"action": "search_history", "query": "youtube"},
     {"action": "search_history", "query": "youtube"}),
    ({"action": "search_history", "query": ""}, {"action": "unknown", "text": ""}),
    ({"action": "set_timer", "minutes": 5, "note": "stretch"},
     {"action": "set_timer", "minutes": 5, "note": "stretch"}),
    ({"action": "set_timer", "minutes": 0}, {"action": "unknown", "text": ""}),
    ({"action": "set_timer", "minutes": 200}, {"action": "unknown", "text": ""}),
]

# Context update for the new actions: a video stays a video, a search
# result opens the result page (results list is gone).
CONTEXT_NEW_CASES = [
    ({"action": "play_youtube", "query": "lofi"}, True, None),
    ({"action": "video_pause"}, True, "youtube"),   # video stays open
    ({"action": "video_like"}, True, "youtube"),
    ({"action": "open_youtube_search", "query": "lofi"}, False, "youtube"),
    ({"action": "search_web", "query": "x"}, False, "google"),
    ({"action": "open_search_result", "index": 1}, True, None),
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
    for command, expected in PLAYER_CASES:
        check(f"player: {command!r}", parse_local(command), expected)
    for command, expected in RESULT_CASES:
        check(f"result: {command!r}", parse_local(command), expected)
    for command, site, results_page, query, expected in CLICK_PLAY_CASES:
        ctx = SessionContext(last_site=site, on_search_results=results_page,
                             last_query=query)
        check(f"click-play({site}/{results_page}): {command!r}",
              parse_local(command, ctx), expected)
    for command, expected in TAB_CASES:
        check(f"tab: {command!r}", parse_local(command), expected)
    for command, expected in NEW_CASES:
        check(f"new-v4: {command!r}", parse_local(command), expected)
    for raw, expected in NEW_VALIDATE_CASES:
        check(f"validate-new: {raw}", _validate(raw), expected)
    for action, expected_site in CONTEXT_UPDATE_CASES:
        ctx = SessionContext()
        ctx.update_from_action(action)
        check(f"ctx-update: {action}", ctx.last_site, expected_site)
    for action, expected_video, expected_results in CONTEXT_NEW_CASES:
        ctx = SessionContext(last_site="youtube", on_video=True,
                             on_search_results="youtube")
        ctx.update_from_action(action)
        check(f"ctx-new: {action}", (ctx.on_video, ctx.on_search_results),
              (expected_video, expected_results))
    for raw, expected in VALIDATE_CASES:
        check(f"validate: {raw}", _validate(raw), expected)

    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
