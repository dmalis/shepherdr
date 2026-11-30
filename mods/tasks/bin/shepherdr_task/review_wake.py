"""A finished reviewer wakes its idle worker (dmalis/shepherdr#725).

A worker that started its recorded reviewer (review_records.py) waits for it with wait-for. When something ends that
wait early (a message arrives meanwhile) and its turn ends, nothing told it once the reviewer was done: the verdict sat
unread until someone nudged it. Each tick, for a task whose recorded round still runs: once its reviewer has given its
answer (its own log says the first turn ended), or rests past its first turn with none past review_records.LOST_MS,
while the task's worker is idle, the worker hears one line naming the command that collects it. Once per round (its
launch row keeps `woke`).

It only reads: the reviewer's hc record and log, the worker's hc status. It sends the way other task news goes
(news.send_or_hold: herdr-core's send, held while the person writes to it), never keys, and never to a task the person
stopped. A reviewer in an error, blank or frozen is reviewers.reviewer_pass's, which tells the worker itself.
"""

import shlex

from .ask_closed import notice
from .base import now
from . import review_records as rr


def finished(s, t, row):
    """What the round's reviewer has for its worker: "answer" (its log holds its first turn's answer), "rest" (at rest
    past its first turn with no answer for review_records.LOST_MS: `reviewed` now marks it failed and says what next),
    or None (still at work, starting, unreadable, or another pass's to tell). At rest without an answer, it keeps
    quiet_since on the row as collect() does, so the worker's `reviewed` reads the same time."""
    k = rr.hc_json("get", row["address"])
    live = bool(k) and k.get("state") == "live"
    st = ((k or {}).get("status") or {}).get("state")
    if st == "error" or (live and not (k.get("turn") or 0)):
        return None   # an error is reviewer_pass's; before its first turn ends, nothing to collect
    words, why, _ = rr.answer_of(s, t, row, k)
    if words is not None:
        return "answer"
    if not live or why not in ("no answer yet", "no log"):
        return None
    if not rr.at_rest(k):
        if row.pop("quiet_since", None) is not None:
            s.dirty = True
        return None
    if "quiet_since" not in row:
        row["quiet_since"] = now()
        s.dirty = True
    return "rest" if now() - row["quiet_since"] >= rr.LOST_MS else None


@notice  # Herdr's own words, never someone writing to an open ask (dmalis/shepherdr#639)
def wake_words(s, t, row, what):
    from .launch import own_path
    ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
    design = bool(row.get("design"))
    cmd = f"`{ht} reviewed {ref} --folder {folder}" + (
        f" --design {shlex.quote(row['design_path'])}`" if design and row.get("design_path") else
        " --design <your design file>`" if design else "`")
    which = ("your design round" if design else "the final check" if row.get("final") else
             f"review round {row.get('round')}")
    name = row.get("name") or row.get("address")
    if what == "answer":
        return (f"Herdr: your reviewer {name} finished {which} (commit {row['sha'][:7]}) while you were at rest: run "
                f"{cmd} and Herdr records its answer.")
    return (f"Herdr: your reviewer {name} is at rest on {which} (commit {row['sha'][:7]}) with no finished answer in its "
            f"log: run {cmd} and Herdr says what to do next (no round is used).")


def wake(s, t, report):
    """One task's turn in the tick (under its task list's lock): its idle worker hears once that its reviewer is done."""
    if not rr.on(t) or t.get("state") not in ("running", "ready") or t.get("stopped_by"):
        return None
    rows = [r for r in (rr.running(t), rr.running(t, design=True)) if r and r.get("address") and not r.get("woke")]
    if not rows:
        return None
    from . import commands as c
    from .agents import status_word
    live = c.workers(s, t)
    if not live or status_word(live[-1]) not in ("idle", "done"):
        return None
    worker = live[-1]["address"]
    for row in rows:
        what = finished(s, t, row)
        if not what:
            continue
        from .news import send_or_hold
        got = send_or_hold(worker, wake_words(s, t, row, what))
        if got not in ("sent", "held"):
            continue   # couldn't go (or its agent just exited): the next tick tries again
        row["woke"] = now()
        s.dirty = True
        report.setdefault("review_woke", []).append({"task": s.ref(t), "to": worker, "reviewer": row.get("name"),
                                                     "why": what})
        return worker
    return None
