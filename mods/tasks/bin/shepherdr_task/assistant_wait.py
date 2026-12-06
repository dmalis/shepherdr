"""dmalis/shepherdr#799: a wait that is its Assistant's, worded as the Assistant's in `show` and `list`.

A task waits on its space's Assistant first (wait_record.py): it is the person's only once handed up, or with no
Assistant running in its space (web/shared/attention.ts says the same). Until then `show` and `list` say "With
Shepherdr" and "the Assistant is on it", never "Needs you" or "needs the person". #883: past its deadline (Late after)
it is still the Assistant's, only late, a stall: "With Shepherdr · late" and "the Assistant is on it, late". Who owns a
wait and when it is handed up stay as they are: this only words it. Nothing it can't read is hidden: no record yet, or
no Assistant found here, keeps today's words.
"""
from . import wait_record
from .base import now

WORD = "With Shepherdr"  # the app's word for this tier (web/shared/needs-words.ts TIER_WORDS.shepherdr)
LATE = "late"  # #883: past its Late after, still the Assistant's (web/shared/needs-words.ts lateWords)


def _running(space):
    """The Assistant that owns space's waits runs here: the one its news goes to (launch.told_in: Everything's for this
    machine's own ~ space, Feedback 0cae0bc0ae), as the news pass tells it."""
    from .home import assistant_in
    from .launch import told_in
    try:
        return bool(assistant_in(told_in(space)))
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


def owns(t, v, on):
    """True while this view's wait is its Assistant's: an inferred wait with an open record, not handed up, with its
    space's Assistant running here. Its deadline passing never ends that (#883): it is late() then."""
    if not wait_record.inferred(v):
        return False
    w = wait_record.open_wait(t)
    if not w:
        return False
    up = w.get("up")
    if isinstance(up, dict) and up and not up.get("settled"):
        return False
    return bool(t.get("space")) and on(t["space"])


def late(t, at=None):
    """#883: its open wait is past its deadline, not taken back and not a statement (whose deadline means nothing).
    No open wait, or one with no deadline, is never late."""
    w = wait_record.open_wait(t) or {}
    u = wait_record.open_until(w)
    if u:
        # dmalis/shepherdr#1121: a wait on a condition Shepherdr re-checks is late by that condition's own deadline,
        # answered or not: still not holding by then, its Assistant hears what the check found (news.late_wait)
        return (now() if at is None else at) >= (u.get("deadline") or 0)
    settled = isinstance(w.get("up"), dict) and w["up"].get("settled")
    return bool(w.get("deadline")) and not settled and not w.get("statement") and (now() if at is None else at) >= w["deadline"]


def word(t, v, on):
    """The view worded as the Assistant's when its wait is (status_text, and `owner` for --json, `late` past its
    deadline); else as it was."""
    if owns(t, v, on):
        v["owner"] = "assistant"
        v["status_text"] = WORD
        if late(t):
            v["late"] = True
            v["status_text"] = f"{WORD} · {LATE}"
    return v


def why_line(v):
    """show's line for a waiting task's why."""
    late = f", {LATE}" if v.get("late") else ""
    return f"the Assistant is on it{late}: {v['why']}" if v.get("owner") == "assistant" else f"needs the person: {v['why']}"
