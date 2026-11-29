"""Where a held message with a mark is now (dmalis/shepherdr#535): an artifact page's answer or a Mark up note that
herdr-artifact held for its agent (on a question, or stopped) carries a mark, and the page that sent it asks after it
until it went, so it never says Sent for one that is only held, nor stays held for one that was dropped.

held: still in the held list. sent: it went to its agent (held_pass sent it, or the agent that restarted its task got
it in its first message, take_kept). lost: neither, so it was dropped (kept too long, or its agent ended) or was never
held here: the page says Not sent, with Retry. A sent mark is kept a while (KEEP_MS), long past any page's asking."""

import fcntl
import json
import os

from .base import now, STORE

SENT = os.path.join(STORE, ".held-sent.json")  # {mark: when it went}
KEEP_MS = 3 * 86400000


def _read(path):
    try:
        with open(path) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def delivered(items):
    """Marks the held messages `items` (those with a mark) as gone to their agent."""
    marks = [x["mark"] for x in items if isinstance(x, dict) and isinstance(x.get("mark"), str) and x["mark"]]
    if not marks:
        return
    os.makedirs(STORE, exist_ok=True)
    with open(SENT + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t = now()
        sent = {m: at for m, at in _read(SENT).items() if isinstance(at, (int, float)) and t - at < KEEP_MS}
        sent.update({m: t for m in marks})
        tmp = f"{SENT}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(sent, f)
        os.replace(tmp, SENT)


def state(marks):
    """{mark: "held" | "sent" | "lost"}. Read without a lock (both files are replaced whole): the held list first,
    since held_pass writes a mark as sent before the held list it took it from is saved, so no moment misses it."""
    from .news import HELD
    held = set()
    for items in _read(HELD).values():
        for x in items if isinstance(items, list) else []:
            if isinstance(x, dict) and x.get("mark"):
                held.add(x["mark"])
    sent = _read(SENT)
    return {m: "held" if m in held else "sent" if m in sent else "lost" for m in marks}
