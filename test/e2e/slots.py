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
import subprocess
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
    def __init__(self, n, root, lock_fds, previous=(), scratch_fd=None):
        self.n, self.root, self._fds = n, root, list(lock_fds)
        self.previous = [p for p in previous if p != root]   # slot folders of the last holder(s) of the scratch lock
        self._scratch_fd = scratch_fd

    def claim(self):
        """Record this slot as the scratch lock's last holder. Only after the previous holder's leftovers were checked
        (`prepare`): a run refused for them leaves the record as it was, so the next try is refused too."""
        if self._scratch_fd is not None:
            _write_holder(self._scratch_fd, self.root)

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
                    os.makedirs(root, exist_ok=True)
                    return Slot(n, root, [fd] + ([shared] if shared is not None else []),
                                _read_holder(shared) if shared is not None else (), shared)
            if shared is not None:
                os.close(shared)
        if not told:
            told = True
            say(f"waiting for a free slot: another run holds {'the slot' if count == 1 else 'every one of the ' + str(count) + ' slots'}"
                f" under {base}" + (" or the scratch repository" if scratch_lock else ""))
        time.sleep(poll_s)


def _read_holder(fd):
    """The scratch lock file's record: the slot folder(s) of whoever held it last. A run killed hard leaves its
    throwaway running while its lock goes, so the next holder, in any test folder, looks for that one's leftovers."""
    os.lseek(fd, 0, os.SEEK_SET)
    return [p for p in os.read(fd, 4096).decode("utf-8", "replace").split("\n") if p.strip()]


def _write_holder(fd, root):
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, root.encode())


def busy(root):
    """The processes (other than this one) whose working folder is inside `root`: [(pid, cwd)]. A run that was killed
    hard can leave its throwaway's agents there while the kernel lets go of its lock; the next run must not reset
    folders under them. Linux (/proc) only: elsewhere nothing is seen."""
    found, root = [], os.path.realpath(root)
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit() and int(p) != os.getpid()]
    except OSError:
        return found
    for pid in pids:
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            continue
        if cwd == root or cwd.startswith(root + os.sep):
            found.append((int(pid), cwd))
    return found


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


def tidy_worktrees(slot_root):
    """The empty folders of the slot's worktrees folder removed, and nothing else: the checkouts of a run's tasks are
    removed by git, each clone's reset (`reset_clone`); a folder with anything in it is somebody's and stays."""
    root = worktrees_root(slot_root)
    for here, dirs, files in os.walk(root, topdown=False, followlinks=False):
        if not os.path.islink(here):
            try:
                os.rmdir(here)
            except OSError:
                pass


def reset_clone(folder, url, to=None):
    """`folder` reset to `to` (a commit; the remote main as it is now when none), after checking that it is a clone of
    `url`: the check is here, at the destructive step, so no caller can reset a folder that isn't the runner's."""
    if not os.path.isdir(os.path.join(folder, ".git")):
        raise SlotError(f"{folder} is not a clone: not touched")
    origin = git(folder, "remote", "get-url", "origin", check=False)
    if origin != url:
        raise SlotError(f"{folder} is a clone of {origin or 'no remote'}, not of {url}: not touched")
    rows = [line[len("worktree "):] for line in git(folder, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]
    own = worktrees_root(os.path.dirname(folder))
    foreign = [p for p in rows[1:] if not os.path.realpath(p).startswith(own + os.sep)]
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
    in it, then check that Claude Code's record trusts every clone folder of the picked setups. -> the slot, held.
    Raises SlotError (the slot let go) when something runs in the slot, and TrustStop naming the folders when any isn't
    trusted: that one keeps the slot held, in `.slot`, until its catcher releases it."""
    slot = take_slot(test_folder, say, poll_s=poll_s, scratch_lock=scratch_lock)
    try:
        for root in [slot.root, *slot.previous]:   # this slot, and the slot the scratch repo's last holder used
            running = busy(root)
            if running:
                raise SlotError("something still runs in " + root + " (a run that was killed?): "
                                + ", ".join(f"pid {p} in {c}" for p, c in running[:5]) + ". Stop it, then run again.")
        missing = untrusted([slot.clone(n) for n in setup_names], record)
        slot.claim()   # nothing of an earlier run is left: this one is the last holder now
    except BaseException:
        slot.release()
        raise
    if missing:
        raise TrustStop(missing, slot)
    return slot
