"""The fenced rollback's down steps (docs/specs/rebuild.md, "Which way the core is rebuilt"; docs/specs/layers/
5b-the-owner.md, "The wiring"). The install step's rollback (install.rollback) calls it before its checkout, when the
tag it goes back to reads an older store layout than the one installed.

- plan(): the down steps from the installed layout to the target tag's (store.LAYOUT, store.DOWN); Stopped, said
  before anything is fenced, when a layout between has none.
- run(): fence, stop every writer, stage the store and run the down steps on the copy, count it with the target
  tag's own reader, then journal each list's swap. After a crash it finishes (or, with no swap begun, redoes) what
  the journal names. The fence stays up: finish() lifts it once the tag has changed.

`mod(name)` is the installed shepherdr_task's module of that name (install.tasks_module): its STORE, its fence."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

from . import names

JOURNAL = "rollback-journal.jsonl"   # in the state folder (owner.state_path), beside the fence's mark
STAGED = "rollback-staged"
_move = os.replace       # a swap's rename (a test cuts it short)
STORE_PY = "mods/tasks/bin/{}/store.py"

# The count, the same words in this process and in the target tag's reader: each list's tasks by id, counted and hashed.
CENSUS = r'''
import hashlib as _h, json as _j
def census(tasks):
    by = sorted(tasks, key=lambda t: t.get("id") if isinstance(t, dict) and type(t.get("id")) is int else -1)
    return [len(by), _h.sha256(_j.dumps(by, sort_keys=True, separators=(",", ":")).encode()).hexdigest()]
'''
_ns = {}
exec(CENSUS, _ns)
census = _ns["census"]

# The target tag's own reader, run under its code: every task list in a folder, as that code reads it.
READER = CENSUS + r'''
import importlib, os, sys
sys.path.insert(0, sys.argv[1])
store = importlib.import_module(sys.argv[2] + ".store")
out = {}
for name in sorted(os.listdir(sys.argv[3])):
    d = store.read_list(os.path.join(sys.argv[3], name)) if name.endswith(".json") else None
    if store.is_task_list(d):
        out[name] = census(d["tasks"])
print(_j.dumps(out))
'''


class Stopped(Exception):
    """The down step can't go on: its words, and whether any list was swapped already (`moved`)."""

    def __init__(self, why, moved=False):
        super().__init__(why)
        self.moved = moved


def layout_at(repo, sha):
    """The store layout the tag at sha reads: its store.py's LAYOUT, else 2 when it reads the archive, else 1."""
    for pkg in (f"{names.NEW}_task", f"{names.OLD}_task"):    # the older name before 3.2.27 (names.py)
        r = subprocess.run(["git", "-C", repo, "show", f"{sha}:{STORE_PY.format(pkg)}"], capture_output=True, text=True)
        if r.returncode == 0:
            for line in r.stdout.splitlines():
                if line.startswith("LAYOUT = "):
                    return int(line.split("=", 1)[1].split("#")[0])
            return 2 if "def read_archive(" in r.stdout else 1
    return 1


def plan(mod, repo, sha):
    """[the down steps, newest first] to take the store to the layout the tag at sha reads: none when it reads this
    one, or when the store can't hold the newer layout (no list names an archive and the archive's switch is off).
    Stopped when a layout between has no down step."""
    store = mod("store")
    target, steps = layout_at(repo, sha), []
    for n in range(store.LAYOUT, target, -1):
        if n not in store.DOWN:
            raise Stopped(f"the store's layout {n} has no down step, so it can't be rolled back to {sha[:12]}")
        steps.append(store.DOWN[n])
    in_use = store.archive_on() or any(isinstance(d, dict) and d.get("archive")
                                       for d in map(store.read_list, store.list_paths()))
    return steps if in_use else []


def target_bin(repo, sha, into):
    """The tag's mods/tasks/bin (its own reader), from git, in a scratch folder -> (its bin folder, its package)."""
    data = subprocess.run(["git", "-C", repo, "archive", sha, "mods/tasks/bin"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", into], input=data, check=True)
    b = os.path.join(into, "mods", "tasks", "bin")
    return b, names.package(b)


def read_with(bin_dir, pkg, folder):
    """{list name: [count, checksum]} of the task lists in folder, read by the code in bin_dir."""
    env = {**os.environ, **{f"{pre}STORE": folder for pre in names.task_prefixes()}}
    r = subprocess.run([sys.executable, "-I", "-c", READER, bin_dir, pkg, folder], capture_output=True, text=True,
                       env=env, timeout=300)
    if r.returncode != 0:
        raise Stopped(f"the target's reader failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def live_census(store):
    """{list name: [count, checksum]} of the store as the installed code reads it: each list with its archive."""
    out = {}
    for p in store.list_paths():
        d = store.read_list(p)
        if store.is_task_list(d):
            out[os.path.basename(p)] = census(d["tasks"] + store.set_aside_tasks(p, d))
    return out


def _sha(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None


def _journal(mod):
    return mod("owner").state_path(JOURNAL)


def _log(mod, rec):
    """One line on the journal, synced (its folder too) before this returns."""
    path = _journal(mod)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
        f.flush()
        os.fsync(f.fileno())
    mod("durable").confirm_dir(os.path.dirname(path))


def journal(mod):
    """The journal's lines, or [] when there is none."""
    try:
        with open(_journal(mod), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def run(mod, repo, sha, stop, reader=None, why=None):
    """The fenced down steps to the tag at sha -> what moved ({"lists", "tasks"}), or None when there is nothing to
    do. stop(): stops every writer, or raises Stopped. reader(folder): the target's census of a folder (by default
    its own code from git). The fence stays up; Stopped when the down step can't go on (`moved`: a list was swapped)."""
    owner, store = mod("owner"), mod("store")
    lines = journal(mod)
    if lines and not any("swap" in x for x in lines):
        os.remove(_journal(mod))    # cut short before any swap: the staging is undone and done again
        lines = []
    steps = None if lines else plan(mod, repo, sha)
    if not lines and not steps:
        if owner.fenced():
            finish(mod)     # an earlier run's fence, with nothing left to fold
        return None
    owner.fence(why or f"rolling back to {sha[:12]}")
    tmp = tempfile.mkdtemp(prefix="rollback-reader-") if reader is None else None
    try:
        if tmp:
            b, pkg = target_bin(repo, sha, tmp)
            reader = lambda folder: read_with(b, pkg, folder)   # noqa: E731
        return _run(mod, owner, store, lines, steps, stop, reader)
    except Stopped as e:
        if not e.moved:
            finish(mod)     # nothing swapped: the staging gone and the fence lifted, the store as it was
        raise
    except (OSError, subprocess.SubprocessError) as e:
        moved = any("swap" in x for x in journal(mod))
        if not moved:
            finish(mod)
        raise Stopped(f"the down step failed: {e}", moved=moved)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def _run(mod, owner, store, lines, steps, stop, reader):
    try:
        stop()
    except Stopped as e:
        raise Stopped(str(e), moved=any("swap" in x for x in lines))
    staged = owner.state_path(STAGED)
    if not lines:
        shutil.rmtree(staged, ignore_errors=True)
        os.makedirs(staged)
        lists, want = {}, {}
        for p in store.list_paths():
            if not store.is_task_list(store.read_list(p)):
                continue
            name = os.path.basename(p)
            # under the list's lock, from the very bytes its checksum is taken of: a save after it is seen at the swap
            with mod("durable").Lock(store.lock_path(p)):
                with open(p, "rb") as f:
                    raw = f.read()
                d = json.loads(raw)
                with open(os.path.join(staged, name), "wb") as f:
                    f.write(raw)
                a = store.archive_file(p, d)
                if a and os.path.exists(a):
                    shutil.copy2(a, os.path.join(staged, os.path.basename(a)))
            lists[name] = hashlib.sha256(raw).hexdigest()
            want[name] = census(d["tasks"] + store.set_aside_tasks(os.path.join(staged, name), d))
        for name in lists:
            for step in steps:
                step(os.path.join(staged, name))
        got = reader(staged)
        if want != got:
            bad = sorted(n for n in set(want) | set(got) if want.get(n) != got.get(n))
            raise Stopped(f"the target's reader doesn't read the down step's copy as the store holds it ({', '.join(bad)})")
        _log(mod, {"plan": {n: {"was": lists[n], "staged": _sha(os.path.join(staged, n)), "census": want[n]}
                            for n in lists}})
        lines = journal(mod)
    the_plan = lines[0].get("plan") if lines else None
    if not isinstance(the_plan, dict):
        raise Stopped("the rollback's journal can't be read: the person looks", moved=True)
    if any(x.get("done") for x in lines):
        return _said(the_plan)
    moved = any("swap" in x for x in lines)
    for name, p in sorted(the_plan.items()):
        moved = _swap(mod, store, staged, name, p, moved) or moved
    got = reader(store.STORE)
    bad = sorted(n for n, p in the_plan.items() if got.get(n) != p["census"])
    if bad:
        raise Stopped(f"after the swap the target's reader doesn't count {', '.join(bad)} as staged", moved=True)
    _log(mod, {"done": True})
    shutil.rmtree(staged, ignore_errors=True)
    return _said(the_plan)


def _swap(mod, store, staged, name, p, moved):
    """One list's staged copy put in place, under its lock, journalled: "swap" synced before the rename, "swapped"
    after. One already there is only marked. -> whether it swapped."""
    live = os.path.join(store.STORE, name)
    with mod("durable").Lock(store.lock_path(live)):
        now = _sha(live)
        if now == p["staged"]:
            _log(mod, {"swapped": name})
            return False
        src = os.path.join(staged, name)
        if now != p["was"] or _sha(src) != p["staged"]:
            raise Stopped(f"the task list {name} changed after it was staged, or its staged copy is gone: the person "
                          "looks (the lists swapped so far read the same in both releases)", moved=moved)
        _log(mod, {"swap": name, "sha": p["staged"]})
        _move(src, live)
        mod("durable").confirm_dir(store.STORE)
        _log(mod, {"swapped": name})
    return True


def _said(the_plan):
    return {"lists": len(the_plan), "tasks": sum(p["census"][0] for p in the_plan.values())}


def finish(mod):
    """After the tag changed: the journal and the staged copy gone, then the fence lifted (the owner may start)."""
    owner = mod("owner")
    shutil.rmtree(owner.state_path(STAGED), ignore_errors=True)
    try:
        os.remove(_journal(mod))
    except FileNotFoundError:
        pass
    owner.unfence()
