"""An answer reaches the worker first (dmalis/shepherdr#580).

A task's wait for its Assistant (Herdr's used-up review wait, review_decide.wait, or the worker's own typed ask) is
decided by an answer (`herdr-task answer --wait <id>`), often with a second command beside it: `review-more` adds the
round the answer is about. That round's notice went to the resting worker at once and started its turn, and the answer
was then held until that turn ended: the worker acted on half the decision. So:

- While the task has such a wait open and unanswered, review-more's notice is held behind it (`hold_behind`): it goes
  right after the answer, in the same message (held_pass joins one agent's held news), or on its own once the wait is
  settled or closes without one (`waiting`).
- An answer held for a worker goes before anything else held for it (`first`), and a message for that worker meanwhile
  is held behind it (`answer_held`, news.send_or_hold).
- `answer --wait <id> --review-more` (or `--final-check off`) does both in one command (asks.cmd_answer, `decide`).

`edit --set final_check=…` and `edit --set review.rounds=…` send the worker nothing of their own, so there is nothing of
theirs to hold; `answer --final-check` says it with the answer.

Nothing here reads a screen or types: it orders what Herdr already holds for an agent (AGENTS.md "Nothing that risks
a ban")."""

import os

from .base import Fail, now
from . import wait_record

ANSWER = "<herdr-answer"


def pending(t):
    """The id of task t's wait for its Assistant that no answer settled yet, else None: its open typed reply wait
    (review_decide's, or the worker's ask), or the worker's typed ask while another wait hides it."""
    w = wait_record.open_wait(t)
    if w and w.get("kind") == "reply" and w.get("typed") and not wait_record.answered(w):
        return w["id"]
    a = wait_record.open_ask(t)
    return a["id"] if a else None


def is_answer(x):
    return str((x or {}).get("text") or "").startswith(ANSWER)


def answer_held(address):
    """Whether an answer waits in the held list for this agent (its turn hasn't ended yet)."""
    from .news import HELD, held_messages
    if not address or not os.path.exists(HELD):
        return False
    with held_messages() as held:
        return any(is_answer(x) for x in held.get(address) or [])


def hold_behind(s, t, address, text):
    """review-more's notice for the worker at `address`, held behind the task's open wait (sent with its answer, or once
    the wait is over) or behind an answer still held for it. -> the wait's id, "answer", or None: nothing is in its
    way, the caller sends it as before."""
    wid = pending(t)
    if not wid and not answer_held(address):
        return None
    from .news import held_messages
    with held_messages() as held:
        held.setdefault(address, []).append({"text": text, "how": "news", "at": now(), "task": s.key(t),
                                             **({"after": wid} if wid else {})})
    return wid or "answer"


def _task(key):
    """Task `key` (slug#id) read from its list on disk, else None."""
    from .store import read_list, store_files
    slug, _, tid = str(key or "").rpartition("#")
    for p in store_files():
        if os.path.basename(p)[:-5] == slug:
            return next((t for t in (read_list(p) or {}).get("tasks") or [] if str(t.get("id")) == tid), None)
    return None


def waiting(x, tasks=None):
    """Held message x waits on its task's wait still: held behind it (hold_behind) and that wait is neither answered,
    settled nor over. tasks: a {key: task} cache for one pass."""
    if not x.get("after"):
        return False
    key = x.get("task")
    if tasks is None or key not in tasks:
        t = _task(key)
        if tasks is not None:
            tasks[key] = t
    else:
        t = tasks[key]
    return bool(t) and t.get("state") == "running" and pending(t) == x["after"]


def first(batch):
    """One agent's held messages in the order they go: answers first, the rest as they came."""
    return [x for x in batch if is_answer(x)] + [x for x in batch if not is_answer(x)]


# ---- answer --review-more / --final-check -----------------------------------------------------------------------

def decide(s, t, more, final, me):
    """`answer --review-more` / `--final-check on|off`: the decision recorded on the task before its answer settles the
    wait (in the same lock: a refusal records nothing). -> (words for the answer itself, the notice that goes right after
    it or None, what to read back: (rounds wanted or None, final check wanted or None))."""
    words, notice, rounds, fc = [], None, None, None
    if more:
        from .commands import add_round
        rounds, notice = add_round(s, t, me)
        words.append(f"one review round added, {rounds} in all")
    if final is not None:
        from . import review_records
        from .settings import set_task
        if not review_records.on(t):
            raise Fail(f"Final check doesn't apply to {s.name(t)} (its reviews aren't recorded by Herdr). Nothing was "
                       "answered.")
        fc = final == "on"
        set_task(t, "final_check", final)
        t.pop("review_out", None)
        s.dirty = True
        words.append("Final check is " + ("on" if fc else "off: once your rounds are used, ready takes your last commit "
                                          "without another check (say in --details that it wasn't reviewed again)"))
    said = f"(Herdr recorded it: {'; '.join(words)}.)" if words else ""
    return said, notice, (rounds, fc)


def read_back(opened, ref, want):
    """#1494's rule for answer's decision: read back from the list as saved (opened(): the task list, its lock held a
    moment), so one that didn't stick is said. A list busy just now says nothing: its save went through."""
    rounds, fc = want
    if rounds is None and fc is None:
        return
    from .commands import review_limits
    from .review_records import final_check
    from .store import Busy
    try:
        with opened() as s:
            t = s.find(ref)
            lost = (rounds is not None and review_limits(s, t)[1] != rounds,
                    fc is not None and final_check(s, t)[0] != fc)
            name, folder = s.name(t), s.loc["folder"]
    except Busy:
        return
    if lost[0]:
        raise Fail(f"{name}'s answer is on its way, but the task list of {folder} didn't keep its added round: run "
                   "review-more; if it says this again, it's a Shepherdr bug.")
    if lost[1]:
        raise Fail(f"{name}'s answer is on its way, but the task list of {folder} didn't keep Final check "
                   f"{'on' if fc else 'off'}: run edit --set final_check={'on' if fc else 'off'}.")
