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

import copy
import uuid

from .base import Fail, hc_json, now

LABEL = "shepherdr.launch"
# what a start recorded on the task beyond queue_stall.START_FIELDS that a launch that started nothing keeps: the
# worktree it made (its setup owed)
WORKTREE = ("worktree", "branch", "base", "start", "worktree_made")


def snapshot(t):
    """The task before this start (begin()'s first line), for undo()."""
    return copy.deepcopy(t)


def _put(t, fields):
    from .queue_stall import START_FIELDS
    for k in START_FIELDS:
        if k in fields:
            t[k] = fields[k]
        else:
            t.pop(k, None)


def claim(s, t, before, space):
    """The task with a fresh launch claim and its space, saved and confirmed before its worker starts, in the state it
    had before this start (`before`: queue_stall.before_start). A list this open can't write saves nothing."""
    if not getattr(s, "write", False):
        return None
    from .queue_stall import START_FIELDS
    now_fields = {k: t[k] for k in START_FIELDS if k in t}
    t["launching"] = {"id": uuid.uuid4().hex[:12], "at": now()}
    t["space"] = space
    _put(t, before)
    s.dirty = True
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
    """Nothing launched after the claim was saved: the task as it was before this start (`was`: snapshot()), with the
    worktree this start made and its setup owed, saved now (the failure that got here is still raised by the caller;
    a save that fails here leaves the claim, which the next start reconciles)."""
    from . import durable
    if "launching" not in t:
        return
    kept = {k: t[k] for k in WORKTREE if k in t}
    made = kept.get("worktree") and kept.get("worktree") != was.get("worktree")
    t.clear()
    t.update(was)
    t.update(kept)
    if made:
        # its setup (Before the agent starts) never ran: the next start runs it (as queue_stall.put_back says)
        t["setup_failed"] = {"why": "its start was refused before its setup ran", "at": now()}
    s.dirty = True
    try:
        s.save()
    except durable.SaveError:
        pass


def terminals(claim_id):
    """herdr-core's live terminals labelled with this claim -> [records], or None when herdr-core didn't answer."""
    d = hc_json("ls", "--label", f"{LABEL}={claim_id}")
    if not isinstance(d, dict):
        return None
    return [k for k in d.get("terminals") or [] if k.get("state") == "live"]


def reconcile(t, name="It"):
    """An older claim on the task, before any new launch -> the worker it launched, adopted onto the task (its agent
    record), or None (no claim, or its worker isn't live: the claim stays, marked looked at). Raises Fail, the claim
    kept, when herdr-core can't say."""
    c = t.get("launching") or {}
    if not c.get("id"):
        return None
    live = terminals(c["id"])
    if live is None:
        raise Fail(f"{name} has a launch whose record wasn't saved, and herdr-core didn't answer whether its worker "
                   "is running: nothing was started. Try again in a moment.")
    if not live:
        c["looked"] = now()
        return None
    k = live[0]
    t.pop("launching", None)
    t["state"], t["started"], t["review_gate"] = "running", c.get("at") or now(), True
    for f in ("queue", "queued_at", "attention", "attention_at", "held", "scheduled_for"):
        t.pop(f, None)
    agents = t.setdefault("agents", [])
    a = next((x for x in agents if x.get("address") == k.get("address")), None)
    if a is None:
        a = {"address": k.get("address"), "agent": (k.get("labels") or {}).get("shepherdr.agent"), "at": c.get("at") or now()}
        agents.append(a)
    return a


def owed(t, starting_ms):
    """The scheduler's pass: a claim older than a launch takes, not looked at yet (a command that died mid-start)."""
    c = t.get("launching") or {}
    return bool(c.get("id")) and not c.get("looked") and now() - (c.get("at") or 0) > starting_ms
