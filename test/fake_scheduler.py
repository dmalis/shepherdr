"""A running stand-in for shepherdr-task's scheduler, for tests of the checks that ask whether a pid is one
(shepherdr_task/scheduler.py `alive`). Its command line has the real scheduler's shape, `<python> <…/shepherdr-task>
scheduler`, and does nothing for `seconds`: a process that only has `scheduler` among its words doesn't pass."""
import os
import shutil
import subprocess
import sys
import tempfile


def make_entry(folder, seconds=600, package=True):
    """A script named shepherdr-task that does nothing for `seconds`. With `package`, as the real entry has it: beside
    a `shepherdr_task` folder (shepherdr_task/scheduler.py `real_entry`); without, a look-alike."""
    entry = os.path.join(folder, "shepherdr-task")
    with open(entry, "w") as f:
        f.write(f"import time\ntime.sleep({int(seconds)})\n")
    if package:
        os.makedirs(os.path.join(folder, "shepherdr_task"), exist_ok=True)
    return entry


def start(test, seconds=600, entry=None):
    """The running stand-in (its `entry` is the script it runs); killed, and its folder removed, when `test` ends.
    `entry`: a script made by make_entry that the install being checked names as its own."""
    folder = tempfile.mkdtemp(prefix="fake-scheduler-")
    entry = entry or make_entry(folder, seconds)
    p = subprocess.Popen([sys.executable, entry, "scheduler"], stdin=subprocess.DEVNULL)
    p.entry = entry

    def end():
        p.kill()
        p.wait()
        shutil.rmtree(folder, ignore_errors=True)
    test.addCleanup(end)
    return p
