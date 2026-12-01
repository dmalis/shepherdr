"""Where a held message with a mark is now (dmalis/shepherdr#535): an artifact page's answer or a Mark up note that
shepherdr-artifact held for its agent (on a question, or stopped) carries a mark, and the page that sent it asks after it
until it went, so it never says Sent for one that is only held, nor stays held for one that was dropped.

held: still in the held list, or taken out for an agent that is starting with it (going). sent: it went to its agent
(held_pass sent it, or the agent that restarted its task started with it in its first message, take_kept). lost:
neither, so it was dropped (kept too long, or its agent ended) or was never held here: the page says Not sent, with
Retry. A sent mark is kept a while (KEEP_MS), long past any page's asking."""

import fcntl
import json
import os

from .base import now, STORE

SENT = os.path.join(STORE, ".held-sent.json")  # {mark: when it went}
GOING = os.path.join(STORE, ".held-going.json")  # {mark: when it was taken for an agent that is starting}
KEEP_MS = 3 * 86400000
GOING_MS = 15 * 60000  # an agent's start takes far less: one left past this was never started (a crash)


def _read(path):
    try:
        with open(path) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _marks(items):
    return [x["mark"] for x in items if isinstance(x, dict) and isinstance(x.get("mark"), str) and x["mark"]]


def _change(path, keep_ms, add=(), drop=()):
    """Adds marks `add` (now) to the file at path and drops `drop`, under its lock; written whole."""
    if not add and not drop:
        return
    os.makedirs(STORE, exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t = now()
        got = {m: at for m, at in _read(path).items() if isinstance(at, (int, float)) and t - at < keep_ms and m not in drop}
        got.update({m: t for m in add})
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(got, f)
        os.replace(tmp, path)


def going(items):
    """The held messages `items` were taken out for an agent that is starting with them (take_kept): still held until
    it started (delivered) or they were put back (not_going)."""
    _change(GOING, GOING_MS, add=_marks(items))


def not_going(items):
    """The agent `items` were taken for didn't start: they're back in the held list (news.put_back)."""
    _change(GOING, GOING_MS, drop=_marks(items))


def delivered(items):
    """Marks the held messages `items` (those with a mark) as gone to their agent."""
    marks = _marks(items)
    if not marks:
        return
    _change(SENT, KEEP_MS, add=marks)
    if os.path.exists(GOING):
        _change(GOING, GOING_MS, drop=marks)


def drop_sent(held):
    """dmalis/shepherdr#756: held_pass, first: a held message whose mark is already recorded as sent went to its agent,
    and only the held list's save after that failed. It goes from the held list, so it is never sent twice."""
    sent = _read(SENT)
    if not sent:
        return
    for addr, items in list(held.items()):
        if not isinstance(items, list):
            continue
        keep = [x for x in items if not (isinstance(x, dict) and x.get("mark") in sent)]
        if len(keep) == len(items):
            continue
        if keep:
            held[addr] = keep
        else:
            held.pop(addr)


def state(marks):
    """{mark: "held" | "sent" | "lost"}. Read without a lock (each file is replaced whole): the held list and the ones
    going first, since held_pass writes a mark as sent before the held list it took it from is saved, take_kept writes
    it as going before, and an agent's start writes it as sent before it is dropped from going, so no moment misses it."""
    from .news import HELD
    held = set()
    for items in _read(HELD).values():
        for x in items if isinstance(items, list) else []:
            if isinstance(x, dict) and x.get("mark"):
                held.add(x["mark"])
    t = now()
    held |= {m for m, at in _read(GOING).items() if isinstance(at, (int, float)) and t - at < GOING_MS}
    sent = _read(SENT)
    return {m: "held" if m in held else "sent" if m in sent else "lost" for m in marks}
