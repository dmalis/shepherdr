"""Which channel this Shepherdr is, and which projects it takes (dmalis/shepherdr#848, docs/specs/channels.md).

A channel is one whole Shepherdr install on a machine: Stable (no root, today's places) or Insiders (its own root,
named by SHEPHERDR_ROOT and its marker). The places themselves are layout.py's; this module only says the channel's
name, the labels the app shows, and whether a project runs here.

A project's channel is one line in its repo's own config, `git config --local shepherdr.channel insiders`, set once by
setup: a worktree and a subfolder share it with their repo. Anything else (no line, an unknown name, no repo) is
Stable's, so an install without channels sees every project as before. Stable's home folder, where its home space
Assistant works, is no project: Stable's own. A channel works only in its own home folder (layout.work_home, Insiders'
test folder) and a task worktree of a repo there: an agent in ~ could act on Stable's projects.
"""

import os
import subprocess

from . import layout

LABELS = {"stable": "Stable", "insiders": "Insiders"}
GIT_KEY = "shepherdr.channel"


def name():
    """This install's channel: "stable" with no root, else its root's marker."""
    return layout.channel()["name"]


def label(ch=None):
    return LABELS.get(ch or name(), "Stable")


def app_name(ch=None):
    """The app's name as its tab and installed app show it: "Shepherdr", or "Shepherdr Insiders"."""
    ch = ch or name()
    return "Shepherdr" if ch == "stable" else f"Shepherdr {label(ch)}"


def of_project(folder):
    """The channel a project runs on: its repo's shepherdr.channel when that names a channel, else Stable."""
    if not folder:
        return "stable"
    try:
        r = subprocess.run(["git", "-C", folder, "config", "--local", "--get", GIT_KEY], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "stable"
    v = r.stdout.strip() if r.returncode == 0 else ""
    return v if v in layout.CHANNELS else "stable"


def _inside(path, top):
    p, t = os.path.realpath(path), os.path.realpath(top)
    return p == t or p.startswith(t.rstrip("/") + "/")


def _repo_folder(folder):
    """The main checkout of the repo a worktree or subfolder belongs to, or None (no repo)."""
    try:
        r = subprocess.run(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    common = r.stdout.strip() if r.returncode == 0 else ""
    return os.path.dirname(common) if os.path.basename(common) == ".git" else None


def runs_here(folder):
    """None when this channel takes work for the project at folder, else the words that refuse it. Asked where work
    begins: add, start, a schedule firing, a new space, and every agent start (launch_gate.start)."""
    mine = name()
    if mine != "stable":
        work = layout.work_home()
        if folder and (_inside(folder, work) or _inside(_repo_folder(folder) or folder, work)):
            return None
        home = os.path.expanduser("~").rstrip("/")
        shown = "~" + work[len(home):] if work.startswith(home + "/") else work
        return f"Shepherdr {label(mine)} works only in {shown}."
    if folder and os.path.realpath(folder) == os.path.realpath(os.path.expanduser("~")):
        return None
    theirs = of_project(folder)
    if theirs == mine:
        return None
    return f"This project runs on Shepherdr {label(theirs)}."
