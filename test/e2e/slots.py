"""The e2e runner's fixed clone folders (dmalis/shepherdr#881).

Claude Code trusts each git repository at its own root, so a clone made fresh for every run is never trusted. The runner
keeps a small pool of fixed slots instead, as CI runners keep a work folder and clean it between jobs:

    <test folder>/e2e/slot-<n>/e2e-<setup>/       one clone per setup, the same folders every run
    <test folder>/e2e/slot-<n>/worktrees/         the throwaway's tasks.worktree_root, emptied each run
    <test folder>/e2e/slot-<n>.lock               the slot's lock

The developer trusts each clone once (README.md). A run takes a free slot under a lock, resets each clone to the starting
commit (`ready_clone`), and checks Claude Code's own record before any agent starts (`untrusted`, read only). This module
never writes trust, never answers a prompt and never starts an agent."""
import fcntl
import json
import os
import shutil
import subprocess
import time

SLOTS = 1   # one slot: every run shares the scratch repo's main, which each run resets, so two runs never overlap
BRANCH = "main"


class SlotError(RuntimeError):
    """A slot folder that isn't what the runner made: refused, never wiped."""


class TrustStop(Exception):
    """A slot's folders that Claude Code's record doesn't trust. The text is the stop's own words."""

    def __init__(self, folders):
        self.folders = list(folders)
        super().__init__(trust_stop(folders))


# ---- the slots and their lock ---------------------------------------------------------------------------------------
class Slot:
    def __init__(self, n, root, lock_fd):
        self.n, self.root, self._fd = n, root, lock_fd

    @property
    def worktrees(self):
        return os.path.join(self.root, "worktrees")

    def clone(self, setup):
        """The one fixed folder of a setup's clone in this slot."""
        return os.path.join(self.root, f"e2e-{setup}")

    def release(self):
        if self._fd is not None:
            os.close(self._fd)   # closing drops the flock
            self._fd = None


def take_slot(test_folder, say, count=SLOTS, poll_s=5):
    """A free slot, locked until `release` (or until this process ends: the kernel drops a flock, so a killed run holds
    nothing). With none free it says so once through `say(...)` and waits."""
    base = os.path.join(test_folder, "e2e")
    os.makedirs(base, exist_ok=True)
    told = False
    while True:
        for n in range(1, count + 1):
            fd = os.open(os.path.join(base, f"slot-{n}.lock"), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                continue
            root = os.path.join(base, f"slot-{n}")
            os.makedirs(root, exist_ok=True)
            return Slot(n, root, fd)
        if not told:
            told = True
            say(f"waiting for a free slot: another run holds {'the slot' if count == 1 else 'every one of the ' + str(count) + ' slots'}"
                f" under {base}")
        time.sleep(poll_s)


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
    if os.path.isdir(os.path.join(folder, ".git")):
        origin = git(folder, "remote", "get-url", "origin", check=False)
        if origin != url:
            raise SlotError(f"{folder} is a clone of {origin or 'no remote'}, not of {url}: not touched")
    else:
        if os.path.lexists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
            raise SlotError(f"{folder} exists and is not the scratch repository's clone: not touched")
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        r = subprocess.run(["git", "clone", "-q", url, folder], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise SlotError(f"git clone {url}: {(r.stderr or r.stdout).strip()[-300:]}")
    return reset_clone(folder)


def reset_clone(folder):
    rows = [line[len("worktree "):] for line in git(folder, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]
    for path in rows[1:]:   # the first row is the clone itself
        git(folder, "worktree", "remove", "--force", "--force", path, check=False)
        shutil.rmtree(path, True)   # one git could not remove (a folder a run left behind)
    git(folder, "worktree", "prune")
    git(folder, "fetch", "-q", "--prune", "--force", "origin")
    git(folder, "checkout", "-q", "-f", "-B", BRANCH, f"origin/{BRANCH}")
    git(folder, "reset", "-q", "--hard", f"origin/{BRANCH}")
    git(folder, "clean", "-q", "-ffdx")
    for name in git(folder, "for-each-ref", "refs/heads", "--format=%(refname:short)").splitlines():
        if name != BRANCH:
            git(folder, "branch", "-q", "-D", name)
    git(folder, "stash", "clear")
    return git(folder, "rev-parse", "HEAD")


# ---- the trust check ------------------------------------------------------------------------------------------------
def claude_record(environ, home):
    """Claude Code's own record of trusted folders: its config file, in its config folder when one is set."""
    return os.path.join(environ.get("CLAUDE_CONFIG_DIR") or home, ".claude.json")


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
            "Run `claude` in each and answer \"Yes, I trust this folder\" (test/e2e/README.md, \"The developer's step\"). "
            "The runner never answers it for you.")


def prepare(test_folder, setup_names, say, record, poll_s=5):
    """What a run does before anything starts: take a free slot (waiting, and saying so), then check that Claude Code's
    record trusts every clone folder of the picked setups. -> the slot, held; raises TrustStop (the slot let go) naming
    the folders when any isn't trusted."""
    slot = take_slot(test_folder, say, poll_s=poll_s)
    try:
        missing = untrusted([slot.clone(n) for n in setup_names], record)
        if missing:
            raise TrustStop(missing)
    except BaseException:
        slot.release()
        raise
    return slot
