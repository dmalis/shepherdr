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
import os
import re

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
        agent = task_agent(task)
        # dmalis/shepherdr#1098: a pause of its own from before (yours, an agent's) stays once the stop resets by itself
        before = bool(a.get("paused")) and not a.get("recovery_paused")
        a["provider_stop"] = {"at": at, "by": by, "why": why, "id": f"{ref or 'run'}@{at}", **({"task": ref, "last": ref} if ref else {}),
                              **({"agent": agent} if agent else {}), **({"paused_before": True} if before else {}),
                              **({"reset": reset_at(why, at)} if by == "limit" else {})}
    else:
        # another stop, another run's or the same run's again: a Run now from before it waits again (held)
        stop["n"] = int(stop.get("n") or 1) + 1  # counted: never an earlier stop's id, in the same millisecond too
        stop["id"] = f"{ref or 'run'}@{at}#{stop['n']}"
        if ref:
            stop["last"] = ref
        # dmalis/shepherdr#1098: the newest stop's reset is the one to wait for; what blocked a recheck is now this
        stop.update(last_at=at, last_by=by, last_why=why, reset=reset_at(why, at) if by == "limit" else None)
        stop.pop("still", None)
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


# ---- a plan limit's reset (dmalis/shepherdr#1098) ---------------------------------------------------------------------
# A plan's limit names when it resets ("Out of allowance until 4pm", "... until Dec 1"): provider.provider_error keeps
# the provider's own words. Once that time has passed, the scheduler rechecks the stop (back()): with no later limit
# stop of the same agent in the list, the stop lifts by itself, as the provider's own "wait for the limit to reset"
# does; else it says what still blocks it. Only a plan limit: a sign-out, a refusal or a rate limit still waits for the
# person's Resume, and so does a limit with no reset time that can be read.

MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
DAYS = {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})\b|\b(\d{{1,2}})\s+{_MONTH}", re.I)
_WEEKDAY = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", re.I)
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(\d{1,2}):(\d{2})\b", re.I)


def task_agent(task):
    """The agent a task runs on (its newest agent's), or None."""
    return next((x.get("agent") for x in reversed(task.get("agents") or []) if x.get("agent")), None) or task.get("agent")


def reset_at(why, at):
    """When a plan limit resets (ms, this machine's clock), read from its words ("Out of allowance until 4pm",
    "until Dec 1", "until Monday 9:00") as the next such time after the stop (`at`, ms); None when they name none."""
    m = re.search(r"\buntil\s+(.+)$", str(why or ""), re.I)
    if not m or not isinstance(at, (int, float)) or at <= 0:
        return None
    words = m.group(1).rstrip("…").strip()
    base = datetime.datetime.fromtimestamp(at / 1000)
    clock = _CLOCK.search(_DATE.sub(" ", words))
    hour = minute = 0
    if clock:
        if clock.group(3):
            hour, minute = int(clock.group(1)) % 12 + (12 if clock.group(3).lower() == "pm" else 0), int(clock.group(2) or 0)
        else:
            hour, minute = int(clock.group(4)), int(clock.group(5))
        if hour > 23 or minute > 59:
            return None
    date, day = _DATE.search(words), _WEEKDAY.search(_DATE.sub(" ", words))
    try:
        if date:
            month = MONTHS[(date.group(1) or date.group(4)).lower()[:3]]
            dom = int(date.group(2) or date.group(3))
            when = base.replace(month=month, day=dom, hour=hour, minute=minute, second=0, microsecond=0)
            if when < base - datetime.timedelta(days=1):  # "Jan 2" said in late December: next year's
                when = when.replace(year=base.year + 1)
        elif day:
            when = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            when += datetime.timedelta(days=(DAYS[day.group(1).lower()] - when.weekday()) % 7)
            if when <= base:
                when += datetime.timedelta(days=7)
        elif clock:
            when = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if when <= base:
                when += datetime.timedelta(days=1)
        else:
            return None
    except ValueError:  # "Feb 30"
        return None
    return int(when.timestamp() * 1000)


def is_limit(stop):
    """Whether a stop is a plan's limit (the newest of it): an older list's marker says so in its words."""
    by = (stop or {}).get("last_by") or (stop or {}).get("by")
    return by == "limit" or (by is None and "Out of allowance" in str((stop or {}).get("why") or ""))


def reset_of(a):
    """When schedule a's plan-limit stop resets (ms), or None: no limit stop, or its words name no time."""
    stop = of(a)
    if not stop or not is_limit(stop):
        return None
    if "reset" in stop:
        return stop["reset"]
    return reset_at(stop.get("last_why") or stop.get("why"), stop.get("last_at") or stop.get("at"))


def back(s, a, at):
    """The scheduler's recheck of a plan-limit stop past its reset time: True when it lifted by itself (the stop goes as
    on the person's Resume, and the schedule runs again unless it was paused before the stop); else False, and when a
    later limit stop of the same agent blocks it, that stays on the stop as `still` ({task, at}) for its row to say."""
    stop = of(a)
    if not stop or not is_limit(stop):
        return False
    if not isinstance(a.get("provider_stop"), dict) or "reset" not in a["provider_stop"]:
        adopt(a)  # an older list's marker becomes a stop of its own, its reset worked out once
        a["provider_stop"]["reset"] = reset_of(a)
        s.dirty = True
    stop = a["provider_stop"]
    reset = stop.get("reset")
    if not reset or at < reset:
        return False
    agent = stop.get("agent")
    later = [t for t in s.data.get("tasks") or [] if t.get("stopped_by") == "limit" and (t.get("stopped_at") or 0) >= reset
             and (not agent or task_agent(t) in (None, agent))]
    if later:
        t = max(later, key=lambda t: t.get("stopped_at") or 0)
        still = {"task": s.ref(t), "title": t.get("title"), "at": t.get("stopped_at")}
        if stop.get("still") != still:
            stop["still"] = still
            s.dirty = True
        return False
    lift(s, a, at, reset, agent)
    return True


def lift(s, a, at, reset=None, agent=None):
    """Schedule a's plan-limit stop goes by itself, as on the person's Resume (the reset time passed, or a task carried on
    after its limit): the schedule runs again unless it was paused before the stop."""
    before = bool((of(a) or {}).get("paused_before"))
    clear(a, at)
    a["resumed"] = {"at": at, "reset": reset, "agent": agent}
    if not before and not a.get("recovery_paused"):
        a["paused"] = False
    s.dirty = True


# ---- a plan limit's stop on a task: one recognition, and carrying on by itself (dmalis/shepherdr#1148) ----------------
# docs/specs/limit-carry-on.md. A task is stopped by a plan's limit (stopped_by "limit") whether its log ends on the
# provider's error line or its agent sits in Claude Code's usage-limit menu: tick.stopped_now reads both through
# limit_stop. The switch After a plan limit: carry on by itself (tasks.limit_carry_on, on unless set off) lets
# start_gate.carry_on_pass start it again once the reset time its own words state has passed. Nothing else decides it: no
# turn is ever started to test an allowance.

SETTING = "tasks.limit_carry_on"
LABEL = "After a plan limit: carry on by itself"
GRACE_MS = 60 * 1000          # after the reset time named in its words, before a task carries on
LOOK_MS = 2 * 60 * 1000      # a look at one resting terminal's screen for the usage-limit menu: at most this often
KEEP = 20                     # carry-ons kept on the task, newest last


def menu_stop(menu):
    """(by, why) for an agent's own menu on its screen (agent_menu.menu_of) when it is Claude Code's usage-limit menu, else
    None: the stop an error line of the same limit makes, in the same words ("Out of allowance until 4pm (...)")."""
    if not menu or menu.get("id") != "usage-limit":
        return None
    return "limit", "Out of allowance until " + menu["reset"] if menu.get("reset") else "Out of allowance"


def carry_on_on(s, t):
    """After a plan limit: carry on by itself, for t's repo (its own value, then Everywhere's): on unless set off. A settings
    file that can't be trusted (lost, unreadable: effective_settings says "unreadable") or an error reading it is no yes: the
    task stays stopped, as if it were set off, until the file reads again."""
    try:
        from . import effective_settings as E
        e = E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING)
        return e.source != "unreadable" and e.value is not False
    except Exception:  # noqa: BLE001
        return False


def looked(key, every, at=None):
    """Whether `key` (a look at one terminal's screen) is due: not done in the last `every` ms,
    by any tick process (the service starts a fresh one every 15 s, so memory can't hold it): kept in a small file in the
    task store. Records the time when it is due. A file that can't be read or written says due only once per process."""
    import json
    from .base import STORE
    path = os.path.join(STORE, ".limit-looks.json")
    at = at if at is not None else __import__("time").time() * 1000
    try:
        with open(path) as f:
            seen = json.load(f)
        seen = seen if isinstance(seen, dict) else {}
    except Exception:  # noqa: BLE001: unreadable (or a test's guard): nothing seen
        seen = {}
    if at - float(seen.get(key) or 0) < every:
        return False
    seen = {k: v for k, v in seen.items() if at - float(v or 0) < 24 * 3600 * 1000}
    seen[key] = at
    try:
        from . import durable
        durable.write_json(path, seen)
    except Exception:  # noqa: BLE001
        pass
    return True


def limit_reset(t):
    """When task t's plan limit resets (ms), read once from its words and kept on the task with the stop it was read for
    (t["limit"]["reset"]); None when its words name no time."""
    lim = t.setdefault("limit", {})
    if lim.get("for") != t.get("stopped_at"):
        lim.clear()
        lim["for"] = t.get("stopped_at")
        lim["reset"] = reset_at(t.get("stopped_why"), t.get("stopped_at"))
    return lim.get("reset")


def carry_due(t, at):
    """"reset" when task t, stopped by a plan's limit, may carry on now: the reset time its own stop's words state has
    passed (plus GRACE_MS), and it wasn't carried on at that reset already; else None. Only the stop's own words say when:
    Shepherdr never starts a turn to find out whether an allowance is back, and a stop that names no time waits for the person."""
    if t.get("state") != "running" or t.get("stopped_by") != "limit":
        return None
    reset = limit_reset(t)
    # a reset it already carried on at is spent: the same words again (the stop came back with them) wait for the person
    if reset and at >= reset + GRACE_MS and not any(c.get("reset") == reset for c in t.get("carried_on") or []):
        return "reset"
    return None


def carried(t, at, how, why, reset=None):
    """One carry-on on the task: its list (with the reset time it acted on), and the words its row shows."""
    t["carried_on"] = ((t.get("carried_on") or []) + [{"at": at, "how": how, "why": why, "reset": reset}])[-KEEP:]
    t.pop("limit", None)


def carried_lines(t):
    """`shepherdr-task show`'s lines: each time Shepherdr carried this task on by itself after a plan limit."""
    import time
    return [f"carried on by itself: {time.strftime('%Y-%m-%d %H:%M', time.localtime(c['at'] / 1000))}, after its plan limit "
            f"({c.get('why')}), its reset time had passed"
            for c in t.get("carried_on") or []]
