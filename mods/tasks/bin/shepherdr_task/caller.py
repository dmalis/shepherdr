"""Who is calling a person-only command: the person, or an agent (dmalis/shepherdr#848, `shepherdr insiders allow`).

An agent's terminal is known by its process ancestry, not only by variables an agent's shell could drop: the caller
is refused when this process or any process above it is herdr-core or an agent's CLI (claude, codex), or carries a
terminal's or Shepherdr's guard variables (an agent's shell under another agent). Unlike the task guard (guard.py,
which fails open so agents always start), this fails closed: when the ancestry can't be read (no /proc, a process
above that can't be looked at), the caller is refused. A process above whose environment can't be read (an ssh
session's own process) is judged by its name only.

Agents run as the same user, so this stops mistakes, not a determined agent; their instructions forbid it too.
"""

import json
import os
import re

AGENT_NAMES = ("herdr-core", "claude", "codex", "hc")
AGENT_VARS = ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "SHEPHERDR_GUARD_SESSION", "SHEPHERDR_GUARD_LIVE", "CLAUDECODE")
PROC_VAR = "SHEPHERDR_CALLER_PROC"   # a test's fake process table (honoured only off the live home: agent_caller)
PID_INIT_NS = "pid:[4026531836]"     # the kernel's first pid namespace (PROC_PID_INIT_INO, fixed in the kernel)


def _read(path, binary=False):
    try:
        with open(path, "rb") as f:
            data = f.read()
        return data if binary else data.decode(errors="replace")
    except OSError:
        return None


def chain(proc="/proc", pid=None):
    """[(pid, name, environment or None)] from pid (this process) up to pid 1, pid 1 included, or None when it can't
    be walked. A pid outside the kernel's first pid namespace (PID_INIT_NS: a sandbox or container) has ancestors
    this walk can't see, an agent among them, so its chain can't be walked either."""
    if not os.path.isdir(proc):
        return None
    if pid is None:
        own = _read(os.path.join(proc, "self-pid"))
        pid = int(own) if own and own.strip().isdigit() else os.getpid()
    try:
        if os.readlink(os.path.join(proc, str(pid), "ns", "pid")) != PID_INIT_NS:
            return None
    except OSError:
        return None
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


def served_by(service_pid, env=None, procs=None, live=True):
    """Why this process isn't run by Shepherdr's own running service, with no agent between them; None when it is
    (the yes from a card, docs/specs/channels.md). service_pid is the pid the service's own run file names. What runs
    above the service (systemd, or herdr-core where it was started from) is not judged: it is the install's, not the
    caller's. Fails closed like agent_caller: an unreadable chain, or a service not found in it, is a refusal."""
    env = os.environ if env is None else env
    if procs is None:
        fake = env.get(PROC_VAR)
        procs = chain(fake if fake and not live else "/proc")
    if procs is None:
        return "who is calling can't be told (its processes can't be read)"
    if not service_pid:
        return "the running service can't be found, so the answer can't be told from an agent's"
    below = []
    for item in procs:
        if item[0] == service_pid:
            return agent_caller(env, below, live)
        below.append(item)
    return "it isn't run by Shepherdr's own service"


# ---- caller() (layer 5b part 3, docs/specs/layers/5b-the-owner.md, "caller()") ----------------------------------

DEVELOPER, UNPLACED = "developer", "unplaced"


def _terminal(tid):
    from .base import hc_json
    return hc_json("get", tid)


_KEY = re.compile(r"^[A-Za-z]+[0-9]*-[0-9]+$")


def task_of(label):
    """A terminal's task label -> its task's key, as the contract and its conversation name it (SHOP-4), else None.
    launch labels a task's terminals with its list's own key (<list slug>#<n>), which the contract would read as a
    slot (worker:<task>#<slot>): the number is read through that list's prefix (its folder's, before it has one), as
    the task's own ref is (store.ref). A label that is a task's key already is itself; a list that can't be read:
    None (layer 10d part 4)."""
    label = str(label or "")
    slug, hashed, n = label.rpartition("#")
    if not hashed:
        return label if _KEY.match(label) else None
    if not slug or not n.isdigit():
        return None
    from . import base
    try:
        with open(os.path.join(base.STORE, f"{slug}.json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    pre = d.get("prefix")
    if not pre and d.get("folder"):
        from .store import auto_prefix
        pre = auto_prefix(os.path.basename(str(d["folder"]).rstrip("/")))
    return f"{pre}-{n}" if pre else None


def role_of(labels):
    """The agent a terminal's labels name: worker:<task key>, reviewer:<task key>, assistant:<project>; else
    unplaced (a helper, a shell, a terminal with no agent, a task whose list can't be read)."""
    role = labels.get("shepherdr.role") or "worker"
    if role == "coordinator":
        space = labels.get("shepherdr.coordinator.space") or labels.get("shepherdr.space")
        return f"assistant:{space}" if space else UNPLACED
    task = task_of(labels.get("shepherdr.task")) if role in ("worker", "reviewer") else None
    return f"{role}:{task}" if task else UNPLACED


def caller(pid=None, procs=False, terminal=None):
    """Who is calling, from evidence it can't forge, never an argument -> DEVELOPER, worker:<task>,
    reviewer:<task>, assistant:<project> or UNPLACED. procs: the process chain from pid (default: this process) up,
    from the kernel (chain(), read here when not given; None, as chain() gives, is a chain that can't be read);
    terminal: herdr-core's record of a terminal id.

    - A herdr-core terminal counts only when its root process (its record's pid) is one of the caller's ancestors:
      the terminal ids the chain's environments name are only where to look, so a process that names another
      terminal is still its own terminal's. That terminal's labels name the agent (role_of).
    - No such terminal: outside herdr-core's family and every agent's CLI (agent_caller) is the developer's own
      shell; under them, or with ancestry that can't be read, unplaced. A terminal with no agent is unplaced too,
      the app's own shell included: herdr-core records nothing a process can't set about who opened a terminal (its
      labels and its parent are set by whoever starts it), so no terminal is proof of the developer."""
    procs, terminal = chain(pid=pid) if procs is False else procs, terminal or _terminal
    if not procs:
        return UNPLACED
    pids = {p for p, _, _ in procs}
    for tid in dict.fromkeys((env or {}).get("HC_TERMINAL_ID") for _, _, env in procs):
        k = terminal(tid) if tid else None
        if k and k.get("pid") in pids:
            return role_of(k.get("labels") or {})
    return UNPLACED if agent_caller(env={}, procs=procs) else DEVELOPER
