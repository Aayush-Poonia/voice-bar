"""Voice Bar — the AGENTIC loop (v5).

This is now the main path, replacing the fixed regex parser for
browser commands. It works the way Muse's own browser works:

  1. OBSERVE — snapshot the current page: URL, title, and a NUMBERED
     list of the visible interactive elements (links, buttons, inputs)
     with their role + visible text, e.g.
         [1] link "GitHub: Let's build from here"
         [2] button "Like this video"
         [3] textbox "Search" (search box)
  2. THINK — send the user's command + the snapshot + what has been
     done so far to Groq (Llama 3.3 70B) and ask for the NEXT single
     action as JSON: click element 3, type "arijit singh" into
     element 5, press key "k", scroll, wait, or DONE with a summary.
  3. ACT — execute that one action in Playwright (click by snapshot
     index, type into that element, press the key), then re-observe.
  4. Repeat up to 8 steps until the LLM says DONE, the goal is
     visibly achieved, or a step keeps failing.

That is what makes "click on first website", "click second video",
"play first video", "pause", "like" and "fill the search box" all
work without a special case for each: the LLM sees what is actually
on screen and picks the right element, whatever the site is.

The old fixed parser (brain.py) stays ONLY as a fast offline
fallback when Groq is unavailable — main.py falls back to it.

Safety (enforced in the prompt AND in the executor):
- Only click/type/scroll/navigate in the assistant's own CDP browser.
- NEVER type into or click a password / OTP / card / payment field,
  and never log in, check out, or buy anything. The snapshot marks
  sensitive fields, and the executor refuses them even if the LLM
  asks for one.
"""

import json
import os
import re
import urllib.parse

from brain import SessionContext, _clean_json

MODEL_PRIMARY = "llama-3.3-70b-versatile"
MODEL_FALLBACK = "llama-3.1-8b-instant"
MAX_STEPS = 8

SENSITIVE = re.compile(
    r"pass(word)?|otp|pin|cvv|cvc|card(\s*(number|no|details?))?|"
    r"payment|bank|upi|secret|token|security\s*code|expir(y|ation)",
    re.IGNORECASE,
)

SAFE_KEYS = {
    "enter", "tab", "escape", "esc", "space", "backspace", "delete",
    "arrowdown", "arrowup", "arrowleft", "arrowright",
    "pagedown", "pageup", "home", "end",
    "k", "f", "j", "l", "m", "n", "p", "shift+n", "shift+p",
}
_KEY_ALIASES = {"esc": "Escape", "return": "Enter",
                "down": "ArrowDown", "up": "ArrowUp",
                "left": "ArrowLeft", "right": "ArrowRight"}

# One JS collector, used both for the snapshot and for acting by
# index — so the element the LLM picks is the element that gets
# clicked. It tags each visible element with data-voice-bar-idx so
# Playwright can find it again by that index.
COLLECT_JS = """() => {
  const els = [];
  const seen = new Set();
  const nodes = document.querySelectorAll(
    'a, button, input, textarea, select, [role="button"], [role="link"], [role="textbox"], video');
  for (const el of nodes) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const tag = el.tagName.toLowerCase();
    let role = el.getAttribute('role') || '';
    if (!role) {
      role = tag === 'a' ? 'link'
        : tag === 'button' ? 'button'
        : tag === 'input' ? (el.type === 'submit' || el.type === 'button' ? 'button' : 'textbox')
        : tag === 'textarea' ? 'textbox'
        : tag === 'select' ? 'combobox'
        : tag === 'video' ? 'video' : tag;
    }
    let text = (el.innerText || el.value || el.getAttribute('aria-label')
      || el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ');
    if (!text && (el.placeholder || el.name)) {
      text = (el.placeholder || el.name).trim();
    }
    if (!text) continue;
    const key = tag + '|' + text.slice(0, 60);
    if (seen.has(key)) continue;
    seen.add(key);
    const field = (el.getAttribute('aria-label') || '') + ' ' + (el.placeholder || '')
      + ' ' + (el.name || '') + ' ' + (el.id || '') + ' ' + text;
    const sensitive = /pass(word)?|otp|pin|cvv|cvc|card|payment|bank|upi|secret|token/i.test(field)
      || el.type === 'password';
    const idx = els.length + 1;
    el.setAttribute('data-voice-bar-idx', String(idx));
    els.push({index: idx, role, text: text.slice(0, 80),
              tag, href: el.getAttribute('href') || '',
              sensitive: !!sensitive,
              is_search: /search/i.test(field)});
    if (els.length >= 40) break;
  }
  const v = document.querySelector('video');
  return {url: location.href, title: document.title,
          elements: els,
          video: v ? {paused: v.paused, muted: v.muted,
                      currentTime: v.currentTime, duration: v.duration,
                      fullscreen: !!document.fullscreenElement} : null};
}"""

AGENT_SYSTEM_PROMPT = """You are the browser agent for a Windows desktop voice assistant.
The user speaks one command. You drive the browser step by step.

You will get, each step:
- the user's command
- a snapshot of the current page: URL, title, and a numbered list of
  visible interactive elements with role + visible text
- what you have already done in this command, and any errors

Reply with ONLY one JSON object, no other text. One of:
{"action": "click", "index": 3}
{"action": "type", "index": 5, "text": "arijit singh"}
{"action": "type", "text": "hello"}  (type into the focused field)
{"action": "press", "key": "Enter"}  (also k, f, j, l, m, Tab, Escape, arrows, PageDown, Shift+N)
{"action": "scroll", "direction": "down"}
{"action": "wait", "seconds": 2}
{"action": "goto", "url": "https://www.youtube.com"}
{"action": "done", "summary": "Playing Arijit Singh on YouTube"}
{"action": "cannot", "reason": "I can't see a search box on this page"}

Rules:
- Pick elements ONLY from the numbered snapshot, by index. Never invent an index.
- "click on first website" / "open first website" = click the FIRST link in the results list.
- "click second video" = click the 2nd video link. "play first video" = click the 1st video link — do NOT search again when results are already on screen.
- "pause" = press key "k" on a video page, or click the pause button if the snapshot shows one. "fullscreen" = press "f". "like" = click the Like button. "skip ad" = click the Skip Ad button if it is in the snapshot; if not, reply done with "no skippable ad right now".
- To search: type into the search box element, then press Enter — that is two steps, that is fine.
- Say DONE as soon as the goal is visibly achieved (URL changed to the site/video, video paused state changed, text is in the box). Do not keep clicking.
- If a step failed, try a different element or way — do not repeat the exact same failing action.
- NEVER click or type into a password, OTP, PIN, card, payment, bank or UPI field — those are marked sensitive in the snapshot. If the user's goal needs one, reply cannot and say the user must fill it themselves.
- Never log in, check out, pay, or send a message as the user. Never open a URL that is not http(s).
- If the page has no element that can do what was asked, reply cannot and say what is missing.
- The user may ask for the time or date: the snapshot tells you the current time — reply done with it, no browser action needed.
"""


def snapshot_page(page):
    """OBSERVE: URL, title, numbered visible elements, video state.

    Returns a dict: {url, title, elements, video, error}.
    Elements are numbered [1..N] with role, text, tag, href,
    sensitive flag and is_search flag.
    """
    try:
        snap = page.evaluate(COLLECT_JS)
    except Exception as exc:
        return {"url": getattr(page, "url", "") or "",
                "title": "", "elements": [], "video": None,
                "error": str(exc)}
    snap["error"] = None
    return snap


def format_snapshot(snap):
    """The snapshot as text for the LLM."""
    lines = [f"URL: {snap.get('url') or '(no page yet)'}",
             f"Title: {snap.get('title') or '(none)'}"]
    import datetime
    lines.append("Now: " + datetime.datetime.now().strftime("%I:%M %p, %A %d %B %Y"))
    video = snap.get("video")
    if video:
        lines.append(
            f"Video on page: {'paused' if video['paused'] else 'playing'}, "
            f"{video['currentTime']:.0f}s / {video['duration'] or 0:.0f}s, "
            f"muted={video['muted']}, fullscreen={video['fullscreen']}")
    else:
        lines.append("Video on page: none")
    elements = snap.get("elements") or []
    if not elements:
        lines.append("Visible interactive elements: none")
    else:
        lines.append("Visible interactive elements:")
        for el in elements:
            flag = ""
            if el.get("sensitive"):
                flag = " [SENSITIVE — do not use]"
            elif el.get("is_search"):
                flag = " [search box]"
            lines.append(f"[{el['index']}] {el['role']} \"{el['text']}\"{flag}")
    return "\n".join(lines)


def _parse_agent_action(raw):
    """Parse the LLM's one JSON action. Returns a validated dict or None."""
    try:
        action = _clean_json(raw)
    except Exception:
        return None
    if not isinstance(action, dict):
        return None
    name = action.get("action")
    if name == "click":
        try:
            index = int(action.get("index", 0))
        except (TypeError, ValueError):
            return None
        return {"action": "click", "index": index} if index >= 1 else None
    if name == "type":
        text = str(action.get("text", "")).strip()
        if not text:
            return None
        try:
            index = int(action.get("index", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        return {"action": "type", "index": index, "text": text} if index >= 1 else {"action": "type", "text": text}
    if name == "press":
        key = str(action.get("key", "")).strip()
        return {"action": "press", "key": key} if key.lower() in SAFE_KEYS else None
    if name == "scroll":
        direction = str(action.get("direction", "down")).strip().lower()
        return {"action": "scroll", "direction": direction if direction in ("up", "down") else "down"}
    if name == "wait":
        try:
            seconds = int(action.get("seconds", 2))
        except (TypeError, ValueError):
            seconds = 2
        return {"action": "wait", "seconds": min(max(seconds, 1), 10)}
    if name == "goto":
        url = str(action.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            return None
        return {"action": "goto", "url": url}
    if name == "done":
        return {"action": "done", "summary": str(action.get("summary", "")).strip() or "Done"}
    if name == "cannot":
        return {"action": "cannot", "reason": str(action.get("reason", "")).strip() or "I can't do that on this page"}
    return None


def agent_step(command, snap, history, client, model):
    """THINK: ask Groq for the next single action. Returns an action dict or None."""
    prompt = (
        f"User command: {command}\n\n"
        f"Current page snapshot:\n{format_snapshot(snap)}\n\n"
        "Steps done so far in this command:\n"
        + ("\n".join(history) if history else "(none yet)")
        + "\n\nReply with ONLY one JSON action object."
    )
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": AGENT_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=200,
        )
        raw = resp.choices[0].message.content or ""
        return _parse_agent_action(raw)
    except Exception:
        return None


def _element_by_index(page, index):
    """The Playwright locator for snapshot element `index`."""
    return page.locator(f'[data-voice-bar-idx="{int(index)}"]').first


def execute_agent_action(page, action, snap):
    """ACT: run one agent action. Returns (ok, detail) — detail is a
    human-readable result, or an error to feed back to the LLM."""
    name = action.get("action")
    before_url = page.url or ""

    if name == "click":
        index = action["index"]
        el_meta = next((e for e in snap.get("elements", [])
                        if e["index"] == index), None)
        if el_meta is None:
            return False, f"there is no element {index} in the snapshot"
        if el_meta.get("sensitive"):
            return False, ("element %d is a sensitive field (password/payment/OTP) — "
                           "refused" % index)
        el = _element_by_index(page, index)
        try:
            el.scroll_into_view_if_needed(timeout=5000)
            el.wait_for(state="visible", timeout=5000)
            el.click(timeout=5000)
        except Exception as exc:
            try:
                el.evaluate("el => el.click()")
            except Exception as exc2:
                return False, f"could not click element {index}: {exc2 or exc}"
        try:
            page.wait_for_timeout(1000)
        except Exception:
            pass
        changed = page.url != before_url
        return True, (f"clicked [{index}] \"{el_meta['text']}\""
                      + (f" — now on {page.url}" if changed else ""))

    if name == "type":
        text = action["text"]
        index = action.get("index") or 0
        if index:
            el_meta = next((e for e in snap.get("elements", [])
                            if e["index"] == index), None)
            if el_meta is None:
                return False, f"there is no element {index} in the snapshot"
            if el_meta.get("sensitive"):
                return False, ("element %d is a sensitive field — refused" % index)
            el = _element_by_index(page, index)
            try:
                el.click(timeout=3000)
                el.fill("", timeout=2000)
                page.keyboard.press("Control+A")
                page.keyboard.type(text, delay=15)
                page.wait_for_timeout(300)
                got = el.input_value(timeout=1000)
                if text not in got:
                    el.fill(text, timeout=3000)
                    got = el.input_value(timeout=1000)
                if text not in got:
                    return False, f"typed but the box shows {got!r}"
                return True, f"typed \"{text}\" into [{index}] \"{el_meta['text']}\""
            except Exception as exc:
                return False, f"could not type into element {index}: {exc}"
        try:
            page.keyboard.type(text, delay=15)
            return True, f"typed \"{text}\""
        except Exception as exc:
            return False, f"could not type: {exc}"

    if name == "press":
        key = _KEY_ALIASES.get(action["key"].lower(), action["key"])
        try:
            page.keyboard.press(key, delay=50)
            return True, f"pressed {key}"
        except Exception as exc:
            return False, f"could not press {key}: {exc}"

    if name == "scroll":
        amount = 600 if action.get("direction", "down") == "down" else -600
        try:
            page.mouse.wheel(0, amount)
            return True, f"scrolled {action.get('direction', 'down')}"
        except Exception as exc:
            return False, f"could not scroll: {exc}"

    if name == "wait":
        try:
            page.wait_for_timeout(int(action.get("seconds", 2)) * 1000)
            return True, f"waited {action.get('seconds', 2)}s"
        except Exception as exc:
            return False, f"could not wait: {exc}"

    if name == "goto":
        url = action["url"]
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return True, f"opened {url}"
        except Exception as exc:
            return False, f"could not open {url}: {exc}"

    return False, f"unknown agent action {name!r}"


def _update_context_from_url(ctx, url):
    """Advance the session context from the real final URL."""
    if not url:
        return ctx
    low = url.lower()
    ctx.last_url = url
    if "youtube.com/watch" in low or "youtu.be/" in low:
        ctx.last_site = "youtube"
        ctx.on_video = True
        ctx.on_search_results = None
    elif "youtube.com/results" in low or "youtube.com" in low:
        ctx.last_site = "youtube"
        ctx.on_search_results = "youtube"
        ctx.on_video = False
    elif "google.com/search" in low:
        ctx.last_site = "google"
        ctx.on_search_results = "google"
        ctx.on_video = False
    elif "google.com" in low:
        ctx.last_site = "google"
        ctx.on_video = False
    return ctx


def run_command_agent(command, context=None, page=None, client=None,
                      max_steps=MAX_STEPS, model=None):
    """Run one command through the agent loop.

    Returns (result_text, used_llm, steps) where steps is a list of
    {"step", "action", "ok", "detail"} for reporting. If Groq is
    unavailable (no key / no client / API error), returns
    (None, False, steps) — the caller falls back to the old
    parse + execute path. Never raises.
    """
    ctx = context if context is not None else SessionContext()
    steps = []
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key and client is None:
        return None, False, steps
    if client is None:
        try:
            from groq import Groq
            client = Groq(api_key=key)
        except Exception:
            return None, False, steps
    model = model or os.environ.get("GROQ_MODEL", MODEL_PRIMARY)

    # Get (or launch) the browser page. A blank page is fine — the
    # agent's first step can be a goto.
    try:
        from actions import _current_page, _get_page
        if page is None:
            page = _current_page() or _get_page()
    except Exception as exc:
        return None, False, [{"step": 0, "action": None, "ok": False,
                              "detail": f"could not open the browser: {exc}"}]
    if page is None:
        return None, False, steps

    history = []
    for step_no in range(1, max_steps + 1):
        snap = snapshot_page(page)
        action = agent_step(command, snap, history, client, model)
        if action is None:
            # LLM call failed or returned garbage — try the fallback
            # model once, then give up so the caller falls back.
            if model != MODEL_FALLBACK:
                action = agent_step(command, snap, history, client, MODEL_FALLBACK)
            if action is None:
                return None, False, steps
        if action["action"] == "done":
            summary = action["summary"]
            steps.append({"step": step_no, "action": action, "ok": True,
                          "detail": summary})
            _update_context_from_url(ctx, page.url or "")
            return summary, True, steps
        if action["action"] == "cannot":
            reason = action["reason"]
            steps.append({"step": step_no, "action": action, "ok": False,
                          "detail": reason})
            _update_context_from_url(ctx, page.url or "")
            return reason, True, steps
        ok, detail = execute_agent_action(page, action, snap)
        steps.append({"step": step_no, "action": action, "ok": ok, "detail": detail})
        history.append(f"Step {step_no}: {action} -> {'OK: ' if ok else 'FAILED: '}{detail}")
        if not ok:
            # Feed the failure back: the next THINK gets it in history
            # and can try another way instead of repeating it.
            continue
    _update_context_from_url(ctx, page.url or "")
    return ("Tried 8 steps and didn't finish — the page may need a click "
            "from you. Last step: " + (steps[-1]["detail"] if steps else "none")), True, steps
