"""Agent state: a task's agents at work, and a Ready task taken back to work."""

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
