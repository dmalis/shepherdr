"""Another machine's herdr-task too old for a command (dmalis/shepherdr#331).

`herdr-task --on <machine> feedback --list --all` exited 2 with only argparse's usage line: that machine runs its own
Shepherdr install (cli.remote_run's "source" mark: herdr-task is never copied there), and its herdr-task was older
than this one, without --all. Now a command that machine's herdr-task refuses as unknown (argparse's "unrecognized
arguments" or "invalid choice"), while this machine's own parser takes every word it refused for that command (its
--help, which runs nothing), says so: it is older, update Shepherdr there. A word this one doesn't take there either
(a typo, a flag of another command) keeps argparse's own words. Words only: argparse refuses before anything runs
there, and the exit stays argparse's 2."""

import os
import re
import subprocess
import sys

from .base import ENTRY, STORE

REFUSED = re.compile(r"error: (?:unrecognized arguments: (?P<args>.+)|argument [^:]+: invalid choice: '(?P<choice>[^']+)')")


def runs_its_own(machine):
    """That machine holds herdr-task's source (its own Shepherdr install), so it runs its own herdr-task."""
    try:
        with open(os.path.join(STORE, ".remote", machine)) as f:
            return f.read().strip() == "source"
    except OSError:
        return False


def help_of(*argv):
    """This herdr-task's own --help for a command ("" for the top level): argparse prints it before anything runs."""
    try:
        r = subprocess.run([sys.executable, ENTRY, *argv, "--help"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def known_here(text, words):
    return bool(words) and all(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in words)


def words(machine, argv, r):
    """What to say instead of a bare usage error from that machine's herdr-task, or None."""
    if r.returncode != 2 or not runs_its_own(machine):
        return None
    m = REFUSED.search(r.stderr or "")
    if not m:
        return None
    verb = next((a for a in argv if not a.startswith("-")), None)
    if m.group("choice"):
        refused = [m.group("choice")]
        known = known_here(help_of(), refused)  # a command: this one's top level lists it
    else:
        refused = [w.split("=")[0] for w in m.group("args").split() if w.startswith("-")]
        known = bool(verb) and known_here(help_of(verb), refused)  # a flag: this one's same command takes it
    if not known:
        return None
    return (f"{machine}'s herdr-task doesn't know {', '.join(refused)}, which this machine's has: {machine} runs its own "
            f"Shepherdr install, likely older than this one. Update Shepherdr on {machine}, then run it again. Nothing ran "
            "there.")
