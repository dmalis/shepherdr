"""Who is calling a person-only command: the person, or an agent (dmalis/shepherdr#848, `shepherdr insiders allow`).

An agent's terminal is known by its process ancestry, not only by variables an agent's shell could drop: the caller
is refused when this process or any process above it is herdr-core or an agent's CLI (claude, codex), or carries a
terminal's or Shepherdr's guard variables (an agent's shell under another agent). Unlike the task guard (guard.py,
which fails open so agents always start), this fails closed: when the ancestry can't be read (no /proc, a process
above that can't be looked at), the caller is refused. A process above whose environment can't be read (an ssh
session's own process) is judged by its name only.

Agents run as the same user, so this stops mistakes, not a determined agent; their instructions forbid it too.
"""

import os

AGENT_NAMES = ("herdr-core", "claude", "codex", "hc")
AGENT_VARS = ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "SHEPHERDR_GUARD_SESSION", "SHEPHERDR_GUARD_LIVE", "CLAUDECODE")
PROC_VAR = "SHEPHERDR_CALLER_PROC"   # a test's fake process table (honoured only off the live home: agent_caller)


def _read(path, binary=False):
    try:
        with open(path, "rb") as f:
            data = f.read()
        return data if binary else data.decode(errors="replace")
    except OSError:
        return None


def chain(proc="/proc", pid=None):
    """[(pid, name, environment or None)] from pid (this process) up to pid 1, or None when it can't be walked."""
    if not os.path.isdir(proc):
        return None
    if pid is None:
        own = _read(os.path.join(proc, "self-pid"))
        pid = int(own) if own and own.strip().isdigit() else os.getpid()
    out, seen = [], set()
    while pid and pid not in seen:
        seen.add(pid)
        stat = _read(os.path.join(proc, str(pid), "stat"))
        if stat is None or ")" not in stat:
            return None
        name = (_read(os.path.join(proc, str(pid), "comm")) or stat[stat.find("(") + 1:stat.rindex(")")]).strip()
        raw = _read(os.path.join(proc, str(pid), "environ"), binary=True)
        env = None if raw is None else dict(x.decode(errors="replace").split("=", 1)
                                            for x in raw.split(b"\0") if b"=" in x)
        out.append((pid, name, env))
        try:
            pid = int(stat[stat.rindex(")") + 2:].split()[1])
        except (IndexError, ValueError):
            return None
        if pid <= 1:
            break
    return out


def agent_caller(env=None, procs=None, live=True):
    """Why the caller is an agent, or can't be told from one; None for the person's own terminal. live: the command
    acts on the live home, where a test's fake process table (PROC_VAR) is never taken."""
    env = os.environ if env is None else env
    hit = [k for k in AGENT_VARS if env.get(k)]
    if hit:
        return f"this terminal is an agent's ({hit[0]} is set)"
    if procs is None:
        fake = env.get(PROC_VAR)
        procs = chain(fake if fake and not live else "/proc")
    if procs is None:
        return "who is calling can't be told (its processes can't be read)"
    for pid, name, penv in procs:
        if name in AGENT_NAMES or name.startswith("herdr-core"):
            return f"it runs under {name} (process {pid}), an agent's or herdr-core's"
        found = [k for k in AGENT_VARS if (penv or {}).get(k)]
        if found:
            return f"process {pid} ({name}) above it is an agent's terminal ({found[0]})"
    return None
