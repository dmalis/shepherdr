"""A finished reviewer wakes its idle worker (dmalis/shepherdr#725).

A worker that started its recorded reviewer (review_records.py) waits for it with wait-for. When something ends that
wait early (a message arrives meanwhile) and its turn ends, nothing told it once the reviewer was done: the verdict sat
unread until someone nudged it. Each tick, for a Working or Ready task (a Ready one's extra round: review-more) whose
recorded round still runs: once `reviewed` has something to do with it (its reviewer's answer is in its own log; its
turn ended without one, cut off say; or it rests past its first turn with none for review_records.LOST_MS) while the
task's worker is idle, the worker hears one line naming the command that collects it. Once per round (its launch row
keeps `woke`).

The person's Stop holds it back until their next message carries on, Ready or Working: Stop keeps the worker's turn on
each round still running (stopped()), and no wake goes while the worker is still on that turn (a Working task's
stopped_by too). A turn Stop couldn't read holds it until that round is collected.

It only reads: the reviewer's hc record and log, the worker's hc status. It sends with news.news_send, Herdr's news
path (herdr-core's send, only while the worker is idle, not written to and not asking anything: no permission card
or question of its own), never keys. A worker that can't take it now is tried again on the next tick; it is only kept
for later in news_send's own case, its agent exiting between two reads, for the agent that restarts the task. A
reviewer in an error by hc's word is reviewers.reviewer_pass's, which tells the worker itself.
"""

import shlex

from .ask_closed import notice
from .base import now
from . import review_records as rr


def finished(s, t, row):
    """What `reviewed` would do now with this round's reviewer, as (what, why): ("answer", None) once its log holds its
    first turn's answer; ("ended", why) once it never will (its turn cut off, it ended without one: review_records.WHY);
    ("rest", None) at rest past its first turn with none for review_records.LOST_MS; else None (at work, starting,
    unreadable, or an hc error: reviewer_pass's). Read every tick, whatever its worker does, so its rest is timed from
    when it began: quiet_since on the row, by collect()'s own rule, so the worker's `reviewed` reads the same time."""
    k = rr.hc_json("get", row["address"])
    live = bool(k) and k.get("state") == "live"
    if ((k or {}).get("status") or {}).get("state") == "error" or (live and not (k.get("turn") or 0)):
        return None   # an error is reviewer_pass's; before its first turn ends, nothing to collect
    words, why, _ = rr.answer_of(s, t, row, k)
    if words is not None:
        return "answer", None
    if not k:
        return None   # hc couldn't say: unknown is no news
    if live and why in ("no answer yet", "no log"):
        if not rr.at_rest(k):
            if row.pop("quiet_since", None) is not None:
                s.dirty = True
            return None
        if "quiet_since" not in row:
            row["quiet_since"] = now()
            s.dirty = True
        return ("rest", None) if now() - row["quiet_since"] >= rr.LOST_MS else None
    return "ended", why


@notice  # Herdr's own words, never someone writing to an open ask (dmalis/shepherdr#639)
def wake_words(s, t, row, what, why=None):
    from .launch import own_path
    ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
    design = bool(row.get("design"))
    cmd = f"`{ht} reviewed {ref} --folder {folder}" + (
        f" --design {shlex.quote(row['design_path'])}`" if design and row.get("design_path") else
        " --design <your design file>`" if design else "`")
    which = ("your design round" if design else "the final check" if row.get("final") else
             f"review round {row.get('round')}")
    head = f"Herdr: your reviewer {row.get('name') or row.get('address')}"
    if what == "answer":
        return (f"{head} finished {which} (commit {row['sha'][:7]}) while you were at rest: run {cmd} and Herdr records "
                "its answer.")
    state = ("is at rest" if what == "rest" else "ended") + f" on {which} (commit {row['sha'][:7]}) without its answer"
    return (f"{head} {state} ({'no finished answer in its log' if what == 'rest' else rr.WHY.get(why, why)}): run {cmd} "
            "and Herdr says what to do next (no round is used).")


def stopped(t, workers):
    """The person's Stop (commands.cmd_stop, under the task list's lock, after its interrupt): each round still running
    keeps its worker's turn now (workers: hc get's records), so no wake goes until a later turn (their next message
    carries on). A turn it couldn't read is kept as None: no wake for that round at all."""
    k = workers[-1] if workers else {}
    turn = k.get("turn") if type(k.get("turn")) is int else None
    for row in (rr.running(t), rr.running(t, design=True)):
        if row:
            row["stop_turn"] = {"address": k.get("address"), "turn": turn}


def held_by_stop(row, k):
    """Whether the person's Stop still holds this round's wake: its worker (k) is on the turn Stop left it on."""
    stop = row.get("stop_turn")
    if not isinstance(stop, dict):
        return False
    if stop.get("turn") is None:
        return True
    return k.get("address") == stop.get("address") and type(k.get("turn")) is int and k["turn"] <= stop["turn"]


def wake(s, t, report):
    """One task's turn in the tick (under its task list's lock): its idle worker hears once that its reviewer is done."""
    if not rr.on(t) or t.get("state") not in ("running", "ready"):
        return None
    rows = [r for r in (rr.running(t), rr.running(t, design=True)) if r and r.get("address") and not r.get("woke")]
    done = [(r, got) for r in rows if (got := finished(s, t, r))]
    if not done or t.get("stopped_by"):
        return None   # the person stopped it: Herdr doesn't carry it on
    from . import commands as c
    from .agents import front, status_word
    live = c.workers(s, t)
    if not live or front(live[-1]) != "agent" or status_word(live[-1]) not in ("idle", "done"):
        return None
    worker = live[-1]["address"]
    done = [(r, got) for r, got in done if not held_by_stop(r, live[-1])]
    if not done:
        return None   # stopped (Ready or Working) and not carried on since
    row, (what, why) = done[0]
    from .news import news_send
    if not news_send(worker, wake_words(s, t, row, what, why)):
        return None   # it can't take it now (asks something, written to, at work again): the next tick tries again
    # (True: sent. "held"/"restarted" only if its agent exited between the two reads: news_send kept it for the agent
    # that restarts the task, as all news; never sent twice)
    row["woke"] = now()
    s.dirty = True
    report.setdefault("review_woke", []).append({"task": s.ref(t), "to": worker, "reviewer": row.get("name"), "why": what})
    return worker
