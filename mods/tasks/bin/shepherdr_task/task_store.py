"""The task store's interface (layer 5, docs/specs/layers/5-the-task-store.md): every task record read and changed
through four calls, over a storage port with two adapters: JsonFiles, the real one (the task lists under STORE,
written only by store.Store under its lock), and MemoryLists (test/memory_ports.py). 5b's owner serves the same calls
over its local API.

- tasks(scope) and find(task_id) read: no lock, and nothing needs to be writable (a read-only sandbox reads too).
- change(task_id, fn) reads, changes and saves one task under its list's lock: fn's change is saved whole or refused
  (busy, or a save that failed), never half saved and never lost without words.
- archive(task_id) sets a task aside: out of tasks(), still found by find().

A task is named by its key (HAT-4: its list's prefix and its number), unique on this machine. A task these calls
return is a copy, with `ref` (its key) and `folder` (its list's) beside its own fields; changing it changes nothing.
A task set aside in its list's archive (the archive part, store.py "the archive") is read as one in its list: listed
with archived=True, found, and changed back in its list."""

import copy
import os

from .base import Fail, now
from .store import auto_prefix, belongs_to, identity, is_task_list, locate, parse_ref, read_list, set_aside_tasks, Store, store_files

CHANGE_WAIT = 30   # seconds a change waits for its list's lock before it is refused (store.Busy)


def set_archived(t, by=None, at=None):
    """The record of a task set aside: when, and by whom ("you": the person's Archive, kept in any state until its
    agent works again; None: the archive pass, Archive Done after). -> whether it changed."""
    if t.get("archived"):
        return False
    t["archived"] = at or now()
    if by:
        t["archived_by"] = by
        t.pop("unarchived", None)
        t.pop("unarchived_by", None)
    return True


def prefix_of(d):
    """A list's key: its own, or for a list from before stored prefixes, its folder's (the Store's rule)."""
    return d.get("prefix") or auto_prefix(os.path.basename(d["folder"]))


class JsonFiles:
    """The task lists as they are on disk: one JSON file per folder under STORE, each saved only by store.Store."""

    def lists(self, archived=False):
        """Every task list, as read now (no lock). archived: each with the tasks set aside in its archive too."""
        out = []
        for p in store_files():
            d = read_list(p)
            if is_task_list(d):
                if archived and d.get("archive"):
                    d["tasks"] = d["tasks"] + set_aside_tasks(p, d)
                out.append(d)
        return out

    def edit(self, prefix, fn, wait=CHANGE_WAIT, bring=None):
        """fn(the list's data) under the list's lock, then saved (Store's save: confirmed on disk) -> what fn returned.
        bring: a task's number, brought back in the list first when it is set aside in its archive. fn raising saves
        nothing; a busy list raises store.Busy, a failed save durable.SaveError."""
        folders = [d["folder"] for d in self.lists() if prefix_of(d) == prefix]
        if not folders:
            raise Fail(f"No task list here has the key {prefix}.")
        if len(folders) > 1:   # two lists given one key at once: never a guess at which one is meant
            raise Fail(f"{len(folders)} task lists here have the key {prefix} ({', '.join(folders)}). Nothing was changed.")
        folder = folders[0]
        with Store(locate(folder), wait=wait) as s:
            if s.prefix != prefix:
                raise Fail(f"The task list for {folder} has another key now ({s.prefix}). Nothing was changed.")
            if bring is not None and not any(isinstance(t, dict) and t.get("id") == bring for t in s.data["tasks"]):
                s.bring_back(bring)
            return fn(s.data)


def _out(d, t):
    return dict(copy.deepcopy(t), ref=f"{prefix_of(d)}-{t['id']}", folder=d["folder"])


def _reads(storage):
    """The storage a read uses: the one given; in the owner, its memory; else the files (read-only)."""
    from . import owner
    return storage or owner.SERVING or JsonFiles()


def tasks(scope=None, storage=None, archived=False):
    """The tasks in scope (None: every list; a folder: its list), as read now, in their lists' order. archived: the
    ones set aside too. With no storage given and the owner's switch on, the owner answers (layer 5b), and the files
    do when it is down."""
    folder = scope and os.path.realpath(os.path.expanduser(scope))
    if storage is None:
        from . import owner
        served = owner.ask("/v1/tasks", {"scope": folder or None, "archived": 1 if archived else None})
        if served is not None:
            return served["tasks"]
    storage = _reads(storage)
    ident = identity(folder) if folder else None
    return [_out(d, t) for d in storage.lists(archived=archived) if folder is None or belongs_to(d, folder, ident)
            for t in d["tasks"] if isinstance(t, dict) and (archived or not t.get("archived"))]


def _key(task_id):
    pre, n = parse_ref(task_id)
    if not pre:
        raise Fail(f"{task_id!r} needs its list's key, like HAT-4.")
    return pre, n


def find(task_id, storage=None):
    """The task with this key, set aside or not, as read now; None when there is none. A key two lists hold names no
    one task: refused (Fail). With no storage given, the owner answers when its switch is on (as tasks)."""
    pre, n = _key(task_id)
    if storage is None:
        from . import owner
        served = owner.ask("/v1/find", {"id": task_id})
        if served is not None:
            return served["task"]
    hits = [d for d in _reads(storage).lists(archived=True) if prefix_of(d) == pre]
    if len(hits) > 1:
        raise Fail(f"{len(hits)} task lists here have the key {pre}: name the task by its folder.")
    return next((_out(d, t) for d in hits for t in d["tasks"] if isinstance(t, dict) and t.get("id") == n), None)


def change(task_id, fn, storage=None, wait=CHANGE_WAIT):
    """fn(task) changes the task in place, under its list's lock, and the list is saved -> the task as saved. Refused
    (Fail, store.Busy, durable.SaveError) rather than lost: when fn raises, the task isn't there, the list is busy for
    longer than `wait` or its save fails, nothing of fn's change is kept unconfirmed. fn works on a copy, put in place
    only once it returns: a refusal it raises keeps nothing of it, even one the store would save on (save_store). A
    task set aside in its list's archive is changed back in its list (the live list wins).

    With no storage given and the owner's switch on (layer 5b), the owner saves it: fn must be a named change
    (task_changes.Change), which crosses as its name and arguments. With the owner down the change is refused with
    words (owner.WriteDown), never saved here around it."""
    pre, n = _key(task_id)
    if storage is None:
        from . import owner
        if owner.client():
            from .task_changes import Change
            if not isinstance(fn, Change):
                raise Fail(f"{task_id} wasn't changed: with the task owner on, a change reaches it only as a named "
                           "change (task_changes).")
            return owner.write("/v1/change", {"id": task_id, "change": fn.name, "args": fn.args, "wait": wait})["task"]

    def edit(d):
        t = next((t for t in d["tasks"] if isinstance(t, dict) and t.get("id") == n), None)
        if t is None:
            raise Fail(f"No task {task_id} in {d['folder']}.")
        work = copy.deepcopy(t)
        fn(work)
        t.clear()
        t.update(work)
        return _out(d, t)
    return (storage or JsonFiles()).edit(pre, edit, wait=wait, bring=n)


def restore(name):
    """The task store put back as its backup `name` was (backups.restore) -> what was restored. The owner does it when
    its switch is on (a write: refused with words while it is down)."""
    from . import owner
    if owner.client():
        return owner.write("/v1/restore", {"name": name})
    from . import backups
    return backups.restore(name)


def archive(task_id, storage=None, by="you"):
    """The task set aside (set_archived) -> the task as saved: the named change `archived`, so through the owner when
    its switch is on (change)."""
    from .task_changes import Change
    return change(task_id, Change("archived", by=by), storage)
