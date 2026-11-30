"""Each space's closes on this machine (dmalis/shepherdr#563): when Archive or Remove stopped its schedules, and
whether each of those closes is saved yet.

The service stops a space's schedules (`auto pause --space <id> --all --close <its id>`) before it saves the space's
new state, which can take as long as it takes. Until it says so (`--saved` with the same id, once the state is written
or the close gave up), a check of the serving machine's list can still read that space live, so Resume and a move
there wait. Every close and reopen also counts up `n`: a resume checked meanwhile sees the count moved and changes
nothing.

A close is the service's, by its own id (`<core id>/<run>:<n>`: the machine whose service opened it, that service
process, its count), and only its own `--saved` retires it. The service knows which of its closes are still under way:
Unarchive (`auto resume --space <id> --all --busy <those ids> --issued <its newest id then>`) clears each close of that
space proven over, one that stopped part way: its own not under way and opened by then, or another process's once that
machine's node record names a newer process (its service restarted). It leaves the rest: those under way, any opened
after the snapshot, and another process's that may still be running (another machine's service, during Serve from).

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


def _change(space, at, fn, locked=False):
    with (contextlib.nullcontext() if locked else held()):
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


def _over(k, busy, issued, replaced=None):
    """A close proven over: of the run of the service that took the snapshot, opened by then (its n up to issued's)
    and not under way; or of another run, when its machine's service (the core id in the id) is another process now
    (replaced(core, run): its node record says so). One opened after the snapshot, another process's that may still
    run, or an id of another shape, isn't."""
    run, _, n = str(issued).rpartition(":")
    core, _, kid = str(k).rpartition("/")
    krun, _, kn = kid.rpartition(":")
    if not (run and n.isdigit() and krun and kn.isdigit()):
        return False
    if krun == run:
        return int(kn) <= int(n) and k not in busy
    return bool(core and replaced and replaced(core, krun))


def reopened(space, at, busy=None, issued=None, locked=False, replaced=None):
    """Unarchive brings the space back. busy and issued: the service's closes still under way (a list, maybe empty) and
    the newest close id it had opened when it listed them (`<run>:<n>`): a close proven over (_over, with replaced for
    another process's) never finished and is cleared. The snapshot is taken before this lock: a close opened since has
    a higher n and stays. None (by hand): every close stays. locked: the caller holds this file's lock (held)."""
    def fn(n, opened):
        if busy is not None and issued:
            for k in [k for k in opened if _over(k, busy, issued, replaced)]:
                del opened[k]
        return n + 1
    _change(space, at, fn, locked)


def stopped(space, at):
    """Schedules of this space stopped without a close of the service's (by hand): only the count moves."""
    _change(space, at, lambda n, opened: n + 1)
