"""The e2e runner's fixed clone folders (dmalis/shepherdr#881).

Claude Code trusts each git repository at its own root, so a clone made fresh for every run is never trusted. The runner
keeps a small pool of fixed slots instead, as CI runners keep a work folder and clean it between jobs:

    <test folder>/e2e/slot-<n>/e2e-<setup>/       one clone per setup, the same folders every run
    <test folder>/e2e/slot-<n>/worktrees/         the throwaway's tasks.worktree_root, emptied each run
    <test folder>/e2e/slot-<n>.lock               the slot's lock

The developer trusts each clone once (README.md). A run takes a free slot under a lock, makes sure nothing still runs in
it, resets each clone to the starting commit (`ready_clone`), and checks Claude Code's own record before any agent starts
(`untrusted`, read only). This module never writes trust, never answers a prompt and never starts an agent."""
import fcntl
import json
import os
import re
import subprocess
import sys
import time

SLOTS = 1   # one slot: every run shares the scratch repo's main, which each run resets, so two runs never overlap
BRANCH = "main"


class SlotError(RuntimeError):
    """A slot folder that isn't what the runner made, or one in use: refused, never wiped."""


class TrustStop(Exception):
    """A slot's folders that Claude Code's record doesn't trust. The text is the stop's own words. The slot stays held
    (`slot`) so the caller can finish what it does for the developer; it releases it."""

    def __init__(self, folders, slot=None):
        self.folders, self.slot = list(folders), slot
        super().__init__(trust_stop(folders))


# ---- the slots and their lock ---------------------------------------------------------------------------------------
class Slot:
    def __init__(self, n, root, lock_fds, scratch_lock=None):
        self.n, self.root, self._fds, self.scratch_lock = n, root, list(lock_fds), scratch_lock

    @property
    def worktrees(self):
        return os.path.join(self.root, "worktrees")

    def clone(self, setup):
        """The one fixed folder of a setup's clone in this slot."""
        return os.path.join(self.root, f"e2e-{setup}")

    def release(self):
        for fd in self._fds:
            os.close(fd)   # closing drops the flock
        self._fds = []


def _try_lock(path):
    """The fd of `path`, flocked; None when another holds it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def take_slot(test_folder, say, count=SLOTS, poll_s=5, scratch_lock=None):
    """A free slot, locked until `release` (or until this process ends: the kernel drops a flock, so a killed run holds
    nothing). `scratch_lock` is a lock file named after the scratch repository, held too: two runs with different test
    folders still share that one GitHub repo, so they never overlap. With none free it says so once through
    `say(...)` and waits."""
    base = os.path.join(test_folder, "e2e")
    told = False
    while True:
        shared = _try_lock(scratch_lock) if scratch_lock else None
        if not scratch_lock or shared is not None:
            for n in range(1, count + 1):
                fd = _try_lock(os.path.join(base, f"slot-{n}.lock"))
                if fd is not None:
                    root = os.path.join(base, f"slot-{n}")
                    fds = [fd] + ([shared] if shared is not None else [])
                    try:
                        if os.path.islink(root) or os.path.realpath(root) != os.path.join(os.path.realpath(base), f"slot-{n}"):
                            raise SlotError(f"{root} is a link or resolves outside {base}: not touched")
                        os.makedirs(root, exist_ok=True)
                    except BaseException:
                        for f in fds:
                            os.close(f)
                        raise
                    return Slot(n, root, fds, scratch_lock)
            if shared is not None:
                os.close(shared)
        if not told:
            told = True
            say(f"waiting for a free slot: another run holds {'the slot' if count == 1 else 'every one of the ' + str(count) + ' slots'}"
                f" under {base}" + (" or the scratch repository" if scratch_lock else ""))
        time.sleep(poll_s)


def busy(*roots, exact=()):
    """The processes (other than this one) whose working folder is inside any of `roots`, or is exactly one of `exact`
    (a folder itself, not what is below it): [(pid, cwd)]. A run that was
    killed hard can leave its throwaway's agents there while the kernel lets go of its lock; the next run must not reset
    folders under them. Linux (/proc) only: elsewhere nothing is seen."""
    found, roots, exact = [], [os.path.realpath(r) for r in roots], {os.path.realpath(e) for e in exact}
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit() and int(p) != os.getpid()]
    except OSError:
        return found
    for pid in pids:
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            continue
        if cwd in exact or any(cwd == r or cwd.startswith(r + os.sep) for r in roots):
            found.append((int(pid), cwd))
    return found


def touched(slot, setup_names):
    """What of `slot` this run resets or uses -> (folders with everything inside them, folders themselves). Inside: the
    picked setups' clones and the slot's worktrees folder (the throwaway's tasks.worktree_root, emptied each run). The
    folder itself: the slot folder, where the run's own `shepherdr-task tick` starts and can outlive a killed run. Nothing
    else in the slot is changed: another setup's clone is not reset here, and the scratch repository's own pushes
    (`push_main_change`) go through a temporary clone of their own, not a slot folder."""
    return [slot.clone(n) for n in setup_names] + [slot.worktrees], [slot.root]


def untouched_clones(slot, setup_names):
    """The clones in `slot` that exist and that this run does not touch (a setup it did not pick), as paths."""
    picked = {slot.clone(n) for n in setup_names}
    try:
        names = sorted(os.listdir(slot.root))
    except OSError:
        return []
    return [os.path.join(slot.root, n) for n in names
            if n.startswith("e2e-") and os.path.join(slot.root, n) not in picked and os.path.isdir(os.path.join(slot.root, n))]


def _record_path(scratch_lock):
    return scratch_lock + ".run"


def previous_run(scratch_lock):
    """The slot root the last run on this scratch repository recorded (`record_run`), or None. Read under the scratch
    repository's lock, so it is the last run that held it."""
    root = _record(scratch_lock).get("slot")
    return root if isinstance(root, str) and root else None


def _record(scratch_lock):
    try:
        with open(_record_path(scratch_lock), encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _write_record(scratch_lock, record):
    path = _record_path(scratch_lock)
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(record, f)
    os.replace(tmp, path)


def record_throwaway(slot, token):
    """Adds the throwaway's id (test/throwaway.py's `Service.token`, the value of MARK in everything it starts) to this run's
    record, so a retry finds what the run started wherever it sits. No-op without the scratch lock."""
    if slot.scratch_lock:
        _write_record(slot.scratch_lock, {**_record(slot.scratch_lock), "token": token})


def _by_session(pid):
    """{pid: argv} of the processes whose environment names a throwaway session `ts<pid><4 hex>`, as test/throwaway.py
    names its own after the process that made it: what a record from before the throwaway's id was kept (it holds only the
    runner's pid) can still say. Linux (/proc) only."""
    want = re.compile(rb"SHEPHERDR_SESSION=ts%d[0-9a-f]{4}$" % pid)
    found = {}
    try:
        names = [n for n in os.listdir("/proc") if n.isdigit() and int(n) != os.getpid()]
    except OSError:
        return found
    for name in names:
        try:
            with open(f"/proc/{name}/environ", "rb") as f:
                if not any(want.match(row) for row in f.read().split(b"\0")):
                    continue
            with open(f"/proc/{name}/cmdline", "rb") as f:
                found[int(name)] = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
    return found


def survivors(scratch_lock):
    """{pid: its working folder, or its command} of the processes the last recorded run's throwaway started that still run,
    wherever they sit: its service, core and agents. Found by the throwaway's mark (test/throwaway.py's `marked`) from the
    id in the record, or, in a record without one, by the session name made from the runner's pid in it. No record:
    nothing found. A record that names neither: SlotError, never a go-ahead. Read only: this never signals a process."""
    record = _record(scratch_lock)
    token, pid = record.get("token"), record.get("pid")
    if isinstance(token, str) and token:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # test/, where throwaway.py is
        if here not in sys.path:
            sys.path.insert(0, here)
        import throwaway
        procs = throwaway.marked(token)
    elif isinstance(pid, int) and pid > 0:
        procs = _by_session(pid)
    elif os.path.exists(_record_path(scratch_lock)):
        # a record is there but names neither the throwaway nor the runner: whose run it was can't be told, so nothing
        # is known to be gone, and the reset must not go on
        raise SlotError(f"{_record_path(scratch_lock)} names neither the last run's throwaway nor its runner, so what it "
                        "left running can't be found: check that nothing of it runs, remove the file, then run again.")
    else:
        return {}
    found = {}
    for p, argv in procs.items():
        try:
            found[p] = os.readlink(f"/proc/{p}/cwd")
        except OSError:
            found[p] = " ".join(argv)[:80]
    return found


def record_run(slot):
    """Writes down which slot this run uses, next to the scratch repository's lock (which every run on it holds, whatever
    its test folder). A retry from another test folder reads it to find what a killed run left running. No-op without
    the scratch lock."""
    if not slot.scratch_lock:
        return
    _write_record(slot.scratch_lock, {"slot": os.path.realpath(slot.root), "pid": os.getpid()})   # absolute: another checkout reads it


def retire_run(slot):
    """Takes this run's record away once the run and everything it started have shut down, so a later shell in the slot is
    nobody's survivor. Only a record that names this slot goes: a trust stop or a refusal never calls this, and the record
    of an earlier killed run stays for the retry that must check it."""
    if not slot.scratch_lock:
        return
    path = _record_path(slot.scratch_lock)
    current = previous_run(slot.scratch_lock)
    if current and os.path.realpath(current) == os.path.realpath(slot.root):
        try:
            os.remove(path)
        except OSError:
            pass


# ---- a slot's clone -------------------------------------------------------------------------------------------------
def git(folder, *args, check=True):
    r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=180)
    if check and r.returncode != 0:
        raise SlotError(f"git {' '.join(args[:3])} in {folder}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def ready_clone(folder, url):
    """The clone at `folder`, made if it isn't there, and reset to the remote main as it is now (the starting commit:
    the scratch repo's reset has just made it). Files, ignored files, nested repositories, other branches, worktrees
    and stashes a run left are removed. A folder that is not this repository's clone is refused and left as it is.
    -> the starting commit."""
    if not os.path.isdir(os.path.join(folder, ".git")):
        if os.path.lexists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
            raise SlotError(f"{folder} exists and is not the scratch repository's clone: not touched")
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        r = subprocess.run(["git", "clone", "-q", url, folder], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise SlotError(f"git clone {url}: {(r.stderr or r.stdout).strip()[-300:]}")
    return reset_clone(folder, url)


def worktrees_root(slot_root):
    """The slot's worktrees folder (the throwaway's tasks.worktree_root), resolved. A link, or one that resolves outside
    the slot, is refused: the runner removes things only below a folder that is really its own."""
    path = os.path.join(slot_root, "worktrees")
    real = os.path.join(os.path.realpath(slot_root), "worktrees")
    if os.path.islink(path) or os.path.realpath(path) != real:
        raise SlotError(f"{path} is a link or resolves outside the slot: not touched")
    return real


def registered_worktrees(slot_root):
    """The worktrees git lists under each clone of the slot (the clone itself left out), as real paths."""
    found = []
    for name in sorted(os.listdir(slot_root)) if os.path.isdir(slot_root) else []:
        clone = os.path.join(slot_root, name)
        if name.startswith("e2e-") and os.path.isdir(os.path.join(clone, ".git")) and not os.path.islink(clone):
            rows = git(clone, "worktree", "list", "--porcelain", check=False).splitlines()
            found += [os.path.realpath(r[len("worktree "):]) for r in rows if r.startswith("worktree ")][1:]
    return found


def strays(slot_root):
    """What is in the slot's worktrees folder that is not a worktree git lists under one of the slot's clones, as paths:
    a link anywhere, a file, a folder with something in it. Empty folders are not strays. Raises SlotError when the
    folder itself is a link or resolves outside the slot. The runner proves what it made before it removes anything,
    and stops, naming these, for a person to look at what it did not."""
    root = worktrees_root(slot_root)
    ours = registered_worktrees(slot_root)
    found = []
    for here, dirs, files in os.walk(root, followlinks=False):
        real = os.path.realpath(here)
        if any(real == w or real.startswith(w + os.sep) for w in ours):
            dirs[:] = []   # inside a registered worktree: git's to remove
            continue
        for name in list(dirs):
            if os.path.islink(os.path.join(here, name)):
                found.append(os.path.join(here, name))
                dirs.remove(name)
        found += [os.path.join(here, f) for f in files]
    return found


def folders_in(slot_root):
    """The folders that exist in the slot's worktrees folder now, itself included, as real paths: what was there before
    a run started, so `tidy_worktrees` can tell its own folders from anybody else's."""
    root = os.path.join(os.path.realpath(slot_root), "worktrees")
    found = set()
    for here, dirs, _files in os.walk(root, followlinks=False):
        found.add(here)
    return found


def tidy_worktrees(slot_root, before):
    """The empty folders of the slot's worktrees folder that this run made (not in `before`, `folders_in` at its start),
    removed with a plain rmdir (it refuses a folder with anything in it). A folder that was there before the run is never
    removed, empty or not. Raises SlotError naming the strays (`strays`) when there are any: nobody's the runner can
    prove."""
    left = strays(slot_root)
    if left:
        raise SlotError("not made by this runner, left for you to look at: " + ", ".join(left[:5]))
    root = worktrees_root(slot_root)
    for here, dirs, files in os.walk(root, topdown=False, followlinks=False):
        if here in before or os.path.islink(here):
            continue
        try:
            os.rmdir(here)
        except OSError:
            pass


def reset_clone(folder, url, to=None):
    """`folder` reset to `to` (a commit; the remote main as it is now when none), after checking that it is a clone of
    `url`: the check is here, at the destructive step, so no caller can reset a folder that isn't the runner's."""
    if not os.path.isdir(os.path.join(folder, ".git")):
        raise SlotError(f"{folder} is not a clone: not touched")
    for p in (os.path.dirname(folder), folder):
        if os.path.islink(p) or os.path.realpath(p) != os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)):
            raise SlotError(f"{p} is a link or resolves elsewhere: not touched")
    origin = git(folder, "remote", "get-url", "origin", check=False)
    if origin != url:
        raise SlotError(f"{folder} is a clone of {origin or 'no remote'}, not of {url}: not touched")
    rows = [line[len("worktree "):] for line in git(folder, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]
    own = worktrees_root(os.path.dirname(folder))
    foreign = [p for p in rows[1:] if os.path.islink(p) or not os.path.realpath(p).startswith(own + os.sep)]
    if foreign:   # a worktree somebody made elsewhere is theirs: refused before anything is removed
        raise SlotError(f"{folder} has a worktree outside {own}: {', '.join(foreign)}: not touched")
    for path in rows[1:]:   # the first row is the clone itself
        # git removes a checkout only if it is one of this clone's own; a folder that replaced it is left as it is
        git(folder, "worktree", "remove", "--force", "--force", path, check=False)
    git(folder, "worktree", "prune")   # clears the records of checkouts that are gone, or were replaced by another folder
    left = git(folder, "worktree", "list", "--porcelain").count("worktree ") - 1
    if left:
        raise SlotError(f"{folder} still has {left} worktree(s) git would not remove: not touched further")
    git(folder, "fetch", "-q", "--prune", "--force", "origin")
    target = to or f"origin/{BRANCH}"
    git(folder, "checkout", "-q", "-f", "-B", BRANCH, target)
    git(folder, "reset", "-q", "--hard", target)
    git(folder, "clean", "-q", "-ffdx")
    for name in git(folder, "for-each-ref", "refs/heads", "--format=%(refname:short)").splitlines():
        if name != BRANCH:
            git(folder, "branch", "-q", "-D", name)
    git(folder, "stash", "clear")
    return git(folder, "rev-parse", "HEAD")


# ---- the trust check ------------------------------------------------------------------------------------------------
def claude_record(home):
    """Claude Code's own record of trusted folders: the config file in the home the run's agents get. The throwaway's
    agents start with a clean environment (test/throwaway.py's `env`: HOME, no CLAUDE_CONFIG_DIR), so this reads the
    file they read, never another profile."""
    return os.path.join(home, ".claude.json")


def untrusted(folders, record):
    """The folders Claude Code's record doesn't trust, in the order given. READ ONLY: the record is opened for reading
    and nothing is ever written to it. A repository is trusted only by its own entry (`hasTrustDialogAccepted`), never
    by a parent folder's; an unreadable or missing record trusts nothing."""
    try:
        with open(record, encoding="utf-8") as f:
            projects = json.load(f).get("projects")
    except (OSError, ValueError, AttributeError):
        projects = None
    if not isinstance(projects, dict):
        projects = {}

    def trusted(folder):
        for key in {folder, os.path.realpath(folder)}:
            entry = projects.get(key)
            if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True:
                return True
        return False
    return [f for f in folders if not trusted(f)]


def trust_stop(folders):
    lines = "\n".join(f"  {f}" for f in folders)
    return (f"trust these folders first:\n{lines}\n"
            "Run `env -u CLAUDE_CONFIG_DIR claude` in each (the run's agents read $HOME/.claude.json, no other profile) and "
            "answer \"Yes, I trust this folder\" (test/e2e/README.md, \"The developer's step\"). "
            "The runner never answers it for you.")


def prepare(test_folder, setup_names, say, record, poll_s=5, scratch_lock=None):
    """What a run does before anything starts: take a free slot (waiting, and saying so), make sure nothing still runs
    in what this run resets or uses (the picked setups' clones and the slot's worktrees folder; a process in another
    setup's clone is named, "left alone", and does not stop the run), and that nothing the last recorded run's throwaway
    started still runs, wherever it sits (`survivors`), then check that Claude Code's record trusts every clone folder of the picked setups. -> the slot, held.
    Raises SlotError (the slot let go) when something runs in what the run touches, and TrustStop naming the folders when any isn't
    trusted: that one keeps the slot held, in `.slot`, until its catcher releases it."""
    slot = take_slot(test_folder, say, poll_s=poll_s, scratch_lock=scratch_lock)
    try:
        inside, exactly = touched(slot, setup_names)
        running = busy(*inside, exact=exactly)
        if running:
            raise SlotError("something still runs in what this run resets or uses under " + slot.root
                            + " (a run that was killed?): "
                            + ", ".join(f"pid {p} in {c}" for p, c in running[:5]) + ". Stop it, then run again.")
        old = previous_run(slot.scratch_lock) if slot.scratch_lock else None
        if old and (os.path.realpath(old) != os.path.realpath(slot.root) or not _record(slot.scratch_lock).get("token")):
            # the last run on this scratch repository used another test folder's slot, or left no throwaway id (a record
            # from before it was kept): a run killed hard may have left agents in the scratch repo, and nothing tells
            # them from a developer's shell or says which setups it picked, so anything in that slot counts
            running = busy(old)
            if running:
                raise SlotError("something still runs in " + old + ", the slot of the last run on the scratch repository "
                                "(a run that was killed?): " + ", ".join(f"pid {p} in {c}" for p, c in running[:5])
                                + ". Stop it, then run again.")
        alive = survivors(slot.scratch_lock) if slot.scratch_lock else {}
        if alive:   # whatever the throwaway of the last run started still runs: it may use the scratch repository this run resets
            raise SlotError("something the last run on the scratch repository started still runs (a run that was killed?): "
                            + ", ".join(f"pid {p} in {c}" for p, c in list(alive.items())[:5]) + ". Stop it, then run again.")
        for clone in untouched_clones(slot, setup_names):   # not this run's to reset: named, never a stop
            pids = [pid for pid, _cwd in busy(clone)]
            if pids:
                say(f"left alone: {clone} is in use (pid {', '.join(map(str, pids[:5]))}); this run does not touch it")
        missing = untrusted([slot.clone(n) for n in setup_names], record)
        if not missing:   # only a run that goes on can leave agents using the scratch repo: a trust stop starts none
            record_run(slot)
    except BaseException:
        slot.release()
        raise
    if missing:
        raise TrustStop(missing, slot)
    return slot
