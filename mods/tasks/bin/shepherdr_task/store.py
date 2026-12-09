"""Where a folder's tasks live (~/.herdr/tasks/<slug>.json) and the locked Store that edits them."""

import hashlib
import json
import os
import re
import shlex
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from enum import Enum

from . import analytics, durable
from .base import beside_store, Fail, git, hc_json, HOME, LEGACY, now, plugin_off, run, STORE
from .agents import agent_running, live_agents, live_helpers
from .sessions import session_of
from .launch import retag_tabs
from . import layout
from .layout import PY

ARTIFACTS = beside_store("artifacts", "artifacts")


class TaskState(str, Enum):
    """A task's state, as its list keeps it (layer 5, from layer 2's closed sets): the words on disk, so a list reads
    and saves the same. Compare through it, never the raw word."""
    TODO = "todo"
    SCHEDULED = "scheduled"
    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    DONE = "done"
    FAILED = "failed"

    def __str__(self):
        return self.value


# ---- where a folder's tasks live ------------------------------------------------------------

def locate(path):
    """The task folder for a path: {folder, kind: repo|folder, name, common}."""
    path = os.path.realpath(os.path.expanduser(path or os.getcwd()))
    if not os.path.isdir(path):
        raise Fail(f"No such folder: {path}")
    ok, out, _ = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel")
    lines = out.split("\n") if ok else []
    if len(lines) == 2:
        common, top = lines
        main = common[:-5] if common.endswith("/.git") else top
        return {"folder": main, "kind": "repo", "name": os.path.basename(main) or "/", "common": common}
    name = "~" if path == HOME else (os.path.basename(path) or "/")
    return {"folder": path, "kind": "folder", "name": name, "common": None}


def bare_by_mistake(path):
    """#1052: a repo whose .git/config says core.bare = true though its files are checked out (a .git
    folder with work beside it): git then sees no work tree, so to shepherdr-task it looked like a plain
    folder and tasks quietly worked in it, Worktrees on or not. Returns what to say, else None."""
    ok, out, _ = git(path, "rev-parse", "--is-bare-repository", "--path-format=absolute", "--git-dir")
    lines = out.split("\n") if ok else []
    if len(lines) != 2 or lines[0] != "true" or os.path.basename(lines[1]) != ".git":
        return None
    folder = os.path.dirname(lines[1])
    return (f"{folder} is a git repo, but its .git/config says core.bare = true, so git sees no work tree here and "
            f"tasks would quietly skip their worktrees. If its files belong there, run: git -C {folder} config core.bare false")


def slug_of(folder):
    # Folders in home drop the home part: ~/dev/app -> dev-app, ~ -> home.
    rel = os.path.relpath(folder, HOME) if folder == HOME or folder.startswith(HOME + "/") else folder
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", "home" if rel == "." else rel.strip("/")).strip("-")
    return s or "root"


# ---- a repo's stable id (SHEP-141) ------------------------------------------------------------
# A repo's tasks are kept by its folder's name (the slug), so renaming or moving the folder would lose them. Each
# repo gets an id of its own in its .git/config (`git config --local shepherdr.id`: never committed, shared by its
# worktrees, moved with it), recorded in its task list as "project_id": a folder with no list of its own finds the
# list whose repo it is when the old folder is gone. Its task numbers and prefix stay the same.

def project_id(folder, make=False):
    """The repo's id (None outside git); make: give it one when it has none."""
    ok, out, _ = git(folder, "config", "--local", "--get", "shepherdr.id")
    if ok and out.strip():
        return out.strip()
    if not make:
        return None
    import uuid
    new = str(uuid.uuid4())
    return new if git(folder, "config", "--local", "shepherdr.id", new)[0] else None


# ---- a plain folder's id (rename-safe keys, layer 5) ------------------------------------------
# The same for a folder outside git, recorded in its list as "folder_id", so a renamed or moved plain folder keeps its
# list, its key and its tasks' numbers. On Linux it is an extended attribute of the folder (user.shepherdr.id: no file
# in it, moved with it, gone with it); where Python can't set one (macOS), the file system's id for the folder, which
# APFS never gives a deleted folder's to a new one. Turned down: the inode on Linux (ext4 hands a deleted folder's to
# the next one made, which would take over its list) and a marker file in the folder (the developer's files are theirs).
# A file system without user attributes keeps a plain folder by its path, as before.

ID_ATTR = "user.shepherdr.id"


def folder_id(folder, make=False):
    """A plain folder's id (None: none, or none can be given); make: give it one when it has none."""
    if not hasattr(os, "setxattr"):
        try:
            st = os.stat(folder)
        except OSError:
            return None
        return f"i:{st.st_dev}:{st.st_ino}"
    try:
        return "x:" + os.getxattr(folder, ID_ATTR).decode("ascii", "replace")
    except OSError:
        pass
    if not make:
        return None
    new = uuid.uuid4().hex
    try:
        os.setxattr(folder, ID_ATTR, new.encode("ascii"))
    except OSError:
        return None
    return "x:" + new


def identity(folder):
    """(the list's field, its value) that names this folder's list wherever the folder goes: its repo's project_id, a
    plain folder's folder_id; (None, None) when it has neither."""
    if os.path.exists(os.path.join(folder, ".git")):
        pid = project_id(folder)
        return ("project_id", pid) if pid else (None, None)
    fid = folder_id(folder)
    return ("folder_id", fid) if fid else (None, None)


def moved_here(d, ident):
    """List d is this folder's own, moved with it: the same id, and its old folder gone, or another folder made at its
    old path since (a plain folder with an id of its own or none, a repo that isn't this one: a copy of the folder still
    has the same id, so it is not that)."""
    key, value = ident
    if not value or d.get(key) != value:
        return False
    old = d["folder"]
    if not os.path.isdir(old):
        return True
    return (folder_id(old) if key == "folder_id" else project_id(old)) != value


def at_its_path(d, folder, ident):
    """List d, kept for this path, is this folder's: a plain folder's list that names its folder's id names that folder
    only, so a fresh folder made at a renamed one's old path never takes its list (it gets one of its own, and the
    renamed folder still finds its list by its id). A repo's keeps today's rule (other_repo_words)."""
    if d.get("folder") != folder:
        return False
    theirs = d.get("folder_id")
    return not theirs or os.path.exists(os.path.join(folder, ".git")) or ident == ("folder_id", theirs)


def belongs_to(d, folder, ident=None):
    """List d (as read, any time) is this folder's: the id it records (a repo's project_id, a plain folder's folder_id)
    is this folder's, and the list is kept for this path or moved with the folder, not written since (moved_here); a
    list that records no id is its path's. A list that records an id this folder doesn't have (another repo made at the
    path since, or the folder's own id lost or never given) is another's, as the Store treats it (other_repo_words):
    never mixed. The reads' one rule for a folder's list, so a renamed folder is found before its first write and a
    fresh folder at its old path never takes its list."""
    ident = identity(folder) if ident is None else ident
    if ident[1] and d.get(ident[0]) == ident[1]:
        return d.get("folder") == folder or moved_here(d, ident)
    return not (d.get("project_id") or d.get("folder_id")) and d.get("folder") == folder


def folder_store_path(folder, root, ident=(None, None)):
    """The filename for a folder, disambiguated when two paths (or two folders at one path) produce the same slug."""
    slug = slug_of(folder)
    p = os.path.join(root, slug + ".json")
    data = read_list(p)
    if isinstance(data, dict) and data.get("folder") is not None:
        theirs = at_its_path(data, folder, ident) if is_task_list(data) else data.get("folder") == folder
        if not theirs and not (is_task_list(data) and moved_here(data, ident)):
            slug = f"{slug}-{hashlib.sha1(folder.encode()).hexdigest()[:6]}"
            p = os.path.join(root, slug + ".json")
    return slug, p


def resolve_store(folder):
    """Canonical task list and, when the folder moved (a repo, or a plain folder with its id), the older file it still
    lives in."""
    ident = identity(folder)
    slug, path = folder_store_path(folder, STORE, ident)
    data = read_list(path)
    if is_task_list(data) and at_its_path(data, folder, ident):
        return slug, path, None
    if ident[1]:
        for p in store_files():
            d = read_list(p)
            if is_task_list(d) and d.get(ident[0]) == ident[1] and (d["folder"] == folder or moved_here(d, ident)):
                return slug, path, p
    return slug, path, None


def store_path(folder):
    slug, path, old = resolve_store(folder)
    return (os.path.basename(old)[:-5], old) if old else (slug, path)


def lock_path(path):
    return os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".lock")


def write_list(path, data):
    durable.write(path, json.dumps(data, separators=(",", ":")) + "\n")


def move_artifacts(old_folder, old_slug, loc):
    """Move the artifact index. Version files are stored by artifact ID and stay where they are."""
    folder = loc["folder"]
    slug, destination = folder_store_path(folder, ARTIFACTS)
    source = folder_store_path(old_folder, ARTIFACTS)[1] if old_folder != folder else os.path.join(
        ARTIFACTS, old_slug + ".json")
    if source == destination or not os.path.isfile(source):
        return
    with ExitStack() as locks:
        for path in sorted((source, destination)):
            locks.enter_context(durable.Lock(lock_path(path)))
        if not os.path.isfile(source):
            return
        old = read_list(source)
        if not isinstance(old, dict) or not isinstance(old.get("artifacts"), list):
            raise Fail(f"Can't move the artifacts in {source}: the list isn't readable.")
        origin = old.get("folder")
        if origin not in (old_folder, folder) and (old_folder != folder or os.path.isdir(origin or "")):
            return  # The old task slug also happens to name a different folder's artifacts.
        new = read_list(destination)
        if os.path.exists(destination) and not isinstance(new, dict):
            raise Fail(f"Can't move the artifacts: {destination} isn't readable.")
        new = new or {}
        if new.get("folder") not in (None, folder):
            raise Fail(f"Can't move the artifacts: {destination} belongs to another folder.")
        items = {a["id"]: a for a in old["artifacts"]}
        items.update((a["id"], a) for a in new.get("artifacts") or [])
        values = sorted((dict(a, folder=folder) for a in items.values()), key=lambda a: a.get("at") or 0, reverse=True)
        write_list(destination, {**old, **new, "artifacts": values, "slug": slug,
                                 **{k: loc[k] for k in ("folder", "kind", "name")}})
        os.unlink(source)


def remote_repo(folder):
    """GitHub's owner/name from the git remote, with no network or credentials."""
    ok, out, _ = git(folder, "remote", "-v")
    lines = [ln.split() for ln in out.splitlines()] if ok else []
    rows = [row for row in lines if len(row) == 3 and row[-1] == "(fetch)"]
    rows.sort(key=lambda row: row[0] != "origin")
    for _, url, _ in rows:
        m = re.search(r"(?:^|[@/])github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url, re.I)
        if m:
            return m[1]
    return None


# Ask peers for a number only, using their own store path (including on older Shepherdr installs).
PEER_NEXT = "import json, os, re, subprocess, sys\n" + PY + r"""
pid, repo = json.load(sys.stdin)
root = os.environ.get("SHEPHERDR_TASK_STORE") or SHEP(".herdr/tasks")
highest = 0
for name in os.listdir(root) if os.path.isdir(root) else []:
    if not name.endswith(".json"):
        continue
    try:
        with open(os.path.join(root, name)) as f:
            d = json.load(f)
    except (OSError, ValueError):
        continue
    if not isinstance(d, dict) or not isinstance(d.get("tasks"), list) or not isinstance(d.get("folder"), str):
        continue
    if not (pid and d.get("project_id") == pid):
        if not repo:
            continue
        known = (d.get("github") or {}).get("repo")
        if not known and os.path.isdir(d["folder"]):
            try:
                result = subprocess.run(["git", "-C", d["folder"], "remote", "get-url", "origin"],
                                        capture_output=True, text=True, timeout=1)
                match = re.search(r"(?:^|[@/])github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$",
                                  result.stdout.strip(), re.I)
                known = match[1] if match else None
            except (OSError, subprocess.TimeoutExpired):
                pass
        if not known or known.lower() != repo:
            continue
    highest = max(highest, *(t["id"] for t in d["tasks"] if isinstance(t, dict) and isinstance(t.get("id"), int)),
                  int(d.get("next") or 1) - 1)
print(json.dumps(highest))
"""


def peer_next(folder, pid):
    """Seed a new repo list from the highest number reachable on its linked machines."""
    from .machines import connected_machines, _remote_python
    try:
        peers = [m["name"] for m in connected_machines() if m.get("state") == "connected" and m.get("name")]
    except (Fail, OSError):
        return 1
    if not peers:
        return 1
    repo = remote_repo(folder)

    def read(peer):
        try:
            result = _remote_python(peer, PEER_NEXT, [pid, repo.lower() if repo else None], timeout=5)
            return result if type(result) is int else 0
        except (Fail, OSError):
            return 0

    with ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
        return 1 + max(pool.map(read, peers))


def words_of(name):
    """A folder name's words: split on anything but letters, and at camelCase humps."""
    return [w for w in re.split(r"[^A-Za-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name)) if w]


def auto_prefix(name):
    """A task id prefix from a folder name: the initials of its words (herdr-app-ttt -> HAT, up
    to 5), or a single word's first 4 letters (shepherdr -> SHEP); at least 2 letters."""
    ws = words_of(name)
    p = "".join(w[0] for w in ws)[:5] if len(ws) > 1 else (ws[0][:4] if ws else "")
    if len(p) < 2:
        letters = "".join(ws)
        p = letters[:2] if len(letters) >= 2 else "TASK"
    return p.upper()


def prefixes_in_use(skip=None):
    """{prefix: folder} for every folder's tasks on this machine, but `skip` (a list's path). A list from before stored
    prefixes is read by the key its folder's name gives it (Store.prefix): taken like any other, never given to a new list."""
    out = {}
    for path in store_files():
        d = read_list(path) if path != skip else None
        if is_task_list(d):
            out[d.get("prefix") or auto_prefix(os.path.basename(d["folder"]))] = d["folder"]
    return out


# ---- keys: picked under one lock across lists (layer 5) ---------------------------------------
# A list's prefix (HAT, SHOP2) is picked once, under the store's one keys lock, and kept in STORE/.task-keys
# ({prefix: folder}) before anyone is told a key with it, so two lists opened at once never get the same one (#933's
# review: each held only its own list's lock while it picked, and two first saves both got AO-1). A list keeps its
# prefix for good, in its own file; .task-keys only keeps a prefix from being picked again for another folder before
# that folder's list is saved. Turned down: holding the keys lock until the new list's first save (a lock held across a
# whole command, and a second list's open inside it would wait on itself).

def keys_path():
    return os.path.join(STORE, ".task-keys")   # JSON; no .json name, so no reader of the lists takes it for one


def pick_prefix(folder, path, claim=False, want=None):
    """A prefix for the list at path (folder's): `want` when no other list has it, else the one kept for this folder,
    else the folder's own (auto_prefix) or the first free one after it (SHOP2). claim: picked under the keys lock and
    kept for this folder (.task-keys) before it returns; else only a look (a list that may never be saved)."""
    def pick():
        kept = read_list(keys_path())
        kept = kept if isinstance(kept, dict) else {}
        taken = set(prefixes_in_use(path)) | {p for p, f in kept.items() if f != folder}
        mine = [p for p, f in kept.items() if f == folder and p not in taken]
        if want and want not in taken:
            got = want
        elif mine:
            got = mine[0]
        else:
            base, n = auto_prefix(os.path.basename(folder)), 1
            while (base if n == 1 else f"{base}{n}") in taken:
                n += 1
            got = base if n == 1 else f"{base}{n}"
        return got, kept
    if not claim:
        return pick()[0]
    with durable.Lock(lock_path(keys_path())):
        got, kept = pick()
        if kept.get(got) != folder:
            kept[got] = folder
            durable.write_json(keys_path(), kept, sync=True, separators=(",", ":"))
    return got


def parse_ref(ref):
    """"HAT-1", "hat-1", "#1", "1" or a label key "<slug>#1" -> (prefix or None, number); else Fail (a title: find())."""
    r = str(ref).strip()
    if "#" in r[1:]:
        r = r.rsplit("#", 1)[-1]
    r = r.lstrip("#")
    m = re.fullmatch(r"([A-Za-z]+[0-9]*)-([0-9]+)", r)
    if m:
        return m.group(1).upper(), int(m.group(2))
    if r.isdigit():
        return None, int(r)
    raise Fail(f"{ref!r} isn't a task id; use one like HAT-4 or 4.")


def norm_title(text):
    """A title as matched: case and runs of spaces ignored, quotes around it dropped."""
    t = " ".join(str(text or "").split()).casefold()
    return t[1:-1].strip() if len(t) > 1 and t[0] + t[-1] in ('""', "''", "\u201c\u201d") else t


def by_title(tasks, text):
    """The tasks (or schedules) a title names: those whose whole title it is, else those whose title holds it (SHEP-322)."""
    q = norm_title(text)
    if not q:
        return []
    exact = [t for t in tasks if norm_title(t.get("title")) == q]
    return exact or [t for t in tasks if q in norm_title(t.get("title"))]


def quoted(title):
    """A title as said in a line: "Fix login"."""
    return '"' + (" ".join(str(title or "").split()) or "untitled") + '"'


class OtherRepo(Fail):
    """dmalis/shepherdr#599: the list kept for this folder names another repo (other_repo_words())."""


class Busy(Fail):
    """The list's lock not free within a change's wait."""


# dmalis/shepherdr#599: a save's failure is only about the task list
OUTSIDE = ("Anything this command already did outside the list (git, GitHub, an agent) still stands. Look at the "
           "task (shepherdr-task show) before running it again.")


# ---- the archive: archived Done tasks out of the live list (layer 5; #821, redone narrowly) ------------------------
# Behind the layer's switch (Settings › Plugins › Task archive, on unless switched off: everywhere.plugins_off), a save
# sets aside each archived Done task nothing here reads in the list any more: archived at least SET_ASIDE_AFTER ago (the
# news pass, which reads an archived task's closed ask or untold notice in its list, has long told it), and no open
# task in the list waits after it. Its whole record goes to the list's archive, a JSON Lines file beside it named in the
# list ("archive"), and only then leaves the list:
# - The record is appended and confirmed on disk (durable.append: synced, and its size checked, so a zero-byte copy is
#   never a save) before the list is saved without it. A failed append keeps it in the list; a list save that fails
#   after it leaves it in both, read once.
# - The live list wins: a record the list holds again (brought back by a change, or unarchived) is the one read, and its
#   archive line is only an old copy. A change to a set-aside task brings it back into the list (Store.find), where it
#   is saved; still set aside, it goes out again as a new line, read last. A removed task is taken out of the archive
#   too: the file written again without it under a new name (rewrite_archive), in the same format.
# - Readers read both: task_store's tasks(archived=True) and find(), Store.find(), Store.archived_tasks(),
#   queues.ext_state, feedback_tie, and the service's reader (core/tasklists.js), which puts each list back together.
# - Off again, nothing new is set aside and every reader still reads the archive. fold_archive() is the down step: the
#   archive back in the list, for the install tag before this one, whose reader knows no archive.
# Turned down: #826's light rows (every reader's done task changed shape) and one file per task (a folder of files
# that can each be lost or left behind). The file lives in STORE under its own name, so a moved list keeps it.

ARCHIVE_SWITCH = "task-archive"
SET_ASIDE_AFTER = 24 * 3600 * 1000
LIST_BOUND = 4 * 1024 * 1024    # past this, a save says so: half herdr-core's 8 MiB exec cut (#820)
_ARCHIVE_NAME = re.compile(r"\.archive-[0-9a-f]{12}\.jsonl")


# The switch's precondition (the Assistant, 2026-12-03): the install step's rollback by tag runs fold_archive (the fence,
# the staged copy, the journal) before the install tag before this one is put back, since that tag's reader knows no
# archive (tools/sync/down.py). Opened by #1140, with the switch on by default: what it left is fixed and each fix has a
# test (the effective key, a removal that leaves the archive, a scoped read of a renamed folder, the no-python3 read, the one-writer
# guard), and a list past its bound shrinks on its next save. Kept as a constant, not removed: a test or a stand-in
# for a tag with no down step holds it False.
ARCHIVE_READY = True


def waited_on(tasks):
    """The ids an open task in this list waits after (its "after"): never set aside, nor archived by the pass."""
    return {i for o in tasks if isinstance(o, dict) and o.get("state") != TaskState.DONE
            for i in (o["after"] if isinstance(o.get("after"), list) else [])}


def archive_on():
    from .owner import fenced      # the rollback's fence holds the layout: nothing is set aside while it is up
    # A channel's store (Shepherdr Insiders) stays whole: its rollback runs no down step yet (tools/sync/install.py
    # returns before folding a channel's lists), so an archive there could not come back for an older reader.
    return ARCHIVE_READY and not plugin_off(ARCHIVE_SWITCH) and not fenced() and not layout.is_root()


def archive_file(path, d):
    """The archive of list d (at path), or None when it has none."""
    name = d.get("archive") if isinstance(d, dict) else None
    return os.path.join(os.path.dirname(path), name) if isinstance(name, str) and _ARCHIVE_NAME.fullmatch(name) else None


def archive_len(d):
    """The archive's committed end, as list d keeps it ("archive_len", bytes): only that much of the file is the
    archive. What lies past it was written for a save that was never committed (it failed, or crashed before the list
    was replaced): never read, and cut by the next write."""
    n = d.get("archive_len") if isinstance(d, dict) else None
    return n if type(n) is int and n > 0 else 0


def read_archive(path, d):
    """{id: task} kept in list d's archive (its committed part), each id's last line; a line that can't be read is left out. {} when it has none; Fail when it names one that can't be read
    (never read as empty)."""
    f, out = archive_file(path, d), {}
    if not f or not archive_len(d):   # nothing committed to it yet
        return out
    try:
        with open(f, "rb") as fh:
            committed = fh.read(archive_len(d))
        if len(committed) < archive_len(d):
            raise OSError(5, f"shorter than its list says ({archive_len(d)} bytes)")
    except OSError as e:
        raise Fail(f"Can't read the archive of the task list for {d.get('folder')} ({f}: {e.strerror or e}). "
                   "Nothing was changed. Fix it first.")
    for line in committed.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        t = r.get("task") if isinstance(r, dict) else None
        if isinstance(t, dict) and type(t.get("id")) is int:
            out[t["id"]] = t
    return out


def set_aside_tasks(path, d):
    """The tasks of list d (at path) that are set aside in its archive, but those its live list holds again."""
    live = {t.get("id") for t in d.get("tasks") or [] if isinstance(t, dict)}
    return [t for n, t in read_archive(path, d).items() if n not in live]


def fold_archive(path):
    """The down step: the archive of the list at path put back in the list, under its lock, saved and confirmed whole,
    then the archive file removed -> how many tasks came back. The list is then what the install tag before the archive
    reads. Cut short, nothing is lost: the list as it was, its archive still named in it, and it can run again."""
    with durable.Lock(lock_path(path)):
        d = read_list(path)
        if not is_task_list(d) or "archive" not in d:
            return 0
        f = archive_file(path, d)
        back = set_aside_tasks(path, d) if f else []
        d["tasks"].extend(back)
        d.pop("archive")
        d.pop("archive_len", None)
        rev = d.get("revision")
        d["revision"], d["operation_id"] = (rev if type(rev) is int and rev > 0 else 0) + 1, uuid.uuid4().hex
        put_list(path, d, f"Save not confirmed: the task list {path} took its archive back but couldn't be confirmed on "
                          "disk ({why}). Its archive file is kept.",
                 f"Not saved: the task list {path} couldn't take its archive back ({{why}}). The list and its archive are "
                 "as they were.")
        if f:
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            durable.sync_dir(os.path.dirname(path))
    return len(back)


# The store's layout (the wiring task, tools/sync/down.py): 2 since the archive. DOWN[n] takes a list from layout n to
# n-1, for the install step's rollback to a tag that reads the older one; a layout change adds its step here.
LAYOUT = 2
DOWN = {2: fold_archive}


def backup_files():
    """[(name, bytes)] of every task list in STORE and its archive (backups.take), each list's archive right after it:
    each list read whole first, its archive after it, so the copy holds the committed part the list names. Whole or
    refused (Fail): a list or a named archive that can't be read, or moved meanwhile, fails the backup (never a copy
    missing a list, which could push the last whole one out)."""
    out = []
    for p in list_paths():
        try:
            with open(p, "rb") as f:
                raw = f.read()
            d = json.loads(raw)
            a = archive_file(p, d) if is_task_list(d) else None
            if a:
                with open(a, "rb") as f:
                    kept = f.read()
        except (OSError, ValueError) as e:
            raise Fail(f"Can't back up {p} or its archive ({getattr(e, 'strerror', None) or e}).")
        if not is_task_list(d):
            continue
        out.append((os.path.basename(p), raw))
        if a:
            if len(kept) < archive_len(d):
                raise Fail(f"Can't back up {p}'s archive {a}: shorter than the list says it is.")
            out.append((os.path.basename(a), kept))
    return out


def _same_list(a, b):
    """Whether lists a and b are one folder's: by its repo's or plain folder's id when either names one, else by
    folder."""
    for k in ("project_id", "folder_id"):
        if a.get(k) or b.get(k):
            return a.get(k) == b.get(k)
    return a.get("folder") == b.get("folder")


def restore_lists(entries, before, wait=30):
    """Task lists put back from a backup (backups.restore): entries [(name, list bytes, (archive name, bytes) or
    None)]. All or nothing is refused before anything is written: a list whose path now holds another folder's list
    (a folder renamed, another made at its old path), whose folder's list now lives elsewhere, or whose key another
    list holds now. Then every list's lock is taken (each up to `wait`, else Busy, nothing written), before() runs
    (the before-restore backup: nothing is saved between it and the restore), and each list is put back: its archive
    under a new name first, synced, then the list naming it, with a revision past the one it replaces and its next
    number never lower (a key is never given twice). The old archive file is left for readers of the old list."""
    lists = [(name, json.loads(raw), arch) for name, raw, arch in entries]
    now = {n: d for n, d in ((os.path.basename(p), read_list(p)) for p in list_paths()) if is_task_list(d)}
    for name, d, _ in lists:
        if not is_task_list(d):
            raise Fail(f"{name} in the backup isn't a task list. Nothing was restored.")
        here = now.get(name)
        if here is not None and not _same_list(d, here):
            raise Fail(f"{name} now holds another folder's task list ({here['folder']}), not {d['folder']}'s. "
                       "Nothing was restored.")
        for other, o in ((n, o) for n, o in now.items() if n != name):
            if _same_list(d, o):
                raise Fail(f"{d['folder']}'s task list is now {other}, not {name} (its folder moved?). Nothing was "
                           "restored.")
            if d.get("prefix") and o.get("prefix") == d["prefix"]:
                raise Fail(f"Another task list ({o['folder']}) has the key {d['prefix']} now. Nothing was restored.")
    with ExitStack() as held:
        for name, _, _ in sorted(lists, key=lambda x: x[0]):
            lk = held.enter_context(durable.Lock(lock_path(os.path.join(STORE, name)), wait=0, read_only=True))
            if not lk.writable:
                raise Fail(f"Can't restore: {STORE} is read-only. Nothing was restored.")
            if not lk.held and not lk.take(wait):
                raise Busy(f"Not restored: the task list {name} is busy (held for over {wait:g} s). Nothing was "
                           "restored. Try again in a minute.")
        kept = before()
        for name, d, arch in lists:
            path = os.path.join(STORE, name)
            cur = read_list(path)
            cur = cur if is_task_list(cur) else {}
            revs = [x.get("revision") for x in (d, cur)]
            d["revision"] = max([r for r in revs if type(r) is int] or [0]) + 1
            d["operation_id"] = uuid.uuid4().hex
            d["next"] = max([n for n in (d.get("next"), cur.get("next")) if type(n) is int] or [1])
            if arch:
                fresh = f".archive-{uuid.uuid4().hex[:12]}.jsonl"
                durable.write(os.path.join(STORE, fresh), arch[1].decode("utf-8"), sync=True)
                d["archive"] = fresh
            put_list(path, d, f"Restore not confirmed: the task list {name} was put back but couldn't be confirmed on "
                              f"disk ({{why}}). The lists as they were are backup {kept}.",
                     f"Not restored: the task list {name} couldn't be written ({{why}}); it is as it was. Lists put back "
                     f"before it stay so; the lists as they were are backup {kept}.")
    return kept


def put_list(path, d, unconfirmed, unsaved):
    """List d saved whole at path and confirmed on disk, its lock held by the caller (the down step's save, a
    restore's); a failure raises NotConfirmed or NotSaved in the words given, {why} said where it stands."""
    try:
        durable.replace(path, json.dumps(d, separators=(",", ":")) + "\n", sync_top(path))
    except durable.Failed as e:
        why = e.err.strerror or str(e.err)
        if e.replaced:
            raise durable.NotConfirmed(unconfirmed.replace("{why}", why), d["revision"], d["operation_id"])
        raise durable.NotSaved(unsaved.replace("{why}", why))


def sync_top(path):
    """Where the folders that lead to a list stop being confirmed: the person's home folder (there long before
    shepherdr-task) when the list is inside it; else None, the root of its file system (a store set elsewhere:
    SHEPHERDR_HOME, SHEPHERDR_TASK_STORE). SHEPHERDR_TASK_SYNC_TOP names another such folder: the tests' own run folder
    (test/home_guard.py), whose guard refuses opening the shared temp folder above it."""
    for top in (HOME, os.environ.get("SHEPHERDR_TASK_SYNC_TOP")):
        if top and path.startswith(os.path.abspath(top) + os.sep):
            return top
    return None


def progress_dir(path):
    """#1490: where status lines wait while their list is busy: one file per task, the newest replacing the last."""
    return os.path.join(STORE, "." + os.path.basename(path) + ".progress")


def queue_progress(path, task_id, progress):
    """A status line kept for the list's next holder (Store.save()), since its lock is held now."""
    d = progress_dir(path)
    os.makedirs(d, exist_ok=True)
    # dmalis/shepherdr#474: on disk before the worker is told it was kept
    durable.write(os.path.join(d, f"{task_id}.json"), json.dumps({"id": task_id, "progress": progress}), sync=True)


class Store:
    """One folder's tasks, locked while open. `with Store(loc) as s: s.data[...]; s.dirty = True`.
    write: True (refused where nothing can be written), False (read only), or "try" (a read that
    saves what it learns when it can: show, list)."""

    def __init__(self, loc, write=True, wait=None):
        self.loc, self.write, self.best_effort = loc, bool(write), write == "try"
        self.slug, self.path, self.moved = resolve_store(loc["folder"])
        self.dirty = self.read_only = False
        self.read_as = None   # the list as read or saved last (save() writes when it differs)
        self.wait = wait  # seconds a change waits for the lock before it gives up (None: as long as it takes)
        self.taken = []  # kept status lines claimed (take_progress()), removed once a save has applied them
        # dmalis/shepherdr#599: the last confirmed save's (revision, operation_id); the save failure that ended this
        # open (every later save refuses with it); whether what the command says waits for this list (durable.hold())
        self.receipt = self.failed = None
        self.holding = False

    def __enter__(self):
        try:
            os.makedirs(STORE, exist_ok=True)
        except OSError:
            pass
        # #1130: a read never waits for the lock, nor opens it (a read-only sandbox reads too). Every save replaces the
        # list whole (a rename), so a read sees the old list or the new one, never half: a plain read takes no lock, and
        # one that would save what it learns (show, list) saves only when the lock is free now; else it reads like any
        # other. A change waits, up to `wait`.
        self.lock = None
        if self.write:
            self.take_lock()
            self.same_list()
        try:
            _, _, moved = resolve_store(self.loc["folder"]) if self.moved else (None, None, None)
            if moved and self.write:
                self.move(moved)
            source = (moved if not self.write else None) or self.path
            try:
                with open(source) as f:
                    self.data = json.load(f)
                if source != self.path:
                    self.slug, self.path = os.path.basename(source)[:-5], source
            except FileNotFoundError:
                self.data = (read_list(self.path) if source != self.path else None) or {}
            except ValueError:
                raise Fail(f"{self.path} isn't valid JSON. Fix it first.")
            except OSError as e:
                # dmalis/shepherdr#599: only a list that isn't there is new; one that can't be read is never written over
                raise Fail(f"Can't read {source} ({e.strerror or e}). Fix it first.")
        except BaseException:
            self.let_go()
            raise
        d = self.data
        d.setdefault("version", 1)
        d["folder"], d["kind"], d["name"] = self.loc["folder"], self.loc["kind"], self.loc["name"]
        if d.get("slug") != self.slug and os.path.exists(self.path):
            d["slug"] = self.slug
            self.dirty = True
        d["slug"] = self.slug
        d.setdefault("next", 1)
        d.setdefault("tasks", [])
        self.before = analytics.snapshot(d["tasks"]) if self.write else None
        self.live_seen = {t.get("id") for t in d["tasks"] if isinstance(t, dict)}   # settle_archive(): what leaves it
        self.swapped = None   # rewrite_archive(): (old file, new file, old name, old end) until the list is saved
        self.new_prefix = self.unclaimed = False
        if self.write and self.loc["kind"] == "repo" and not d.get("project_id"):
            pid = project_id(self.loc["folder"], make=True)
            if pid:
                d["project_id"] = pid
                self.dirty = self.dirty or os.path.exists(self.path)
        if self.write and self.loc["kind"] == "folder":
            fid = folder_id(self.loc["folder"], make=True)   # rename-safe: the list follows the folder (folder_id())
            if fid and not d.get("folder_id"):   # a list that names an id is only ever opened by that folder
                d["folder_id"] = fid
                self.dirty = self.dirty or os.path.exists(self.path)
        if self.write:
            if not d.get("prefix"):
                # Its id prefix, unique on this machine; lists made before prefixes get one too. A list that is saved
                # now claims it under the keys lock; a new one only once it gets its first task (claim()).
                kept = bool(d["tasks"]) or os.path.exists(self.path)
                d["prefix"] = pick_prefix(self.loc["folder"], self.path, claim=kept)
                self.dirty = self.new_prefix = kept
                self.unclaimed = not kept
            self.migrate()
        self.read_as = self.text() if self.write else None
        if self.write:
            durable.hold()
            self.holding = True
        return self

    def same_list(self):
        """dmalis/shepherdr#599: the list at its path, read under its lock, is this folder's. Its path was found before
        the lock was taken, and two plain folders can pick the same name (each before the other's list was there): a
        list that turns out to be another folder's is never taken over, but its path found again and that lock taken."""
        for _ in range(3):
            if not self.lock or self.owns():
                return
            self.let_go()
            self.slug, self.path, self.moved = resolve_store(self.loc["folder"])
            self.take_lock()
        self.let_go()
        raise Fail(f"Can't open the task list for {self.loc['folder']}: its name keeps being taken by another folder's "
                   "list. Nothing was changed. Try again.")

    def owns(self):
        try:
            with open(self.path) as f:
                d = json.load(f)
        except FileNotFoundError:
            return True
        except ValueError:
            return True   # said below, as before ("isn't valid JSON")
        except OSError as e:
            self.let_go()
            raise Fail(f"Can't read {self.path} ({e.strerror or e}). Fix it first.")
        folder = d.get("folder") if isinstance(d, dict) else None
        if not isinstance(folder, str):
            return True
        ident = identity(self.loc["folder"])
        if at_its_path(d, self.loc["folder"], ident):
            why = other_repo_words(self.path, d, ident[1] if ident[0] == "project_id" else None)
            if why:
                self.let_go()
                raise OtherRepo(why)
            return True
        # the same repo or plain folder, its old folder gone: its own list, moved with it (folder_store_path())
        return moved_here(d, ident)

    def move(self, source):
        """Move under both locks. A reader can still use the old file until the move completes."""
        if source == self.path:
            self.move_locked(source)
            return
        with durable.Lock(lock_path(source), wait=0 if self.best_effort else None, read_only=True) as lock:
            if not lock.writable:
                raise Fail("Can't move the old task list here: it is read-only.")
            if not lock.held:
                self.write = False
                return
            self.move_locked(source)

    def move_locked(self, source):
        d = read_list(source)
        if not is_task_list(d):
            return
        old_folder, folder = d["folder"], self.loc["folder"]
        old_slug = d.get("slug") or os.path.basename(source)[:-5]
        if old_folder == folder and source == self.path:
            return
        if source != self.path and os.path.exists(self.path):
            raise Fail("The old and new folders each have a task list. Move one aside before retrying.")
        move_artifacts(old_folder, old_slug, self.loc)
        if old_folder != folder and any(t.get("worktree") for t in d["tasks"]):
            git(folder, "worktree", "repair")
        if source != self.path:
            durable.move(source, self.path)
        repo = remote_repo(folder)
        d.update(folder=folder, name=self.loc["name"], slug=self.slug,
                 github={"repo": repo, "at": 0})
        write_list(self.path, d)
        if old_slug != self.slug:
            for t in d["tasks"]:
                if not t.get("agents"):
                    continue
                old_key = f"{old_slug}#{t['id']}"
                for k in live_agents(old_key) + live_helpers(old_key):
                    run(["hc", "label", k["address"], f"shepherdr.task={self.key(t)}"])

    def text(self):
        # compact (#1175: the panels read every list through one capped exec; indented, a busy list was
        # a third spaces); ASCII-escaped still, since readers open it in the locale's encoding
        return json.dumps(self.data, separators=(",", ":"))

    def take_lock(self):
        """The list's lock (durable.Lock), opened and taken: a read that would save what it learns gives up its save
        when the lock isn't free now or can't be written (a read-only sandbox); a change waits up to `wait`, else is
        refused (Busy), and is refused where nothing can be written."""
        self.lock = lk = durable.Lock(lock_path(self.path), wait=0, read_only=True)
        if not lk.writable:
            self.let_go()
            if not self.best_effort:
                raise Fail(f"Can't change the task list here: {STORE} is read-only (a sandbox?). Run this outside it.")
            self.write, self.read_only = False, True
            return
        if lk.held:
            return
        if self.best_effort:
            self.let_go()
            self.write = False
            return
        if not lk.take(self.wait):
            self.let_go()
            raise Busy(f"Not saved: busy, try again. The task list for {self.loc['name']} is busy: another "
                       f"shepherdr-task has held it for over {self.wait:g} s (the scheduler, or a slow command), so "
                       "nothing was changed. Try again in a minute.")

    def let_go(self):
        """The list's lock let go and closed (none held: nothing to do)."""
        if self.lock:
            self.lock.close()
            self.lock = None

    def take_progress(self):
        """#1490: the status lines queued while the list was busy (queue_progress()), on their tasks: a newer one
        than its task shows wins. Each file is claimed by a rename first, so one queued meanwhile waits for the next.
        dmalis/shepherdr#474: a claimed file stays until the save that applies it (save() removes self.taken), so a
        crash before it loses nothing: a `.taking` file seen here is a holder's that has gone (only the list's lock
        holder claims), and is taken again, once; one its task already shows (a holder gone after the save) is let go."""
        d = progress_dir(self.path)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            return False
        by_id = {t.get("id"): t for t in self.data.get("tasks") or [] if isinstance(t, dict)}
        changed = False
        for n in names:
            left = n.endswith(".taking")
            if left:
                mine = os.path.join(d, n)
            elif n.endswith(".json"):
                # its own name (a leftover from a gone holder with this pid is never written over)
                mine = os.path.join(d, f".{n}.{os.getpid()}.{time.time_ns()}.taking")
                try:
                    os.rename(os.path.join(d, n), mine)
                except OSError:
                    continue
            else:
                continue
            if mine in self.taken:
                continue
            try:
                with open(mine) as f:
                    q = json.load(f)
            except OSError:
                # dmalis/shepherdr#599: not read, so not applied: it stays claimed for the next holder, never let go
                continue
            except ValueError:
                q = None  # written whole (queue_progress), so never a line: let go
            self.taken.append(mine)
            t = by_id.get(q.get("id")) if isinstance(q, dict) else None
            p = q.get("progress") if t else None
            said, shown = (p.get("set") or 0) if isinstance(p, dict) else 0, ((t or {}).get("progress") or {}).get("set") or 0
            # a leftover the same as its task shows was saved before its holder went: its task's line may have moved on
            # since (paused_at, the time left), so it is only let go
            if isinstance(p, dict) and t.get("state") in (TaskState.RUNNING, TaskState.READY) and (said > shown or said == shown and not left):
                t["progress"] = p
                changed = True
        return changed

    def save(self):
        """Writes the list when anything in it changed since it was read or saved, flagged (`dirty`) or not
        (#1489, #1488: ready's head, set without `dirty`, was dropped when released() read the list again).
        dmalis/shepherdr#599: returns its receipt, (revision, operation_id), once the list is confirmed on disk (None:
        nothing to write); a save that fails raises durable.NotSaved or NotConfirmed and ends this open's saves."""
        if self.failed:
            raise self.failed
        if not self.write:
            return None
        if self.lock and self.take_progress():
            self.dirty = True
        from .landing import keep_cards   # dmalis/shepherdr#882: each Ready card's approval record, as the app reads it
        keep_cards(self.data.get("tasks"))
        if self.lock:
            self.settle_archive()
        text = self.text()
        wrote = self.dirty or text != self.read_as
        receipt = None
        if wrote:
            try:
                receipt = self.commit()
            except durable.NotSaved:
                if self.swapped:
                    self.retire_archive(False)
                raise
            if self.swapped:
                self.retire_archive(True)
            self.bound(text)
        elif self.lock and (self.taken or not self.best_effort):
            # dmalis/shepherdr#599: nothing to write, so the list as it is (maybe a save whose holder was gone before it
            # was confirmed) is what this command and its kept lines count on: confirmed on disk first
            self.confirm()
        # dmalis/shepherdr#474: only now, with the list that holds them saved (or already holding something newer)
        for mine in self.taken:
            durable.step("retire-claim", mine)
            try:
                os.remove(mine)
            except OSError:
                pass
        self.taken = []
        if wrote:
            # personal analytics (analytics.py): what changed, as ids and timings, on this machine only
            if self.before is not None:
                analytics.saved(self.before, self.data)
                from .start_after import saved  # dmalis/shepherdr#54: a task done now starts what waits for it
                saved(self, self.before)
                self.before = analytics.snapshot(self.data.get("tasks"))
        return receipt

    def commit(self):
        """dmalis/shepherdr#599: the list written and confirmed on disk, with the next revision and a new operation id."""
        self.claim()
        d = self.data
        before = {k: d[k] for k in ("revision", "operation_id") if k in d}
        rev = d.get("revision")
        rev = (rev if type(rev) is int and rev > 0 else 0) + 1
        op = uuid.uuid4().hex
        d["revision"], d["operation_id"] = rev, op
        text = self.text()
        try:
            durable.replace(self.path, text + "\n", self.top())
        except durable.Failed as e:
            why = e.err.strerror or str(e.err)
            if e.replaced:
                self.failed = durable.NotConfirmed(
                    f"Save not confirmed: the task list for {self.loc['name']} was written ({self.path}), but couldn't be "
                    f"confirmed on disk ({why}), so a crash could still lose it. Revision {rev}, operation {op}. "
                    f"{OUTSIDE}", rev, op)
            else:
                d.pop("revision", None)
                d.pop("operation_id", None)
                d.update(before)
                # what is on disk, read now (another command may have saved it since this one did)
                now_rev = (read_list(self.path) or {}).get("revision") if os.path.exists(self.path) else None
                last = durable.receipts.get(self.path)
                kept = ("this change wasn't kept, and the list on disk is as it was"
                        + (f" (revision {now_rev})" if type(now_rev) is int else "")
                        + (f"; this command's earlier save of it (revision {last[0]}) was confirmed before this one"
                           if last else ", with nothing this command changed in it"))
                self.failed = durable.NotSaved(
                    f"Not saved: the task list for {self.loc['name']} couldn't be written ({why}): {kept}. {OUTSIDE}")
            raise self.failed
        self.dirty, self.read_as = False, text
        self.receipt = durable.receipts[self.path] = (rev, op)
        return self.receipt

    def confirm(self):
        try:
            durable.confirm(self.path, self.top())
        except OSError as e:
            d = self.data
            self.failed = durable.NotConfirmed(
                f"Save not confirmed: the task list for {self.loc['name']} ({self.path}) couldn't be confirmed on disk "
                f"({e.strerror or e}), so what it shows may still be lost in a crash. {OUTSIDE}",
                d.get("revision"), d.get("operation_id"))
            raise self.failed

    def top(self):
        return sync_top(self.path)

    # ---- the archive (above): set aside, found and listed --------------------------------------------------------

    def settle_archive(self):
        """What a save owes the list's archive: each archived Done task nothing here still reads in the list, out to its
        archive (the archive's rule above; only with the switch on), and each task this open held in the list that is no
        longer in it (removed), out of the archive too, whose old record must not come back (the switch on or off).
        Set aside is appended. A removal rewrites the archive whole under a new name (synced before the list names it;
        the old file goes after the list is saved), in the one format the install tag before this reads: no line only
        this version understands. A set-aside write that fails keeps the tasks in the list, said on stderr; a removal
        that can't be written fails the save (NotSaved), so a removed task is never left readable."""
        from .news import owes   # what the news pass still has to tell reads the task in its list
        tasks, t0 = self.data["tasks"], now()
        live = {t.get("id") for t in tasks if isinstance(t, dict)}
        removed = {n for n in self.live_seen - live if type(n) is int}
        waited = waited_on(tasks)
        out = [t for t in tasks if isinstance(t, dict) and type(t.get("id")) is int and t.get("state") == TaskState.DONE
               and type(t.get("archived")) in (int, float) and t0 - t["archived"] >= SET_ASIDE_AFTER and t["id"] not in waited
               and not owes(t)] if archive_on() else []
        named = "archive" in self.data
        if not out and not (named and removed):
            self.live_seen = live
            return
        self.data.setdefault("archive", f".archive-{uuid.uuid4().hex[:12]}.jsonl")
        f = archive_file(self.path, self.data)
        try:
            kept = read_archive(self.path, self.data)
        except Fail:
            if not named:
                self.data.pop("archive")
            return   # never written over: its readers say why
        drop = removed & set(kept)
        if drop:
            self.rewrite_archive(f, [t for n, t in kept.items() if n not in drop] + out)
        else:
            # a record the committed part holds as it is (confirmed on disk before it was committed) isn't written
            # again; the rest goes past the committed end, where anything left (never committed, nor maybe synced) is
            # cut first
            lines = "".join(json.dumps({"task": t}, separators=(",", ":")) + "\n" for t in out if kept.get(t["id"]) != t)
            try:
                end = durable.append(f, lines, archive_len(self.data), self.top())
            except OSError as e:
                if not named:
                    self.data.pop("archive")
                if out:
                    print(f"Kept in the task list for {self.loc['name']}: {len(out)} archived task(s) couldn't be written "
                          f"to its archive ({e.strerror or e}).", file=sys.stderr)
                return
            self.data["archive_len"] = end   # committed with the list's save, in the same replace
        gone = {id(t) for t in out}
        tasks[:] = [t for t in tasks if id(t) not in gone]
        self.live_seen = {t.get("id") for t in tasks if isinstance(t, dict)}

    def rewrite_archive(self, old, records):
        """The archive as exactly `records`, in a new file the list is to name (synced first: a crash before the list is
        saved leaves the old one named, untouched); the old file is removed once the list is saved (retire_archive)."""
        body = "".join(json.dumps({"task": t}, separators=(",", ":")) + "\n" for t in records)
        name = f".archive-{uuid.uuid4().hex[:12]}.jsonl"
        new = os.path.join(os.path.dirname(self.path), name)
        try:
            durable.write(new, body, sync=True, private=True)
        except OSError as e:
            self.failed = durable.NotSaved(
                f"Not saved: the task list for {self.loc['name']} couldn't take a removed task out of its archive "
                f"({e.strerror or e}): nothing was changed. {OUTSIDE}")
            raise self.failed
        self.swapped = (old, new, self.data.get("archive"), self.data.get("archive_len"))
        self.data["archive"], self.data["archive_len"] = name, len(body.encode("utf-8"))

    def retire_archive(self, saved):
        """After the list is saved (or not): the archive file it no longer names goes, the other way round when the
        save failed: the new one was never named."""
        old, new, was, was_len = self.swapped
        self.swapped = None
        gone = old if saved else new
        if not saved:
            self.data["archive"] = was
            if was_len is None:
                self.data.pop("archive_len", None)
            else:
                self.data["archive_len"] = was_len
        try:
            os.remove(gone)
        except OSError:
            pass

    def bring_back(self, n):
        """Task n, set aside in the archive, back in this list (where a change to it is saved) -> it; None when it
        isn't there."""
        t = {x["id"]: x for x in set_aside_tasks(self.path, self.data)}.get(n) if self.data.get("archive") else None
        if t is not None:
            self.data["tasks"].append(t)
            self.live_seen.add(n)
        return t

    def archived_tasks(self):
        """Every archived task of this list: in it, and set aside in its archive."""
        return [t for t in self.data["tasks"] if isinstance(t, dict) and t.get("archived")] + (
            set_aside_tasks(self.path, self.data) if self.data.get("archive") else [])

    def archived_count(self):
        return len(self.archived_tasks())

    def bound(self, text):
        """The size bound: a list past LIST_BOUND says so (saved all the same: never refused), with what fills it and
        what happens to it: its archived tasks (held in the list while the Task archive switch is off or the rollback
        can't fold the archive back, else set aside a day after), and its Done tasks, archived by the archive pass
        (archive.py) after the folder's Archive after (days), tasks.archive_after, the same settings_for read. It names
        that setting by its words and key, changed through the Assistant (the web app's Settings has no row for it yet),
        and the switch by its page, Settings › Plugins, only when it is what holds them."""
        if len(text) <= LIST_BOUND:
            return
        from .archive import archive_after_ms, archive_day
        from .settings import settings_for
        tasks = [t for t in self.data["tasks"] if isinstance(t, dict)]
        archived = sum(1 for t in tasks if t.get("archived"))
        ms = archive_after_ms(settings_for(self)["tasks"].get("archive_after"))
        days, waited = (ms or 0) // 86400000, waited_on(tasks)
        unarchived_done = [t for t in tasks if t.get("state") == TaskState.DONE and not t.get("archived")]
        dated = [d for d in (archive_day(t, ms, waited) for t in unarchived_done) if d is not None]
        waiting = unarchived_done if not ms else dated
        stay = len(unarchived_done) - len(dated) if ms else 0
        opened = archive_on()
        setting = "Archive after (days), tasks.archive_after: your Assistant changes it"
        said = [f"The task list for {self.loc['name']} is {len(text) / 1048576:.1f} MB, past its "
                f"{LIST_BOUND / 1048576:g} MB bound."]
        if archived and not opened:
            said.append(f"Its {archived} archived task{'s stay' if archived != 1 else ' stays'} in it while Task archive "
                        "is off (Settings › Plugins).")
        if waiting:
            n = f"{len(waiting)} Done task{'s are' if len(waiting) != 1 else ' is'}"
            if days:
                first = min(dated)
                lt = time.localtime(first / 1000)
                when = f"on {lt.tm_mday} {time.strftime('%b', lt)}" if first > now() else "due now"
                said.append(f"{n} archived {days} day{'s' if days != 1 else ''} after they're done, the first {when} "
                            f"({setting}).")
            else:
                said.append(f"{n} never archived: Archive after is off ({setting}).")
        if stay:
            said.append(f"{stay} {'more ' if waiting else ''}Done task{'s stay' if stay != 1 else ' stays'}: unarchived "
                        "by you, waited on by an open task, or a follow-up still offered.")
        if opened:
            said.append("Its archived tasks leave the list a day after they're archived.")
        print(" ".join(said), file=sys.stderr)

    @contextmanager
    def released(self):
        """The lock let go while slow work outside the list runs (#1007: a git push through the repo's
        pre-push hook can take many minutes, and every other command here waited on it): what changed
        is saved first, and the list read again after, since others may have changed it meanwhile.
        Each task's dict stays the same object, updated in place, so a caller's `t` sees the new state.
        Never inside a loop over the tasks (the list itself is a new one after).
        dmalis/shepherdr#599: let go only once what changed is confirmed on disk; read again, a list that is gone,
        unreadable or another folder's now ends this open (NotSaved), never written over with what it held."""
        if self.failed:
            raise self.failed
        if not (self.lock and self.write):
            yield
            return
        held = list(self.data.get("tasks") or [])   # the save may set some aside: the caller still holds them
        self.save()
        had, pid = os.path.exists(self.path), self.data.get("project_id")
        if self.holding:
            durable.let_go(True)   # what it said so far is confirmed now; what runs meanwhile says its own
        self.lock.release()
        try:
            yield
        finally:
            self.lock.take()
            if self.holding:
                durable.hold()
            why, fresh, gone = None, None, False
            try:
                with open(self.path) as f:
                    fresh = json.load(f)
            except FileNotFoundError:
                gone = True
                why = "was removed" if had else None   # else: nothing there before or now, an unchanged first open
            except OSError as e:
                why = f"can't be read ({e.strerror or e})"
            except ValueError:
                why = "isn't valid JSON"
            if not (gone or why) and not is_task_list(fresh):   # whatever it holds (null too) once read
                why = "isn't a task list"
            elif not (gone or why) and (fresh["folder"] != self.loc["folder"] or pid and fresh.get("project_id") != pid):
                why = "now belongs to another folder"
            if why:
                if not os.path.isdir(self.loc["folder"]):
                    why = "moved with its folder"
                self.failed = durable.NotSaved(
                    f"Not saved: the task list for {self.loc['name']} ({self.path}) {why} while this command let it go "
                    f"for slow work, so nothing it did after that was saved (what it saved before is kept). {OUTSIDE}")
                raise self.failed
            if fresh is not None:
                mine = {t.get("id"): t for t in held if isinstance(t, dict)}
                tasks = []
                for t in fresh["tasks"]:
                    old = mine.get(t.get("id")) if isinstance(t, dict) else None
                    if old is not None:
                        old.clear()
                        old.update(t)
                        t = old
                    tasks.append(t)
                # one the caller holds that the save before the release set aside: back in the list, so the caller's
                # `t` is still the list's and what it changes next is saved
                have = {t.get("id") for t in tasks if isinstance(t, dict)}
                if fresh.get("archive") and any(i not in have for i in mine):
                    aside = {t["id"]: t for t in set_aside_tasks(self.path, fresh)}
                    for i, old in mine.items():
                        if i not in have and i in aside:
                            old.clear()
                            old.update(aside[i])
                            tasks.append(old)
                fresh["tasks"] = tasks
                self.data.clear()
                self.data.update(fresh)
                self.live_seen = {t.get("id") for t in tasks if isinstance(t, dict)}
                # what others changed meanwhile, they recorded themselves
                self.before = analytics.snapshot(tasks)
                # what is on disk now: anything the caller changes after this is saved on the way out (save())
                self.read_as = self.text()

    def __exit__(self, kind, value=None, *_):
        said = not (kind and issubclass(kind, durable.SaveError))
        try:
            # dmalis/shepherdr#235: a refusal that changed the list on purpose (triage_fix.Refused) keeps the change
            if kind is None or getattr(value, "save_store", False):
                self.save()
        except durable.SaveError:
            said = False
            raise
        finally:
            self.let_go()
            if self.holding:
                # dmalis/shepherdr#599: what the command said is said now, after its last list's save, or never
                self.holding = False
                durable.let_go(said)
        if kind is None and self.new_prefix:
            # A list that just got its prefix: its running tasks' tabs say it too.
            retag_tabs(self)

    def key(self, task):
        return f"{self.slug}#{task['id']}"

    @property
    def prefix(self):
        return self.data.get("prefix") or auto_prefix(os.path.basename(self.loc["folder"]))

    def ref(self, task):
        """Its hidden key, HAT-4: what commands, links and tags carry. Never shown to the person (SHEP-322):
        people and agents' words name a task by its title (name())."""
        return f"{self.prefix}-{task['id']}"

    def name(self, task):
        """What people and agents call it: its title, in quotes ("Fix login")."""
        return quoted(task.get("title"))

    def find(self, ref):
        """A task by its key (HAT-4, 4, #4, a label's key), else by its title: the exact title, else a unique part of
        one (SHEP-322). Two or more that fit are refused with each listed, never a guess."""
        try:
            pre, n = parse_ref(ref)
        except Fail:
            pre = n = None
        if n is not None and (not pre or pre == self.prefix):
            for t in self.data["tasks"]:
                if t["id"] == n:
                    return t
            t = self.bring_back(n)   # set aside in the archive: back in the list, where a change to it is saved
            if t is not None:
                return t
        # by title over the list and its archive at once, so an exact title set aside wins over a part of a live one's
        aside = set_aside_tasks(self.path, self.data) if self.data.get("archive") else []
        hits = by_title(self.data["tasks"] + aside, ref)
        if len(hits) == 1:
            return self.bring_back(hits[0]["id"]) if any(hits[0] is x for x in aside) else hits[0]
        if hits:
            raise Fail(f"{len(hits)} tasks here fit {quoted(ref)}, so nothing was done. Name one by its key (for commands "
                       f"only; never say it to the person) or its full title:\n" +
                       "\n".join(f"  {self.ref(t)}  {t.get('state', 'todo'):<8} {' '.join(str(t.get('title') or '').split())}"
                                  for t in hits[:12]) + (f"\n  … and {len(hits) - 12} more" if len(hits) > 12 else ""))
        raise Fail(f"No task {quoted(ref)} in {self.loc['folder']}.")

    def claim(self):
        """A new list's prefix kept under the keys lock (pick_prefix()) before any key with it is said or saved."""
        if self.unclaimed:
            self.data["prefix"] = pick_prefix(self.loc["folder"], self.path, claim=True, want=self.data.get("prefix"))
            self.unclaimed = False

    def new(self, title, prompt="", mode="here"):
        self.claim()
        d = self.data
        if d["next"] == 1 and not d["tasks"] and d.get("kind") == "repo":
            d["next"] = peer_next(d["folder"], d.get("project_id"))
        t = {"id": d["next"], "title": title, "prompt": prompt, "mode": mode, "state": TaskState.TODO.value,
             "created": now(), "agents": []}
        d["next"] += 1
        d["tasks"].append(t)
        self.dirty = True
        return t

    # The Tasks panel's old lists: <repo>/.git/shepherdr-tasks.json, and data/tasks/<slug>.json in the
    # app's home for folders outside git. Read once, then set aside as *.migrated.
    def migrate(self):
        from .layout import is_root
        if is_root():   # a channel's root has no old data: the old list in a repo's .git stays as it is (#848)
            return
        old = []
        if self.loc["common"]:
            old.append(os.path.join(self.loc["common"], "shepherdr-tasks.json"))
        old.append(os.path.join(LEGACY, re.sub(r"[^\w.-]+", "_", "local" + self.loc["folder"]) + ".json"))
        for p in old:
            if not os.path.isfile(p):
                continue
            try:
                with open(p) as f:
                    items = json.load(f).get("tasks") or []
            except (OSError, ValueError):
                continue
            for o in items:
                if not isinstance(o, dict) or not o.get("title"):
                    continue
                state = {"started": "running", "complete": "done"}.get(o.get("state"), "todo")
                t = self.new(o["title"], o.get("prompt") or "", "here")
                t.update(state=state, created=o.get("created") or now(), legacy_id=o.get("id"))
                if o.get("started"):
                    t["started"] = o["started"]
                if o.get("completed"):
                    t["done_at"] = o["completed"]
                if o.get("terminal"):
                    a = {"address": o["terminal"], "agent": o.get("agent") or "", "at": o.get("started") or now()}
                    k = hc_json("get", o["terminal"])
                    if k and k.get("state") == "live":
                        # Still running: label it so it shows as this task's agent.
                        run(["hc", "label", o["terminal"], f"shepherdr.task={self.key(t)}"])
                        labels = k.get("labels") or {}
                        t["space"], t["tab"] = labels.get("shepherdr.space"), labels.get("shepherdr.tab")
                        pid = (k.get("foreground") or {}).get("pid")
                        sid, log = session_of(pid) if pid and agent_running(k) else (None, None)
                        if sid:
                            a["session"], a["log"] = sid, log
                    t["agents"].append(a)
            durable.move(p, p + ".migrated")
            self.dirty = True


def open_store(args, write=True, wait=None):
    """The list a command works on: --folder's, else the one whose prefix the id names (HAT-4
    from anywhere), else the current folder's."""
    folder = getattr(args, "folder", None)
    ref = getattr(args, "id", None)
    if not folder and ref:
        m = re.fullmatch(r"([A-Za-z]+[0-9]*)-[Aa]?[0-9]+", str(ref).strip())
        if m:
            folder = prefixes_in_use().get(m.group(1).upper())
            if folder and not os.path.isdir(folder):
                here = locate(None)
                candidate = read_list(store_path(here["folder"])[1])
                if is_task_list(candidate) and candidate.get("prefix") == m.group(1).upper():
                    folder = here["folder"]
    return Store(locate(folder), write, wait)


def is_task_list(d):
    """THE rule for what in STORE is a folder's task list: a JSON object with a string "folder"
    and a list "tasks". Everything else there (shepherdr-task's own .news.json, .seen.json, ...; some
    are lists) is skipped. A list's slug can start with a dot (~/.config/x: .config-x.json), so
    names can't tell them apart. The panels' copy of this rule: lib/tasklists.js."""
    return isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list)


def store_files(folder=None):
    """`folder`'s list path, or every task list in STORE (see is_task_list)."""
    if folder:
        return [store_path(locate(folder)["folder"])[1]]
    return [p for p in list_paths() if is_task_list(read_list(p))]


def list_paths():
    """Every file in STORE that may be a task list (a .json name), unread: store_files reads each to keep the lists,
    the owner's memory (owner.Memory) parses each once and keeps what it read."""
    names = sorted(f for f in os.listdir(STORE) if f.endswith(".json")) if os.path.isdir(STORE) else []
    return [os.path.join(STORE, f) for f in names]


def other_repo_words(path, d, pid):
    """dmalis/shepherdr#599: the refusal when the list d (at path) names its repo (project_id, SHEP-141) and the repo
    in its folder now isn't it (another id, or none: a repo put there since); None when it is, or the list is from
    before ids (it keeps its folder's repo, as before). Never mixed."""
    theirs = d.get("project_id") if isinstance(d, dict) else None
    if not theirs or pid == theirs:
        return None
    folder, q = d.get("folder"), shlex.quote
    return (f"The task list for {folder} ({path}) is another repo's: the one that was in this folder before (its "
            "shepherdr.id isn't this repo's). Nothing was changed. If this is that same project (cloned again), give "
            f"it that id: git -C {q(folder)} config --local shepherdr.id {q(theirs)}. Else move that repo back here, or "
            "move its list out of the way. Then try again.")


def read_list(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
