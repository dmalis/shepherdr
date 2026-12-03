"""The task store's daily backups and their restore (layer 5b part 2, docs/specs/layers/5b-the-owner.md, "Backups").

- take(why): a copy of every task list and its archive (store.backup_files) in a folder of its own under the state
  folder's `task-backups` (owner.state_path: outside the store a rollback swaps), with a manifest of each file's
  SHA-256. Written as `<name>.partial` and renamed into place once whole and synced: a copy cut short is never listed.
  The KEEP newest are kept.
- daily(): the owner's round takes one when the newest is a day old (behind the switch `task-owner`).
- restore(name): each file checked against its manifest first (a damaged backup restores nothing), and each list
  against the store now (store.restore_lists: a path that holds another folder's list now, a folder's list that
  moved, a key another list holds, each refuse the whole restore); then every list's lock taken, the store as it is
  then kept as a backup of its own ("before-restore", so a restore can be undone, with nothing saved in between),
  and each list put back. A list made after the backup is left as it is; a task number is never given twice. Run by
  the owner when its switch is on (task_store.restore); the keys file (.task-keys) is never put back: a prefix
  claimed since stays claimed.
- The person's only (person_only): refused from an agent's terminal, by its process ancestry (caller.agent_caller,
  fail closed), in the CLI and again in the owner by its caller's pid. Part 3's caller() replaces it.
"""

import hashlib
import json
import os
import shutil
import time

from . import durable, store
from .base import Fail

FOLDER = "task-backups"
KEEP = 7
DAY_S = 24 * 3600
MANIFEST = "manifest.json"


def where():
    from .owner import state_path
    return state_path(FOLDER)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _read_manifest(folder):
    try:
        with open(os.path.join(folder, MANIFEST)) as f:
            m = json.load(f)
        return m if isinstance(m, dict) and isinstance(m.get("files"), dict) else None
    except (OSError, ValueError):
        return None


def listing():
    """The backups kept, newest first: [{name, at, why, lists}]."""
    root = where()
    out = []
    for name in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
        if name.endswith(".partial"):
            continue
        m = _read_manifest(os.path.join(root, name))
        if m:
            out.append({"name": name, "at": m.get("at"), "why": m.get("why"), "lists": len(m.get("lists") or {})})
    return out


def take(why="daily", clock=time.time):
    """A backup of the store now -> its name."""
    root = where()
    os.makedirs(root, exist_ok=True)
    at = clock()
    name = time.strftime("%Y%m%d-%H%M%S", time.localtime(at)) + f"-{why}"
    while os.path.exists(os.path.join(root, name)):
        name += "x"
    part = os.path.join(root, name + ".partial")
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    files, lists, last = {}, {}, None
    for fname, raw in store.backup_files():
        durable.write(os.path.join(part, fname), raw.decode("utf-8"), sync=True)
        files[fname] = _sha(raw)
        if fname.endswith(".json"):
            lists[fname], last = None, fname
        elif last:
            lists[last] = fname     # an archive comes right after its list (store.backup_files)
    durable.write_json(os.path.join(part, MANIFEST), {"at": int(at * 1000), "why": why, "files": files,
                                                      "lists": lists}, sync=True)
    durable.move(part, os.path.join(root, name))
    durable.confirm_dir(root)
    for old in listing()[KEEP:]:
        shutil.rmtree(os.path.join(root, old["name"]), ignore_errors=True)
    return name


def due(clock=time.time):
    newest = next(iter(listing()), None)
    return newest is None or not newest.get("at") or clock() * 1000 - newest["at"] >= DAY_S * 1000


def daily(clock=time.time):
    """The owner's round: a backup when the newest is a day old -> its name, or None."""
    return take("daily", clock) if due(clock) else None


def person_only(pid=None):
    """Why a restore is refused here (an agent's terminal, or a caller whose processes can't be read), or None for the
    person's own: this process's ancestry, or the process pid's (the owner's caller, from the kernel)."""
    from .caller import agent_caller, chain
    if pid is None:
        why = agent_caller()
    else:
        why = agent_caller(env={}, procs=chain(pid=pid))
    return f"A restore is the person's own, and {why}. Nothing was restored." if why else None


def restore(name):
    """The store put back as backup `name` was -> {"restored": [list names], "kept": the before-restore backup}."""
    folder = os.path.join(where(), os.path.basename(name or ""))
    m = _read_manifest(folder) if name and not name.endswith(".partial") else None
    if not m:
        known = ", ".join(b["name"] for b in listing()) or "none yet"
        raise Fail(f"No backup named {name!r}. Nothing was restored. Backups: {known}.")
    raws = {}
    for fname, sha in m["files"].items():
        try:
            with open(os.path.join(folder, os.path.basename(fname)), "rb") as f:
                raws[fname] = f.read()
        except OSError as e:
            raise Fail(f"Backup {name} is missing {fname} ({e.strerror or e}). Nothing was restored.")
        if _sha(raws[fname]) != sha:
            raise Fail(f"Backup {name} is damaged: {fname} doesn't match its checksum. Nothing was restored.")
    entries = [(lname, raws[lname], (aname, raws[aname]) if aname else None)
               for lname, aname in (m.get("lists") or {}).items()]
    kept = store.restore_lists(entries, lambda: take("before-restore"))
    return {"restored": [e[0] for e in entries], "kept": kept}
