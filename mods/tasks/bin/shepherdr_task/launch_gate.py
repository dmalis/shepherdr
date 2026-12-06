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

from .base import Fail, now, plugin_off, run
from . import provider_stop
from .tick import last_cut, launch_held

# ---- the start intent (layer 3d, docs/specs/layers/3d-start-intent.md): the one writer of added_by and start_intent ----
ON = "start-intent"  # its switch (Settings › Plugins), off by default until its Insiders proof: off, the gate holds nothing


def caller(args=None):
    """Who calls, as a task's record keeps it: "person", "assistant" or "agent" (overrides.kind), until 5b's caller().
    A call an agent sent on (--on, --detach) carries --by-agent: its terminal is lost on the way."""
    from .launch import caller_labels
    from .overrides import kind
    return "agent" if getattr(args, "by_agent", False) else kind(caller_labels())


def added(t, by):
    """Every new task records who added it: "person", "assistant", "agent", "schedule" or "triage"."""
    t["added_by"] = by


def intend(t, when, by=None, args=None):
    """What authorizes the work records it ("now", "at", "after"; decision 7: a plain add records none); None takes it
    back (To do again). by: caller()'s, or a Shepherdr process's own name."""
    if when is None:
        return t.pop("start_intent", None)
    by = by or caller(args)
    t["start_intent"] = {"when": when, "by": "triage" if by == "person" and t.get("triage_fix") else by, "at": now()}


def on():
    """Its switch, start-intent, is on (Settings › Plugins: off by default)."""
    return plugin_off(ON, "plugins_on") and not plugin_off(ON)


def may_start(t):
    """The Start gate's list, asked before a first worker (begin, switch): None, or why not. Today one entry: a task
    never started with no start intent (a queued or scheduled one counts as one: an older install's write sets none)."""
    if not t.get("started") and not t.get("start_intent") and t.get("state") not in ("queued", "scheduled") and on():
        return "Nothing started it: it was added for later. Start it with shepherdr-task start."
    return None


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


class Released(str):
    """A release by the person's chat yes (release_by): the action ("resume", "switch") as every `by` is, carrying their
    words (`chat`: {id, words, at}), which `released` keeps on the task."""
    chat = None


CARRY_ON = "carry on"   # Shepherdr's own release of a plan limit's stop, allowed by the switch (start_gate.carry_on_pass)


def release_by(s, t, action, args=None):
    """`action` when the caller is the person, or when its Assistant names the person's own chat yes (--chat-yes <message
    id>, checked as accept's and override's are: chat_yes.check, the words kept with it); else None. What a command that
    lifts a provider's stop passes as `by`. An id that isn't the person's own message since the task stopped is refused
    (Fail, nothing changed), never read as no yes."""
    by = by_person(action, args)
    if by:
        return by
    mid = getattr(args, "chat_yes", None)
    if mid is None:
        return None
    from . import chat_yes
    since = t.get("stopped_at") or t.get("started") or 0
    chat = chat_yes.check(t, mid, question=chat_yes.Question(since, (), "restarted", "it stopped", "--chat-yes"))
    by = Released(action)
    by.chat = chat
    return by


def carry_hold(s, t, was_limit=False):
    """Why Shepherdr's own carry-on (CARRY_ON) must not start task t, read now: its newest log ends on a provider's stop
    that is not a plan's limit (a sign-out, a refusal: nothing to carry on past), or, with was_limit, its row's stop isn't
    a plan's limit (a newer stop replaced it, or the agent went on by itself). Else None. The switch is no yes for those."""
    stop = last_cut(s, t)[0] if t.get("agents") else None
    if stop and stop[0] != "limit" and provider_stop.restricted(*stop):
        return f"{stop_words(*stop)}, a stop a plan limit's carry-on doesn't lift: it waits for you to start it again"
    if was_limit and t.get("stopped_by") != "limit":
        return "its plan-limit stop is no longer the one that holds it"
    return None


def stop_words(by, why, agent=None, at=None):
    """"Stopped by Claude Code's plan limit since Tue 14:02", as a schedule's stop says it (provider_stop.words)."""
    return provider_stop.words({"provider_stop": {"by": by, "why": why, "at": at, **({"agent": agent} if agent else {})}})


def schedule_of(s, t):
    aid = t.get("automation")
    return next((a for a in (getattr(s, "data", None) or {}).get("automations") or [] if aid and a.get("id") == aid), None)


def task_stop(s, t, pressed=None, own=False):
    """The open provider stop that holds an automatic start of task t's agent, read now: its words, or None.
    pressed: the stop id a Run now was pressed on (else the one its run's record keeps), counted only while no launch
    used it (provider_stop.unused); own: it is this very launch's, already spent on it (recheck)."""
    hold = t.get("stop_hold")
    if isinstance(hold, dict):
        return f"{hold.get('words') or 'Stopped by its provider'}, and its schedule was removed or left it: it waits for you to start it"
    a = schedule_of(s, t)
    if pressed is not None and not own:
        pressed = provider_stop.unused(t, pressed)
    if a and launch_held(s, a, pressed if pressed is not None else provider_stop.pressed_on(s, a, t)):
        return f"{provider_stop.words(a)}: it waits for your Resume"
    if t.get("stop_source"):
        why = source_stop(s, t["stop_source"])
        if why:
            return why
    return own_stop(s, t)


def own_stop(s, t):
    """Task t's own provider stop: its last worker's log ends on one, or its row keeps one (stopped_by, saved when it was
    seen). The saved one holds by itself, its log gone or unreadable too, until the person's own start (fail closed)."""
    stop = last_cut(s, t)[0] if t.get("agents") else None
    saved = (t.get("stopped_by"), t.get("stopped_why")) if provider_stop.restricted(t.get("stopped_by"), t.get("stopped_why")) else None
    if not (stop or saved):
        return None
    agent = next((x.get("agent") for x in reversed(t.get("agents") or []) if x.get("agent")), None)
    at = t.get("stopped_at") if saved else None
    return f"{stop_words(*(stop or saved), agent=agent, at=at or now())}: it waits for you to start it again"


def source_stop(s, ids):
    """A removed schedule's waiting run keeps the runs of it still at work when it was removed (provider_stop.carry):
    one of them stopped by its provider since, read now, holds it. One that can't be found any more holds it too
    (fail closed): its stop can't be read."""
    tasks = {u.get("id"): u for u in (getattr(s, "data", None) or {}).get("tasks") or []}
    for sid in ids:
        u = tasks.get(sid)
        if u is None:
            return "A run of its removed schedule can't be read any more, so it waits for you to start it"
        why = own_stop(s, u)
        if why:
            name = s.name(u) if hasattr(s, "name") else f"“{u.get('title') or 'a run'}”"
            return f"{why.split(': it waits')[0]} on {name}, a run of its removed schedule: it waits for you to start it"
    return None


def log_stop(kind, log):
    """An agent's session log that ends on its provider's stop (a plan's limit, a rate limit, a sign-out, a refusal):
    its words, or None. For an Assistant or an agent moved between sessions, which have no task."""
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
    """A refused start, on the task's row (noted): the caller is told to point the person to the task's Resume."""
    noted(s, t, why)
    name = s.name(t) if hasattr(s, "name") else f"“{t.get('title') or 'this task'}”"
    raise Refused(why[:1].upper() + why[1:] + ". " + point_to_resume(name))


def noted(s, t, why):
    """A held start, on the task's row: why, and since when (the first time while the why stays)."""
    old = t.get("launch_refused") or {}
    at = old.get("at") if old.get("why") == why else now()
    if old != {"why": why, "at": at} or t.get("attention") != why[:1].upper() + why[1:] + ".":
        t["launch_refused"] = {"why": why, "at": at}
        t["attention"], t["attention_at"] = why[:1].upper() + why[1:] + ".", at
        s.dirty = True


def released(s, t, by):
    """The person's own action let this start through: kept on the task, with the stop it went past."""
    over = task_stop(s, t)
    a = schedule_of(s, t)
    stop = provider_stop.acted_on(a) if a else None  # the schedule's stop it went past: recheck binds to it
    chat = getattr(by, "chat", None)   # the person's chat yes (release_by): their words, kept with the release
    t["launch_by"] = {"by": str(by), "at": now(), **({"over": over} if over else {}), **({"stop": stop} if stop else {}),
                      **({"chat": chat} if chat else {})}
    t.pop("stop_hold", None)
    t.pop("stop_source", None)
    s.dirty = True


def check_task(s, t, by=None, pressed=None):
    """The gate for task t's agent, read now. by: the person's own action (person()); "run now" stays bound to its
    stop (pressed). Raises Refused, recorded on the task."""
    why = carry_hold(s, t) if by == CARRY_ON else None   # dmalis/shepherdr#1148: its release is for a plan limit's stop only
    if why:
        refuse(s, t, why)
    if by and by != "run now":
        released(s, t, by)
    else:
        why = task_stop(s, t, pressed)
        if why:
            refuse(s, t, why)
        spend(s, t, pressed)
        if by:
            released(s, t, by)
    if t.pop("launch_refused", None) is not None:
        t.pop("attention", None)
        t.pop("attention_at", None)
        s.dirty = True


def spend(s, t, pressed=None):
    """A launch that went past an open stop on the person's Run now uses it up (`run_now` on the task): no later launch
    of this run passes on it again (provider_stop.unused), only this launch's own setup check once (recheck)."""
    a = schedule_of(s, t)
    if not (a and provider_stop.of(a)):
        return
    sid = pressed if pressed is not None else provider_stop.pressed_on(s, a, t)
    if sid and sid == provider_stop.acted_on(a):
        t["run_now"] = {"stop": sid, "at": now()}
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
    if "--cwd" in argv:
        # dmalis/shepherdr#848: a project runs on one channel only, whichever path started its agent
        from .channel import runs_here
        no = runs_here(argv[argv.index("--cwd") + 1])
        if no:
            raise Refused(no)
    why = refusal() if callable(refusal) else refusal
    if why:
        raise Refused(why)
    return (run_with or run)(["hc", *argv], **kw)


def task_start(s, t, argv, by=None, pressed=None, **kw):
    """A task's worker or reviewer: check_task right before hc run. The incident's recovery hold first: no task's
    agent starts until the person's Jobs on (recovery.py; an Assistant starts through assistant_start)."""
    from .recovery import refuse
    refuse()
    check_task(s, t, by, pressed)
    return start(argv, **kw)


def assistant_start(argv, kind, log, by=None, **kw):
    """An Assistant's start on its own conversation (revive): its log's provider stop holds it unless the person
    started it."""
    return start(argv, refusal=None if by else (lambda: log_stop(kind, log)), **kw)


def recheck(s, t, by=None, pressed=None):
    """The gate read again after a worktree's setup, right before its agent's exec (launch.SETUP_SH: a setup can take
    minutes after the launch's own check). Bound to that launch: the person's own start released the stop open then
    (launch_by's `stop`), so only a stop since holds it; any other start is read as at its launch (task_stop).
    -> words, or None."""
    from .recovery import WHY, held
    if held():
        return WHY
    if not (by and by != "run now"):
        spent = t.get("run_now") or {}
        if spent.get("stop") and not spent.get("checked"):
            # the Run now this launch used, read once more for its own setup (and never again: a replay of its command
            # finds it checked, so only an unused press, i.e. none, lets it through)
            spent["checked"] = now()
            s.dirty = True
            return task_stop(s, t, spent["stop"], own=True)
        return task_stop(s, t, pressed)
    if by == CARRY_ON:
        return carry_hold(s, t)
    if isinstance(t.get("stop_hold"), dict):
        return task_stop(s, t)
    a = schedule_of(s, t)
    if a and launch_held(s, a, (t.get("launch_by") or {}).get("stop")):
        return f"{provider_stop.words(a)}, after you started it: it waits for your Resume"
    return None


def cmd_launch_check(args):
    """`shepherdr-task _launch-check <task> --folder F [--by B] [--pressed ID]`, run by launch.SETUP_SH after the setup
    and before the agent: recheck. Held: the agent doesn't start, and the task is Stopped with why (its row, Needs
    you) until the person starts it again; never started again on its own. Any failure here holds it too (the shell
    starts the agent only on exit 0)."""
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        why = recheck(s, t, args.by or None, args.pressed or None)
        if not why:
            return 0
        noted(s, t, why)
        for ag in (t.get("agents") or [])[-1:]:
            ag.setdefault("ended", now())  # its agent never started: never "already running" when started again
        t["stopped_by"], t["stopped_at"] = "error", now()
        t["stopped_why"] = f"Not started after its setup: {why}"
        s.dirty = True
        raise Refused(why[:1].upper() + why[1:] + ". Its agent was not started.")


def cmd_log_stop(args):
    """`shepherdr-task _log-stop --kind K --log L`: service/restart.sh's check right before a resumed start it was asked to
    gate (SHEPHERDR_RESTART_GATE, rename's restart): the agent's log ends on its provider's stop -> refused, its words."""
    why = log_stop(args.kind, args.log or None)
    if why:
        raise Refused(why[:1].upper() + why[1:] + ".")
    return 0
