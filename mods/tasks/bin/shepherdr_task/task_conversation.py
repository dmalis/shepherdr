"""A task's own conversation in the store (core rebuild layer 10, 10d part 3; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d, part 3"): the `task` request its space's Assistant opened, under its natural key `task:<task>`, with its
brief by reference (pinned by its rev). Every other conversation of a task hangs under it (kinds.json's `task`), so
once it is recorded, what names it (a heads-up's `re`, a hold, resume or amend) is the contract's to check instead of
refused as unknown-conversation. Behind `settlement` (off: nothing here runs).

- record(ref, t, space, brief): at its start (start_gate.begin), before its agent is launched with the brief -> its
  record, or None (switched off). Recorded already with the same sender and brief, or tried already: that record
  stands. Never tried and started again with another brief or from another space (a start the gate refused, then
  started elsewhere): that launch's own record, `task:<task>.2` (.3, …), the first superseded (the same Assistant) or
  withdrawn by its own (another space's), 10d part 5.
- current(ref): the id of its newest record, which what names the task's conversation names.
- typed(ref, terminal, space, brief): its agent was launched with the brief as its first message: one try kept on the
  mark of the record of that launch (its sender and brief), only while the switch is on.
- ensure(ref, t, space): recorded first by what names it, for a task started before the switch (its brief then is
  gone: pinned by its prompt instead) -> its record, or None (switched off).

A store that can't be written never stops a start: start_gate catches it, and ensure records it at its first need."""

import hashlib

from . import outbox, settlement
from .protocol_gen import Kind, Mark

TITLE = 300   # kinds.json's limits: title_chars


def id_of(ref):
    return f"task:{ref}"


def worker_of(ref):
    return f"worker:{ref}"


def _rev(text):
    return hashlib.sha256(str(text).encode()).hexdigest()[:16]


def _records(ref, storage=None):
    """Its records, oldest first: task:<ref>, then .2, .3 for each start that replaced one never tried."""
    out, mid = [], id_of(ref)
    while (rec := outbox.state(mid, storage)) is not None:
        out.append(rec)
        mid = f"{id_of(ref)}.{len(out) + 1}"
    return out


def current(ref, storage=None):
    """The id of its newest record (its first when none is recorded yet)."""
    had = _records(ref, storage)
    return had[-1]["id"] if had else id_of(ref)


def _tried(rec):
    """Its brief may have reached its worker: a mark past pending, or a try kept on it."""
    return any(m["state"] != Mark.PENDING.value or (m.get("evidence") or {}).get("tries") for m in rec["marks"].values())


def _message(ref, t, space, text):
    title = " ".join(str(t.get("title") or ref).split())[:TITLE] or ref
    return {"id": id_of(ref), "kind": Kind.TASK.value, "to": [worker_of(ref)], "sender": f"assistant:{space}",
            "payload": {"title": title, "brief": {"id": f"brief:{ref}",
                                                  "rev": _rev(text),
                                                  "title": f"{title[:TITLE - 7]}: brief"}},
            "made": outbox.iso(int(t.get("started") or 0) or outbox.now())}


def record(ref, t, space, brief, storage=None):
    """Task t's brief as its conversation, before its agent gets it -> its record, or None (switched off)."""
    if not settlement.on():
        return None
    had = _records(ref, storage)
    msg = _message(ref, t, space or "none", brief)
    last = had[-1] if had else None
    if last is not None:
        env = last["envelope"]
        if (env["from"] == msg["sender"] and env["payload"]["brief"]["rev"] == msg["payload"]["brief"]["rev"]) \
                or _tried(last):
            return last   # this start's own, or one that may have reached its worker: it stands
        # part 3's review: never tried (the gate refused its launch), now started with another brief or elsewhere: the
        # record is this launch's. The same Assistant supersedes its own; another space's withdraws the first by its
        # own sender (nothing of it reached anyone), as the contract lets only a request's sender take it back.
        msg["id"] = f"{id_of(ref)}.{len(had) + 1}"
        if env["from"] == msg["sender"]:
            msg["supersedes"] = last["id"]
        else:
            outbox.settle(last["id"], outbox.How.WITHDRAWN, "Started again from another space", by=env["from"],
                          storage=storage)
    try:
        return outbox.deliver(**msg, storage=storage)
    except outbox.Refused as e:
        if e.reason != outbox.Refusal.SAME_ID_OTHER_PRINT:
            raise
        return outbox.state(msg["id"], storage)   # recorded meanwhile with its first words: that record stands


def typed(ref, terminal, space=None, brief=None, storage=None):
    """Its agent was launched with the brief as its first message: one try kept (Not yet confirmed until evidence), on
    the record of that launch: its newest, while its sender is this space's Assistant and its brief this brief (part
    3's review: a record from another launch is never marked by this one). Switched off, or none of this launch:
    None, nothing kept."""
    if not settlement.on():
        return None
    had = _records(ref, storage)
    if not had:
        return None
    env = had[-1]["envelope"]
    if space is not None and env["from"] != f"assistant:{space or 'none'}":
        return None
    if brief is not None and env["payload"]["brief"]["rev"] != _rev(brief):
        return None
    # (task "Delivered once the agent acts": with the words its worker's log shows it by, its first message there,
    # so receipts.py confirms it once the worker took it up)
    from .receipts import words_of
    return outbox.typed(had[-1]["id"], worker_of(ref), to=terminal, logged_as=words_of(brief) if brief else None,
                        storage=storage)


def ensure(ref, t, space, storage=None):
    """Its conversation recorded before something names it -> its record, or None (switched off). A task started
    before the switch: its brief as typed then is gone, so it is pinned by what the task holds (its prompt)."""
    if not settlement.on():
        return None
    had = _records(ref, storage)
    return had[-1] if had else record(ref, t, space, (t.get("prompt") or "").strip() or t.get("title") or ref,
                                      storage=storage)
