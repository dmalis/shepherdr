"""Keeps the scheduler (shepherdr-automations) running on this machine."""

import hashlib
import json
import os
import subprocess
import sys
import time
import zipfile

from .base import bundle, ENTRY, hc_json, HOME, LIVE_ENTRY, run
from .store import read_list, store_files, TaskState

AT_WORK = (TaskState.SCHEDULED, TaskState.QUEUED, TaskState.RUNNING, TaskState.READY)   # a list that wants the scheduler


def script_hash(path=None):
    """The hash of this shepherdr-task's code; path: of another entry's (LIVE_ENTRY: what a channel's `current`
    names now)."""
    return hashlib.sha1(bundle(path)).hexdigest()


def follow(started):
    """The entry the running scheduler re-execs into when the code it would start now differs from what it started
    with (`started`, its own script_hash()), or None. Under a channel's root that is LIVE_ENTRY, the release `current`
    names now, so a switch of `current` moves the scheduler within one round; on Stable LIVE_ENTRY is ENTRY, as
    before."""
    return LIVE_ENTRY if script_hash(LIVE_ENTRY) != started else None


SCHEDULER = "shepherdr-automations"


def record(path, budget=10, entry=None):
    """What the scheduler's .scheduler.json says ({"hash", "pid", "mtime"}; empty when it can't be read), and
    whether that pid is a running scheduler ("alive"). shepherdr-task's scheduler writes the file once as it starts,
    so a re-exec (os.execv: the same pid) rewrites it and nothing else does. The one check of a running scheduler:
    Stable's install health (tools/sync install.scheduler_line) and a channel's (channel_core.scheduler) both ask it.
    `budget`: the seconds its look at the process may take, for a caller with a time limit of its own. `entry`: the
    installed shepherdr-task's own entry point (base.ENTRY), which "ours" asks the process to run; "alive" is any real
    scheduler (one still on an older release's path is alive, not ours), and "cut" says the look ran out of time."""
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        mtime = os.stat(path).st_mtime
    except (OSError, ValueError):
        rec, mtime = {}, None
    rec = rec if isinstance(rec, dict) else {}
    pid = rec.get("pid")
    look = _look(pid, mtime, budget, entry, rec.get("started"))
    return {"hash": rec.get("hash"), "pid": pid, "mtime": mtime, **look}


ENTRY_NAME = "shepherdr-task"
START_SLACK_S = 0.25    # a process's start from /proc (to 1/100 s): the scheduler writes its record after it starts
IDENTITY_S = 0.05       # a scheduler's own record names when its process began (`started`): the same clock, read twice
PS_START_SLACK_S = 1.5  # ... and from ps's elapsed time, which is whole seconds (it floors: up to a second late)


def _etime_seconds(text):
    """ps's elapsed time `[[dd-]hh:]mm:ss` in seconds, or None."""
    days, _, rest = text.strip().rpartition("-")
    try:
        parts = [int(x) for x in rest.split(":")]
        if not 1 <= len(parts) <= 3 or days and not days.isdigit():
            return None
        secs = 0
        for x in parts:
            secs = secs * 60 + x
        return secs + (int(days) * 86400 if days else 0)
    except ValueError:
        return None


class _OutOfTime(Exception):
    """ps didn't answer in the time it had: the process wasn't looked at, which isn't "there is no such process"."""


def _ps(pid, field, timeout=10):
    if timeout <= 0:
        raise _OutOfTime()
    try:
        r = subprocess.run(["ps", "-ww", "-o", f"{field}=", "-p", str(pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise _OutOfTime()
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _proc_argv(pid):
    """The process's own argument list, word for word, where /proc has it (Linux); else None."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [w.decode("utf-8", "replace") for w in f.read().split(b"\0") if w]
    except OSError:
        return None


def process_start(pid):
    """When the process began (epoch seconds, to 1/100 s), from /proc where there is one; else None."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            ticks = int(f.read().rsplit(b")", 1)[1].split()[19])
        with open("/proc/uptime", "rb") as f:       # (/proc/stat's btime is whole seconds)
            up = float(f.read().split()[0])
        return time.time() - up + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def real_entry(path):
    """Whether path is shepherdr-task's own entry point, what `base.ENTRY` names: the zipapp (one file), or the script
    beside its `shepherdr_task` package. Another script that happens to be named shepherdr-task isn't."""
    try:
        return (os.path.basename(path) == ENTRY_NAME and os.path.isfile(path) and
                (zipfile.is_zipfile(path) or os.path.isdir(os.path.join(os.path.dirname(os.path.realpath(path)), "shepherdr_task"))))
    except (OSError, ValueError):
        return False


def script_of(argv, program=None):
    """The script of the shepherdr-task scheduler's own command line, or None when argv isn't one. That line is
    `<python> <shepherdr-task> scheduler`, exactly what `ensure_scheduler` starts and the scheduler re-execs itself as.
    Not any process that has the word `scheduler` among its arguments (a shell's $0, a python script's argument, an
    editor), and whose script is the real entry point (real_entry), not another file with its name. `program` is the
    process's executable where the command line was flattened (ps), whose words can't be told apart exactly: its tail
    is then checked, the script being what lies between the interpreter and `scheduler`. Only an absolute
    path counts: what `ensure_scheduler` starts and the scheduler re-execs itself as always is one. A relative one is
    never accepted: resolving it needs the process's folder, which can change after it started (a chdir, a symlink
    moved), ps flattens spaces on macOS, and lsof, the macOS way to read the folder, can time out and look dead. It is
    not proven to be anyone's."""
    if not argv:
        return None
    if program is None:
        script = argv[1] if (len(argv) == 3 and os.path.basename(argv[0]).lower().startswith("python") and
                             argv[2] == "scheduler") else None
    else:
        script = " ".join(argv[1:-1]) if (os.path.basename(program).lower().startswith("python") and len(argv) >= 3 and
                                          argv[-1] == "scheduler" and not set(argv[:-2]) & {"-c", "-m"}) else None
    return script if script and os.path.isabs(script) and real_entry(script) else None


def same_file(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, ValueError):
        return False


def alive(pid, since=None, budget=10, entry=None):
    """Whether pid is a running shepherdr-task scheduler: its command line is `<python> <shepherdr-task> scheduler`
    (script_of; read exactly from /proc where there is one, else from ps, whole: without -ww Linux's ps cuts it at
    the terminal's width), and, when `since` (the epoch second its record was written) is given, it began no later than
    that (to the second ps says, or to 1/100 s from /proc): a scheduler writes its record just after it starts, so a
    process begun after it is another one that took the pid. A process that isn't a scheduler, or a pid reused by one, never passes. `budget`: the seconds all of its
    ps calls together may take (a caller with a deadline of its own gives what is left of it); one cut short says no.
    `entry`: the shepherdr-task entry point of the install being checked (base.ENTRY of its code): the process must run
    that very file, not another install's or a look-alike."""
    return _look(pid, since, budget, entry)["ours"]


def _look(pid, since, budget, entry, started=None):
    """{"alive": a scheduler's command line begun no later than since, "ours": and, when entry is given, running that
    entry; "cut": a look the budget cut short}."""
    no = {"alive": False, "ours": False, "cut": False}
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return no
    end = time.monotonic() + budget
    cut = {"hit": False}

    def ps(field):
        try:
            return _ps(pid, field, min(10, end - time.monotonic()))
        except _OutOfTime:
            cut["hit"] = True
            return None
    program = ps("comm")
    if not program:
        return dict(no, cut=cut["hit"])
    argv = _proc_argv(pid)
    if argv is None:
        argv = (ps("command") or "").split()
    else:
        program = None
    script = script_of(argv, program)
    if not script:
        return dict(no, cut=cut["hit"])
    if since is not None or started is not None:
        began = process_start(pid)
        if began is not None and started is not None and abs(began - started) > IDENTITY_S:
            return no       # the record names another process's start: this pid was taken by one begun later
        if since is not None and began is not None and began <= time.time() + 1:
            if began > since + START_SLACK_S:
                return no
        elif since is not None:
            age = _etime_seconds(ps("etime") or "")
            if age is None or time.time() - age > since + PS_START_SLACK_S:
                return dict(no, cut=cut["hit"])
    return {"alive": True, "ours": entry is None or same_file(script, entry), "cut": False}


def ensure_scheduler(quiet=False, want=False):
    """Keeps one scheduler on this machine while any folder has automations or tasks at work (it
    runs the queue and tells Assistants their tasks' news), and always on the machine that serves the web app
    (its home round tells Everything every machine's news: home.main_here): herdr-core runs it (hc run --keep) as
    shepherdr-automations, in Shepherdr's own herdr-core session (base.SESSION) like everything it starts.
    With the owner's switch on (layer 5b, owner.py), always: the owner holds state whether or not work runs. Never
    while the rollback's fence is up, and one look-and-start at a time with it (owner.admitted)."""
    from . import owner
    try:
        with owner.admitted() as fenced:
            need = owner.on() or any((d := read_list(p) or {}).get("automations") or any(t.get("state") in AT_WORK for t in d.get("tasks") or [])
                       for p in store_files())
            if not need:
                from .home import main_here
                # want: dmalis/shepherdr#783, a machine's own alert (machine_alert.py) shows on its terminal
                need = want or main_here()
            k = hc_json("get", SCHEDULER)
            ok = bool(k and k.get("state") == "live" and "scheduler" in " ".join(argv := (k.get("foreground") or {}).get("argv") or k.get("argv") or []))
            # moved: a channel's scheduler that runs a release by that release's own path, not through `current` (one an older
            # release started), would never follow the next release: replaced. Never on Stable (LIVE_ENTRY is ENTRY there).
            moved = ok and LIVE_ENTRY != ENTRY and LIVE_ENTRY not in argv
            if (ok and not moved) or not need:
                return {"running": ok, "started": False, "needed": bool(need),
                        "note": "The scheduler is running." if ok else "Nothing at work here: no scheduler needed."}
            if fenced:
                return {"running": ok, "started": False, "needed": True, "fenced": fenced,
                        "note": f"A rollback is under way ({fenced}): the scheduler isn't started until it ends."}
            if k:
                # Its program was lost (a restart left a shell), or it runs a channel's release by its own path: replace it.
                run(["hc", "kill", SCHEDULER])
                run(["hc", "rm", SCHEDULER])
            r = run(["hc", "run", "--bg", "--json", "--keep", "--no-parent", "--no-notify", "--name", SCHEDULER, "--cwd", HOME,
                     "--", sys.executable, LIVE_ENTRY, "scheduler"])
            started, done = r.returncode == 0, "Restarted the scheduler through current: an older release ran it." if moved else "Started the scheduler."
            return {"running": started, "started": started, "needed": True, **({"restarted": True} if moved else {}),
                    "note": done if started else f"Couldn't start the scheduler: {r.stderr.strip()}"}
    except owner.StartBusy as e:
        return {"running": False, "started": False, "needed": True, "note": str(e)}
