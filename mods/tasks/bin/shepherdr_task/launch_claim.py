"""The launch claim (layer 5, #844; 3d's must-keep, docs/specs/layers/3d-start-intent.md section 4): a first worker
starts only after its task, its worktree and a claim for this launch are saved and confirmed, so a save lost after
the launch never leaves the worker's work outside its task's record, and a retried start finds what it left.

- `claim(s, t)` before the launch: `launching: {id, at}` saved with the task as begin() set it up (its worktree,
  branch and start); a save that fails raises (durable.NotSaved, NotConfirmed) and nothing is launched.
- `labels(t)`: the launch labels the worker's terminal `shepherdr.launch=<id>` beside `shepherdr.task`.
- `done(t)`: the launch recorded its agent; the claim goes with the same save.
- `undo(s, t, before)`: the launch failed with nothing started: the task as it was before (its new worktree kept, its
  setup owed), saved where it can, never hiding the failure.
- `adopt(t, live)`: a retried start that finds the claimed worker live records it, so the task names its worker and
  nothing starts a second one; with none live, the claim is dropped and the start goes on in the saved worktree.

Turned down: saving the claim with the task still queued and a scheduler pass that reconciles it (3d's first plan):
begin() already marks the task Working before its launch, and a second state for "launching" would be one more
reader of every running task. With the owner on (task-owner, off), the claim's save moves into its named start."""

import uuid

from .base import now

LABEL = "shepherdr.launch"


def claim(s, t):
    """The task with a fresh launch claim, saved and confirmed before its worker starts (a list this open can't write,
    a plain read, saves nothing: then nothing changes)."""
    if not getattr(s, "write", False):
        return None
    t["launching"] = {"id": uuid.uuid4().hex[:12], "at": now()}
    s.dirty = True
    s.save()
    return t["launching"]


def labels(t):
    c = t.get("launching") or {}
    return ["--label", f"{LABEL}={c['id']}"] if c.get("id") else []


def done(t):
    t.pop("launching", None)


def undo(s, t, before):
    """Nothing launched after the claim was saved: the task as it was before this start, saved now (the failure that
    got here is still raised by the caller; a save that fails here is said by the next read, as any)."""
    from . import durable
    from .queue_stall import put_back
    if "launching" not in t:
        return
    put_back(t, before)
    t.pop("launching", None)
    s.dirty = True
    try:
        s.save()
    except durable.SaveError:
        pass


def adopt(t, live):
    """A retried start: the worker its claim launched, live (hc records, with labels), recorded on the task once ->
    True when the task changed. With none live, the claim is dropped (the start goes on in its saved worktree)."""
    c = t.get("launching") or {}
    if not c.get("id"):
        return False
    mine = next((k for k in live if (k.get("labels") or {}).get(LABEL) == c["id"]), None)
    t.pop("launching", None)
    if mine is None:
        return True
    agents = t.setdefault("agents", [])
    if not any(a.get("address") == mine.get("address") for a in agents):
        labels_ = mine.get("labels") or {}
        agents.append({"address": mine.get("address"), "agent": labels_.get("shepherdr.agent"), "at": c.get("at") or now()})
    return True
