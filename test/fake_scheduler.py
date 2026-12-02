"""A running stand-in for shepherdr-task's scheduler, for tests of the checks that ask whether a pid is one
(shepherdr_task/scheduler.py `alive`). Its command line has the real scheduler's shape, `<python> <…/shepherdr-task>
scheduler`, and does nothing for `seconds`: a process that only has `scheduler` among its words doesn't pass."""
import os
import shutil
import subprocess
import sys
import tempfile


def start(test, seconds=600):
    """The running stand-in; killed, and its folder removed, when `test` ends."""
    folder = tempfile.mkdtemp(prefix="fake-scheduler-")
    entry = os.path.join(folder, "shepherdr-task")
    with open(entry, "w") as f:
        f.write(f"import time\ntime.sleep({int(seconds)})\n")
    p = subprocess.Popen([sys.executable, entry, "scheduler"], stdin=subprocess.DEVNULL)

    def end():
        p.kill()
        p.wait()
        shutil.rmtree(folder, ignore_errors=True)
    test.addCleanup(end)
    return p
