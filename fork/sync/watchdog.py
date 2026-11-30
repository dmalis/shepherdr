"""The install's watchdog (dmalis/shepherdr#738; fork/specs/sync-pipeline.md, "The watchdog").

A run that dies, or stalls, after its install moved the folder leaves the phase at installing, installed or
rolling-back, and until another run of the schedule starts nothing finishes it: with Shepherdr's service or scheduler
down, no run starts at all. So when the install step sets the phase to installing (and recover to rolling-back), it
also sets up a user timer: systemd --user on Linux, launchd on macOS. The timer runs `fork/bin/sync watchdog` every
few minutes.

The watchdog never starts an install. It only finishes one, and only with the install step's own steps: the update's
outcome read, health, and on failure rollback. It acts only when all of these hold:
- the phase is open and has stood for STALL_S;
- the lease's run is still open, and (live) may ask for the update: a run of a schedule the person let update
  Shepherdr. It acts as that run, with the run's key as the terminal key update-shepherdr compares;
- it holds its own flock, so a second watchdog stops at once. Every state change still takes the state's flock.

When it acts, it tells the person, and the record lands in the state (`watchdog`). With no install open, it removes
its timer.

The timer runs a copy of the pipeline's code in the state folder (`watchdog/`), so it outlives the run's worktree. It
is named apart from Shepherdr's and herdr-core's units (the task guard refuses those). Scratch roots set no timer
unless FORK_SYNC_SCRATCH_TIMER=1: the tests' fake systemctl and launchctl."""
import contextlib
import os
import pwd
import shutil
import subprocess
import sys
import time

from . import install, names, state
from .state import Refused

NAME = "fork-sync-watchdog"           # never shepherdr-* or herdr-*: the task guard keeps those for the live units
LABEL = "local." + NAME               # launchd's; no "herdr" in it either
STALL_S = 20 * 60                     # the phase stood this long: the run isn't finishing it
EVERY_S = 5 * 60
OPEN = ("installing", "installed", "rolling-back")
SCRATCH_TIMER = "FORK_SYNC_SCRATCH_TIMER"
HERE = os.path.dirname(os.path.abspath(__file__))       # fork/sync
SYNC = os.path.join(os.path.dirname(HERE), "bin", "sync")


def macos():
    return sys.platform == "darwin"


def real_home():
    try:
        return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return os.path.realpath(os.path.expanduser("~"))


def timers_here(p):
    """Whether this root may set a timer: the person's own home, or a scratch root whose test says so (its fake
    systemctl and launchctl first on PATH). A scratch root never reaches the real user manager otherwise."""
    return os.environ.get(SCRATCH_TIMER) == "1" or os.path.realpath(p.home) == real_home()


def files(p):
    """The timer's own files under the root."""
    if macos():
        return [os.path.join(p.home, "Library", "LaunchAgents", LABEL + ".plist")]
    d = os.path.join(p.home, ".config", "systemd", "user")
    return [os.path.join(d, NAME + ".service"), os.path.join(d, NAME + ".timer")]


def code_dir(p):
    return os.path.join(p.dir, "watchdog")


def tool(*argv):
    """systemctl or launchctl, on this unit only. (exit code, words); never raises."""
    try:
        r = subprocess.run(list(argv), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, type(e).__name__
    return r.returncode, (r.stderr or r.stdout).strip()[-300:]


def copy_code(p):
    """fork/bin/sync and fork/sync/*.py into the state folder: the timer runs these, whatever happens to the
    worktree it came from."""
    dest = code_dir(p)
    tmp = dest + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, "bin"), mode=0o700)
    os.makedirs(os.path.join(tmp, "sync"), mode=0o700)
    shutil.copy2(SYNC, os.path.join(tmp, "bin", "sync"))
    for f in os.listdir(HERE):
        if f.endswith(".py"):
            shutil.copy2(os.path.join(HERE, f), os.path.join(tmp, "sync", f))
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)
    return os.path.join(dest, "bin", "sync")


def argv_for(p, repo):
    """The timer's command: the copy, the run's worktree, and the root unless it is the person's home."""
    entry = copy_code(p)
    scratch = os.path.realpath(p.home) != real_home()
    return [sys.executable, entry, "watchdog", "--repo", os.path.abspath(repo)] + (["--root", p.home] if scratch else [])


def env_for():
    """What the timer's run needs from the arming run's environment: PATH (shepherdr-task, git, gh) and herdr-core's
    session. Nothing else: no terminal, no task key (the watchdog sets the run's own when it acts)."""
    keep = {"PATH": os.environ.get("PATH", "")}
    for k in ("HC_SESSION", "SHEPHERDR_SESSION", "SHEPHERDR_TASK_STORE"):
        if os.environ.get(k):
            keep[k] = os.environ[k]
    if os.environ.get(SCRATCH_TIMER) == "1":
        keep.update({k: v for k, v in os.environ.items() if k.startswith("FORK_SYNC_") or k.startswith("FAKE_")})
    return keep


def systemd_quote(word):
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def unit_text(argv, env):
    service = ("[Unit]\nDescription=Shepherdr fork: finish a stalled install (fork/sync/watchdog.py)\n\n"
               "[Service]\nType=oneshot\n" +
               "".join(f"Environment={systemd_quote(f'{k}={v}')}\n" for k, v in sorted(env.items())) +
               "ExecStart=" + " ".join(systemd_quote(a) for a in argv) + "\n")
    timer = ("[Unit]\nDescription=Shepherdr fork: the install's watchdog\n\n"
             f"[Timer]\nOnActiveSec={EVERY_S}s\nOnUnitActiveSec={EVERY_S}s\nAccuracySec=30s\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return service, timer


def plist_text(argv, env):
    from xml.sax.saxutils import escape

    def s(x):
        return f"<string>{escape(str(x))}</string>"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n'
            f"<key>Label</key>{s(LABEL)}\n"
            "<key>ProgramArguments</key><array>" + "".join(s(a) for a in argv) + "</array>\n"
            "<key>EnvironmentVariables</key><dict>" +
            "".join(f"<key>{escape(k)}</key>{s(v)}" for k, v in sorted(env.items())) + "</dict>\n"
            f"<key>StartInterval</key><integer>{EVERY_S}</integer>\n"
            "<key>RunAtLoad</key><false/>\n"
            "</dict></plist>\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def arm(p, repo, live):
    """Sets up the timer (or sets it up again: the newest run's code and worktree). Returns what was done, for the
    step's JSON line: "set", "not here" (a scratch root) or "failed: <why>". A timer that can't be set never stops the
    install; the next run, as before, finishes it."""
    if not timers_here(p):
        return "not here"
    try:
        argv, env = argv_for(p, repo), env_for()
        if macos():
            write(files(p)[0], plist_text(argv, env))
            target = f"gui/{os.getuid()}"
            tool("launchctl", "bootout", f"{target}/{LABEL}")       # an older copy, if one is loaded
            code, why = tool("launchctl", "bootstrap", target, files(p)[0])
        else:
            service, timer = unit_text(argv, env)
            write(files(p)[0], service)
            write(files(p)[1], timer)
            code, why = tool("systemctl", "--user", "daemon-reload")
            if code == 0:
                code, why = tool("systemctl", "--user", "enable", "--now", NAME + ".timer")
    except OSError as e:
        return f"failed: {type(e).__name__}"
    return "set" if code == 0 else f"failed: {why or 'no answer'}"


def disarm(p):
    """Removes the timer: its files, then the unit (launchd's bootout ends the job that calls it, so it goes last)."""
    if not timers_here(p):
        return "not here"
    there = [f for f in files(p) if os.path.exists(f)]
    if not there:
        return "none"
    for f in there:
        with contextlib.suppress(OSError):
            os.remove(f)
    if macos():
        tool("launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}")
    else:
        tool("systemctl", "--user", "disable", "--now", NAME + ".timer")
        tool("systemctl", "--user", "daemon-reload")
    return "removed"


@contextlib.contextmanager
def only_one(p):
    """The watchdog's own flock, never waited for: yields False when another watchdog holds it."""
    import fcntl
    os.makedirs(p.dir, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(p.dir, "watchdog.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def tell(p, run, did, outcome, why=None, live=True):
    """The person hears what the watchdog did: an alert from a terminal of its own on herdr-core, which stays in the
    bell as any alert not from a task's agent does (a watchdog run has no terminal, and borrowing the run's would
    speak as its agent), and a record kept in the state (`watchdog`, with whether the alert went)."""
    rec = {"at": state.stamp(), "run": run, "did": did, "outcome": outcome, **({"why": why} if why else {})}
    title = f"The Shepherdr install stalled: the watchdog {did}"
    body = f"Outcome: {outcome}." + (f" {why}" if why else "") + " fork/bin/sync preflight says where it stands."
    told = False
    if live or os.environ.get(SCRATCH_TIMER) == "1":       # a scratch root's alert goes to its test's fake hc only
        code, _ = tool("hc", "run", "--bg", "--no-parent", "--no-notify", "--rm", "--name", NAME, "--",
                       names.task(), "alert", title[:240], "--body", body[:4000])
        told = code == 0
    rec["told"] = told
    with state.locked(p) as st:
        st["watchdog"] = rec
    return rec


def finish_it(p, run, folder, repo, live, now, sleep):
    """The install step's own steps from where the phase stands, until it is final or waits. -> (did, outcome, why)."""
    did, failed_health = [], False
    for _ in range(6):
        with state.locked(p) as st:
            phase, ins, rb = st.get("phase"), dict(st.get("install") or {}), dict(st.get("rollback") or {})
        try:
            if phase == "installed" and failed_health:
                did.append("rolled back")
                install.rollback(p, run, folder, live=live, now=now, sleep=sleep)
            elif phase == "installing" and ins.get("ask"):
                did.append("read the update's outcome")
                install.install(p, run, folder, repo, ins["sha"], live=live, now=now, sleep=sleep)
            elif phase == "installing":
                # never asked for: the watchdog asks no update of the candidate, only rollback's of the baseline
                did.append("rolled back an install whose update was never asked for")
                install.rollback(p, run, folder, live=live, now=now, sleep=sleep)
            elif phase == "installed":
                did.append("ran health")
                install.health(p, run, folder, repo, ins["sha"], live=live, sleep=sleep)
            elif phase == "rolling-back":
                did.append("finished the rollback" if not rb.get("recover") else "finished the recover")
                install.rollback(p, run, folder, live=live, now=now, sleep=sleep)
            else:
                return did, phase, None
        except Refused as e:
            out = e.fields.get("outcome")
            if out == "failed" and e.fields.get("next") == "health":
                continue                    # the update failed: health still runs (it may have half-landed)
            if out == "rollback" and e.fields.get("next") == "rollback":
                failed_health = True        # health failed: the install step's own rollback is next
                continue
            if out == "wait" and e.fields.get("next") == "health":
                return did, "waiting", e.why  # health passed, only the tag is pending: the next tick retries it
            return did, out or "stopped", e.why
    with state.locked(p) as st:
        return did, st.get("phase"), None


def watchdog(p, repo, live=True, now=time.time, sleep=time.sleep, owner=state.task_state):
    """`watchdog`: one look, from the timer. Returns its JSON fields; refused only when another watchdog runs."""
    with only_one(p) as mine:
        if not mine:
            raise Refused("another watchdog is running", outcome="nothing")
        with state.locked(p) as st:
            phase, at, lease = st.get("phase"), st.get("phase_at"), dict(st.get("lease") or {})
        if phase not in OPEN:
            return {"acted": False, "phase": phase, "timer": disarm(p)}
        try:
            age = now() - state.parse_stamp(at)
        except (TypeError, ValueError):
            age = None
        if age is None or age < STALL_S:
            return {"acted": False, "phase": phase, "why": "the run may still be finishing it"}
        run, folder = lease.get("run"), lease.get("folder")
        if not run or not folder or owner(run, folder) != "open":
            # its run is over: the schedule's next run takes the lease and resumes it
            return {"acted": False, "phase": phase, "why": "the run that owns the install isn't open"}
        saved = os.environ.get("SHEPHERDR_BROWSER_TASK")
        try:
            if live:
                t = install.task_json(run, folder) or {}
                if t.get("key"):
                    os.environ["SHEPHERDR_BROWSER_TASK"] = t["key"]     # acting as that run (update-shepherdr's check)
                why = install.may_ask(run, folder)
                if why:
                    return {"acted": False, "phase": phase, "why": why}
            did, outcome, why = finish_it(p, run, folder, repo, live, now, sleep)
        finally:
            if saved is None:
                os.environ.pop("SHEPHERDR_BROWSER_TASK", None)
            else:
                os.environ["SHEPHERDR_BROWSER_TASK"] = saved
        if not did or outcome in ("wait", "waiting"):
            # still running, or health passed with only its tag pending: the next look tries again, quietly
            return {"acted": False, "phase": phase, "why": why or "the update is still running"}
        rec = tell(p, run, ", then ".join(did), outcome, why, live=live)
        with state.locked(p) as st:
            left = st.get("phase")
        timer = disarm(p) if left not in OPEN else "kept"
        return {"acted": True, "phase": left, "did": rec["did"], "outcome": outcome, "told": rec["told"],
                "timer": timer}
