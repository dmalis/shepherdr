"""shepherdr-task from one tree, like ht.py, with one task-list save made to fail (dmalis/shepherdr#599's tests):
python3 ht_fault.py <tree> <args...>.

The fault is shepherdr_task.durable.step's hook, set from the environment:
  FAULT_STEP   the step that fails: temp-write, file-sync, replace, dir-open, dir-sync, file-confirm, retire-claim
  FAULT_TEXT   only a save whose new list holds this text (the temp file, read at the step), else every one
  FAULT_STACK  only a save made inside this function (released, say)
  FAULT_EXIT   the process ends there at once with this code (a crash: nothing after runs), instead of an OSError
  FAULT_LOG    a file each step is appended to, as "<step> <path>", the fault's as "FAULT <step> <path>"
Nothing else changes: the command is shepherdr-task's own, its output and exit code its own."""
import errno
import os
import runpy
import sys

sys.dont_write_bytecode = True
tree = sys.argv[1]
sys.path.insert(0, f"{tree}/mods/tasks/bin")
import shepherdr_task.base as base  # noqa: E402
import shepherdr_task.durable as durable  # noqa: E402

if not hasattr(base, "THROWAWAY"):
    base.not_real = lambda: None
STEP, TEXT, STACK = os.environ.get("FAULT_STEP"), os.environ.get("FAULT_TEXT"), os.environ.get("FAULT_STACK")
EXIT, LOG = os.environ.get("FAULT_EXIT"), os.environ.get("FAULT_LOG")


def log(line):
    if LOG:
        with open(LOG, "a") as f:
            f.write(line + "\n")


def hits(name, path):
    if name != STEP:
        return False
    if TEXT:
        tmp = path if name in ("temp-write", "file-sync") else f"{path}.{os.getpid()}.tmp"
        try:
            with open(tmp) as f:
                if TEXT not in f.read():
                    return False
        except OSError:
            return False
    if STACK:
        frame, names = sys._getframe(), set()
        while frame:
            names.add(frame.f_code.co_name)
            frame = frame.f_back
        if STACK not in names:
            return False
    return True


def step(name, path):
    if not hits(name, path):
        log(f"{name} {path}")
        return
    log(f"FAULT {name} {path}")
    if EXIT:
        os._exit(int(EXIT))
    raise OSError(errno.EIO, "Input/output error (a test's fault)", path)


durable.step = step
sys.argv = [f"{tree}/mods/tasks/bin/shepherdr-task", *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
