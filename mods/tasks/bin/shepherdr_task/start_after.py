"""Start after (dmalis/shepherdr#54): a task started --after others waits for them and starts by itself once they
are all done.

dmalis/shepherdr#1176: only a start queues it (`start`, `add --start`). `add --after` alone records what it comes
after and leaves it in To do, also once those are done: adding permits no work (docs/specs/deep-modules.md). #54 had
add --after queue at once, and a task an Assistant added for later started by itself. A task an older add queued
that way (queue "added") goes back to To do at the next tick (unqueue_added); a start before that is its first.

The moment a task's done state is saved, whichever way it got there (a merge, Accept, Mark as done, nothing to
merge, ready --nothing / --told), a task here waiting for it wakes the scheduler: its next round, the queue's own
locked path (one_pass, under the tick's lock), runs within a second instead of up to 15 s later. The tick stays
the fallback, and a task starts once: the queue starts only tasks still queued, under their list's lock."""

import os
import time

from .base import STORE
from .store import Store, locate, read_list, store_files

# In the task lists' folder, as its .tick.lock (not a .json, so never read as a list): one wake per store.
WAKE = os.path.join(STORE, ".queue-wake")
NAP_STEP = 0.5  # how often a sleeping scheduler looks for a wake (s)


def unqueue_added(s, t):
    """dmalis/shepherdr#1176: a task an older add --after queued (queue "added") and nothing started since goes back to
    To do, keeping what it comes after, as add leaves one now: the tick does it before it could start one. True when
    it did. A start on it (cmd_start replaces the queue) is a start: that one stays queued."""
    if t["state"] != "queued" or not (t.get("queue") or {}).get("added") or t.get("started"):
        return False
    t["state"] = "todo"
    for k in ("queue", "queued_at", "held"):
        t.pop(k, None)
    if (t.get("start_intent") or {}).get("when") == "after":  # the old add's own intent: adding permits no work
        t.pop("start_intent")
    s.dirty = True
    return True


def first_start(t):
    """Whether a start on it is its first: To do, or queued by an older add --after (#54) and not started since."""
    return t["state"] != "queued" or bool((t.get("queue") or {}).get("added"))


def follow_move(old, new, here, there):
    """A task moved from folder `here` (old: its prefix and id) to `there` (new: its ref, prefix and id): what waits
    for it in every other folder on this machine waits for it there, never for a task that is gone (move_task
    retargets only the folder it left). In `there` itself it becomes a plain --after."""
    for p in store_files():
        d = read_list(p) or {}
        folder = d.get("folder")
        if not folder or not os.path.isdir(folder) or os.path.realpath(folder) == os.path.realpath(here):
            continue
        if not any(points_at(x, old) for t in d.get("tasks") or [] for x in t.get("after_ext") or []):
            continue
        with Store(locate(folder)) as s:
            same = os.path.realpath(folder) == os.path.realpath(there)
            for t in s.data["tasks"]:
                ext = t.get("after_ext") or []
                if not any(points_at(x, old) for x in ext):
                    continue
                t["after_ext"] = [x for x in ext if not points_at(x, old)]
                if same:
                    t["after"] = [*(t.get("after") or []), new["id"]]
                else:
                    t["after_ext"].append({"ref": new["ref"], "machine": None, "prefix": new["prefix"], "id": new["id"],
                                           "state": "todo", "checked": 0})
                if not t["after_ext"]:
                    t.pop("after_ext")
                s.dirty = True


def moved_to(s, old_id, new_ref, folder):
    """The list a task moved out of keeps where it went (data "moved": its old id to its new ref and folder), so a
    lookup by its old key, here or from another machine, finds it there instead of taking it as removed."""
    s.data.setdefault("moved", {})[str(old_id)] = {"ref": new_ref, "folder": folder}


def moved_here(data, task_id):
    """Where a task that was in this list (data) moved to, or None."""
    mv = ((data or {}).get("moved") or {}).get(str(task_id))
    return mv if isinstance(mv, dict) and mv.get("ref") and mv.get("folder") else None


def follow(x, data):
    """An after_ext entry `x` of this machine whose task left `data`'s list by a move: x now names it where it went.
    Whether it did."""
    mv = moved_here(data, x.get("id"))
    if not mv:
        return False
    pre, n = mv["ref"].rsplit("-", 1)
    x.update(ref=mv["ref"], prefix=pre, id=int(n))
    return True


def show_moved(args):
    """show <an old key>: the task where it moved to (a dependent on another machine asks by the key it knew)."""
    from .base import Fail
    from .store import open_store, parse_ref
    for _ in range(5):
        try:
            with open_store(args, write=False) as s:
                try:
                    s.find(args.id)
                    return
                except Fail:
                    try:
                        n = parse_ref(args.id)[1]
                    except Fail:
                        return
                    mv = moved_here(s.data, n)
        except Fail:
            return
        if not mv:
            return
        args.folder, args.id = mv["folder"], mv["ref"]


def points_at(x, old):
    return not x.get("machine") and x.get("prefix") == old["prefix"] and x.get("id") == old["id"]


def saved(s, before):
    """The list was just saved: a task that became done there wakes the scheduler when a queued task on this
    machine waits for it (in this folder, or another folder's by its key). Never raises."""
    try:
        done = {i for i, t in ((t.get("id"), t) for t in s.data.get("tasks") or [] if isinstance(t, dict))
                if t.get("state") == "done" and i in before and (before[i] or {}).get("state") != "done"}
        if done and waits_for(s, done):
            wake()
    except Exception:
        pass


def waits_for(s, done):
    """Whether a queued task waits for one of `done` (this list's ids)."""
    if any(t.get("state") == "queued" and set(t.get("after") or []) & done for t in s.data.get("tasks") or []):
        return True
    prefix = s.data.get("prefix")
    for p in store_files():
        if os.path.realpath(p) == os.path.realpath(s.path):
            continue
        for t in (read_list(p) or {}).get("tasks") or []:
            if t.get("state") == "queued" and any(not x.get("machine") and x.get("prefix") == prefix and x.get("id") in done
                                                  for x in t.get("after_ext") or []):
                return True
    return False


def wake():
    """Asks the scheduler for its next round now."""
    try:
        os.makedirs(os.path.dirname(WAKE), exist_ok=True)
        with open(WAKE, "a"):
            pass
        # Stamped from time.time(), the clock nap()'s `since` comes from: the file system's own stamp can come from the
        # kernel's coarse clock, a tick behind, so a wake right after a round began read as before it (#216's red main).
        t = time.time()
        os.utime(WAKE, (t, t))
    except OSError:
        pass


def woken_since(t0):
    try:
        return os.path.getmtime(WAKE) >= t0
    except OSError:
        return False


def nap(seconds, since):
    """The scheduler's sleep between rounds: `seconds`, or less once a wake comes after `since` (its round's
    start, time.time()): a wake during a round brings the next one at once."""
    end = time.monotonic() + seconds
    while not woken_since(since):
        left = end - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(NAP_STEP, left))
    return True
