"""dmalis/shepherdr#738: a sync run never opens a pull request of its own.

A run of a schedule the person let update Shepherdr (its may_update: the fork's "Upstream sync" and "Install each
merge") changes main only through its sync's own pull request, which `fork/bin/sync merge` merges after its gates. Its
task branch is never a second pull request: ready with --summary or --pr is refused before anything is pushed or
opened, naming the sync's pull request when the pipeline recorded one, and the run ends with `ready --nothing` or
`--told "…"`, the command `fork/bin/sync finish` prints. `--nothing` and `--told` (commands.quiet_ready) open none and
are untouched."""

import json
import os

from .self_update import schedule_of


def state_path():
    """The fork's sync state (fork/sync/state.py's Paths), read only."""
    return os.path.join(os.path.expanduser("~"), ".local", "state", "shepherdr-fork", "sync", "state.json")


def sync_pr():
    """The sync's own pull request number the pipeline recorded, or None."""
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        pr = (st.get("sync") or {}).get("pr") if isinstance(st, dict) else None
        return int(pr) if pr not in (None, "", False) else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def refusal(s, t):
    """Why ready refuses this task's pull request path, or None for any task that isn't a sync run."""
    a = schedule_of(s, t)
    if not a or not a.get("may_update"):
        return None
    pr = sync_pr()
    theirs = f"Its sync's own pull request (#{pr}) merges" if pr else "A sync's own pull request merges"
    return (f"{s.name(t)} is a run of a schedule that may update Shepherdr: ready opens no pull request for it. "
            f"{theirs} through `fork/bin/sync merge`. End the run with the command `fork/bin/sync finish` prints "
            "(`ready --nothing` or `--told \"…\"`); a branch with commits main doesn't hold is reset to the run's start "
            "first.")
