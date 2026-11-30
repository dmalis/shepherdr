"""The flow check's clock (test/test_flow.py, dmalis/shepherdr#585): a run's time never passes on its own. It starts at
the real time and moves STEP_MS at the start of each step, then stands still through the step and the test's reads of
it, however long the machine takes. Every run then sees the same times, as an infinitely fast machine would, and a slow
one never moves a run past a time-based line: Herdr's 20 s grace before Needs you (agents.GRACE_MS), the 90 s a new
agent counts as starting (STARTING_MS), "Ready just now" (core/tasks.js ago()). Time a case lets pass is explicit:
forward() (test_flow.py's wait(): a news line settling, 5.5 s, as the real sleep it replaces), or the task's own times
moved back (later(), age(), edit_task()). The longest case has 15 steps: 15 s of steps, the same as a fast machine's.

One file per run, clock.json in its fake core's folder (FLOW_HC_DIR): {"at": the run's time in ms}. shepherdr-task reads it
through test/flow/ht.py (base.now), the service through test/flow/clock.ts (Date.now). Without the file both keep the
real clock (the harness's other tests, a real core)."""
import json
import os
import time

NAME = "clock.json"
STEP_MS = 1000


def _path(folder):
    return os.path.join(folder, NAME)


def read(folder):
    """The run's time in ms, or None without a clock."""
    try:
        with open(_path(folder)) as f:
            return int(json.load(f)["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def step(folder):
    """The run's clock at its next step: on the real time at the first, STEP_MS on from the last after that."""
    at = read(folder)
    _write(folder, int(time.time() * 1000) if at is None else at + STEP_MS)


def forward(folder, ms):
    """Time a step's scenario lets pass (a news line settling): the clock moves on that much at once."""
    _write(folder, now(folder) + int(ms))


def _write(folder, at):
    tmp = _path(folder) + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"at": at}, f)
    os.replace(tmp, _path(folder))


def now(folder):
    """The run's time in ms (the real one without a clock)."""
    at = read(folder)
    return int(time.time() * 1000) if at is None else at
