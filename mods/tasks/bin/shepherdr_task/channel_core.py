"""A channel's own herdr-core, and only its own (dmalis/shepherdr#848, docs/specs/channels.md "Its own core").

herdr-core keeps each session apart (its socket `<XDG_RUNTIME_DIR>/herdr-core/<session>.sock`, its state
`<XDG_STATE_HOME>/herdr-core/<session>/`), so Insiders' core is the session `shepherdr-insiders`. Before any herdr-core
call from a channel's root, `problem()` checks that the call reaches that core:
- herdr-core's shared config.toml pins no top-level `socket` (it would send every session to one core);
- none of the caller's herdr-core variables cross (HC_SOCKET, HC_CORE_ID, HC_TERMINAL_ID, HC_TERMINAL_SOCKET), except
  a terminal's own of the channel's core (its HC_TERMINAL_SOCKET is that session's socket: an Insiders agent);
- HC_SESSION is the channel's session;
- the session's core.json has the id the channel recorded at its first boot.

**First boot:** `<root>/bin/shepherdr insiders core-start` starts the core after the socket and variable checks, from a
clean environment (HOME, USER, PATH, LANG, HC_SESSION and the resolved XDG_RUNTIME_DIR, XDG_STATE_HOME and
XDG_CONFIG_HOME, the same every later call uses: `xdg()`, plus the channel's own SHEPHERDR_ROOT, SHEPHERDR_SESSION and
HERDR_APP_HOME and its commands first on PATH, which every terminal, agent and reader it starts inherits), then records
the id from that session's core.json.
"""

import json
import os
import socket
import subprocess
import sys
import time

from . import layout

RECORD = "core.json"   # <root>/state/core.json: {"id", "session", "xdg"}


def xdg(env=None, home=None):
    """The three XDG folders herdr-core resolves, as every call from the channel uses them: an absolute variable, else
    the default (/run/user/<uid> for the runtime folder, else none)."""
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    run = layout._abs(env.get("XDG_RUNTIME_DIR")) or (f"/run/user/{os.getuid()}" if os.path.isdir(f"/run/user/{os.getuid()}") else None)
    out = {"XDG_STATE_HOME": layout._abs(env.get("XDG_STATE_HOME")) or os.path.join(home, ".local", "state"),
           "XDG_CONFIG_HOME": layout._abs(env.get("XDG_CONFIG_HOME")) or os.path.join(home, ".config")}
    if run:
        out["XDG_RUNTIME_DIR"] = run
    return out


def session_of(root):
    return layout.CHANNELS[layout.marker(root)]["session"]


def record_path(root):
    return os.path.join(root, "state", RECORD)


def recorded(root):
    try:
        with open(record_path(root)) as f:
            r = json.load(f)
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def core_id(session, env=None, home=None):
    """The id in that session's core.json (herdr-core's state), or None."""
    p = os.path.join(xdg(env, home)["XDG_STATE_HOME"], "herdr-core", session, "core.json")
    try:
        with open(p) as f:
            return (json.load(f) or {}).get("id")
    except (OSError, ValueError, AttributeError):
        return None


def holders(session, env=None, home=None):
    """[(pid, HOME)] of the herdr-core processes on this session in the runtime folder the channel uses (read from
    /proc: none where there is none), for naming whose core holds a socket."""
    run = xdg(env, home).get("XDG_RUNTIME_DIR")
    out = []
    try:
        pids = sorted(int(n) for n in os.listdir("/proc") if n.isdigit())
    except OSError:
        return out
    for pid in pids:
        try:
            with open(f"/proc/{pid}/comm") as f:
                if f.read().strip() != "herdr-core":
                    continue
            with open(f"/proc/{pid}/environ", "rb") as f:
                e = dict(kv.split(b"=", 1) for kv in f.read().split(b"\0") if b"=" in kv)
        except (OSError, ValueError):
            continue
        got = {k.decode(errors="replace"): v.decode(errors="replace") for k, v in e.items()}
        if got.get("HC_SESSION") == session and (layout._abs(got.get("XDG_RUNTIME_DIR")) or run) == run:
            out.append((pid, got.get("HOME") or "unknown"))
    return out


def stray(session, env=None, home=None, root=None):
    """Words for a core that holds this session's socket but isn't the channel's, or None: the socket answers and the
    channel's state folder has no record of the core behind it (core.json missing), or has another one's than the
    channel recorded (root: the channel's root, where its record is). Names the pid and HOME of the herdr-core process
    on that session when it can be read, so a leftover of a test's (its throwaway HOME gone) is seen for what it is
    (dmalis/shepherdr#899)."""
    run = xdg(env, home).get("XDG_RUNTIME_DIR")
    if not run:
        return None
    path = os.path.join(run, "herdr-core", session + ".sock")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            s.connect(path)
    except (OSError, ValueError):
        return None
    have = core_id(session, env, home)
    rec = (recorded(root) or {}).get("id") if root else None
    if have and rec in (None, have):
        return None
    who = holders(session, env, home)
    names = "; ".join(f"pid {pid}, HOME {h}" for pid, h in who)
    return "a core from elsewhere holds this session's socket (" + (names or "its pid isn't known") + ")"


def pinned(env=None, home=None):
    """herdr-core's config.toml's top-level `socket` (bare or quoted key), or None: layout.pinned_socket."""
    return layout.pinned_socket(os.path.join(xdg(env, home)["XDG_CONFIG_HOME"], "herdr-core", "config.toml"))


def env_problem(root, env=None, home=None):
    """Why a herdr-core call from here could reach another core than the channel's, before its id is looked at."""
    env = os.environ if env is None else env
    pin = pinned(env, home)
    if pin:
        return f"herdr-core's config.toml pins every session's socket to {pin}: the channel's core would be Stable's"
    want = env.get("SHEPHERDR_SESSION") or session_of(root)
    run = xdg(env, home).get("XDG_RUNTIME_DIR")
    own = os.path.join(run, "herdr-core", want + ".sock") if run else None
    mine = bool(own and env.get("HC_TERMINAL_SOCKET") == own)    # a terminal of the channel's own core
    for k in layout.CALLER_VARS:
        if env.get(k) and not (mine and k in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET")):
            return f"{k} is set (the caller's herdr-core): it would reach that core, not the channel's own"
    if env.get("HC_SESSION") != want:
        return f"HC_SESSION is {env.get('HC_SESSION') or 'not set'}, not the channel's own ({want})"
    return None


def problem(root, env=None, home=None):
    """Why herdr-core calls from the channel's root can't go ahead, or None: env_problem, then the recorded id."""
    why = env_problem(root, env, home)
    if why:
        return why
    rec = recorded(root)
    if not rec or not rec.get("id"):
        return f"the channel's core was never started: run `{os.path.join(root, 'bin', 'shepherdr')} insiders core-start`"
    session = (env if env is not None else os.environ).get("SHEPHERDR_SESSION") or session_of(root)
    have = core_id(session, env, home)
    if have != rec["id"]:
        return (f"the core of session {session} isn't the one the channel recorded ({have or 'none there'}): "
                "a different core answers there" + (f"; {words}" if (words := stray(session, env, home, root)) else ""))
    return None


def clean_env(root, env=None, home=None):
    """The core's start environment: only HOME, USER, PATH, LANG, HC_SESSION and the resolved XDG folders."""
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    session = env.get("SHEPHERDR_SESSION") or session_of(root)
    path = [os.path.join(root, "bin")] + [p for p in (env.get("PATH") or "/usr/bin:/bin").split(":") if p]
    out = {"HOME": home, "USER": env.get("USER") or os.path.basename(home), "PATH": ":".join(dict.fromkeys(path)),
           "LANG": env.get("LANG") or "C.UTF-8", "HC_SESSION": session,
           layout.ROOT_VAR: root, "SHEPHERDR_SESSION": session,
           "HERDR_APP_HOME": layout.places(home, {layout.ROOT_VAR: root})["app_home"]}
    out.update(xdg(env, home))
    return out


def start(root, env=None, home=None, wait=20, deadline=None):
    """`insiders core-start`: the checks, the core started from a clean environment, its id recorded. -> words.
    A core already recorded and answering is left as it is. deadline (time.monotonic()): it gives up by then."""
    env = dict(os.environ if env is None else env)
    session = env.get("SHEPHERDR_SESSION") or session_of(root)
    if session in layout.STABLE_SESSIONS:
        raise layout.RootRefused(f"{session} is Stable's live session: the channel's core is its own")
    env["HC_SESSION"] = session
    for k in layout.CALLER_VARS:
        env.pop(k, None)
    why = env_problem(root, env, home)
    if why:
        raise layout.RootRefused(why + ": nothing was started")
    rec = recorded(root)
    if rec and rec.get("id") and core_id(session, env, home) == rec["id"]:
        return f"The core of {session} is already the channel's ({rec['id']})."
    ce = clean_env(root, env, home)
    try:
        r = subprocess.run(["hc", "server", "start"], env=ce, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=left(deadline, 60) or 0.1)
    except subprocess.TimeoutExpired:
        raise layout.RootRefused("hc server start didn't answer in time")
    if r.returncode != 0:
        raise layout.RootRefused(f"hc server start failed: {(r.stderr or r.stdout).strip()[:300]}")
    cid = None
    for _ in range(int(left(deadline, wait) * 4)):
        cid = core_id(session, ce, home)
        if cid:
            break
        time.sleep(0.25)
    if not cid:
        raise layout.RootRefused(f"the core of {session} started but wrote no core.json in {ce['XDG_STATE_HOME']}")
    os.makedirs(os.path.dirname(record_path(root)), exist_ok=True)
    tmp = record_path(root) + f".tmp-{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump({"id": cid, "session": session, "xdg": {k: v for k, v in ce.items() if k.startswith("XDG_")},
                   "at": int(time.time())}, f, indent=1)
        f.write("\n")
    os.replace(tmp, record_path(root))
    return f"Started the core of {session} ({cid}) and recorded it."



# the release's shepherdr-task says its code's hash and its store, as the scheduler records them (scheduler.py, automations.py)
_PROBE = ("import json, sys; sys.path.insert(0, sys.argv[1]); from shepherdr_task import base, scheduler; "
          "print(json.dumps({'hash': scheduler.script_hash(), 'store': base.STORE, 'entry': base.ENTRY}))")


def left(deadline, most):
    """Seconds a step may take: most, cut to what is left before deadline (time.monotonic()), never below 0."""
    return most if deadline is None else max(0.0, min(most, deadline - time.monotonic()))


def scheduler(root, env=None, home=None, wait=45, poll=1.0, deadline=None):
    """(ok, words): the channel's scheduler checked, and started when it is needed (`shepherdr-task scheduler --ensure`
    from the root's commands, in the core's clean environment), only once the core checks out. ok when nothing is at
    work yet (a fresh channel needs none), or once the scheduler's own record (.scheduler.json in the channel's store,
    written as it starts and again as it re-execs) names a live scheduler running the code of the release current
    names, as Stable's health asks (tools/sync install.scheduler_line): hc taking the launch isn't enough. wait: how
    long to wait for it (0: one look, for a caller that mustn't block); deadline (time.monotonic()): every step ends
    by then, for a caller with a time limit of its own (a dead runner's --status)."""
    env = os.environ if env is None else env
    ce = clean_env(root, env, home)
    if ce["HC_SESSION"] in layout.STABLE_SESSIONS:
        return False, f"its scheduler wasn't checked: {ce['HC_SESSION']} is Stable's live session"
    why = problem(root, ce, home)
    if why:
        return False, f"its scheduler wasn't checked: {why}"
    cli = layout.own_command("shepherdr-task", env=ce)
    if not cli:
        return False, f"its scheduler wasn't checked: no shepherdr-task in {os.path.join(root, 'bin')}"
    try:
        r = subprocess.run([cli, "scheduler", "--ensure", "--json"], env=ce, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=left(deadline, 20) or 0.1)
        out = json.loads(r.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return False, f"its scheduler's check failed ({e.__class__.__name__})"
    if out.get("needed") is False:
        return True, "nothing is at work yet: it needs no scheduler"
    try:
        p = subprocess.run([sys.executable, "-c", _PROBE, os.path.join(root, "current", "mods", "tasks", "bin")],
                           env=ce, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=left(deadline, 30) or 0.1)
        want = json.loads(p.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError):
        want = {}
    if not want.get("hash") or not want.get("store"):
        return False, "its scheduler wasn't checked: the release's shepherdr-task can't say its code's hash"
    rec_path = os.path.join(want["store"], ".scheduler.json")
    from . import scheduler as tasks_scheduler
    end = time.monotonic() + left(deadline, wait)
    while True:
        look = left(deadline, 10)               # the last look gets what is left of the caller's time, never more
        if deadline is not None and look <= 0:
            return False, "its scheduler wasn't checked: the status check's time ran out"
        rec = tasks_scheduler.record(rec_path, look, want.get("entry"))   # the one check, Stable's install health's too
        alive = rec["alive"]
        if rec["ours"] and rec["hash"] == want["hash"]:
            return True, "its scheduler is running the release's code"
        if time.monotonic() >= end:
            break
        time.sleep(poll)
    if not out.get("running"):
        return False, f"its scheduler didn't start: {out.get('note') or (r.stderr or '').strip()[-300:] or 'no answer'}"
    if not alive and rec["cut"]:
        return False, "its scheduler couldn't be verified in the time left: the check of its process ran out of time"
    if not alive:
        return False, "its scheduler isn't running: hc took the launch, but no live scheduler wrote its record"
    return False, "its scheduler still runs older code than the release's"
