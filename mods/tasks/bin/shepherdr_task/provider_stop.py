"""A provider's stop of a scheduled run is never lost (dmalis/shepherdr#754; AGENTS.md "Nothing that risks a ban").

Upstream pauses a run's schedule when its provider stops the run (tick.pause_restricted_schedule: a plan's limit, a
rate limit, a sign-out, a refusal), marked by `last_error` of kind "provider". That marker was lost three ways: a
schedule already paused by hand got none, a Run now's start cleared it, and the queue let a run wait out a hand pause
with no marker. So the stop is kept apart, in `provider_stop` on the schedule ({at, by, why, agent, task}):

- **Kept whatever the pause:** written when the run stops, paused or not, and kept until the person's own Resume of
  that schedule. Nothing else clears it: not a Run now, not its space coming back, not a later error of the run.
- **Starts nothing:** while it holds, the schedule fires nothing and a run of it that waits in the queue doesn't start
  (one the person started with Run now on this very stop does: theirs, bound to the stop's `id`). Each new stop, the
  same run's again too, gets a new `id`, so a Run now pressed before it waits again. Every automatic launch reads its
  runs' logs again right before it starts, a stop already open or not (tick.launch_held), and a one-off stays in the
  list while it is stopped or a run of it waits in the queue.
- **Said where Resume and Run now are:** `words()` ("Stopped by Claude Code's plan limit since Tue 14:02"), in the CLI's
  answers and on the app's schedule row (auto_view's `stop`).

An older list's upstream marker alone (paused, `last_error` of kind "provider") still counts as a stop.
"""

import datetime

RESTRICTED = ("Rate limited", "Signed out", "Provider refused it")  # provider.provider_error's reasons that bar a retry
NAMES = {"claude": "Claude Code", "codex": "Codex"}


def restricted(by, why):
    """Whether a run's stop (stopped_by, stopped_why) is its provider's: a plan's limit, or a rate limit, a sign-out or
    a refusal. Its schedule starts nothing after one until the person resumes it."""
    return by == "limit" or str(why or "").startswith(RESTRICTED)


def record(s, task, by, why, at):
    """The run's schedule keeps its provider's stop and is paused, whatever its pause was. The first stop's time stays
    while the stop holds; each call is a new stop (a run's stop is recorded once, when it is first seen), so its id is
    new each time: a Run now pressed on an earlier one waits again."""
    aid = task.get("automation")
    if not aid or not restricted(by, why):
        return
    a = next((x for x in s.data.get("automations") or [] if x.get("id") == aid), None)
    if not a:
        return
    ref = s.ref(task) if task.get("id") else None
    stop = a.get("provider_stop")
    if not isinstance(stop, dict):
        agent = next((x.get("agent") for x in reversed(task.get("agents") or []) if x.get("agent")), None) or task.get("agent")
        a["provider_stop"] = {"at": at, "by": by, "why": why, "id": f"{ref or 'run'}@{at}", **({"task": ref, "last": ref} if ref else {}),
                              **({"agent": agent} if agent else {})}
    else:
        # another stop, another run's or the same run's again: a Run now from before it waits again (held)
        stop["n"] = int(stop.get("n") or 1) + 1  # counted: never an earlier stop's id, in the same millisecond too
        stop["id"] = f"{ref or 'run'}@{at}#{stop['n']}"
        if ref:
            stop["last"] = ref
    a["paused"] = True
    a["last_error"] = {"at": at, "message": f"Paused after the provider stopped a run. {why}", "kind": "provider"}
    s.dirty = True


def of(a):
    """The schedule's provider stop ({at, by, why, agent?}), or None. An older list's marker counts too."""
    if isinstance(a.get("provider_stop"), dict):
        return a["provider_stop"]
    err = a.get("last_error") or {}
    if a.get("paused") and err.get("kind") == "provider":
        return {"at": err.get("at"), "by": None, "why": err.get("message")}
    return None


def agent_name(stop):
    key = (stop or {}).get("agent")
    return NAMES.get(key, str(key).capitalize()) if key else None


def words(a):
    """"Stopped by Claude Code's plan limit since Tue 14:02" ("...'s provider since Tue 14:02 (Rate limited)" for
    another of its stops), or None without a stop."""
    stop = of(a)
    if not stop:
        return None
    at = stop.get("at")
    since = f" since {datetime.datetime.fromtimestamp(at / 1000):%a %H:%M}" if isinstance(at, (int, float)) and at > 0 else ""
    who = agent_name(stop)
    if stop.get("by") is None and not who:
        return "Paused after the provider stopped a run"  # an older list's marker: its words as before
    if stop.get("by") == "limit":
        return f"Stopped by {who or 'its agent'}'s plan limit{since}"
    kind = str(stop.get("why") or "").split(":")[0].strip()[:60]
    return f"Stopped by {who or 'its agent'}'s provider{since}" + (f" ({kind})" if kind else "")


def view(a):
    """For auto_view (the app's schedule row): {at, agent, limit, why, words}, or None."""
    stop = of(a)
    if not stop:
        return None
    return {"at": stop.get("at"), "agent": agent_name(stop), "limit": stop.get("by") == "limit", "why": stop.get("why"),
            "words": words(a)}


def adopt(a):
    """An older list's marker alone becomes a stop of its own, before anything that rewrites `last_error` (a Run now's
    start, its failure) can lose it."""
    stop = of(a)
    if stop and not isinstance(a.get("provider_stop"), dict):
        a["provider_stop"] = {**stop, "id": f"older@{stop.get('at')}"}


def acted_on(a):
    """The stop a Run now is pressed on (its id, kept on its run's record), or None: only that stop lets it start."""
    return (of(a) or {}).get("id")


def clear(a, at):
    """The person's Resume: the stop and its marker go, and a run's stop from before `at` is theirs, lifted."""
    a.pop("provider_stop", None)
    a["stop_lifted"] = at
    if (a.get("last_error") or {}).get("kind") == "provider":
        a.pop("last_error")


def owed(a, t):
    """Whether run t's provider stop, already on the task (an older version's: it kept no stop on a schedule paused by
    hand), still belongs on schedule a: paused since, and not lifted by the person's Resume after it."""
    return bool(a.get("paused")) and not of(a) and restricted(t.get("stopped_by"), t.get("stopped_why")) \
        and (t.get("stopped_at") or 0) > (a.get("stop_lifted") or 0)


def held(a, pressed=None):
    """Whether an automatic start of schedule a waits for the person's Resume: a provider stop holds, and the start
    isn't the person's Run now pressed on this very stop (`pressed`, the stop's id when they pressed it: not by time, so
    one pressed before it, in the same millisecond too, or before any stop since, the same run's again too, waits)."""
    stop = of(a) if a else None
    if not stop:
        return False
    sid = stop.get("id")
    return not (sid and pressed == sid)


def pressed_on(s, a, t):
    """The stop id the person's Run now for queued run t was pressed on, or None (not a Run now, or none was open)."""
    ref = s.ref(t)
    return unused(t, next((r.get("stop") for r in reversed(a.get("runs") or [])
                           if r.get("task") == ref and r.get("why") == "run now"), None))


def unused(t, sid):
    """A Run now's stop id while it's still unused, else None. It lets one launch of run t past that stop: once one went
    past it (`run_now`, launch_gate.check_task), no later launch of t can use it again."""
    return None if sid and (t.get("run_now") or {}).get("stop") == sid else sid


def waiting(s, a):
    """The runs of schedule a that wait in the queue."""
    return [t for t in s.data.get("tasks") or [] if a and t.get("automation") == a.get("id") and t.get("state") == "queued"]


def carry(s, a, at):
    """The schedule is removed while its provider's stop holds: each run of it that waits keeps the stop (`stop_hold`),
    so none starts on its own; the person's own start of one lets it go (cmd_start). Returns how many.
    With no stop yet, each run that waits keeps the runs of it still at work (`stop_source`): a stop one of them logs
    later holds it as the schedule would have (launch_gate.source_stop)."""
    sources = [u["id"] for u in s.data.get("tasks") or []
               if a and u.get("automation") == a.get("id") and u.get("agents") and u.get("state") not in ("queued", "done")]
    if sources and not of(a):
        for t in waiting(s, a):
            t["stop_source"] = sources
            s.dirty = True
    runs = waiting(s, a) if of(a) else []
    for t in runs:
        t["stop_hold"] = {"words": words(a), "schedule": a.get("title"), "at": (of(a) or {}).get("at")}
        t["attention"] = f"{words(a)}, and its schedule was removed: it waits for you to start it."
        t["attention_at"] = at
        s.dirty = True
    return len(runs)


def holds(s, a, t):
    """Whether queued run t of schedule a waits for the person's Resume (held, for the Run now it may be)."""
    return bool(a) and held(a, pressed_on(s, a, t))
