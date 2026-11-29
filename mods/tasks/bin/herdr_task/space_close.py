"""Each space's closes on this machine (dmalis/shepherdr#563): when Archive or Remove stopped its schedules, and
whether that close is saved yet.

The service stops a space's schedules (`auto pause --space <id> --all`) before it saves the space's new state, which
can take as long as it takes. Until it says so (`--saved`, once the state is written or the close gave up), a check
of the serving machine's list can still read that space live, so Resume and a move there wait. Every close and
reopen (Unarchive's `auto resume --space <id> --all`) also counts up `n`: a resume checked meanwhile sees the count
moved and changes nothing.

A close the service never finished (it stopped part way) stays open until the space is archived and unarchived
again: that reopen clears it.

{bare space id: {"n": closes and reopens so far, "open": closes not saved yet, "at": the last one's time}}, in one
file beside the task lists. It is written under its own lock and replaced whole, so a read needs no lock.
"""

import fcntl
import os

from . import store
from .store import lock_path, read_list, write_list


def path():
    return os.path.join(store.STORE, ".space-closes.json")


def of(space):
    """This space's record now: {"n", "open"} (both 0 for a space never closed here)."""
    d = read_list(path())
    r = d.get(space) if isinstance(d, dict) else None
    r = r if isinstance(r, dict) else {}
    return {"n": int(r.get("n") or 0), "open": int(r.get("open") or 0)}


def _change(space, how, at):
    os.makedirs(store.STORE, exist_ok=True)
    with open(lock_path(path()), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = read_list(path())
        d = d if isinstance(d, dict) else {}
        r = d.get(space) if isinstance(d.get(space), dict) else {}
        n, open_ = int(r.get("n") or 0), int(r.get("open") or 0)
        if how == "close":
            n, open_ = n + 1, open_ + 1
        elif how == "saved":
            open_ = max(0, open_ - 1)
        else:  # reopen
            n, open_ = n + 1, 0
        d[space] = {"n": n, "open": open_, "at": at}
        write_list(path(), d)


def closing(space, at):
    """Archive or Remove is about to stop this space's schedules (before any of them is stopped)."""
    _change(space, "close", at)


def saved(space, at):
    """That close's state is written now, or it gave up: it no longer holds a resume back."""
    _change(space, "saved", at)


def reopened(space, at):
    """Unarchive brings the space back: every close of it before is over."""
    _change(space, "reopen", at)
