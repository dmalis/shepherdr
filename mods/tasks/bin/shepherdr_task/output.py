"""Output: a task as JSON and as one line of text."""

import json

from .base import now
from .agents import (
    agent_running, asking, detail, live_helpers, ask_reason, held_ask, last_words, own_line, own_work, OUT_OF_ROUNDS, says_it_waits,
    status_word, STATUSES,
    stopped_facts, task_status, REASONS, written_since,
)
from .queues import waiting_ext, waiting_for
from .urgent import shown as urgent_shown


# ---- output ---------------------------------------------------------------------------------

def typed_waits(task):
    """Stalls 2d: its typed ask (shepherdr-task ask) is open, holds its open wait, and nobody wrote to its agent since."""
    from .wait_record import open_ask, open_wait, shown_since
    a, w = open_ask(task), open_wait(task)
    # since its wait was shown again, after another one hid it (feedback 5e26511521)
    return bool(a and w and w.get("typed") and w["id"] == a["id"] and not written_since(task, shown_since(a), wait=a["id"]))


def view(s, task, live=None, helpers=()):
    """helpers: its worker's (its reviewer), as task_agents gives them: a start that holds one is the person's (#560)."""
    known, live = live is not None, live if live is not None else []
    running = [k for k in live if agent_running(k)]
    v = dict(task)
    v["key"] = s.key(task)
    v["folder"] = s.loc["folder"]
    # #1169 (docs/specs/cli-output.md): its worker's terminal, the last one started (agents holds workers only), as
    # start --json names it; None before a start. `live` says which agents run now.
    v["terminal"] = ((task.get("agents") or [{}])[-1] or {}).get("address")
    v["status"], v["needs"], v["why"] = task_status(task, running, helpers)
    base = v["status"]  # before a typed ask's override: its own background work is read from this (own_work below)
    if v["status"] == "working" and task.get("state") == "running" and running and typed_waits(task):
        # Stalls 2d (docs/specs/typed-asks.md): its worker asked typed (shepherdr-task ask) and nobody answered yet: it waits
        # on that answer even while a background job of its own runs (own_work) or its turn goes on, so its Assistant
        # hears the ask, and no "its earlier question cleared" goes out while it is open
        v["status"], v["needs"], v["why"] = "needs", "reply", REASONS["reply"]
    if v["needs"] == "asks":
        # Why it waits, at most LINE_MAX characters: a standard reason or its own question.
        k = next((k for k in running if status_word(k) == "blocked"), None) or next((k for k in running if asking(k)), None)
        st = k.get("status") if k and isinstance(k.get("status"), dict) else {}
        # No agent of its asks in its turn: a start screen holds one (its reviewer's among them, startup_asked), named by
        # task_status; never its worker's own line (feedback 09c962e817: "Committed, starting review" for minutes)
        if k:
            v["why"] = own_line(task, k["address"]) or ask_reason(task, k["address"], held_ask(k["address"]), st.get("kind"), st.get("msg"))
    # Stopped (3.2): who or what stopped it, and why in one line; never a stale one from the stored task.
    for k in ("stopped_by", "stopped_why", "stopped_at", "stopped_turns"):
        v.pop(k, None)
    v.update(stopped_facts(task, v["status"], v["needs"], v["why"]))
    if v["needs"] == "reply":
        # Refused ready with its rounds used up (review_refusal): the Assistant can add one.
        # feedback d171be5298: a status line that says it waits on its own work is no reason it needs the person
        line = own_line(task)
        v["why"] = (None if line and says_it_waits(line) else line) or (OUT_OF_ROUNDS if task.get("review_out") else None) or last_words(task)
        # Stalls 2d (docs/specs/typed-asks.md): a typed ask's own question, never a guess from its last words
        from .agents import fit
        from .wait_record import typed_mark
        if typed_mark(task):
            v["why"] = fit(" ".join(str(task["ask"].get("q") or "").split())) or v["why"]
    # Quiet but on its own background work (SHEP-53), or said ready but not at rest yet (SHEP-148):
    # Working; kept on the task for the Tasks panel (core/tasks.js place()).
    # A tick during a Monitor turn still records running jobs for the quiet gap after it.
    v["own_work"] = (base == "working" and task["state"] in ("running", "ready") and bool(running)
                     and own_work(task, running, ready=task["state"] == "ready",
                                  background_only=any(status_word(k) not in ("idle", "done") for k in running)))
    if known:
        progress_clock(s, task, v["status"])
    v["report"] = report_of(task, v["status"])
    v["status_text"] = STATUSES[v["status"]]
    v["live"] = [{"address": k["address"], "status": (k.get("status") or {}).get("state") if isinstance(k.get("status"), dict) else k.get("status"),
                  "tab": (k.get("labels") or {}).get("shepherdr.tab"), "role": (k.get("labels") or {}).get("shepherdr.role") or "worker"} for k in running]
    # Its worker's own helper agents (SHEP-54: a reviewer it started as an hc child), for the Tasks panel.
    v["subagents"] = subagents(s.key(task)) if known and running and task["state"] in ("running", "ready") else []
    v["ref"], v["prefix"] = s.ref(task), s.prefix
    v["waiting_for"] = waiting_for(s, task)
    v["waiting_ext"] = waiting_ext(task)
    urgent_shown(v, task)  # dmalis/shepherdr#119
    return v


def subagent(k):
    """One helper as people see it: its role, its CLI, its status (working, needs, done) and since when."""
    lb = k.get("labels") or {}
    st = k.get("status")
    st = st.get("state") if isinstance(st, dict) else st
    cli = lb.get("shepherdr.agent") or ("codex" if "codex" in str(k.get("agent") or "") else "claude" if k.get("agent") else None)
    return {"address": k["address"], "parent": k.get("parent"), "role": lb.get("shepherdr.role") or "helper", "agent": cli,
            "name": k.get("name"), "status": "working" if st == "working" else "needs" if st == "blocked" else "done",
            "at": k.get("created_ms")}


def subagents(key):
    return [subagent(detail(k)) for k in live_helpers(key)]


def progress_clock(s, task, status):
    """A task's minutes left count down while it works and stop while it waits on the person: the
    report's clock (at) moves on by the time it waited (paused_at), noted whenever it's looked at."""
    p = task.get("progress")
    if not p or not s.write:
        return
    if status == "needs" and not p.get("paused_at"):
        p["paused_at"] = now()
        s.dirty = True
    elif status != "needs" and p.get("paused_at"):
        p["at"] = p.get("at", now()) + now() - p.pop("paused_at")
        s.dirty = True


# Minutes left show from the agent's very first estimate on, a rough guess beats none (as
# core/tasks.js estimated(), SHEP-13).
def estimated(p):
    return isinstance(p.get("left"), (int, float))


def report_of(task, status):
    """What its agent last reported (shepherdr-task status), as shown: {text, done, left (minutes, or
    None), paused}; None once it is ready, waits for a go or for other tasks."""
    p = task.get("progress")
    if not p or status not in ("working", "needs") or task["state"] != "running":
        return None
    left = None
    if estimated(p):
        rem = max(0, p["left"] - ((p.get("paused_at") or now()) - p.get("at", now())))
        left = 0 if rem < 60000 else -(-rem // 60000)
    return {"text": p.get("text", ""), "done": p.get("done"), "left": left, "paused": status == "needs"}


def minutes(n):
    return "<1m" if n < 1 else f"{n}m" if n < 60 else f"{round(n / 60)}h"


def say(args, data, text):
    from . import durable  # dmalis/shepherdr#599: said once the lists it changed are confirmed on disk
    if getattr(args, "json", False):
        line = json.dumps(data, indent=None)
    elif text:
        line = text
    else:
        return
    if not durable.held(line):
        print(line)


def line(v):
    word = v.get("status_text") or v["state"]
    extra = v.get("why") or ""
    if v["status"] in ("ready", "merging") and not extra:
        extra = f"PR #{v['pr']['number']}" if v.get("pr") else v.get("branch") or ""
    elif v["status"] == "queued":
        n = len(v.get("waiting_for") or []) + len(v.get("waiting_ext") or [])
        extra = v.get("reason") or (f"after {n} other task{'s' if n > 1 else ''}" if n else "")
    elif v["status"] == "working" and v.get("report") and not extra:
        w = v["report"]
        extra = w["text"] + (f" · {w['done']}%" if w.get("done") is not None else "") + (f" · ~{minutes(w['left'])} left" if w.get("left") is not None else "")
    # SHEP-322: the title first; the key last, for commands only
    return f"{word:<9} {v['title']}" + (f"  ({extra})" if extra else "") + f"  [key {v['ref']}]"
