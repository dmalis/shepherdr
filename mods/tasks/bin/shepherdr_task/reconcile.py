"""Keyed reconciliation of the stored questions (core rebuild layer 10, part 10d; docs/specs/layers/10-authority-fan-
out-and-wakeups.md, "Part 10d"; communication.md, "Wake, then drain from a cursor" and "The safety sweep").

A task's open question in the conversation store is kept true to the task, by the task's key:
- **Carried with a move:** a task that moved to another space takes its open question with it, re-addressed to that
  space's Assistant, the old one superseded (the contract keeps both: never answered twice). Without it the new
  Assistant was refused by the contract and the old one could still settle it (10c's follow-up).
- **Cleared when its wait is over for good:** a question whose wait the task's record shows answered or settled
  (Shepherdr cleared it, overrides.settle_stale, or an answer from before the switch) is closed as moved on, by its own
  asker's record. A wait that only moved on may come back under the same id, so its question stays open.

- task(ref, t): reconcile one task's questions now (the event: a move, an answer) -> {carried, cleared}.
- current(ref, t, wait): the open question for that wait, carried first when it must be -> its id (settlement.answer).
- sweep(tasks): every task's questions, as the safety net -> {carried, cleared}; each is a repair a missed event left,
  counted in REPAIRS (repairs()), per module: a count above zero is a missed wake to find, never how a change is noticed.
- sweep_pass(report): the scheduler's round asks it, behind `settlement` (off: nothing).

Every write is outbox.deliver or outbox.settle: this module owns no record of its own except the repair counts."""

import json
import os

from . import durable, outbox, settlement, wait_record
from .base import STORE, now
from .protocol_gen import ConversationState, Kind

REPAIRS = os.path.join(STORE, ".repairs.json")
MODULE = "questions"
NONE = {"carried": 0, "cleared": 0}
SWEEP_MS = 5 * 60_000   # the safety sweep's round, jittered (communication.md, "The safety sweep")
SWEPT = "_swept"        # when it last ran, in the repair file


def _base(ref, wait):
    from .ask_outbox import message_id
    return message_id(ref, wait)


def _wait_of(ref, cid):
    """The wait id a stored question of task ref is for: its natural key, a carried one's before its '@'."""
    return cid[len(f"question:{ref}:"):].split("@", 1)[0]


def _questions(ref, storage):
    """The task's open questions, {conversation id: its opening message}."""
    got = outbox.messages_of(f"task:{ref}", limit=10_000, storage=storage)["conversations"]
    return {c["id"]: c["messages"][0] for c in got if c["kind"] == Kind.QUESTION.value
            and c["state"] == ConversationState.OPEN and c["id"].startswith(f"question:{ref}:")}


def _open_waits(t):
    """The wait ids task t still holds open (a reply wait or a typed ask, not answered yet)."""
    out = set()
    for w in (wait_record.open_wait(t), wait_record.open_ask(t)):
        if w and w.get("kind", wait_record.REPLY) == wait_record.REPLY and not wait_record.answered(w):
            out.add(w["id"])
    return out


def _carry(ref, cid, m, space, storage):
    """Question cid (opening message m) re-addressed to space's Assistant, superseding it -> the new id."""
    base = _base(ref, _wait_of(ref, cid))
    new, n = f"{base}@{space}", 2
    while outbox.state(new, storage) is not None:
        new, n = f"{base}@{space}.{n}", n + 1
    outbox.deliver(new, Kind.QUESTION.value, [f"assistant:{space}"], m.get("body") or "", m.get("re"),
                   sender=m["from"], payload=m.get("payload"), made=m.get("made"), supersedes=cid, storage=storage)
    return new


def _final(t, wid):
    """Whether task t's record says wait wid is over for good: answered or settled (wait_record.settle_answered, as
    overrides.settle_stale leaves it). A wait that only moved on, or that the record no longer shows, may come back under
    the same id (wait_record's reopen), so it is never final here."""
    a = t.get("ask") if isinstance(t.get("ask"), dict) else {}
    for w in (t.get("wait"), a, a.get("prev")):
        if isinstance(w, dict) and w.get("id") == wid and wait_record.answered(w):
            return True
    return False


def task(ref, t, storage=None):
    """Task t's open questions made true to it now -> {carried, cleared}: each carried to its space's Assistant when it
    moved, each whose wait is over for good (_final) closed as moved on; one whose wait may still come back is left."""
    out = dict(NONE)
    space, waits = settlement.space_of(t), _open_waits(t)
    for cid, m in _questions(ref, storage).items():
        wid = _wait_of(ref, cid)
        if wid in waits:
            if space and m.get("to") != [f"assistant:{space}"]:
                _carry(ref, cid, m, space, storage)
                out["carried"] += 1
        elif _final(t, wid):
            outbox.settle(cid, outbox.How.MOVED_ON, "Its wait was cleared", by=m["from"], storage=storage)
            out["cleared"] += 1
    return out


def current(ref, t, wait, storage=None):
    """The open question for task t's wait, carried to its space's Assistant first when the move was missed (the
    answer reconciles its own key) -> its id; the natural key when none is open (settle then says what closed it)."""
    space = settlement.space_of(t)
    for cid, m in _questions(ref, storage).items():
        if _wait_of(ref, cid) != wait:
            continue
        if space and m.get("to") != [f"assistant:{space}"]:
            return _carry(ref, cid, m, space, storage)
        return cid
    # none open: the newest it was carried to (never one a carry superseded), so the same answer again is its first result
    return outbox.latest(_base(ref, wait), storage)


def at_move(ref, t, storage=None):
    """The move's own event (edit --space): task(), with `settlement` on, never failing the move: what it misses,
    the sweep repairs and counts. -> its counts, or None."""
    if not settlement.on():
        return None
    try:
        return task(ref, t, storage)
    except Exception:  # noqa: BLE001: the store never stops a move
        return None


def sweep(storage=None, tasks=None):
    """Every task's questions reconciled, as the safety net -> {carried, cleared}, each counted as a repair. tasks:
    [(ref, task)] to read instead of every task list; a question whose task isn't read is left as it is."""
    from . import task_store
    if tasks is None:
        tasks = [(t["ref"], t) for t in task_store.tasks()]
    out = dict(NONE)
    for ref, t in tasks:
        got = task(ref, t, storage)
        for k in out:
            out[k] += got[k]
    if any(out.values()):
        _count(out)
    return out


def _count(found=None):
    """The repair file: found added to this module's counts, or (None) when the sweep last ran stamped."""
    d = repairs()
    m = d.setdefault(MODULE, dict(NONE)) if found else d
    for k, v in (found or {}).items():
        m[k] = int(m.get(k) or 0) + v
    m["last" if found else SWEPT] = now()
    durable.write(REPAIRS, json.dumps(d))


def repairs(path=None):
    """The sweep's repair counts per module, {module: {carried, cleared, last}} (and SWEPT, when it last ran); {} when
    it never ran."""
    try:
        with open(path or REPAIRS) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _due(path=None):
    """Whether a sweep is due: at most one per SWEEP_MS, jittered (communication.md, "The safety sweep"); the stamp
    kept in the repair file's SWEPT key. A file that can't be read is due."""
    import random
    at = repairs(path).get(SWEPT)
    return not isinstance(at, (int, float)) or now() - at >= SWEEP_MS * (0.8 + 0.4 * random.random())


def sweep_pass(report):
    """The scheduler's round: sweep() with `settlement` on, once per SWEEP_MS -> its counts, else None. Never raises."""
    if not settlement.on() or not _due():
        return None
    try:
        _count()
        got = sweep()
    except Exception as e:  # noqa: BLE001: never stops the round
        report["reconcile_error"] = str(e)[:200]
        return None
    if any(got.values()):
        report["reconciled"] = got
    return got
