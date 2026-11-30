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


def core_root(pid, info):
    """The terminal pid runs in, by its family: the first process of that terminal (the one in pid's parent chain, or
    its session leader's, whose parent is herdr-core; pid itself not counted), 0 when the chain ends at init without
    reaching herdr-core, None when it can't be told (a process it can't read, a loop, a chain too long)."""
    seen = set()

    def chain(p, below):
        for _ in range(DEPTH):
            if p <= 1:
                return 0
            if p in seen:
                return None
            seen.add(p)
            got = info(p)
            if not got:
                return None
            if got[2] == CORE:
                return below
            below, p = p, got[0]
        return None

    me = info(pid)
    if not me:
        return None
    up = chain(me[0], pid)
    if up != 0:
        return up
    # a parent gone (its child handed to init or a subreaper) still leaves the terminal's shell as its session leader;
    # a session leader gone, or never a terminal's, is no agent's by family
    sid = me[1]
    return (chain(sid, sid) or 0) if sid and sid != pid else 0


def in_core(pid, info):
    """Whether pid runs in a herdr-core terminal, by its family: True, False, or None (can't tell)."""
    root = core_root(pid, info)
    return None if root is None else bool(root)


INIT_PID_NS = "pid:[4026531836]"  # the kernel's first PID namespace (PROC_PID_INIT_INO), the same on every Linux


def _namespaced(ns="/proc/self/ns/pid", status="/proc/self/status"):
    """Linux: this process is in a PID namespace of its own (a sandbox, a container), so its family above that can't
    be read. Its namespace isn't the kernel's first one, or /proc/self/status's NSpid has more than one pid. A /proc
    mounted inside the namespace shows one NSpid only (review round 2), so the namespace's own link is what tells.
    Neither readable: taken as one."""
    try:
        return os.readlink(ns) != INIT_PID_NS
    except OSError:
        pass
    try:
        with open(status) as f:
            for line in f:
                if line.startswith("NSpid:"):
                    return len(line.split()) > 2
    except OSError:
        pass
    return True


def _core_here():
    """Linux: whether a herdr-core process can be seen from here (in this PID namespace)."""
    try:
        pids = [int(n) for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return False
    return any((_linux(p) or (0, 0, ""))[2] == CORE for p in pids)


def relayed(root):
    """Whether terminal root (its first process) is herdr-task's own action job, as `herdr-task --on` starts one on
    this machine (link.start: `hc run --label herdr.role=action`): the person's action, or an agent's the sending side
    marked --by-agent there, where its family can be read. A label only herdr-core sets, never an environment
    variable."""
    from .base import hc_json
    d = hc_json("ls", "--label", "herdr.role=action") or {}
    for k in d.get("terminals") or []:
        addr = str(k.get("address") or "")
        if k.get("state") != "live" or not addr or "/" in addr:
            continue
        pid = k.get("pid") or (hc_json("get", addr) or {}).get("pid")
        if pid == root:
            return True
    return False


def from_agent(pid=None, proc=None):
    """Whether the process pid (default: this one) is an agent's, by its family: it runs in a herdr-core terminal that
    isn't herdr-task's own action job. When that can't be told (a PID namespace, a process it can't read, an error),
    it is taken as an agent's: the person's calls run where their family can be read."""
    if not LOOK and proc is None:
        return False
    try:
        own = pid is None
        if own and proc is None and sys.platform.startswith("linux") and _namespaced() and not _core_here():
            # a namespace with no herdr-core in it (a sandbox inside an agent's terminal): its family above can't be read.
            # One holding herdr-core too (Shepherdr run in a container) reads its families as the host does
            return True
        root = core_root(os.getpid() if own else int(pid), lookup(proc))
        if root is None:
            return True
        if not root:
            return False
        return not (proc is None and relayed(root))
    except Exception:
        return True
