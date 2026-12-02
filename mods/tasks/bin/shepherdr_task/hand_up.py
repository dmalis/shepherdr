"""Shepherdr hands a wait up to the person (dmalis/shepherdr "Needs you 6b: hand-up"; the design: docs/specs/needs-you.md).

An inferred wait (wait_record.py) is Shepherdr's first, quiet. Its deadline passing (Late after) makes it late, a stall
that stays Shepherdr's (#883; the service reads the clock: web/shared/attention.ts). It becomes the person's (red, one
alert) only:
- when Shepherdr hands it up: `shepherdr-task alert "<what>" --task <task> [--task <task>] [--choice "<a>" ...]`.
  This writes the hand-up onto each named task's open wait, inside the task list's lock, so it never races the news
  pass that keeps the record:

    wait["up"] = {"at": <ms>, "what": "<the one-line ask>", "why": "<a line more>", "choices": ["<a>", "<b>"],
                  "lead": "<the first named wait's id>", "alert": "<the alert's id>",
                  "tasks": {"<ref>": "<its list's folder>", ...}}   # + "settled": <ms> once answered

  The question's id is its lead, kept on every record: a wait leads one question at most, and a wait taken back is
  never handed up again. A task holds the question when its own record names the lead, unsettled; "tasks" is the
  tasks the question was handed up on, kept on the lead's record too (#883's follow-up). Adding a task, reading who
  holds the question and taking it back all happen in the lead's list's lock, so a take-back never misses a task
  handed up meanwhile; each task is settled in its own list's lock, the lead last. Taken back, the question's id is
  first kept on the lead's task itself, never removed, and saved before any task is settled:

    task["taken_back"] = ["<lead>", ...]

  so it stays answered whatever its lead's wait is by then: moved on, or never saved as handed up. A hand-up of it
  again is refused there (needs.hand_up_mark, needs.hand_up_settle, needs.holders, needs.lead_home).

  One question over several tasks shares its lead, so it is one action, one card and one alert. A hand-up for a wait
  that is over or was replaced by a new question is late: nothing is written or sent.
- at once when no Shepherdr chat runs in the task's space (a fresh read: the service's).

`shepherdr-task alert --task <task> --settled [--wait <id>]` takes a hand-up back (Shepherdr got its answer, or the person picked a choice
on its card): the wait is Shepherdr's again, quiet, and its deadline no longer makes it late.
"""

from .base import Fail, now
from . import wait_record

MAX_CHOICES = 4
CHOICE_MAX = 40  # a chip that still fits a phone-wide card


def choices_of(raw):
    """The card's choices, cleaned: each a short line, at most four, no repeats. A longer choice is refused before
    anything is asked, never cut (a picked chip is the answer its agent gets: dmalis/shepherdr#598)."""
    out = []
    for c in raw or []:
        c = " ".join(str(c or "").split())
        if len(c) > CHOICE_MAX:
            raise Fail(f"A choice is a chip on a phone-wide card: at most {CHOICE_MAX} characters, and \"{c[:CHOICE_MAX]}…\" "
                       f"has {len(c)}. Shorten it and put the detail in the question. Nothing was asked.")
        if c and c not in out:
            out.append(c)
    if len(out) > MAX_CHOICES:
        raise Fail(f"A card holds at most {MAX_CHOICES} choices, and this one has {len(out)}. Keep the {MAX_CHOICES} that "
                   "matter and say the rest in the question. Nothing was asked.")
    return out


def waits_of(raw):
    """--wait as given: one id, or several (one per task); none: any open wait."""
    return None if not raw else {raw} if isinstance(raw, str) else {str(w) for w in raw if w}


def handable(t, wait=None):
    """The task's open wait this hand-up may write: open, the one named (when --wait names any), and not answered
    already (a settled hand-up is final for that wait: a retry after it is late, not a new alert)."""
    w, waits = wait_record.open_wait(t), waits_of(wait)
    if not w or (waits is not None and w["id"] not in waits):
        return None
    return None if isinstance(w.get("up"), dict) and w["up"].get("settled") else w


def lead_of(waits):
    """One question's lead wait, the same whichever order its tasks were named in, or by whom: one it already has
    (a hand-up standing on any of them), else the smallest id."""
    had = sorted(w["up"]["lead"] for w in waits if isinstance(w.get("up"), dict) and w["up"].get("lead"))
    return had[0] if had else min(w["id"] for w in waits)


def mark(tasks, alert_id, what, why="", choices=(), wait=None, at=None, lead=None, where=None):
    """Hand up the open waits of these tasks as one question. tasks: the task dicts. wait: the wait id (or ids) the
    caller saw (news' wait="…"): only those are handed up, and a hand-up for a wait no longer open, replaced or
    already answered is late. lead: the question's lead wait (lead_of), when the waits were read apart. where:
    {ref: folder} of every task the question is handed up on, kept as its "tasks" (handed up again: added to). Returns
    (the ids of the waits handed up, the ids of those that were not handed up before): none handed: nothing was written."""
    at = at or now()
    open_ = [w for w in (handable(t, wait) for t in tasks) if w]
    if not open_:
        return [], []
    lead = lead or lead_of(open_)
    # the card keeps the words whole: it is where the person reads them (dmalis/shepherdr#598)
    why, picks = " ".join(str(why or "").split()), choices_of(choices)
    up = {"at": at, "what": " ".join(str(what or "").split()), "lead": lead, "alert": alert_id, **({"tasks": dict(where)} if where else {}),
          **({"why": why} if why else {}), **({"choices": picks} if picks else {})}
    fresh = []
    for w in open_:
        # a second hand-up of the same wait keeps its lead, time and alert: the same one action, no second alert
        had = w.get("up") if isinstance(w.get("up"), dict) else None
        if had:
            w["up"] = {**up, "lead": had.get("lead") or lead, "at": had.get("at") or at, "alert": had.get("alert") or alert_id, **({"tasks": {**had["tasks"], **(where or {})}} if isinstance(had.get("tasks"), dict) else {})}
        else:
            w["up"] = dict(up)
            fresh.append(w["id"])
    return [w["id"] for w in open_], fresh


def holding(tasks, wait):
    """The tasks whose record holds the question --wait names (by its lead, or a wait's own id) unsettled, whatever
    else holds each task now (#883's follow-up). None named: none."""
    return [t for t in tasks if wait and isinstance(t, dict) and up_of(t, waits_of(wait))]


def up_of(t, waits, settled=False):
    """t's wait's hand-up, unsettled (or either, settled=True), when it is the question waits names, also while that
    wait is closed (a prompt of the agent's own pauses it with outcome person, and it comes back with its hand-up:
    #883's follow-up); with none named (None), its open wait's"""
    w = t.get("wait") if isinstance(t, dict) and isinstance(t.get("wait"), dict) and t["wait"].get("id") else None
    up = w.get("up") if w and (waits or not w.get("outcome")) else None
    return up if isinstance(up, dict) and (settled or not up.get("settled")) and (waits is None or w["id"] in waits or up.get("lead") in waits) else None


def settle(tasks, at=None, wait=None):
    """Take back the hand-up of these tasks' waits (only the ones named, when --wait names any: an old card never
    settles a newer question; a wait named by its own id or by its question's lead). Returns the ids settled."""
    waits, out = waits_of(wait), []
    for t in tasks:
        if up := up_of(t, waits):
            up["settled"] = at or now()
            out.append(t["wait"]["id"])
    return out
