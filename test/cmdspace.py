"""The commands' names as one place, for the tests that patch them (layer 3b, docs/specs/layers/3b-split-and-ports.md, 5).

Before the split every task command was in `shepherdr_task/commands.py`, and a test stood in for any of them with
`patch.object(commands, "begin", ...)`. The commands now live in the file of the module that owns each, so `commands` here
is a stand-in with the same two moves: reading a name finds it in the file that owns it, and setting one (what
`patch.object` does) puts the value on every file that holds that name, the owners and the engine files that read it
from them, and takes it off again when the patch ends. It is transitional: a module's rebuild gives its tests the port
or the argument they stand in for and deletes the names it no longer needs here. No new test file imports it
(test_repo.py's guard holds the list)."""
import importlib

OWNERS = ("agent_state", "effective_settings", "needs", "task_records", "delivery", "merge_gate", "review_ledger", "start_gate",
          "hand_in")
# the engine files that read some of these names, each with the names it took from the old commands.py (a name it
# has from elsewhere, as tick does `git`, is not one the old patch reached, so it is not patched here either)
READERS = {
    "after_merge": ("begin",),
    "answer_first": ("add_round", "cmd_stop", "review_limits", "workers"),
    "asks": ("workers",),
    "automations": ("Held", "begin"),
    "ghnews": ("get", "workers"),
    "landing": ("branch_tip", "carried_over", "cmd_accept", "cmd_state", "finalize", "in_base", "merge_policy", "merge_waits", "moved_reviewed", "review_limits", "review_refusal", "rounds_this_run", "rounds_used"),
    "overrides": ("carried_over", "open_store", "review_refusal", "view"),
    "pr_elsewhere": ("take_pr",),
    "research_review": ("git", "in_base", "review_refusal", "unchanged_folder", "work_tree"),
    "review_decide": ("carried_over", "moved_reviewed", "review_limits", "rounds_this_run", "rounds_used"),
    "review_design": ("STATUSES", "open_store", "say", "view"),
    "review_records": ("carried_over", "in_base", "isalpha", "moved_reviewed", "open_store", "pr_words", "review_limits", "rounds_this_run", "rounds_used", "say", "view", "workers"),
    "review_risk": ("_merge_now", "carried_over", "merge_waits", "moved_reviewed", "review_limits"),
    "review_slots": ("cmd_alert", "moved_reviewed", "rounds_this_run", "rounds_used"),
    "tick": ("Held", "MERGE_FAILED", "back_to_work", "begin", "get", "merge_failed", "merge_now", "merge_waits", "restack", "workers"),
    "triage": ("begin", "get", "quiet_ready"),
    "vision": ("back_to_work", "carried_over", "cmd_ready", "link_failed", "moved_reviewed", "rounds_this_run"),
    "who_decides": ("back_to_work",),
}
# names a file takes from their home at call time (`from .settings import merge_policy` inside a function), which a patch
# has to reach there as well
HOMES = {"merge_policy": "settings", "review_limits": "settings"}


class _Commands:
    def __init__(self):
        object.__setattr__(self, "_saved", {})

    @staticmethod
    def _files(name):
        files = OWNERS + tuple(r for r, names in READERS.items() if name in names) + ((HOMES[name],) if name in HOMES else ())
        return [importlib.import_module(f"shepherdr_task.{n}") for n in files]

    def __getattr__(self, name):
        for m in self._files(name):
            if hasattr(m, name):
                return getattr(m, name)
        raise AttributeError(f"no command file holds {name}")

    def __setattr__(self, name, value):
        was = [(m, getattr(m, name)) for m in self._files(name) if hasattr(m, name)]   # none: a name no file holds, as before
        self._saved.setdefault(name, []).append(was)
        for m, _ in was:
            setattr(m, name, value)

    def __delattr__(self, name):
        for m, old in self._saved[name].pop():
            setattr(m, name, old)


def source():
    """What the commands' files say, as one text: for the tests that pin a line of the code (a seam it relies on)."""
    import inspect
    return "\n".join(inspect.getsource(importlib.import_module(f"shepherdr_task.{n}")) for n in OWNERS)


commands = _Commands()
