"""A channel's own permission and runner (dmalis/shepherdr#848, docs/specs/channels.md "How Insiders installs every
merge").

- **The permission:** `shepherdr insiders allow "<schedule>" [--folder <project>]`, person-only (refused in any
  agent's terminal), kept in the channel's root (`<root>/config/install-allow.json`). Run before Insiders exists as the
  candidate's own executable, it makes the root and its marker. It allows nothing on Stable.
- **The runner:** `python3 <candidate>/mods/tasks/bin/shepherdr-task update-shepherdr <run> --channel insiders
  --source <candidate>`. The run and its schedule are read straight from Stable's store file, opened read-only (Stable
  runs the schedules; its old code never sees this). The run must be a run of an allowed schedule, still open, and the
  caller its own terminal. Then a child in its own process session, the guard off its PATH and only the channel's
  session in its environment, stops the channel's service and scheduler, runs the candidate's
  `bin/shepherdr install --channel <name> --source <candidate>`, and starts both again, also when the install failed
  halfway, but then only on a release that passed doctor (start_safe: else stopped). Its outcome is kept in the
  root (`<root>/state/install-outcome.json`, the log beside it).

Like Stable's runner (self_update.py) this guards against mistakes, not against an agent set on getting round it.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import traceback

from . import channel_core, durable, layout
from .base import Fail
from .self_update import finish, TIMEOUT_S

ALLOW = "install-allow.json"
OUTCOME = "install-outcome.json"
FINISHED = ("done",)   # a task's finished state in Stable's list
SCHEDULER = "shepherdr-automations"   # scheduler.SCHEDULER, named here so this module imports no hc-calling code
SYSTEMD_STOPPED = frozenset(("inactive", "failed"))     # systemd's unit states that mean stopped (`is-active`)


def allow_path(root):
    return os.path.join(root, "config", ALLOW)


def outcome_path(root):
    return os.path.join(root, "state", OUTCOME)


def agents_terminal(env=None):
    """In any agent's terminal (a task's or an Assistant's: Shepherdr's guard is set there)."""
    env = os.environ if env is None else env
    return bool(env.get("SHEPHERDR_GUARD_SESSION") or env.get("SHEPHERDR_GUARD_LIVE"))


def _json(p):
    try:
        with open(p) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    durable.write(p, json.dumps(data, indent=1, sort_keys=True) + "\n")


# ---- Stable's store, read only -------------------------------------------------------------------

def stable_list(folder, home=None, env=None):
    """(the project's main folder, Stable's task list for it, its key prefix slug), opened read-only: Stable's places as
    its own code finds them (no SHEPHERDR_ROOT), never through its commands, which may save."""
    from .store import folder_store_path, identity, locate, read_list
    env = dict(os.environ if env is None else env)
    env.pop(layout.ROOT_VAR, None)
    # the folder Stable's own code is told to keep its lists in (SHEPHERDR_TASK_STORE, as base.STORE reads it) is its store
    tasks = (os.environ.get("SHEPHERDR_CHANNEL_STABLE_STORE") or env.get("SHEPHERDR_TASK_STORE")
             or layout.Where(home=home, env=env).path("tasks"))
    loc = locate(folder)
    slug, p = folder_store_path(loc["folder"], tasks, identity(loc["folder"]))
    data = read_list(p)
    if not isinstance(data, dict) or data.get("folder") != loc["folder"]:
        raise Fail(f"Shepherdr Stable has no task list for {loc['folder']}: the schedule runs there, on Stable.")
    return loc["folder"], data, slug


def schedule_in(data, name):
    """The schedule called name (its id or its title) in a task list, or None."""
    for a in data.get("automations") or []:
        if name in (a.get("id"), a.get("title"), str(a.get("id"))):
            return a
    return None


# ---- the permission ------------------------------------------------------------------------------

def allow(name, schedule, folder, env=None, home=None):
    """`shepherdr insiders allow "<schedule>"`: lets that schedule of the project at folder install the channel. Makes
    the root and its marker when they're missing. -> words to say."""
    if agents_terminal(env):
        raise Fail("Only the person can let a schedule install Shepherdr Insiders: run this from your own terminal, "
                   "not an agent's.")
    root = layout.channel_root(name, home)
    main, data, _slug = stable_list(folder, home=home, env=env)
    a = schedule_in(data, schedule)
    if not a:
        raise Fail(f"No schedule called {schedule!r} in {main}'s list on Shepherdr Stable.")
    if not layout.marker(root):
        layout.write_marker(root, name)
    p = allow_path(root)
    cur = _json(p) or {}
    rows = [r for r in cur.get("schedules") or [] if not (r.get("folder") == main and r.get("schedule") == a["id"])]
    rows.append({"folder": main, "schedule": a["id"], "title": a.get("title") or "", "at": int(time.time())})
    _write(p, {"schedules": rows})
    return f"Shepherdr {name.capitalize()} may now be installed by {a.get('title') or a['id']!r} in {main}."


def allowed(root, main, schedule_id):
    return any(r.get("folder") == main and r.get("schedule") == schedule_id
               for r in (_json(allow_path(root)) or {}).get("schedules") or [])


def install_grant(s, t):
    """What the execution boundary lets this task's own start write beyond its task, only for a run, on Stable, of a
    schedule the person let install a channel (the install step): each channel's root whole, and Stable's pipeline
    state (layout.FORK_SYNC). Never Stable's data root, which holds every task's worktree and the store; [] for any
    other task (docs/boundary.md, "The install run")."""
    a = t.get("automation")
    if a is None or layout.is_root() or not any(allowed(layout.channel_root(n), s.loc.get("folder"), a) for n in layout.CHANNELS):
        return []
    return ([layout.channel_root(n) for n in layout.CHANNELS] + [os.path.join(os.path.expanduser("~"), *layout.FORK_SYNC)]
            + install_services())


def install_services():
    """What the install run needs besides the roots to stop and start a channel's service and scheduler from inside the
    wall, which hides /run/user and makes the home read-only (incident 2026-12-06: the boot guard's write was refused,
    `systemctl --user` found no bus and `hc` no core, so no install could run): the unit's folder and the templates'
    (the installer writes both), the user bus's two sockets (systemctl --user: the private one, else the bus) and each
    channel's own core socket (never Stable's). Paths that don't exist are left out where the grant is applied
    (launch.boundary_paths). docs/boundary.md, "The install run", says what this turns down."""
    from .channel_install import Root
    run = channel_core.xdg().get("XDG_RUNTIME_DIR")
    out = []
    for n in layout.CHANNELS:       # the places the installer writes are its Root's own (unit, templates), not named twice
        r = Root(layout.channel_root(n), os.path.expanduser("~"))
        out += [os.path.dirname(r.unit), r.templates]
    if run:
        out += [os.path.join(run, "bus"), os.path.join(run, "systemd", "private")]
        out += [os.path.join(run, "herdr-core", c["session"] + ".sock") for c in layout.CHANNELS.values()]
    return out


# ---- the runner ----------------------------------------------------------------------------------

def check_run(root, ref, folder, env=None, home=None):
    """The run's checks (see the module's words) -> (the run's key, its schedule's id). Raises Fail with the words."""
    from .store import parse_ref
    env = os.environ if env is None else env
    main, data, slug = stable_list(folder, home=home, env=env)
    try:
        _pre, n = parse_ref(ref)
    except Fail:
        n = None
    t = next((x for x in data.get("tasks") or [] if x.get("id") == n), None)
    if not t:
        raise Fail(f"No task {ref} in {main}'s list on Shepherdr Stable.")
    a = schedule_in(data, t.get("automation")) if t.get("automation") else None
    if not a or not allowed(root, main, a["id"]):
        raise Fail("Refused: only a run of a schedule the person let install Shepherdr Insiders can ask for it "
                   "(`shepherdr insiders allow \"<schedule>\"`, from the person's own terminal).")
    key = f"{slug}#{t['id']}"
    if env.get("SHEPHERDR_BROWSER_TASK") != key:
        raise Fail(f"Refused: only the run's own terminal can ask for its install.")
    if t.get("state") in FINISHED:
        raise Fail("That run is done: the schedule's next run asks for it.")
    return key, a["id"]


def child_env(root, env=None):
    """The child's environment: the caller's, without the guard (self_update.clean_env) and without the caller's
    herdr-core variables, with the channel's own session and root."""
    from .self_update import clean_env
    e = clean_env(dict(os.environ if env is None else env))
    e = {k: v for k, v in e.items() if not k.startswith("SHEPHERDR_BROWSER_")}
    put, drop = layout.channel_env({**e, layout.ROOT_VAR: root, "SHEPHERDR_SESSION": layout.CHANNELS[layout.marker(root)]["session"]})
    for k in drop:
        e.pop(k, None)
    e.update(put)
    e["PATH"] = ":".join([os.path.join(root, "bin"), e.get("PATH") or "/usr/bin:/bin"])
    run = channel_core.xdg(e).get("XDG_RUNTIME_DIR")
    if run:
        e.setdefault("XDG_RUNTIME_DIR", run)    # `systemctl --user` finds its bus there, hc its core's socket
    e["SHEPHERDR_HANDED_OVER"] = "1"   # the candidate's installer runs it: no hand-over to another copy
    return e


def now_ms():
    return int(time.time() * 1000)   # the outcome's times, in ms as Stable's runner keeps them (tools/sync reads both)


def channel_root(name):
    """--channel's root: this process's own (SHEPHERDR_ROOT) when it is that channel's, else the channel's fixed root."""
    if name not in layout.CHANNELS or name == "stable":
        raise Fail(f"--channel {name}: no such channel.")
    mine = layout.root()
    root = mine if mine and layout.marker(mine) == name else layout.channel_root(name)
    if mine and mine != root:
        raise Fail(f"--channel {name} from another channel's terminal: refused.")
    if not layout.marker(root):
        raise Fail(f"--channel {name}: its root isn't made yet (`shepherdr insiders allow` makes it).")
    return root


def cmd_update(args):
    """`update-shepherdr <run> --channel <name> --source <candidate>`: the checks, then the child; waits for it unless
    --no-wait (exit 75: running). --check: only the checks, nothing written. --status: how the last install went."""
    from .output import say
    root = channel_root(args.channel)
    src = os.path.realpath(args.source or "")
    if not os.path.isfile(os.path.join(src, "bin", "shepherdr")):
        raise Fail(f"--source {args.source} isn't a Shepherdr checkout.")
    if args.status:
        u = settle_failed(root, settle_dead(root))     # --status alone: --check stays read-only (Codex's 3rd review)
        say(args, u, f"Shepherdr {layout.marker(root).capitalize()} install: {u.get('state') or 'none yet'}")
        return 0
    key, schedule = check_run(root, args.id, args.folder or os.getcwd())
    if (settle_dead(root).get("state") == "running"):
        raise Fail(f"Shepherdr {layout.marker(root).capitalize()}'s install is already running: --status says when it ends.")
    if getattr(args, "check", False):
        say(args, {"ok": True, "run": key}, f"Run {args.id} may ask for Shepherdr {layout.marker(root).capitalize()}'s install.")
        return 0
    _write(outcome_path(root), {"state": "running", "at": now_ms(), "run": key, "schedule": schedule, "source": src})
    argv = [sys.executable, os.path.join(src, "mods", "tasks", "bin", "shepherdr-task"), "_channel-install",
            "--channel", layout.marker(root), "--source", src, "--run", key]
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=child_env(root), start_new_session=True, close_fds=True)
    if getattr(args, "no_wait", False):
        say(args, {"state": "running"}, f"Shepherdr {layout.marker(root).capitalize()} install: started")
        return 75
    try:
        p.wait(timeout=TIMEOUT_S + 60)
    except subprocess.TimeoutExpired:
        pass
    u = _json(outcome_path(root)) or {}
    say(args, u, f"Shepherdr {layout.marker(root).capitalize()} install: {u.get('state')}"
                 + (f"\n{u['tail']}" if u.get("tail") and u.get("state") != "ok" else ""))
    return {"ok": 0, "running": 75}.get(u.get("state"), 1)


STARTING_S = 120   # a "running" outcome whose child never wrote its pid this long after: that child never started
SETTLE_S = 40   # a dead runner's restart, inside the 60 s the pipeline gives --status (tools/sync channel.update_status)


def child_alive(pid):
    """Whether pid is still a channel install's child (not a reused number)."""
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            return b"_channel-install" in f.read()
    except OSError:
        return not os.path.isdir("/proc/self")   # no /proc (macOS): alive is all there is to know


def settle_dead(root):
    """The outcome, after a child that died mid-install (a reboot, a kill) is settled: "failed" with why, and the
    service and scheduler started again on a release that passed doctor (start_safe), so the pipeline rolls back
    instead of waiting on "running" for ever."""
    u = _json(outcome_path(root)) or {}
    if u.get("state") != "running":
        return u
    pid = u.get("pid")
    if pid is not None and child_alive(pid):
        return u
    if pid is None and now_ms() - int(u.get("at") or 0) < STARTING_S * 1000:
        return u
    # failed first, before anything is started: a restart that stalls, or a --status cut off by its caller's deadline,
    # never leaves "running" behind; the pipeline's rollback then installs the last healthy release, and its runner
    # starts both again whatever happens here; a release that failed is never started (start_safe)
    dead = ("the install's runner ended before it finished (the machine restarted, or it was stopped)")
    u.update(state="failed", done_at=now_ms(), code=None, started=[], tail=f"{dead}. Starting its service and scheduler again on a release that passed.")
    _write(outcome_path(root), u)
    started = start_safe(root, wait=0, deadline=time.monotonic() + SETTLE_S)
    u.update(started=started, tail=f"{dead}. Then: " + "; ".join(started))
    _write(outcome_path(root), u)
    return u


def stop_both(root, timeout=None, confirm=False):
    """The channel's service and scheduler stopped while the files change, in the channel's own environment (child_env,
    the detached runner's). Its core is checked first (channel_core): a call that could reach another core stops
    nothing and raises RootRefused. Before the first boot there is no core, and no scheduler to stop. confirm: -> what
    still runs after the stop, or can't be seen stopped, in words (None: both seen stopped)."""
    ch = layout.CHANNELS[layout.marker(root)]
    env = child_env(root)
    booted = channel_core.recorded(root)
    why = channel_core.problem(root, env) if booted else channel_core.env_problem(root, env)
    if why:
        raise layout.RootRefused(f"{why}: nothing was stopped")
    subprocess.run(["systemctl", "--user", "stop", ch["unit"]], capture_output=True, timeout=timeout)
    if booted:
        subprocess.run(["hc", "kill", SCHEDULER], capture_output=True, env=env, timeout=timeout)
    if not confirm:
        return None
    # seen stopped only on a positive answer (the Assistant's check of 0786f21): systemd's not-running exit with
    # inactive or failed, and hc's list (live terminals only) with no scheduler; any other answer is not stopped
    r = subprocess.run(["systemctl", "--user", "is-active", ch["unit"]], capture_output=True, text=True, timeout=timeout)
    # "no such unit" means nothing runs only on a first install: a channel with a `current` is never one
    first = not os.path.lexists(os.path.join(root, "current"))
    unloaded = first and r.returncode == 4 and "not-found" in subprocess.run(
        ["systemctl", "--user", "show", "-p", "LoadState", ch["unit"]], capture_output=True, text=True, timeout=timeout).stdout
    still = [] if unloaded or r.returncode == 3 and r.stdout.strip() in SYSTEMD_STOPPED else [
        "its service still runs" if r.returncode == 0 else "its service can't be seen stopped"]
    if booted:
        r = subprocess.run(["hc", "ls", "--json"], capture_output=True, text=True, env=env, timeout=timeout)
        try:
            ks = json.loads(r.stdout).get("terminals") if r.returncode == 0 else None
            # a list of terminal rows, or no answer: anything else says nothing about the scheduler (#846's must-keep
            # 1). A row is named, or unnamed by its address alone (hc 0.1.23 leaves "name" out: an Assistant's)
            rows = [k for k in ks if k.get("name") == SCHEDULER] if isinstance(ks, list) and all(
                isinstance(k, dict) and isinstance(k.get("name", k.get("address")), str) for k in ks) else None
        except (ValueError, AttributeError, TypeError):
            rows = None
        if rows != []:      # None: no answer to read; rows: the scheduler is listed, live or not
            still.append("its scheduler still runs" if rows and any(k.get("state") == "live" for k in rows)
                         else "its scheduler can't be seen stopped")
    return "; ".join(still) or None


def boot(root, env=None, deadline=None):
    """The channel's core started if it never was (core-start's checks), before its service needs it: -> words, or
    None when it was already."""
    if channel_core.recorded(root):
        return None
    try:
        return channel_core.start(root, env=child_env(root) if env is None else env, deadline=deadline)
    except layout.RootRefused as e:
        return f"its core didn't start: {e}"    # health says so too: the service answers without its core


def start_both(root, wait=45, deadline=None):
    """Both started again, in the channel's own environment (child_env, also when --status settles a dead runner from
    another terminal): the core first if it was never booted, then the service (it connects only to its own core),
    then the scheduler (channel_core.scheduler, once the core checks out; wait: how long to wait to see it run). Every
    step ends by deadline (time.monotonic()) when one is given; a step with no time left is not tried, and says so.
    -> what was done, in words, as it happened."""
    ch = layout.CHANNELS[layout.marker(root)]
    env = child_env(root)
    late = "not tried: the status check's time ran out"
    said = [w for w in [boot(root, env, deadline)] if w]
    if channel_core.left(deadline, 30) <= 0:
        return said + [f"its service {late}", f"its scheduler {late}"]
    try:
        r = subprocess.run(["systemctl", "--user", "start", ch["unit"]], capture_output=True, text=True,
                           timeout=channel_core.left(deadline, 30))
        said.append("its service started" if r.returncode == 0
                    else f"its service didn't start ({(r.stderr or '').strip()[-200:] or f'exit {r.returncode}'})")
    except subprocess.TimeoutExpired:
        said.append("its service didn't answer in time")
    if channel_core.left(deadline, 1) <= 0:
        return said + [f"its scheduler {late}"]
    said.append(channel_core.scheduler(root, env, wait=wait, deadline=deadline)[1])
    return said


def start_safe(root, ok=False, **kw):
    """start_both, but after an install that failed or died (not ok) only on a release that passed doctor: both are
    stopped first and seen stopped (its activation may have started the failed release: Codex's second review), then
    current is started when the record lists it passed, else the installer's own way back, pointed at first. With
    neither the channel stays stopped, saying so: a release that failed is never started again (dmalis/shepherdr#848)."""
    from .channel_install import Refused, Root, point
    r = Root(root, os.path.expanduser("~"))
    cur = r.current_id()
    if ok or not cur:
        return start_both(root, **kw)
    try:
        still = stop_both(root, timeout=channel_core.left(kw.get("deadline"), 30) or 0.1, confirm=True)
    except (layout.RootRefused, subprocess.TimeoutExpired, OSError) as e:
        still = f"it can't be seen stopped ({e})"
    if still:
        return [f"{cur} wasn't started again, but {still}"]
    good = cur in (r.record().get("passed") or [])
    back, no = (None, None) if good else r.way_back(cur)
    if not (good or back):
        return [f"nothing started: {cur} didn't pass and no release that passed doctor can be gone back to"
                + (f" ({no})" if no else "")]
    if back:
        try:
            point(r, back, timeout=channel_core.left(kw.get("deadline"), 30) or 0.1)
        except (Refused, layout.RootRefused, subprocess.TimeoutExpired, OSError) as e:    # said: the caller goes on
            return [f"{cur} wasn't started again, but {e}"]
    return start_both(root, **kw)


def settle_failed(root, u):
    """--status, with no install running: a release the record lists failed (the pipeline's doctor failed on it after
    the install passed, or at its baseline step) never keeps running; it is stopped, as after a failed install
    (start_safe), and the outcome says what was started instead. The pipeline asks it (channel.stop_failed). -> the
    outcome."""
    from .channel_install import Root
    r = Root(root, os.path.expanduser("~"))
    if u.get("state") == "running" or r.current_id() not in (r.record().get("failed") or []):
        return u
    u.update(started=start_safe(root, wait=0, deadline=time.monotonic() + SETTLE_S))
    _write(outcome_path(root), u)
    return u


def install(root, src, log):
    """(exit code or None on a timeout, the end of its output): the candidate's own installer, its output to log."""
    argv = [sys.executable, os.path.join(src, "bin", "shepherdr"), "install", "--channel", layout.marker(root), "--source", src]
    with open(log, "wb") as out:
        out.write(f"$ {' '.join(argv)}\n".encode())
        out.flush()
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        return finish(p, log)


def open_log(root):
    """The install's log, made at once (install() starts it over with its own lines): in the root's installs folder, else,
    when that can't be written, a file of its own in the temp folder: an install's words are never left with no place."""
    log = os.path.join(root, "state", "installs", f"{time.strftime('%Y%m%d-%H%M%S')}.log")
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
        open(log, "ab").close()
        return log
    except OSError:
        fd, log = tempfile.mkstemp(prefix="shepherdr-install-", suffix=".log")
        os.close(fd)
        return log


def note_in(log, text):
    try:
        with open(log, "ab") as out:
            out.write(text.encode(errors="replace"))
    except OSError:
        pass        # the outcome's tail has the same words


def cmd_child(args):
    """`_channel-install`: stop both, install, start both (always tried: start_safe), and keep the outcome. This child's
    stderr goes nowhere (cmd_update), so an exception anywhere in it is the outcome's tail in its words and its trace
    the log (incident 2026-12-06: the boot guard's write was refused inside the wall and the outcome said nothing)."""
    root = layout.root()
    u = _json(outcome_path(root)) or {}
    if u.get("state") != "running" or u.get("run") != args.run:
        return 0
    u["pid"] = os.getpid()      # settle_dead tells a child that died from one still at work
    _write(outcome_path(root), u)
    code, tail, started, log = None, "", [], None
    try:
        log = open_log(root)
        from .channel_install import Root, guard
        guard(Root(root, os.path.expanduser("~")))      # before any installer runs, an older one included (#846)
        still = stop_both(root, confirm=True)       # current moves only after a confirmed stop (#846)
        booted = None if still else boot(root)      # the first install: its activation needs the core up
        started += [booted] if booted else []
        code, tail = (1, f"{still}: nothing was installed") if still else install(root, os.path.realpath(args.source), log)
    except Exception as e:
        tail = f"the install's runner failed before the installer finished: {type(e).__name__}: {e}"
        log = log or open_log(root)
        note_in(log, traceback.format_exc())
    finally:
        try:
            started += start_safe(root, ok=code == 0)
        except Exception as e:      # the install itself may have gone through, but both aren't seen started: failed
            words = f"starting its service and scheduler again failed: {type(e).__name__}: {e}"
            started.append(words)
            tail = f"{tail}\n{words}" if tail else words
            code = None if code == 0 else code      # not "ok": the pipeline's rollback must see it
            log = log or open_log(root)
            note_in(log, traceback.format_exc())
        u.update(state="ok" if code == 0 else "failed", done_at=now_ms(), code=code, log=log, tail=tail, started=started)
        try:
            u["release"] = os.path.basename(os.readlink(os.path.join(root, "current")))
        except OSError:
            pass
        _write(outcome_path(root), u)
    return 0
