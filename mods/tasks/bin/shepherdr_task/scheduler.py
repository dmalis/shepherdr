"""Keeps the scheduler (shepherdr-automations) running on this machine."""

import hashlib
import json
import os
import subprocess
import sys

from .base import bundle, ENTRY, hc_json, HOME, run, SESSION
from .store import read_list, store_files


def script_hash():
    return hashlib.sha1(bundle()).hexdigest()


SCHEDULER = "shepherdr-automations"


def record(path):
    """What the scheduler's .scheduler.json says ({"hash", "pid", "mtime"}; empty when it can't be read), and
    whether that pid is a running scheduler ("alive"). shepherdr-task's scheduler writes the file once as it starts,
    so a re-exec (os.execv: the same pid) rewrites it and nothing else does. The one check of a running scheduler:
    Stable's install health (fork/sync install.scheduler_line) and a channel's (channel_core.scheduler) both ask it."""
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        mtime = os.stat(path).st_mtime
    except (OSError, ValueError):
        rec, mtime = {}, None
    rec = rec if isinstance(rec, dict) else {}
    pid = rec.get("pid")
    return {"hash": rec.get("hash"), "pid": pid, "mtime": mtime, "alive": alive(pid)}


def alive(pid):
    """Whether pid is a running shepherdr-task scheduler: its command line's words hold `scheduler` (it runs as
    `<python> <shepherdr-task> scheduler`). `ps -ww -o command= -p` reads it whole on Linux and macOS (without -ww,
    Linux's ps cuts it at the terminal's or $COLUMNS's width, and the last word goes first)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        r = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and "scheduler" in r.stdout.split()


def ensure_scheduler(quiet=False, want=False):
    """Keeps one scheduler on this machine while any folder has automations or tasks at work (it
    runs the queue and tells Assistants their tasks' news), and always on the machine that serves the web app
    (its home round tells Everything every machine's news: home.main_here): herdr-core runs it (hc run --keep) as
    shepherdr-automations, in Shepherdr's own herdr-core session (base.SESSION) like everything it starts."""
    need = any((d := read_list(p) or {}).get("automations") or any(t.get("state") in ("scheduled", "queued", "running", "ready") for t in d.get("tasks") or [])
               for p in store_files())
    if not need:
        from .home import main_here
        # want: dmalis/shepherdr#783, a machine's own alert (machine_alert.py) shows on its terminal
        need = want or main_here()
    k = hc_json("get", SCHEDULER)
    ok = bool(k and k.get("state") == "live" and "scheduler" in " ".join((k.get("foreground") or {}).get("argv") or k.get("argv") or []))
    if ok or not need:
        return {"running": ok, "started": False, "needed": bool(need),
                "note": "The scheduler is running." if ok else "Nothing at work here: no scheduler needed."}
    if k:
        # Its program was lost (a restart left a shell): replace it.
        run(["hc", "kill", SCHEDULER])
        run(["hc", "rm", SCHEDULER])
    r = run(["hc", "run", "--bg", "--json", "--keep", "--no-parent", "--no-notify", "--name", SCHEDULER, "--cwd", HOME,
             "--", sys.executable, ENTRY, "scheduler"])
    started = r.returncode == 0
    return {"running": started, "started": started, "needed": True,
            "note": "Started the scheduler." if started else f"Couldn't start the scheduler: {r.stderr.strip()}"}
