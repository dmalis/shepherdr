"""shepherdr-task from one tree, for the flow check (test/test_flow.py) and the test harness (test/harness.py):
python3 ht.py <tree> <args...>.

The test's HOME is a throwaway one (home_guard), where shepherdr-task refuses hc (base.not_real) unless the harness's
SHEPHERDR_TASK_THROWAWAY=1 says its session is a throwaway one (dmalis/shepherdr#479). A tree from before that switch
(main's, in the flow check's comparison) doesn't know it: there the one refusal is lifted by hand, as before. Every
hc here is the harness's fake, or a throwaway session's real one named on every call; nothing else changes.

A flow run's clock (test/flow/clock.py), when it has one, is shepherdr-task's: base.now, which every module takes its time
from, is set before any of them imports it."""
import os
import runpy
import sys

sys.dont_write_bytecode = True
tree = sys.argv[1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clock  # noqa: E402

sys.path.pop(0)
sys.path.insert(0, f"{tree}/mods/tasks/bin")
# a tree from before 3.2.27 has the older package and entry names (rename.py)
PKG = "shepherdr_task" if os.path.isdir(f"{tree}/mods/tasks/bin/shepherdr_task") else "herdr_task"  # old name on purpose
ENTRY = PKG.replace("_", "-")
if PKG != "shepherdr_task":  # it reads its variables by their older names too
    for _k, _v in list(os.environ.items()):
        if _k.startswith("SHEPHERDR_"):
            os.environ.setdefault(_k[len("SHEP"):], _v)
import importlib  # noqa: E402

base = importlib.import_module(f"{PKG}.base")

if not hasattr(base, "THROWAWAY"):
    base.not_real = lambda: None
_hc = os.environ.get("FLOW_HC_DIR")
if _hc and clock.read(_hc) is not None:
    base.now = lambda: clock.now(_hc)
    # #585: wait-for says how long it waited ("after 1 s"), from time.monotonic: that count is the run's clock too.
    # Its waiting doesn't change: wait_for took the real monotonic and sleep as its defaults when it was defined
    try:
        _wait = importlib.import_module(f"{PKG}.helper_wait")
    except ImportError:  # a tree from before it
        _wait = None
    if _wait is not None:
        import time as _time  # noqa: E402

        class _Time:
            def __getattr__(self, name):
                return getattr(_time, name)

            @staticmethod
            def monotonic():
                return clock.now(_hc) / 1000
        _wait.time = _Time()
sys.argv = [f"{tree}/mods/tasks/bin/{ENTRY}", *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
