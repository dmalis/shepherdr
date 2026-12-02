"""The herdr-core sessions that are live on a machine, as shepherdr_task/layout.py names them: Stable's, the Herdr
app's default, and each channel's (a new channel is one place, layout.CHANNELS). The one list home_guard.py and
throwaway.py read (dmalis/shepherdr#899); test_repo.py checks it. Plain Python with no home_guard: throwaway.py runs
without one."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def live_sessions():
    spec = importlib.util.spec_from_file_location("_layout_sessions", os.path.join(
        ROOT, "mods", "tasks", "bin", "shepherdr_task", "layout.py"))
    layout = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layout)
    return tuple(layout.STABLE_SESSIONS) + tuple(c["session"] for c in layout.CHANNELS.values())


LIVE_SESSIONS = live_sessions()
