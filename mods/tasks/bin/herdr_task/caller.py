"""Who is calling, from the process family (dmalis/shepherdr#274).

Every agent runs in a herdr-core terminal: its shell is a child of herdr-core's terminal holder (`herdr-core hold`), or
of the core itself (`herdr-core serve`). A process whose parent chain, or whose session leader's, reaches a herdr-core
process is an agent's, whatever its environment says: an agent can unset HC_TERMINAL_ID, it can't change its parents.
The person's own shell, Shepherdr's service and the app's calls through it don't descend from herdr-core.

Read here, never written: Linux's /proc (<pid>/stat and <pid>/cmdline), macOS's one `ps` listing. Nothing here touches
an agent's login, files or interface (AGENTS.md "Nothing that risks a ban").

What it can't see: a process that left the family on purpose (a double fork with setsid, `systemd-run`, launchd). That
is a deliberate step, not a shortcut; Shepherdr's line stays "stops mistakes, not a determined agent"."""

import os
import subprocess
import sys

CORE = "herdr-core"
DEPTH = 64   # a parent chain longer than this is no shell's
# False only in a test run's own process (test/home_guard.py), started from an agent's terminal like every task's: no
# environment variable turns it off, as an agent could set that
LOOK = True


def _linux(pid):
    """(ppid, session id, argv[0]'s name) of a live process, or None."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            stat = f.read()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv0 = f.read().split(b"\0", 1)[0].decode("utf-8", "replace")
    except OSError:
        return None
    # the name in parentheses may hold spaces and parentheses of its own: the fields start after the last ")"
    rest = stat[stat.rfind(")") + 2:].split()
    try:
        return int(rest[1]), int(rest[3]), os.path.basename(argv0)
    except (IndexError, ValueError):
        return None


def _ps_table():
    """macOS (and any system without /proc): {pid: (ppid, None, argv[0]'s name)} from one `ps` listing."""
    ps = next((p for p in ("/bin/ps", "/usr/bin/ps") if os.path.exists(p)), "ps")
    try:
        out = subprocess.run([ps, "-axo", "pid=,ppid=,command="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in out.splitlines():
        f = line.split(None, 2)
        if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
            cmd = f[2].split(" ", 1)[0] if len(f) == 3 else ""
            table[int(f[0])] = (int(f[1]), None, os.path.basename(cmd))
    return table


def lookup(proc=None):
    """The process reader: pid -> (ppid, sid, name) or None. proc: a stand-in's table, for tests."""
    if proc is not None:
        return proc.get
    if sys.platform.startswith("linux") and os.path.isdir("/proc/self"):
        return _linux
    return _ps_table().get


def in_core(pid, info):
    """Whether pid's parent chain, or its session leader's, reaches a herdr-core process (pid itself not counted)."""
    seen = set()

    def chain(p):
        for _ in range(DEPTH):
            if p in seen or p <= 1:
                return False
            seen.add(p)
            got = info(p)
            if not got:
                return False
            if got[2] == CORE:
                return True
            p = got[0]
        return False

    me = info(pid)
    if not me:
        return False
    if chain(me[0]):
        return True
    # a parent gone (its child handed to init or a subreaper) still leaves the terminal's shell as its session leader
    sid = me[1]
    return bool(sid and sid != pid and chain(sid))


def from_agent(pid=None, proc=None):
    """Whether the process pid (default: this one) runs in a herdr-core terminal, by its family. Can't look: False."""
    if not LOOK and proc is None:
        return False
    try:
        return in_core(os.getpid() if pid is None else int(pid), lookup(proc))
    except Exception:
        return False
