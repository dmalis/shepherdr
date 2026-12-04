"""dmalis/shepherdr#599: a task list's save is on disk before anyone hears it was saved.

Store.save() writes the list whole to a temp file, syncs it, renames it over the list and syncs the folders that lead
to it (the list's own, and each one above it: a first save, or a crash just after one, can leave a folder that a
crash would still lose). Only then is the save confirmed, with a receipt: the list's new `revision` and the
`operation_id` of this write, both kept in the list itself.

A failure before the rename leaves the list as it was: NotSaved ("Not saved: ..."). A failure after it leaves the
new list where readers see it, but not confirmed on disk: NotConfirmed ("Save not confirmed: ...", with the revision
and operation it tried). Both end the command that hit them: they are BaseExceptions, like SystemExit, so no
`except Exception` or `except Fail` on the way swallows one and carries on with a list it can't save; the store
refuses every later save of that open, and shepherdr-task says it once, as its only answer (cli.py).

What a command says while it holds a list it will change (output.say()) is held until the list is confirmed, so a
success is never said before a save that fails."""

import errno
import fcntl
import json
import os
import random
import sys
import time
from time import monotonic, sleep   # a lock's wait: its own clock, whatever a test sets durable.time to

DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
BACKOFF_FIRST = 0.05   # a lock's wait: its first sleep between tries (s), growing by half each time ...
BACKOFF_MAX = 1.0      # ... up to this, each jittered down to half


# ---- the one lock and the one whole-file write (layer 5, docs/specs/layers/5-the-task-store.md) ---------------------
# Every file shepherdr-task keeps is locked and replaced only here: no other file of it calls fcntl or os.replace
# (test_repo's guard). A task list's save adds its confirmation on disk (replace(), below); every other record is
# written whole through a temp file and a rename, so a reader sees the old file or the new one, never half.

class Lock:
    """An exclusive lock on the file at `path` (made, with its folder, when missing), held until close() or the end of
    a `with`. wait: None waits as long as it takes; 0 tries once; n > 0 tries for n seconds. `held` says whether it was
    taken. read_only: where nothing can be written (a read-only sandbox, #841) the lock file is opened to read, which a
    lock still works on, and `writable` is False; a lock file that isn't there then leaves `f` None."""

    def __init__(self, path, wait=None, read_only=False):
        self.path, self.f, self.held, self.writable = path, None, False, True
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        except OSError:
            pass
        try:
            self.f = open(path, "a")
        except OSError as e:
            if not read_only or e.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
                raise
            self.writable = False
            try:
                self.f = open(path)
            except OSError:
                return
        self.take(wait)

    def take(self, wait=None):
        """Takes it again (after release()); -> held."""
        if self.f is None:
            return False
        end = None if not wait else monotonic() + wait
        step = BACKOFF_FIRST
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | (0 if wait is None else fcntl.LOCK_NB))
                self.held = True
                return True
            except BlockingIOError:
                left = None if end is None else end - monotonic()
                if left is None or left <= 0:
                    return False
                # a bounded, jittered backoff (SQLite's busy handler, PostgreSQL's lock_timeout): short tries first, as
                # most holds are short, then up to BACKOFF_MAX apart; the jitter keeps two waiters from trying in step
                sleep(min(left, step * random.uniform(0.5, 1.0)))
                step = min(step * 1.5, BACKOFF_MAX)

    def release(self):
        """Lets go of it, the file kept open for take()."""
        if self.f is not None and self.held:
            fcntl.flock(self.f, fcntl.LOCK_UN)
        self.held = False

    def close(self):
        if self.f is not None:
            self.release()
            self.f.close()
            self.f = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def write(path, text, sync=False, keep_mode=False, private=False, encoding=None):
    """`text` as the whole of `path`, through a temp file beside it and a rename. sync: the file and its folder synced
    on disk before this returns (a write someone is told of). keep_mode: the old file's permissions kept. private:
    only its owner may read it, from its first byte."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o666)
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(text)
            if sync:
                f.flush()
                os.fsync(f.fileno())
        if keep_mode and os.path.exists(path):
            os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if sync:
        sync_dir(os.path.dirname(path) or ".")


def write_json(path, data, sync=False, private=False, **dump):
    """`data` as JSON, the whole of `path` (write()); `dump`: json.dumps's own options (indent, separators)."""
    write(path, json.dumps(data, **dump), sync=sync, private=private)


def _write_all(fd, data):
    while data:
        data = data[os.write(fd, data):]


def append(path, text, at, top=None):
    """`text` written into `path` (a JSON Lines file: the task archive) from byte `at`, its committed end: what lies
    past it (a write whose save was never committed, or a torn line) is cut first. Synced with the folders that lead to
    it, then confirmed by its size: a write that left fewer bytes than it was given (a zero-byte copy) is never taken for
    a save. -> its new end, which the caller commits. Raises OSError; the first `at` bytes stay as they were either way."""
    data = text.encode("utf-8")
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.fstat(fd).st_size < at:
            raise OSError(5, f"the archive {path} is shorter than its list says ({at} bytes)")
        os.ftruncate(fd, at)
        os.lseek(fd, at, os.SEEK_SET)
        step("append", path)
        _write_all(fd, data)
        os.fsync(fd)
        if os.fstat(fd).st_size != at + len(data):
            raise OSError(5, f"the archive {path} didn't take the whole write")
    finally:
        os.close(fd)
    dirs(os.path.dirname(path), top)
    return at + len(data)


def move(src, dst):
    """`src` renamed over `dst` in one step (a file set aside, a rotation, a staged copy put in place)."""
    os.replace(src, dst)


def sync_dir(d):
    """A rename or a removal in d on disk (a machine that crashes after it keeps it); a folder that can't be opened or
    synced is let be."""
    try:
        fd = os.open(d, DIR_FLAGS)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def confirm_dir(d):
    """A rename in d on disk, or OSError: sync_dir for a save someone is told is confirmed (layer 7's alert rows)."""
    fd = os.open(d, DIR_FLAGS)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class SaveError(BaseException):
    """A task list's save that failed (NotSaved) or couldn't be confirmed (NotConfirmed)."""

    def __init__(self, why, revision=None, operation_id=None):
        super().__init__(why)
        self.revision, self.operation_id = revision, operation_id

    def details(self):
        """What a JSON refusal carries beside its "error"."""
        # (went: the command's message reached its agent before this save, delivery.cmd_reply: never Not delivered)
        return {"saved": self.saved, **({"revision": self.revision, "operation_id": self.operation_id}
                                         if self.operation_id else {}), **({"went": True} if getattr(self, "went", False) else {})}


class NotSaved(SaveError):
    """Refused before the list was replaced: the list on disk is as it was."""
    saved = False


class NotConfirmed(SaveError):
    """The new list was put in place, but couldn't be confirmed on disk: readers see it, a crash may still lose it."""
    saved = None


def step(name, path):
    """Each step of a save, in order (temp-write, file-sync, replace, dir-open, dir-sync, file-confirm,
    retire-claim): a no-op, there for tests to fail or stop a save at one of them."""


class Failed(Exception):
    def __init__(self, err, replaced):
        super().__init__(err)
        self.err, self.replaced = err, replaced


# folders confirmed on disk by this process: {path: (device, inode, mtime, ctime)}. Any change since, by any process
# (an entry added, removed or renamed in it, even renamed away and back; the folder itself renamed or made again),
# moves its stamps, so it is confirmed again. The list's own folder is synced after every rename.
_confirmed = {}
# lists confirmed as they are now, by this process: {path: (device, inode, mtime, size)} (every save is a new file)
_files = {}
# each list's last save this process confirmed: {path: (revision, operation_id)}, so a later failure says what is kept
receipts = {}


def replace(path, text, top=None):
    """Writes text to path through a synced temp file and a rename, then confirms the folders on disk.
    Raises Failed(err, replaced)."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        step("temp-write", tmp)
        with open(tmp, "w") as f:
            f.write(text)
            f.flush()
            step("file-sync", tmp)
            os.fsync(f.fileno())
            st = os.fstat(f.fileno())
        step("replace", path)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise Failed(e, False)
    try:
        dirs(os.path.dirname(path), top)
    except OSError as e:
        raise Failed(e, True)
    _files[path] = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)


def confirm(path, top=None):
    """The list as it is now, on disk: synced, with the folders that lead to it (a save before, its holder gone
    before it was confirmed, is confirmed here before anything counts on it). Nothing there: nothing to confirm.
    Raises OSError."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return
    try:
        st = os.fstat(fd)
        seen = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
        known = _files.get(path) == seen
        if not known:
            step("file-confirm", path)
            os.fsync(fd)
    finally:
        os.close(fd)
    # the same file still needs the folders that lead to it as they are now (one may have moved since)
    dirs(os.path.dirname(path), top, mine=not known)
    _files[path] = seen


def chain(d, top=None):
    """The folders a list in d needs on disk to be found again: d and each one above it, up to top when d is in it
    (the person's home folder, there long before shepherdr-task), else up to the root of d's file system (where it is
    mounted), by the path as written. Any of them may be new (a first save; one that never finished, its process gone; a store made again),
    so none is taken as on disk without being confirmed."""
    d = os.path.abspath(d)
    top = os.path.abspath(top) if top and (d + os.sep).startswith(os.path.abspath(top) + os.sep) else None
    out, p = [d], d
    # by the path as written: a link on the way is an entry in the folder above it, never a mount (dirs() adds the
    # folders of the real path)
    while p != top and not (top is None and os.path.ismount(p)):
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
        out.append(p)
    return out


def dirs(d, top=None, mine=True):
    """Syncs d (mine: this process just put the list in it), then each folder of chain(d, top) this process hasn't
    confirmed as it is now. Any of them that can't be opened or synced raises OSError: the list isn't confirmed."""
    d = os.path.abspath(d)
    start = time.time_ns()
    walk = chain(d, top)
    real = os.path.realpath(d)
    if real != d:
        # a store reached through a link (a store moved to another disk, test_layout.py): the folders holding the
        # real one count too, its own folder synced already through d
        rtop = os.path.realpath(top) if top else None
        walk += [p for p in chain(real, rtop)[1:] if p not in walk]
    for p in walk:
        step("dir-open", p)
        fd = os.open(p, DIR_FLAGS)
        try:
            st = os.fstat(fd)
            seen = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns)
            if (mine and p == d) or _confirmed.get(p) != seen:
                step("dir-sync", p)
                os.fsync(fd)
                # a stamp this recent may not show a change made in the same clock tick: confirmed again next time
                if max(st.st_mtime_ns, st.st_ctime_ns) < start - RECENT_NS:
                    _confirmed[p] = seen
                else:
                    _confirmed.pop(p, None)
        finally:
            os.close(fd)


# how old a folder's stamps must be before this process counts on them (2 s: the coarsest file system clocks)
RECENT_NS = 2 * 10**9


# ---- what a command says, held while it holds a list it will change ----------------------------------------------

_held = []
_depth = [0]


def hold():
    _depth[0] += 1


def let_go(said):
    """The end of a list a command changed: said (no save failed), what it held is said once the last such list
    is let go; else it is dropped, and the refusal is the command's only answer."""
    _depth[0] = max(0, _depth[0] - 1)
    if not said:
        _held.clear()
    elif not _depth[0]:
        lines = list(_held)
        _held.clear()
        for line in lines:
            print(line)
        sys.stdout.flush()


def held(line):
    """True when line waits for the lists this command holds (output.say() then prints nothing now)."""
    if not _depth[0]:
        return False
    _held.append(line)
    return True
