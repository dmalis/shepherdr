"""The changes the owner makes to a task, by name (layer 5b part 2, docs/specs/layers/5b-the-owner.md, "Writes").

A change crosses to the owner as its name and its arguments, never as code: `Change("progress", progress=…)`. The
owner looks the name up here and runs it on the task, under its list's lock (task_store.change). So this module is
the owner's whole write vocabulary: a command whose write moves into the owner adds its change here, a function of
(task, **its arguments) that changes the task in place, or raises Fail with words and changes nothing. Part 3 gives
each change the callers it accepts (caller()).

The changes read only the task and their arguments: what a command worked out from the list (a session it saw, the
words it says) travels as an argument; a precondition that must hold when the change is saved (the task is at work)
is checked here, in the owner, on the list as it is then."""

from .base import Fail

CHANGES = {}


def named(fn):
    CHANGES[fn.__name__] = fn
    return fn


class Change:
    """A named change and its arguments (JSON): what task_store.change sends the owner, and runs where it saves."""

    def __init__(self, name, **args):
        if name not in CHANGES:
            raise Fail(f"No change named {name!r} here (known: {', '.join(sorted(CHANGES))}).")
        self.name, self.args = name, args

    def __call__(self, t):
        return CHANGES[self.name](t, **self.args)

    def wire(self):
        return {"change": self.name, "args": self.args}


@named
def progress(t, progress):
    """A task agent's status line (shepherdr-task status): only on a task at work."""
    from .agents import STATUSES
    from .store import quoted, TaskState
    if t["state"] not in (TaskState.RUNNING, TaskState.READY):
        raise Fail(f"{quoted(t.get('title'))} isn't being worked on ({STATUSES.get(t['state'], t['state'])}); "
                   "nothing to report.")
    t["progress"] = dict(progress)


@named
def sessions(t, seen):
    """Each live agent's current session and log, as a read found them (sessions.refresh_sessions): seen is
    [{address, session, log}]."""
    for s in seen:
        a = next((a for a in t.get("agents") or [] if a.get("address") == s["address"]), None)
        if a is not None:
            a["session"], a["log"] = s["session"], s["log"]


@named
def back_to_work(t, why, auto=False):
    """A Ready task taken back to work (agent_state.back_to_work): nothing when it isn't Ready by now."""
    from .agent_state import back_to_work_task
    back_to_work_task(t, why, auto=auto)


@named
def archived(t, by="you"):
    """The task set aside (task_store.set_archived)."""
    from .task_store import set_archived
    set_archived(t, by)
