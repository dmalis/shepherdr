"""The launch claim (layer 5, #844; 3d's must-keep, docs/specs/layers/3d-start-intent.md section 4): a first worker
starts only after a claim for this launch is saved and confirmed with everything the worker's start decided (its
worktree, branch and start, its folder's start commit, its space, the brief's frozen settings), so a save lost after
the launch never leaves the worker's work outside its task's record, and a retried start or the scheduler finds it.

- `claim(s, t, before, space)` right before the launch: `launching: {id, at}` saved with the task. The task on disk
  keeps the state it had (To do, or Queued with its plan) until the launch is recorded: a crash before the launch
  leaves it as it was, never Working with no worker. A save that fails raises (durable.NotSaved, NotConfirmed), and
  nothing is launched.
- `labels(t)`: the launch labels the worker's terminal `shepherdr.launch=<id>` beside `shepherdr.task`.
- `done(t)`: the launch recorded its agent; the claim goes with the same save.
- `undo(s, t, was)`: the launch failed with nothing started: the task as it was before this start (its new worktree
  kept, its setup owed), saved where it can, never hiding the failure.
- `reconcile(t)` before any new launch (begin(), the scheduler's pass): an older claim's terminal, looked up by its
  label whatever its screen shows (a worker still in its startup shell counts) -> its agent record, adopted (Working,
  its review gate on, its queue plan done), and nothing is launched again; none -> the claim stays, marked looked at,
  so the next start keeps what the first saved (its folder's start commit: a worker's commit in place stays in
  review). herdr-core not answering keeps the claim and refuses the start (Fail): never a guess that starts a second.

Turned down: a "launching" state (one more reader of every running task) and saving the task Working before its
launch (a crash there stranded a queued task's plan, the review found). With the owner on (task-owner, off), the
claim's save moves into its named start."""

import uuid

from . import durable
from .base import Fail, hc_json, now
from .queue_stall import START_FIELDS

LABEL = "shepherdr.launch"
# what a start recorded beyond START_FIELDS that a launch that started nothing keeps: the worktree it made, confirmed
# or moved to (#1061)
WORKTREE = ("worktree", "branch", "base", "start", "worktree_made", "worktree_own", "worktree_confirmed",
            "worktree_moved")


def _put(t, fields):
    for k in START_FIELDS:
        t.update({k: fields[k]}) if k in fields else t.pop(k, None)


def claim(s, t, before, space):
    """The task with a fresh launch claim and its space, saved and confirmed before its worker starts, in the state it
    had before this start (`before`: queue_stall.before_start). A list this open can't write saves nothing."""
    if not getattr(s, "write", False):
        return None
    now_fields = {k: t[k] for k in START_FIELDS if k in t}
    t["launching"], t["space"], s.dirty = {"id": uuid.uuid4().hex[:12], "at": now()}, space, True
    _put(t, before)
    try:
        s.save()
    finally:
        _put(t, now_fields)
        s.dirty = True
    return t["launching"]


def labels(t):
    c = t.get("launching") or {}
    return ["--label", f"{LABEL}={c['id']}"] if c.get("id") else []


def done(t):
    t.pop("launching", None)


def undo(s, t, was):
    """Nothing launched after the claim was saved: the task as it was before this start (`was`, a deep copy), with the
    worktree this start made and its setup owed (as queue_stall.put_back says), saved now (the failure that got here
    is still raised by the caller; a save that fails here leaves the claim, which the next start reconciles)."""
    if "launching" not in t:
        return
    kept = {k: t[k] for k in WORKTREE if k in t}
    t.clear()
    t.update(was, **kept)
    if kept.get("worktree") and kept["worktree"] != was.get("worktree"):
        t["setup_failed"] = {"why": "its start was refused before its setup ran", "at": now()}
    s.dirty = True
    try:
        s.save()
    except durable.SaveError:
        pass


def terminals(claim_id):
    """herdr-core's live terminals labelled with this claim -> [records], or None when herdr-core didn't answer."""
    d = hc_json("ls", "--label", f"{LABEL}={claim_id}")
    return [k for k in d.get("terminals") or [] if k.get("state") == "live"] if isinstance(d, dict) else None


def reconcile(t, name="It"):
    """An older claim on the task, before any new launch -> the worker it launched, adopted onto the task (its agent
    record), or None (no claim, or its worker isn't live: the claim stays, marked looked at). Raises Fail, the claim
    kept, when herdr-core can't say."""
    c = t.get("launching") or {}
    live = terminals(c["id"]) if c.get("id") else []
    if live is None:
        raise Fail(f"{name} has a launch whose record wasn't saved, and herdr-core didn't answer whether its worker "
                   "is running: nothing was started. Try again in a moment.")
    if not live:
        if c:
            c["looked"] = now()
        return None
    k, at = live[0], c.get("at") or now()
    _put(t, {"state": "running", "started": at, "review_gate": True})
    t.pop("launching", None)
    agents = t.setdefault("agents", [])
    a = next((x for x in agents if x.get("address") == k.get("address")), None)
    if a is None:
        a = {"address": k.get("address"), "agent": (k.get("labels") or {}).get("shepherdr.agent"), "at": at}
        agents.append(a)
    return a


def owed(t, starting_ms):
    """The scheduler's pass: a claim older than a launch takes, not looked at yet (a command that died mid-start)."""
    c = t.get("launching") or {}
    return bool(c.get("id")) and not c.get("looked") and now() - (c.get("at") or 0) > starting_ms
