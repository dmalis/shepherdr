"""Agent state: a task's agents at work, a Ready task taken back to work, and whether a stopped one may be recovered."""

import re

from .agents import agent_running, detail, fit, live_agents, WORKING_AGAIN
from .base import now


def back_to_work(s, t, why, said=WORKING_AGAIN, auto=False):
    """A Ready task taken back to work (shepherdr-task fix or resume, or its agent at work again):
    Working, its status line saying so until its agent reports, and no Accept until its next
    ready. why: what took it back, for its Assistant's news ("SHEP-7 is working again: why").
    auto: only its agent's own turn took it back (a message, a background job's notice), not a
    fix asked for: Ready again when that turn changed nothing (tick's settle_back())."""
    if not back_to_work_task(t, why, said, auto):
        return False
    s.dirty = True
    return True


def back_to_work_task(t, why, said=WORKING_AGAIN, auto=False):
    """back_to_work on the task alone (also the owner's named change, task_changes.back_to_work) -> whether it
    changed."""
    from .store import TaskState
    if t["state"] != TaskState.READY:
        return False
    t["state"] = TaskState.RUNNING.value
    for k in ("ready_turns", "merge_requested", "waits_why"):
        t.pop(k, None)
    t["back"] = {"at": now(), "why": why, **({"auto": True, "progress": t.get("progress")} if auto else {})}
    # by: Herdr's words, not its agent's (on_it() counts only an agent's own line).
    t["progress"] = {"text": fit(said), "at": now(), "set": now(), "by": "shepherdr"}
    return True


def workers(s, t):
    """The task's agents at work, reviewers left out (hc get's records, oldest first)."""
    return [k for k in map(detail, live_agents(s.key(t)))
            if agent_running(k) and (k.get("labels") or {}).get("shepherdr.role") != "reviewer"]


def held_at_start(t, k):
    """dmalis/shepherdr#560: what the agent k waits on before it began (its task's saved startup wait names it and it
    has reported no status yet: its shell or CLI holds it on a prompt), else None. A message typed in there would
    answer that prompt, not reach the agent."""
    if k.get("status") or not t.get("trust_ask") or t["trust_ask"] != k.get("address"):
        return None
    return t.get("waits") or "a prompt on its screen"


# ---- Recover stopped tasks (dmalis/shepherdr#1118) ----------------------------------------------------------------
# A task stopped by an infrastructure error (a name lookup, the network, herdr-core's link, a service restart, a sandbox
# that wouldn't start) is started again by Shepherdr once the cause is gone (start_gate.recover_pass), while the switch
# Recover stopped tasks (tasks.recover_stopped, on unless set off) says so. Read from its stop's own words
# (stopped_by, stopped_why, as tick.stopped_pass keeps them). Never recovered: the person's Stop, a plan or usage limit,
# a rate limit, a sign-in or trust prompt, a provider's refusal, a start its launch gate held, and a crash whose words
# name no infrastructure cause ("Its agent is no longer running."). Turned down: retrying every "error" stop, which would
# restart agents that crash on their own work, over and over.
SETTING = "tasks.recover_stopped"
LABEL = "Recover stopped tasks"
TRIES = 3   # tries per run of stops; then it stays Stopped for the person, its tries listed
BACKOFF_MS = (60 * 1000, 5 * 60 * 1000, 15 * 60 * 1000)   # before try 1, 2 and 3, from the stop (or the last try)
FRESH_MS = 60 * 60 * 1000   # a stop this long after the last try is a new run of stops: its count starts again
KEEP = 20   # tries kept on the task, newest last
CAUSES = (   # (cause, its words in a stop), the first match wins: a DNS stop also says it can't reach the server
    ("name lookup", re.compile(r"\bEAI_AGAIN\b|\bENOTFOUND\b|getaddrinfo|\bDNS\b|name (?:resolution|lookup)|"
                               r"could not resolve host|temporary failure in name", re.I)),
    ("sandbox", re.compile(r"\bbwrap\b|bubblewrap|sandbox-exec|execution boundary|won't start agents here", re.I)),
    ("core link", re.compile(r"herdr-core|core link|link to (?:the |its )?core|core (?:went away|restarted|isn't running)", re.I)),
    ("service restart", re.compile(r"service (?:restart|restarted|went down)|Shepherdr(?:'s service)? restarted", re.I)),
    ("network", re.compile(r"can't reach|cannot reach|unable to connect|connection (?:refused|reset|error|dropped)|"
                           r"\bECONN(?:REFUSED|RESET|ABORTED)\b|\bETIMEDOUT\b|\bE(?:NET|HOST)UNREACH\b|"
                           r"network (?:is )?unreachable|network error|fetch failed|socket hang up", re.I)),
)
NEVER = re.compile(r"^Not started after its setup|\bsign(?:ed)? ?(?:in|out)\b|\blog ?in\b|\btrust|usage limit|"
                   r"plan's limit|out of allowance|rate.?limit", re.I)


def infra_cause(by, why):
    """The infrastructure cause of a stop (stopped_by, stopped_why): one of CAUSES' names, or None when it isn't one."""
    from . import provider_stop
    why = str(why or "")
    if by != "error" or provider_stop.restricted(by, why) or NEVER.search(why):
        return None
    return next((cause for cause, rx in CAUSES if rx.search(why)), None)


def recover_on(s, t):
    """Recover stopped tasks for t's repo (its own value, then Everywhere's), on unless set off."""
    try:
        from . import effective_settings as E
        return E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING).value is not False
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return True


def recover_next(t, at):
    """What a stopped task t may do now about its stop: None (not an infrastructure stop, or not stopped), {"wait": ms}
    (its next try's backoff), {"gave_up": n} (its tries are used: it stays Stopped for the person), or {"cause", "try"}
    (try it now, once the cause is gone). Reads t only: its stop and t["recover"] ({tries, last}, the run of stops)."""
    if t.get("state") != "running":
        return None
    cause = infra_cause(t.get("stopped_by"), t.get("stopped_why"))
    if not cause:
        return None
    rec = t.get("recover") or {}
    stopped = t.get("stopped_at") or at
    tries = int(rec.get("tries") or 0) if rec.get("last") and stopped - rec["last"] < FRESH_MS else 0
    if tries >= TRIES:
        return {"gave_up": tries}
    due = max(stopped, rec.get("last") or 0) + BACKOFF_MS[tries]
    return {"wait": due - at} if at < due else {"cause": cause, "try": tries + 1}


def recovered(t, entry):
    """One try on the task: its list (each try's {at, cause, why, try, of, result}) and the run's count."""
    t["recover"] = {"tries": entry["try"], "last": entry["at"]}   # entry's try: recover_next's, the run's count
    t["recoveries"] = ((t.get("recoveries") or []) + [entry])[-KEEP:]


def recover_lines(t):
    """`shepherdr-task show`'s lines: each recovery Shepherdr made of this task, and the cause it waits out."""
    import time
    out = []
    for r in t.get("recoveries") or []:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime((r.get("at") or 0) / 1000))
        if r.get("result") == "gave_up":
            out.append(f"recovery: {when}, gave up after {r.get('try')} tries ({r.get('cause')}): it waits for you")
        else:
            out.append(f"recovery: {when}, try {r.get('try')} of {r.get('of')} after a {r.get('cause')} stop: "
                       f"{r.get('result')}" + (f" ({r['why']})" if r.get("why") else ""))
    waiting = (t.get("recover") or {}).get("waiting")
    if waiting and t.get("stopped_by"):
        out.append(f"recovery waits: {waiting}")
    return out
