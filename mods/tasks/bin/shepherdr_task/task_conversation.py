"""A task's own conversation in the store (core rebuild layer 10, 10d part 3; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d, part 3"): the `task` request its space's Assistant opened, under its natural key `task:<task>`, with its
brief by reference (pinned by its rev). Every other conversation of a task hangs under it (kinds.json's `task`), so
once it is recorded, what names it (a heads-up's `re`, a hold, resume or amend) is the contract's to check instead of
refused as unknown-conversation. Behind `settlement` (off: nothing here runs).

- record(ref, t, space, brief): at its start (start_gate.begin), before its agent is launched with the brief -> its
  record, or None (switched off). Recorded already (a start again after a refused launch): the first record stands.
- typed(ref, terminal): its agent was launched with the brief as its first message: one try kept on its mark.
- ensure(ref, t, space): recorded first by what names it, for a task started before the switch (its brief then is
  gone: pinned by its prompt instead) -> its record, or None (switched off).

A store that can't be written never stops a start: start_gate catches it, and ensure records it at its first need."""

import hashlib

from . import outbox, settlement
from .protocol_gen import Kind

TITLE = 300   # kinds.json's limits: title_chars


def id_of(ref):
    return f"task:{ref}"


def worker_of(ref):
    return f"worker:{ref}"


def _message(ref, t, space, text):
    title = " ".join(str(t.get("title") or ref).split())[:TITLE] or ref
    return {"id": id_of(ref), "kind": Kind.TASK.value, "to": [worker_of(ref)], "sender": f"assistant:{space}",
            "payload": {"title": title, "brief": {"id": f"brief:{ref}",
                                                  "rev": hashlib.sha256(str(text).encode()).hexdigest()[:16],
                                                  "title": f"{title[:TITLE - 7]}: brief"}},
            "made": outbox.iso(int(t.get("started") or 0) or outbox.now())}


def record(ref, t, space, brief, storage=None):
    """Task t's brief as its conversation, before its agent gets it -> its record, or None (switched off)."""
    if not settlement.on():
        return None
    had = outbox.state(id_of(ref), storage)
    if had is not None:
        return had
    try:
        return outbox.deliver(**_message(ref, t, space or "none", brief), storage=storage)
    except outbox.Refused as e:
        if e.reason != outbox.Refusal.SAME_ID_OTHER_PRINT:
            raise
        return outbox.state(id_of(ref), storage)   # recorded meanwhile with its first words: that record stands


def typed(ref, terminal, storage=None):
    """Its agent was launched with the brief as its first message: one try kept (Not yet confirmed until evidence)."""
    if outbox.state(id_of(ref), storage) is None:
        return None
    return outbox.typed(id_of(ref), worker_of(ref), to=terminal, storage=storage)


def ensure(ref, t, space, storage=None):
    """Its conversation recorded before something names it -> its record, or None (switched off). A task started
    before the switch: its brief as typed then is gone, so it is pinned by what the task holds (its prompt)."""
    if not settlement.on():
        return None
    return outbox.state(id_of(ref), storage) or record(ref, t, space, (t.get("prompt") or "").strip() or t.get("title") or ref,
                                                       storage=storage)
