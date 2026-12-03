"""The task store's interface (layer 5, docs/specs/layers/5-the-task-store.md): every task record read and changed
through four calls, over a storage port with two adapters: JsonFiles, the real one (the task lists under STORE,
written only by store.Store under its lock), and MemoryLists (test/memory_ports.py). 5b's owner serves the same calls
over its local API.

- tasks(scope) and find(task_id) read: no lock, and nothing needs to be writable (a read-only sandbox reads too).
- change(task_id, fn) reads, changes and saves one task under its list's lock: fn's change is saved whole or refused
  (busy, or a save that failed), never half saved and never lost without words.
- archive(task_id) sets a task aside: out of tasks(), still found by find().

A task is named by its key (HAT-4: its list's prefix and its number), unique on this machine. A task these calls
return is a copy, with `ref` (its key) and `folder` (its list's) beside its own fields; changing it changes nothing."""

import copy
import os

from .base import Fail, now
from .store import is_task_list, locate, parse_ref, read_list, Store, store_files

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
    return True


class JsonFiles:
    """The task lists as they are on disk: one JSON file per folder under STORE, each saved only by store.Store."""

    def lists(self):
        """Every task list, as read now (no lock)."""
        return [d for d in map(read_list, store_files()) if is_task_list(d)]

    def edit(self, prefix, fn, wait=CHANGE_WAIT):
        """fn(the list's data) under the list's lock, then saved (Store's save: confirmed on disk) -> what fn returned.
        fn raising saves nothing; a busy list raises store.Busy, a failed save durable.SaveError."""
        folders = [d["folder"] for d in self.lists() if d.get("prefix") == prefix]
        if not folders:
            raise Fail(f"No task list here has the key {prefix}.")
        if len(folders) > 1:   # two lists given one key at once: never a guess at which one is meant
            raise Fail(f"{len(folders)} task lists here have the key {prefix} ({', '.join(folders)}). Nothing was changed.")
        folder = folders[0]
        with Store(locate(folder), wait=wait) as s:
            if s.data.get("prefix") != prefix:
                raise Fail(f"The task list for {folder} has another key now ({s.data.get('prefix')}). Nothing was changed.")
            return fn(s.data)


def _out(d, t):
    return dict(copy.deepcopy(t), ref=f"{d.get('prefix')}-{t['id']}", folder=d["folder"])


def tasks(scope=None, storage=None, archived=False):
    """The tasks in scope (None: every list; a folder: its list), as read now, in their lists' order. archived: the
    ones set aside too."""
    storage = storage or JsonFiles()
    folder = scope and os.path.realpath(os.path.expanduser(scope))
    return [_out(d, t) for d in storage.lists() if folder is None or d["folder"] == folder
            for t in d["tasks"] if isinstance(t, dict) and (archived or not t.get("archived"))]


def _key(task_id):
    pre, n = parse_ref(task_id)
    if not pre:
        raise Fail(f"{task_id!r} needs its list's key, like HAT-4.")
    return pre, n


def find(task_id, storage=None):
    """The task with this key, set aside or not, as read now; None when there is none. A key two lists hold names no
    one task: refused (Fail)."""
    pre, n = _key(task_id)
    hits = [d for d in (storage or JsonFiles()).lists() if d.get("prefix") == pre]
    if len(hits) > 1:
        raise Fail(f"{len(hits)} task lists here have the key {pre}: name the task by its folder.")
    return next((_out(d, t) for d in hits for t in d["tasks"] if isinstance(t, dict) and t.get("id") == n), None)


def change(task_id, fn, storage=None, wait=CHANGE_WAIT):
    """fn(task) changes the task in place, under its list's lock, and the list is saved -> the task as saved. Refused
    (Fail, store.Busy, durable.SaveError) rather than lost: when fn raises, the task isn't there, the list is busy for
    longer than `wait` or its save fails, nothing of fn's change is kept unconfirmed. fn works on a copy, put in place
    only once it returns: a refusal it raises keeps nothing of it, even one the store would save on (save_store)."""
    pre, n = _key(task_id)

    def edit(d):
        t = next((t for t in d["tasks"] if isinstance(t, dict) and t.get("id") == n), None)
        if t is None:
            raise Fail(f"No task {task_id} in {d['folder']}.")
        work = copy.deepcopy(t)
        fn(work)
        t.clear()
        t.update(work)
        return _out(d, t)
    return (storage or JsonFiles()).edit(pre, edit, wait=wait)


def archive(task_id, storage=None, by="you"):
    """The task set aside (set_archived) -> the task as saved."""
    return change(task_id, lambda t: set_archived(t, by), storage)
