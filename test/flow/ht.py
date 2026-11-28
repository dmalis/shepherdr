"""herdr-task from one tree, for the flow check (test/test_flow.py): python3 ht.py <tree> <args...>.

The test's HOME is a throwaway one (home_guard), where herdr-task refuses hc (base.not_real). Every hc here is the
flow check's fake, or a throwaway session's real one named on every call, so that one refusal is lifted; nothing else
changes."""
import runpy
import sys

sys.dont_write_bytecode = True
tree = sys.argv[1]
sys.path.insert(0, f"{tree}/mods/tasks/bin")
import herdr_task.base as base  # noqa: E402

base.not_real = lambda: None
sys.argv = [f"{tree}/mods/tasks/bin/herdr-task", *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
