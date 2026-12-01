"""Where a folder's tasks live (~/.herdr/tasks/<slug>.json) and the locked Store that edits them."""

import errno
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager

from . import analytics, durable
from .base import beside_store, Fail, git, hc_json, HOME, LEGACY, now, run, STORE
from .settings import settings_for
from .agents import agent_running, live_agents, live_helpers
from .sessions import session_of
from .launch import retag_tabs
from .layout import PY

ARTIFACTS = beside_store("artifacts", "artifacts")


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


def folder_store_path(folder, root, pid=None):
    """The filename for a folder, disambiguated when two paths produce the same slug."""
    slug = slug_of(folder)
    p = os.path.join(root, slug + ".json")
    data = read_list(p)
    if isinstance(data, dict) and data.get("folder") not in (None, folder):
        if not pid or data.get("project_id") != pid or os.path.isdir(data["folder"]):
            slug = f"{slug}-{hashlib.sha1(folder.encode()).hexdigest()[:6]}"
            p = os.path.join(root, slug + ".json")
    return slug, p


def resolve_store(folder):
    """Canonical task list and, when the repo moved, the older file it still lives in."""
    pid = project_id(folder) if os.path.exists(os.path.join(folder, ".git")) else None
    slug, path = folder_store_path(folder, STORE, pid)
    data = read_list(path)
    if is_task_list(data) and data["folder"] == folder:
        return slug, path, None
    if pid:
        for p in store_files():
            d = read_list(p)
            if is_task_list(d) and d.get("project_id") == pid and (
                    d["folder"] == folder or not os.path.isdir(d["folder"])):
                return slug, path, p
    return slug, path, None


def store_path(folder):
    slug, path, old = resolve_store(folder)
    return (os.path.basename(old)[:-5], old) if old else (slug, path)


def lock_path(path):
    return os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".lock")


def write_list(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")
    os.replace(tmp, path)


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
            f = locks.enter_context(open(lock_path(path), "a"))
            fcntl.flock(f, fcntl.LOCK_EX)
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


# ---- the archive (dmalis/shepherdr#821) -------------------------------------------------------------------------------
# A busy repo's list grew past 8 MiB in days: every done task kept its whole record (brief, reviews, pull request text)
# in the live list. Now a done task keeps a light row in the list (its long texts, KEPT_APART, left out), and its whole
# record lives in the archive, a folder beside the list (.archive/<slug>/<id>.json, one file a task). An archived Done
# task leaves the list: the list names it under OUT, and its file holds it. The list alone says which tasks are in it,
# light or whole, and which left (OUT): a file is only ever read for a light row's long texts or for an id under OUT,
# so a save is one commit, the list's replace. The files are written first and let go after, and each holds the whole
# record, valid whether the list's replace happens or not: a failed save, in either direction, loses nothing, and a
# leftover file is never read. A light row whose file can't be read keeps its mark (and its file is never let go), so a
# later save never drops the reference.
# A done task stays in the list while something here still reads it there (still_needed()): a task that comes after
# it, or news about it not told yet. The Store puts each task back together when it opens a list, and read_list() when
# it reads one; the Store alone writes the archive (save()). The service reads the same files (core/tasklists.js,
# READ_CHANGES).
# Turned down: one archive file a list (every open would read every task ever archived), lazy loading (hundreds of
# readers use a done task's fields; each would have to ask for it), and the folder's listing as what left the list
# (a leftover file would come back as a task).
KEPT_APART = ("prompt", "reviews", "review_launches", "pr_body", "details", "shepherdr_update", "review_reviewer",
              "vision_note", "brief_review", "agents_md", "pr_note")
IN_ARCHIVE = "in_archive"   # a light row's mark: its whole record is in its archive file
OUT = "archive"             # the list's key: the ids of archived tasks that left it, each whole in its file


def archive_dir(path):
    """The archive beside the list at path: one file a task."""
    return os.path.join(os.path.dirname(path), ".archive", os.path.basename(path)[:-5])


def archive_file(path, task_id):
    return os.path.join(archive_dir(path), f"{task_id}.json")


def archived_ids(path):
    """The ids that have a file in the list's archive (left over ones too: only the list says which are read)."""
    try:
        names = os.listdir(archive_dir(path))
    except OSError:
        return []
    return [int(n[:-5]) for n in names if n.endswith(".json") and n[:-5].isdigit()]


def out_ids(d):
    """The ids list d says left it, archived (OUT)."""
    return [i for i in (d or {}).get(OUT) or [] if type(i) is int]


def _read_record(path, task_id):
    """(the record in its archive file, its text) or (None, None)."""
    try:
        with open(archive_file(path, task_id)) as f:
            text = f.read().rstrip("\n")
        rec = json.loads(text)
    except (OSError, ValueError):
        return None, None
    ok = isinstance(rec, dict) and rec.get("id") == task_id and isinstance(rec.get("title"), str)
    return (rec, text) if ok else (None, None)


def put_together(path, d):
    """The light rows of list d (read from path) made whole from the archive, in place: -> ({id: file text} read,
    [ids whose file couldn't be read]). The list wins: only the long texts come from the file. A row whose file
    couldn't be read keeps its mark."""
    kept, missing = {}, []
    for t in d.get("tasks") or []:
        if not (isinstance(t, dict) and t.get(IN_ARCHIVE)):
            continue
        rec, text = _read_record(path, t.get("id"))
        if rec is None:
            missing.append(t.get("id"))
            continue
        del t[IN_ARCHIVE]
        kept[t["id"]] = text
        t.update({k: rec[k] for k in KEPT_APART if k in rec and k not in t})
    return kept, missing


def as_out(rec):
    """A record read for an id the list says left it, archived: archived, whatever its file says (the list wins: an
    unarchive whose list wasn't saved is not one)."""
    if not rec.get("archived"):
        rec["archived"] = rec.get("done_at") or 1
    return rec


def archived_records(path, ids):
    """The archived tasks with these ids (ids the list says left it), whole: {id: (record, file text)}; one whose file
    can't be read is left out."""
    out = {}
    for i in sorted(ids):
        rec, text = _read_record(path, i)
        if rec is not None:
            out[i] = (as_out(rec), text)
    return out


def archived_task(path, d, task_id):
    """The archived task with this id that left list d (read from path), whole; None when d doesn't say it left."""
    if task_id not in out_ids(d):
        return None
    rec, _ = _read_record(path, task_id)
    return as_out(rec) if rec is not None else None


def still_needed(t, after):
    """A done task stays in the list while something here still reads it there: a task that comes after it (after:
    their ids), or news about it not told yet (news.py's pass reads only the list)."""
    from .news import accept_failed, untold
    from .queue_owed import untold as queue_untold
    from .wait_record import open_wait
    return (t["id"] in after or bool(t.get("ask_closed")) or bool(open_wait(t)) or untold(t) or accept_failed(t)
            or queue_untold(t))


def split(tasks):
    """A list's tasks as saved: (the list's rows, {id: whole record for its archive file}, [ids that leave it])."""
    after = {i for t in tasks if isinstance(t, dict) and t.get("state") != "done" for i in t.get("after") or []}
    rows, files, out = [], {}, []
    for t in tasks:
        if not isinstance(t, dict) or t.get("state") != "done" or type(t.get("id")) is not int or t.get(IN_ARCHIVE):
            rows.append(t)   # (still marked: its file couldn't be read, so its row keeps the reference as it was)
            continue
        files[t["id"]] = t
        if t.get("archived") and not still_needed(t, after):
            out.append(t["id"])
        else:
            rows.append({**{k: v for k, v in t.items() if k not in KEPT_APART}, IN_ARCHIVE: True})
    return rows, files, out


def record_text(rec):
    return json.dumps(rec, separators=(",", ":"))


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
    """{prefix: folder} for every folder's tasks on this machine, but `skip` (a list's path)."""
    out = {}
    for path in store_files():
        d = read_list(path) if path != skip else None
        if is_task_list(d) and d.get("prefix"):
            out[d["prefix"]] = d.get("folder")
    return out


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


def open_lock(path):
    """(a list's lock file, writable): opened to write, else, where nothing can be written (a
    read-only sandbox: a Codex reviewer's, #841), to read (a shared lock still works on it), else
    None when it doesn't exist yet."""
    try:
        return open(path, "a"), True
    except OSError as e:
        if e.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
            raise
    try:
        return open(path), False
    except OSError:
        return None, False


class OtherRepo(Fail):
    """dmalis/shepherdr#599: the list kept for this folder names another repo (other_repo_words())."""


class Busy(Fail):
    """The list's lock not free within a change's wait."""


# dmalis/shepherdr#599: a save's failure is only about the task list
OUTSIDE = ("Anything this command already did outside the list (git, GitHub, an agent) still stands. Look at the "
           "task (shepherdr-task show) before running it again.")


def progress_dir(path):
    """#1490: where status lines wait while their list is busy: one file per task, the newest replacing the last."""
    return os.path.join(STORE, "." + os.path.basename(path) + ".progress")


def queue_progress(path, task_id, progress):
    """A status line kept for the list's next holder (Store.save()), since its lock is held now."""
    d = progress_dir(path)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{task_id}.{os.getpid()}.tmp")
    with open(tmp, "w") as f:
        json.dump({"id": task_id, "progress": progress}, f)
        # dmalis/shepherdr#474: on disk before the worker is told it was kept
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(d, f"{task_id}.json"))
    sync_dir(d)


def sync_dir(d):
    """A rename or a removal in d on disk (a machine that crashes after it keeps it)."""
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class Store:
    """One folder's tasks, locked while open. `with Store(loc) as s: s.data[...]; s.dirty = True`.
    write: True (refused where nothing can be written), False (read only), or "try" (a read that
    saves what it learns when it can: show, list)."""

    def __init__(self, loc, write=True, wait=None):
        self.loc, self.write, self.best_effort = loc, bool(write), write == "try"
        self.slug, self.path, self.moved = resolve_store(loc["folder"])
        self.dirty = self.read_only = False
        self.read_as = None   # the list as read or saved last (save() writes when it differs)
        self.kept = {}   # dmalis/shepherdr#821: {task id: its archive file's text, as read or written last}
        self.out = set()   # the ids the list says left it, archived (OUT), not among this open's tasks
        self.missing = []  # light rows whose archive file couldn't be read (still marked)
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
        self.lock, can = open_lock(lock_path(self.path))
        if not can:
            if self.write and not self.best_effort:
                if self.lock:
                    self.lock.close()
                raise Fail(f"Can't change the task list here: {STORE} is read-only (a sandbox?). Run this outside it.")
            self.write, self.read_only = False, True
        # #1130: a read never waits for the lock. Every save replaces the list whole (os.replace), so a read sees the old
        # list or the new one, never half: a plain read takes no lock, and one that would save what it learns (show,
        # list) saves only when the lock is free now; else it reads like any other. A change waits, up to `wait`.
        if self.lock and not self.write:
            self.lock.close()
            self.lock = None
        elif self.lock:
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
                if is_task_list(self.data):
                    self.out = set(out_ids(self.data))
                    self.kept, self.missing = put_together(source, self.data)
                if source != self.path:
                    self.slug, self.path = os.path.basename(source)[:-5], source
            except FileNotFoundError:
                self.data = (read_list(self.path) if source != self.path else None) or {}
                self.out = set(out_ids(self.data))
            except ValueError:
                raise Fail(f"{self.path} isn't valid JSON. Fix it first.")
            except OSError as e:
                # dmalis/shepherdr#599: only a list that isn't there is new; one that can't be read is never written over
                raise Fail(f"Can't read {source} ({e.strerror or e}). Fix it first.")
            if isinstance(self.data, dict):
                self.data.pop(OUT, None)   # said again on each save (as_saved())
        except BaseException:
            if self.lock:
                self.lock.close()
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
        self.new_prefix = False
        if self.write and self.loc["kind"] == "repo" and not d.get("project_id"):
            pid = project_id(self.loc["folder"], make=True)
            if pid:
                d["project_id"] = pid
                self.dirty = self.dirty or os.path.exists(self.path)
        if self.write:
            self.migrate()
            if not d.get("prefix"):
                # Its id prefix, unique on this machine; lists made before prefixes get one too.
                taken, base = prefixes_in_use(self.path), auto_prefix(os.path.basename(self.loc["folder"]))
                n = 1
                while (base if n == 1 else f"{base}{n}") in taken:
                    n += 1
                d["prefix"] = base if n == 1 else f"{base}{n}"
                self.dirty = self.new_prefix = bool(d["tasks"]) or os.path.exists(self.path)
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
            self.lock.close()
            self.lock = None
            self.slug, self.path, self.moved = resolve_store(self.loc["folder"])
            self.lock, can = open_lock(lock_path(self.path))
            if not can:
                if self.lock:
                    self.lock.close()
                    self.lock = None
                raise Fail(f"Can't change the task list here: {STORE} is read-only (a sandbox?). Run this outside it.")
            self.take_lock()
        self.lock.close()
        self.lock = None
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
            self.lock.close()
            self.lock = None
            raise Fail(f"Can't read {self.path} ({e.strerror or e}). Fix it first.")
        folder = d.get("folder") if isinstance(d, dict) else None
        if not isinstance(folder, str):
            return True
        pid = project_id(self.loc["folder"]) if os.path.exists(os.path.join(self.loc["folder"], ".git")) else None
        if folder == self.loc["folder"]:
            why = other_repo_words(self.path, d, pid)
            if why:
                self.lock.close()
                self.lock = None
                raise OtherRepo(why)
            return True
        # the same repo, its old folder gone: its own list, moved with it (folder_store_path())
        return bool(pid) and d.get("project_id") == pid and not os.path.isdir(folder)

    def move(self, source):
        """Move under both locks. A reader can still use the old file until the move completes."""
        if source == self.path:
            self.move_locked(source)
            return
        lock, can = open_lock(lock_path(source))
        if not can:
            if lock:
                lock.close()
            raise Fail("Can't move the old task list here: it is read-only.")
        with lock:
            flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if self.best_effort else 0)
            try:
                fcntl.flock(lock, flags)
            except BlockingIOError:
                self.write = False
                return
            self.move_locked(source)

    def move_locked(self, source):
        try:
            with open(source) as f:
                d = json.load(f)   # as saved: light rows and OUT moved as they are, with their archive
        except (OSError, ValueError):
            d = None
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
            # dmalis/shepherdr#821: its archive copied first, each file confirmed, so the list never names files that
            # aren't beside it; the old one is let go only once the list has moved (a move cut short and tried again
            # still reads every file where its list is)
            self.copy_archive(source)
            os.replace(source, self.path)
            shutil.rmtree(archive_dir(source), ignore_errors=True)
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
        return self.as_saved()[0]

    def as_saved(self):
        """dmalis/shepherdr#821: (the list's text as saved, {id: archive file text} for each file that differs from what
        is on disk, [ids whose file goes]: tasks back in the list whole, or removed; {ids whose file the list reads})."""
        tasks = self.data.get("tasks") or []
        rows, files, out = split(tasks)
        here = {t.get("id") for t in tasks if isinstance(t, dict)}
        out = sorted(set(out) | (self.out - here))   # an archived task not read in this open stays where it is
        text = json.dumps({**self.data, "tasks": rows, **({OUT: out} if out else {})}, separators=(",", ":"))
        files = {i: record_text(rec) for i, rec in files.items()}
        reads = set(files) | set(out) | {t.get("id") for t in rows if isinstance(t, dict) and t.get(IN_ARCHIVE)}
        return (text, {i: x for i, x in files.items() if self.kept.get(i) != x},
                [i for i in self.kept if i not in reads], reads)

    def archived_tasks(self):
        """dmalis/shepherdr#821: every archived task that left the list, whole, now among this open's tasks (a change to
        one is saved as any other)."""
        for rec, text in archived_records(self.path, self.out).values():
            self.pull(rec, text)
        return [t for t in self.data["tasks"] if isinstance(t, dict) and t.get("archived")]

    def pull(self, rec, text):
        """An archived task read from the archive, among this open's tasks: as if it had been read with the list (not
        new to analytics)."""
        self.data["tasks"].append(rec)
        self.kept[rec["id"]] = text
        self.out.discard(rec["id"])
        if self.before is not None:
            self.before.update(analytics.snapshot([rec]))

    def archived_left(self):
        """How many archived tasks have left the list and aren't among this open's tasks (read without opening them)."""
        return len(self.out)

    def copy_archive(self, source):
        """A move's archive (the list at source's), copied beside self.path, each file confirmed on disk."""
        for i in archived_ids(source):
            try:
                with open(archive_file(source, i)) as f:
                    text = f.read()
            except OSError:
                continue
            os.makedirs(archive_dir(self.path), exist_ok=True)
            try:
                durable.replace(archive_file(self.path, i), text, self.top())
            except durable.Failed as e:
                raise Fail(f"Can't move the task list for {self.loc['name']}: its archive couldn't be copied "
                           f"({e.err.strerror or e.err}). The old list is where it was. {OUTSIDE}")

    def file_away(self, files):
        """The archive's changed files written, each confirmed on disk, before the list (dmalis/shepherdr#821)."""
        if files:
            os.makedirs(archive_dir(self.path), exist_ok=True)
        for i, text in files.items():
            try:
                durable.replace(archive_file(self.path, i), text + "\n", self.top())
            except durable.Failed as e:
                self.failed = durable.NotSaved(
                    f"Not saved: the task list for {self.loc['name']} couldn't be saved: its archive "
                    f"({archive_dir(self.path)}) couldn't be written ({e.err.strerror or e.err}). The list on disk is as "
                    f"it was. {OUTSIDE}")
                raise self.failed
            self.kept[i] = text

    def let_go_of(self, ids):
        """Archive files no longer needed, once the list that holds their tasks whole (or without them) is saved."""
        for i in ids:
            try:
                os.remove(archive_file(self.path, i))
            except FileNotFoundError:
                pass
            except OSError:
                continue   # still there: the list wins over it, and a later save tries again
            self.kept.pop(i, None)

    def take_lock(self):
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            pass
        if self.best_effort:
            self.lock.close()
            self.lock, self.write = None, False
            return
        if self.wait is None:
            fcntl.flock(self.lock, fcntl.LOCK_EX)
            return
        end = time.time() + self.wait
        while True:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.time() >= end:
                    self.lock.close()
                    self.lock = None
                    raise Busy(f"Not saved: busy, try again. The task list for {self.loc['name']} is busy: another "
                               f"shepherdr-task has held it for over {self.wait:g} s (the scheduler, or a slow command), so "
                               "nothing was changed. Try again in a minute.")
                time.sleep(0.2)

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
            if isinstance(p, dict) and t.get("state") in ("running", "ready") and (said > shown or said == shown and not left):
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
        text, files, gone, reads = self.as_saved()
        wrote = self.dirty or text != self.read_as or bool(files) or bool(gone)
        receipt = None
        if wrote:
            receipt = self.commit()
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
        d = self.data
        before = {k: d[k] for k in ("revision", "operation_id") if k in d}
        rev = d.get("revision")
        rev = (rev if type(rev) is int and rev > 0 else 0) + 1
        op = uuid.uuid4().hex
        d["revision"], d["operation_id"] = rev, op
        text, files, gone, reads = self.as_saved()
        try:
            self.file_away(files)
        except durable.SaveError:
            d.pop("revision", None)
            d.pop("operation_id", None)
            d.update(before)
            raise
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
        # files the saved list no longer reads, and any left by a save cut short before (never read: the list wins)
        self.let_go_of(sorted(set(gone) | (set(archived_ids(self.path)) - reads)))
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
        """Where the folders that lead to the list stop being confirmed: the person's home folder (there long before
        shepherdr-task) when the list is inside it; else None, the root of its file system (a store set elsewhere:
        SHEPHERDR_HOME, SHEPHERDR_TASK_STORE). SHEPHERDR_TASK_SYNC_TOP names another such folder: the tests' own run folder
        (test/home_guard.py), whose guard refuses opening the shared temp folder above it."""
        for top in (HOME, os.environ.get("SHEPHERDR_TASK_SYNC_TOP")):
            if top and self.path.startswith(os.path.abspath(top) + os.sep):
                return top
        return None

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
        self.save()
        had, pid = os.path.exists(self.path), self.data.get("project_id")
        if self.holding:
            durable.let_go(True)   # what it said so far is confirmed now; what runs meanwhile says its own
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        try:
            yield
        finally:
            fcntl.flock(self.lock, fcntl.LOCK_EX)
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
                out = set(out_ids(fresh))
                fresh.pop(OUT, None)
                kept, self.missing = put_together(self.path, fresh)
                mine = {t.get("id"): t for t in self.data.get("tasks") or []}
                tasks = []
                for t in fresh["tasks"]:
                    old = mine.pop(t.get("id"), None) if isinstance(t, dict) else None
                    if old is not None:
                        old.clear()
                        old.update(t)
                        t = old
                    tasks.append(t)
                # dmalis/shepherdr#821: an archived task that left the list, read whole before, stays the same object
                for i, (rec, text) in archived_records(self.path, out & set(mine)).items():
                    mine[i].clear()
                    mine[i].update(rec)
                    tasks.append(mine[i])
                    kept[i] = text
                    out.discard(i)
                self.kept, self.out = kept, out
                fresh["tasks"] = tasks
                self.data.clear()
                self.data.update(fresh)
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
            if self.lock:
                fcntl.flock(self.lock, fcntl.LOCK_UN)
                self.lock.close()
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
            # dmalis/shepherdr#821: an archived task that left the list, read from the archive
            if n in self.out:
                rec, text = _read_record(self.path, n)
                if rec is None:
                    raise Fail(f"Task {n} is archived, but its record in {archive_file(self.path, n)} can't be read. "
                               "Nothing was changed.")
                self.pull(as_out(rec), text)
                return rec
        if self.archived_left():
            self.archived_tasks()   # a title names any task, archived ones too, as before they left the list
        hits = by_title(self.data["tasks"], ref)
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise Fail(f"{len(hits)} tasks here fit {quoted(ref)}, so nothing was done. Name one by its key (for commands "
                       f"only; never say it to the person) or its full title:\n" +
                       "\n".join(f"  {self.ref(t)}  {t.get('state', 'todo'):<8} {' '.join(str(t.get('title') or '').split())}"
                                  for t in hits[:12]) + (f"\n  … and {len(hits) - 12} more" if len(hits) > 12 else ""))
        raise Fail(f"No task {quoted(ref)} in {self.loc['folder']}.")

    def new(self, title, prompt="", mode="here"):
        d = self.data
        if d["next"] == 1 and not d["tasks"] and d.get("kind") == "repo":
            d["next"] = peer_next(d["folder"], d.get("project_id"))
        t = {"id": d["next"], "title": title, "prompt": prompt, "mode": mode, "state": "todo",
             "created": now(), "agents": []}
        d["next"] += 1
        d["tasks"].append(t)
        self.dirty = True
        return t

    # The Tasks panel's old lists: <repo>/.git/shepherdr-tasks.json, and data/tasks/<slug>.json in the
    # app's home for folders outside git. Read once, then set aside as *.migrated.
    def migrate(self):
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
            os.replace(p, p + ".migrated")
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
    names = sorted(f for f in os.listdir(STORE) if f.endswith(".json")) if os.path.isdir(STORE) else []
    return [p for p in (os.path.join(STORE, f) for f in names) if is_task_list(read_list(p))]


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


def read_list(p, archived=False):
    """The file at p, read (None: not there or not JSON). A task list comes whole: its done tasks' long texts put back
    from the archive (dmalis/shepherdr#821); archived: with its archived tasks that left the list too."""
    try:
        with open(p) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if is_task_list(d):
        put_together(p, d)
        if archived:
            ids = {t.get("id") for t in d["tasks"] if isinstance(t, dict)}
            d["tasks"] += [rec for rec, _ in archived_records(p, set(out_ids(d)) - ids).values()]
    return d
