"""dmalis/shepherdr#799: a wait that is its Assistant's, worded as the Assistant's in `show` and `list`.

A task waits on its space's Assistant first (wait_record.py): it is the person's only once handed up, past its deadline,
or with no Assistant running in its space (web/shared/attention.ts says the same). Until then `show` and `list` say
"With Shepherdr" and "the Assistant is on it", never "Needs you" or "needs the person". Who owns a wait and when it is
handed up stay as they are: this only words it. Nothing it can't read is hidden: no record yet, or no Assistant found
here, keeps today's words.
"""
from . import wait_record
from .base import now

WORD = "With Shepherdr"  # the app's word for this tier (web/shared/needs-words.ts TIER_WORDS.shepherdr)


def _running(space):
    from .home import assistant_in
    try:
        return bool(assistant_in(space))
    except Exception:
        return False


def assistants(running=_running):
    """running(space) once per space for one command (an hc read each)."""
    seen = {}

    def on(space):
        if space not in seen:
            seen[space] = running(space)
        return seen[space]
    return on


def owns(t, v, on, at=None):
    """True while this view's wait is its Assistant's: an inferred wait with an open record, not handed up, before its
    deadline (a statement's deadline hands nothing up), with its space's Assistant running here."""
    if not wait_record.inferred(v):
        return False
    w = wait_record.open_wait(t)
    if not w:
        return False
    up = w.get("up")
    if isinstance(up, dict) and up and not up.get("settled"):
        return False
    timed = not (isinstance(up, dict) and up.get("settled")) and not w.get("statement")
    if timed and (now() if at is None else at) >= (w.get("deadline") or 0):
        return False
    return bool(t.get("space")) and on(t["space"])


def word(t, v, on):
    """The view worded as the Assistant's when its wait is (status_text, and `owner` for --json); else as it was."""
    if owns(t, v, on):
        v["status_text"] = WORD
        v["owner"] = "assistant"
    return v


def why_line(v):
    """show's line for a waiting task's why."""
    return f"the Assistant is on it: {v['why']}" if v.get("owner") == "assistant" else f"needs the person: {v['why']}"
