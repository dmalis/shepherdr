"""The flow check's clock (test/test_flow.py, dmalis/shepherdr#585): in a run, time passes only while one of its steps
runs. Between steps (the test reads what the step did: the messages, GitHub, the service's snapshot) the clock stands
still, so a slow machine never moves a run past a time-based line: Herdr's 20 s grace before Needs you
(agents.GRACE_MS), the 90 s a new agent counts as starting (STARTING_MS), "Ready just now" (core/tasks.js ago()).

One file per run, clock.json in its fake core's folder (FLOW_HC_DIR): {"lag": ms the clock is behind the real one,
"stopped": the real ms it stopped at, or null while it runs}. herdr-task reads it through test/flow/ht.py (base.now),
the service through test/flow/clock.ts (Date.now). Without the file both keep the real clock (the harness's other
tests, a real core)."""
import json
import os
import time

NAME = "clock.json"


def _path(folder):
    return os.path.join(folder, NAME)


def _real():
    return time.time() * 1000


def read(folder):
    """(lag, stopped) or None without a clock."""
    try:
        with open(_path(folder)) as f:
            c = json.load(f)
        return float(c["lag"]), (float(c["stopped"]) if c.get("stopped") is not None else None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(folder, lag, stopped):
    tmp = _path(folder) + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"lag": lag, "stopped": stopped}, f)
    os.replace(tmp, _path(folder))


def start(folder):
    """The run's clock, running and on time (its first step), or running again where it stopped (the next step)."""
    c = read(folder)
    if c is None:
        _write(folder, 0, None)
    elif c[1] is not None:
        _write(folder, c[0] + _real() - c[1], None)


def stop(folder):
    """The clock stands still until start()."""
    c = read(folder)
    if c is not None and c[1] is None:
        _write(folder, c[0], _real())


def now(folder):
    """The run's time in ms (the real one without a clock)."""
    c = read(folder)
    if c is None:
        return int(_real())
    lag, stopped = c
    return int((stopped if stopped is not None else _real()) - lag)
