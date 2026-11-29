"""herdr-task from one tree, for the flow check (test/test_flow.py) and the test harness (test/harness.py):
python3 ht.py <tree> <args...>.

The test's HOME is a throwaway one (home_guard), where herdr-task refuses hc (base.not_real) unless the harness's
HERDR_TASK_THROWAWAY=1 says its session is a throwaway one (dmalis/shepherdr#479). A tree from before that switch
(main's, in the flow check's comparison) doesn't know it: there the one refusal is lifted by hand, as before. Every
hc here is the harness's fake, or a throwaway session's real one named on every call; nothing else changes.

A flow run's clock (test/flow/clock.py), when it has one, is herdr-task's: base.now, which every module takes its time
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
import herdr_task.base as base  # noqa: E402

if not hasattr(base, "THROWAWAY"):
    base.not_real = lambda: None
_hc = os.environ.get("FLOW_HC_DIR")
if _hc and clock.read(_hc) is not None:
    base.now = lambda: clock.now(_hc)
sys.argv = [f"{tree}/mods/tasks/bin/herdr-task", *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
