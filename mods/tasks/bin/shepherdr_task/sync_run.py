"""dmalis/shepherdr#738: a sync run never opens a pull request of its own.

A run of the fork's sync pipeline (the "Upstream sync" and "Install each merge" schedules) changes main only through
its sync's own pull request, which `tools/pipeline merge` merges after its gates. Its task branch is never a second
pull request: ready with --summary or --pr is refused before anything is pushed or opened, naming the sync's pull
request (or its branch, before the pipeline recorded the number), and the run ends with `ready --nothing` or
`--told "…"`, the command `tools/pipeline finish` prints. `--nothing` and `--told` (hand_in.quiet_ready) open none and
are untouched.

A task is a sync run when the pipeline's own state names it: its run record or its lease (tools/sync/state.py), which
outlast the run's finish. A schedule's permission to update Shepherdr says nothing about that."""

import json
import os


def state_path():
    """The fork's sync state (tools/sync/state.py's Paths), read only."""
    from .layout import FORK_SYNC
    return os.path.join(os.path.expanduser("~"), *FORK_SYNC, "state.json")


def read_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) else None


def is_this(s, t, key, folder):
    """Whether the pipeline's run key (as the run gave it to tools/pipeline: HAT-4, #4, a label's key) and its folder
    name this task of this store."""
    if not isinstance(key, str) or not key:
        return False
    if folder and s.loc.get("folder") and os.path.realpath(folder) != os.path.realpath(s.loc["folder"]):
        return False
    try:
        found = s.find(key)
    except Exception:  # noqa: BLE001  (not found, or more than one: not this task)
        return False
    return isinstance(found, dict) and found.get("id") == t.get("id")


def refusal(s, t):
    """Why ready refuses this task's pull request path, or None for any task that isn't a sync run."""
    st = read_state()
    if not st:
        return None
    named = [r for r in (st.get("run"), st.get("lease")) if isinstance(r, dict)]
    if not any(is_this(s, t, r.get("key") or r.get("run"), r.get("folder")) for r in named):
        return None
    sync = st.get("sync") if isinstance(st.get("sync"), dict) else {}
    pr, branch = sync.get("pr"), sync.get("branch")
    if pr not in (None, "", False):
        theirs = f"Its sync's own pull request (#{pr}) merges"
    elif branch:
        theirs = f"Its sync's own pull request (from `{branch}`) merges"
    else:
        theirs = "A sync's own pull request merges"
    return (f"{s.name(t)} is a run of the fork's sync: ready opens no pull request for it. "
            f"{theirs} through `tools/pipeline merge`. End the run with the command `tools/pipeline finish` prints "
            "(`ready --nothing` or `--told \"…\"`); a branch with commits main doesn't hold is reset to the run's start "
            "first.")
