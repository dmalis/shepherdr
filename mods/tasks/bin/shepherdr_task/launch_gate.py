"""One launch gate after a provider's stop (dmalis/shepherdr#754; AGENTS.md "Nothing that risks a ban").

Every start of an agent's process (a task's worker, its reviewer, an Assistant) goes through `start()` here: no other
module runs `hc run` for an agent (test_repo's OneLaunchGate checks it). Before, each start path read the stop on its own,
and seven of them could start work again after a provider had stopped it: a run moved to another folder, a merge that
failed going back to its stopped worker, an Assistant brought back after a reboot, a stop logged while the brief was
written, an older list's stop taken for a new baseline, a removed one-off's stop only in its run's log, and a Resume
that lifted a stop newer than the one it was pressed on.

- **Read fresh, right before the process starts:** after the brief and worktree are made, the stop is read again: the
  run's own log (its provider's last line), its schedule's stop with its runs' logs read now (tick.launch_held), and a
  removed schedule's stop kept on the run (`stop_hold`). Nothing is cached between the read and `hc run`.
- **Released only by the person, for exactly this launch:** their own Start, Resume, Restart or a message they write,
  in that moment (`by`, given only when the caller is the person: `person()`), or their Run now bound to the stop's
  id (`pressed`: a newer stop since holds it again). An agent's call, the Assistant's too, is never the person's.
- **No retry, no other place:** a refused start is never tried again elsewhere, on another agent or later by itself.
  The caller keeps the work as it was (a queued run stays queued, a message is kept for the next start).
- **Said where the person looks:** the task's row says why and since when (`attention`, `launch_refused` {why, at});
  a schedule's row already says its stop (provider_stop.words). The person's release is kept too (`launch_by`).

Reads only the agents' own session logs Shepherdr already reads (provider.provider_cut): never plan usage, limits or
sign-in files, and nothing is typed into an agent.
"""

from .base import Fail, now, run

PERSON_ACTIONS = ("start", "resume", "switch", "restart", "write", "run now")


class Refused(Fail):
    """The gate said no: a provider's stop is open and the person didn't release it for this launch. A command's store
    keeps its record on the row (Store.__exit__: save_store)."""
    save_store = True


def person(args=None):
    """Whether the caller is the person (their own shell, Shepherdr's app), as Accept tells them apart: never an
    agent's terminal, the Assistant's included, nor a call sent on as a job or to another machine (--by-agent)."""
    from .vision_hold import by_person
    return by_person(args)


def by_person(action, args=None):
    """`action` when the caller is the person, else None: what a command passes as `by`."""
    return action if person(args) else None


def stop_words(by, why, agent=None, at=None):
    """"Stopped by Claude Code's plan limit since Tue 14:02", as a schedule's stop says it (provider_stop.words)."""
    from . import provider_stop
    return provider_stop.words({"provider_stop": {"by": by, "why": why, "at": at, **({"agent": agent} if agent else {})}})


def schedule_of(s, t):
    aid = t.get("automation")
    return next((a for a in (getattr(s, "data", None) or {}).get("automations") or [] if aid and a.get("id") == aid), None)


def task_stop(s, t, pressed=None):
    """The open provider stop that holds an automatic start of task t's agent, read now: its words, or None.
    pressed: the stop id a Run now was pressed on (else the one its run's record keeps)."""
    from . import provider_stop
    from .tick import last_cut, launch_held
    hold = t.get("stop_hold")
    if isinstance(hold, dict):
        return f"{hold.get('words') or 'Stopped by its provider'}, and its schedule was removed or left it: it waits for you to start it"
    a = schedule_of(s, t)
    if a and launch_held(s, a, pressed if pressed is not None else provider_stop.pressed_on(s, a, t)):
        return f"{provider_stop.words(a)}: it waits for your Resume"
    if t.get("agents"):
        stop, _ = last_cut(s, t)   # its last worker's log ends on its provider's stop: never started again on its own
        if stop:
            agent = next((x.get("agent") for x in reversed(t.get("agents") or []) if x.get("agent")), None)
            at = t.get("stopped_at") if provider_stop.restricted(t.get("stopped_by"), t.get("stopped_why")) else None
            return f"{stop_words(*stop, agent=agent, at=at or now())}: it waits for you to start it again"
    return None


def log_stop(kind, log):
    """An agent's session log that ends on its provider's stop (a plan's limit, a rate limit, a sign-out, a refusal):
    its words, or None. For an Assistant or an agent moved between sessions, which have no task."""
    from . import provider_stop
    from .provider import provider_cut
    from .tick import cut_stop
    cut = provider_cut(log) if log else None
    stop = cut_stop(cut) if cut else None
    if not stop or not provider_stop.restricted(*stop):
        return None
    return f"{stop_words(*stop, agent=kind, at=cut.get('at'))}: it waits for you to start it again"


def point_to_resume(what):
    """What a refused caller is told (an agent's, the Assistant's with any flag: only a terminal-less caller is the
    person): only the person's own Resume of `what` starts it again."""
    return (f"Nothing from an agent's terminal starts it again, the Assistant's included: point the person to Resume on "
            f"{what} in Shepherdr (or this command in their own shell).")


def refuse(s, t, why):
    """A refused start, on the task's row: why, and since when (the first refusal's time while the why stays). The
    caller is told to point the person to the task's Resume."""
    old = t.get("launch_refused") or {}
    at = old.get("at") if old.get("why") == why else now()
    t["launch_refused"] = {"why": why, "at": at}
    t["attention"], t["attention_at"] = why[:1].upper() + why[1:] + ".", at
    s.dirty = True
    name = s.name(t) if hasattr(s, "name") else f"“{t.get('title') or 'this task'}”"
    raise Refused(why[:1].upper() + why[1:] + ". " + point_to_resume(name))


def released(s, t, by):
    """The person's own action let this start through: kept on the task, with the stop it went past."""
    over = task_stop(s, t) if t.get("agents") or t.get("automation") or t.get("stop_hold") else None
    t["launch_by"] = {"by": by, "at": now(), **({"over": over} if over else {})}
    t.pop("stop_hold", None)
    s.dirty = True


def check_task(s, t, by=None, pressed=None):
    """The gate for task t's agent, read now. by: the person's own action (person()); "run now" stays bound to its
    stop (pressed). Raises Refused, recorded on the task."""
    if by and by != "run now":
        released(s, t, by)
    else:
        why = task_stop(s, t, pressed)
        if why:
            refuse(s, t, why)
        if by:
            released(s, t, by)
    if t.pop("launch_refused", None) is not None:
        t.pop("attention", None)
        t.pop("attention_at", None)
        s.dirty = True


def check_first(s, t, by=None, pressed=None):
    """A command's own check before it changes anything (resume, switch): refused, its record on the task is the one
    change saved (Refused.save_store). The person's own action passes; the launch reads it again right before its
    process starts."""
    if by and by != "run now":
        return
    why = task_stop(s, t, pressed)
    if why:
        refuse(s, t, why)


def start(argv, refusal=None, run_with=None, **kw):
    """The only start of an agent's process: `hc` with argv (from "run" on), through run_with (the caller's own run, or
    hc in another session) or base.run. refusal: words when it must not start, read right here (log_stop), else None.
    Raises Refused, and nothing starts."""
    if argv[:1] != ["run"]:
        raise ValueError("launch_gate.start runs hc run only")
    why = refusal() if callable(refusal) else refusal
    if why:
        raise Refused(why)
    return (run_with or run)(["hc", *argv], **kw)


def task_start(s, t, argv, by=None, pressed=None, **kw):
    """A task's worker or reviewer: check_task right before hc run."""
    check_task(s, t, by, pressed)
    return start(argv, **kw)


def assistant_start(argv, kind, log, by=None, **kw):
    """An Assistant's start on its own conversation (revive): its log's provider stop holds it unless the person
    started it."""
    return start(argv, refusal=None if by else (lambda: log_stop(kind, log)), **kw)
