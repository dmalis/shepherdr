"""Another machine's herdr-task too old for a command (dmalis/shepherdr#331).

`herdr-task --on <machine> feedback --list --all` exited 2 with only argparse's usage line: that machine runs its own
Shepherdr install (cli.remote_run's "source" mark: herdr-task is never copied there), and its herdr-task was older
than this one, without --all. Now a command that machine's herdr-task refuses as unknown (argparse's "unrecognized
arguments" or "invalid choice"), while this machine's knows every word it refused, says so: it is older, update
Shepherdr there. A word this machine doesn't know either (a typo) keeps argparse's own words. Words only: argparse
refuses before anything runs there."""

import inspect
import os
import re

from .base import STORE

REFUSED = re.compile(r"error: (?:unrecognized arguments: (?P<args>.+)|argument [^:]+: invalid choice: '(?P<choice>[^']+)')")


def runs_its_own(machine):
    """That machine holds herdr-task's source (its own Shepherdr install), so it runs its own herdr-task."""
    try:
        with open(os.path.join(STORE, ".remote", machine)) as f:
            return f.read().strip() == "source"
    except OSError:
        return False


def known_here(words):
    """Every word is a flag or command this herdr-task's parser names (cli.py's own literals)."""
    from . import cli
    try:
        text = inspect.getsource(cli)
    except (OSError, TypeError):
        return False
    return bool(words) and all(f'"{w}"' in text for w in words)


def words(machine, r):
    """What to say instead of a bare usage error from that machine's herdr-task, or None."""
    if r.returncode != 2 or not runs_its_own(machine):
        return None
    m = REFUSED.search(r.stderr or "")
    if not m:
        return None
    refused = [m.group("choice")] if m.group("choice") else [w.split("=")[0] for w in m.group("args").split() if w.startswith("-")]
    if not known_here(refused):
        return None
    return (f"{machine}'s herdr-task doesn't know {', '.join(refused)}, which this machine's has: {machine} runs its own "
            f"Shepherdr install, likely older than this one. Update Shepherdr on {machine}, then run it again. Nothing ran "
            "there.")
