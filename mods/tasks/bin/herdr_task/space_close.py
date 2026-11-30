"""Each space's closes on this machine (dmalis/shepherdr#563): when Archive or Remove stopped its schedules, and
whether each of those closes is saved yet.

The service stops a space's schedules (`auto pause --space <id> --all --close <its id>`) before it saves the space's
new state, which can take as long as it takes. Until it says so (`--saved` with the same id, once the state is written
or the close gave up), a check of the serving machine's list can still read that space live, so Resume and a move
there wait. Every close and reopen also counts up `n`: a resume checked meanwhile sees the count moved and changes
nothing.

A close is the service's, by its own id (`<run>:<n>`), and only its own `--saved` retires it. The service knows which
of its closes are still under way: Unarchive (`auto resume --space <id> --all --busy <those ids>`) clears every other
close of that space, one that stopped part way (the service restarted, or its save couldn't reach this machine), and
leaves those still under way as they are.

Resume and a move save under this file's lock (held), and a close is counted under it, before the close's schedules
are looked for in any list: so either the save sees the close and changes nothing, or the close's pause sees the saved
schedule and stops it.

{bare space id: {"n": closes and reopens so far, "open": {close id: {"at"}}, "at": the last change's time}}, in
one file beside the task lists. It is replaced whole, so a read needs no lock.
"""

import contextlib
import fcntl
import os

from . import store
from .store import lock_path, read_list, write_list


def path():
    return os.path.join(store.STORE, ".space-closes.json")


def _open(r):
    o = r.get("open") if isinstance(r, dict) else None
    return o if isinstance(o, dict) else {}


def of(space):
    """This space's record now: {"n", "open": its closes not saved yet, "ids"} (all empty for a space never closed)."""
    d = read_list(path())
    r = d.get(space) if isinstance(d, dict) else None
    r = r if isinstance(r, dict) else {}
    return {"n": int(r.get("n") or 0), "open": len(_open(r)), "ids": sorted(_open(r))}


@contextlib.contextmanager
def held():
    """This file's lock, for a save that must not miss a close counted meanwhile (see the module)."""
    os.makedirs(store.STORE, exist_ok=True)
    with open(lock_path(path()), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        yield


def _change(space, at, fn):
    with held():
        d = read_list(path())
        d = d if isinstance(d, dict) else {}
        r = d.get(space) if isinstance(d.get(space), dict) else {}
        n, opened = int(r.get("n") or 0), dict(_open(r))
        n = fn(n, opened)
        d[space] = {"n": n, "open": opened, "at": at}
        write_list(path(), d)


def closing(space, at, close):
    """Archive or Remove (its close id: `<run>:<n>`) is about to stop this space's schedules, before any is stopped."""
    def fn(n, opened):
        opened[close] = {"at": at}
        return n + 1
    _change(space, at, fn)


def saved(space, at, close):
    """That close's state is written now, or it gave up: it no longer holds a resume back."""
    def fn(n, opened):
        opened.pop(close, None)
        return n
    _change(space, at, fn)


def reopened(space, at, busy=None):
    """Unarchive brings the space back. busy: the service's closes still under way (a list, maybe empty): every other
    close of this space never finished and is over. None (by hand): every close stays."""
    def fn(n, opened):
        if busy is not None:
            for k in [k for k in opened if k not in busy]:
                del opened[k]
        return n + 1
    _change(space, at, fn)


def stopped(space, at):
    """Schedules of this space stopped without a close of the service's (by hand): only the count moves."""
    _change(space, at, lambda n, opened: n + 1)
