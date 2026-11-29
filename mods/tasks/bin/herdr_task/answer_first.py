"""An answer reaches the worker first (dmalis/shepherdr#580).

A task's wait for its Assistant (Herdr's used-up review wait, review_decide.wait; the worker's own typed ask; a reply
wait Herdr inferred from a quiet worker, such as "Out of review rounds") is decided by an answer (`herdr-task answer
--wait <id>`), often with a second command beside it: `review-more` adds the round the answer is about. That round's
notice went to the resting worker at once and started its turn, and the answer was then held until that turn ended: the
worker acted on half the decision. So:

- While the task has such a wait open and unanswered, review-more's notice, and an `edit --set` of its Final check or
  review rounds (`settings_note`), is held behind it (`hold_behind`, the entry's `after`). `answer` takes them into its
  own held entry, right after its words (`gather`): one message, one turn, wherever they were held. Once the wait is
  settled or closes without an answer they go on their own (`waiting`), to the task's worker now (`rehome`); a task the
  person stopped keeps them until they carry it on, as its answers.
- An answer held for a worker goes before anything else held for it (`first`); nothing else goes while it can't
  (news.held_pass), and a message for that worker meanwhile is held behind it (`answer_held`, news.send_or_hold).
- A worker's restart never takes what still waits on an open wait (news.take_kept): it comes with the answer.
- `answer --wait <id> --review-more` (or `--final-check on|off`) does both in one command (asks.cmd_answer, `decide`).

Nothing here reads a screen or types: it orders what Herdr already holds for an agent (AGENTS.md "Nothing that risks
a ban")."""

import os

from .base import Fail, now
from . import wait_record

ANSWER = "<herdr-answer"


def pending(t):
    """The id of task t's wait for its Assistant that no answer settled yet, else None: its open reply wait (typed or
    inferred), or the worker's typed ask while another wait hides it."""
    w = wait_record.open_wait(t)
    if w and w.get("kind") == "reply" and not wait_record.answered(w):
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
    """A notice for the task's worker at `address` (review-more's, a review setting changed), held behind the task's
    open wait (it goes with its answer, or once the wait is over) or behind an answer still held for it. -> the wait's
    id, "answer", or None: nothing is in its way, the caller sends it as before."""
    wid = pending(t)
    if not wid and not answer_held(address):
        return None
    from .news import held_messages
    with held_messages() as held:
        held.setdefault(address, []).append({"text": text, "how": "news", "at": now(), "task": s.key(t),
                                             **({"after": wid} if wid else {})})
    return wid or "answer"


def gather(held, key, wait):
    """The notices held behind task `key`'s wait `wait`, from any of its agents' addresses (a worker restarted since),
    taken out of the held list `held`, oldest first: they go inside the answer's own entry."""
    out = []
    for addr, items in list(held.items()):
        mine = [x for x in items if x.get("task") == key and x.get("after") == wait]
        if mine:
            out += mine
            items[:] = [x for x in items if x not in mine]
            if not items:
                held.pop(addr)
    return [x["text"] for x in sorted(out, key=lambda x: x.get("at") or 0)]


def _task(key):
    """Task `key` (slug#id) read from its list on disk, else None."""
    from .store import read_list, store_files
    slug, _, tid = str(key or "").rpartition("#")
    for p in store_files():
        if os.path.basename(p)[:-5] == slug:
            return next((t for t in (read_list(p) or {}).get("tasks") or [] if str(t.get("id")) == tid), None)
    return None


def _cached(key, tasks):
    if tasks is None:
        return _task(key)
    if key not in tasks:
        tasks[key] = _task(key)
    return tasks[key]


def waiting(x, tasks=None):
    """Held message x waits still: held behind its task's wait (hold_behind) and that wait is neither answered, settled
    nor over, or the person stopped the task (it goes once they carry it on, as its answers). tasks: a {key: task}
    cache for one pass."""
    if not x.get("after"):
        return False
    t = _cached(x.get("task"), tasks)
    if not t or t.get("state") != "running":
        return False
    return t.get("stopped_by") == "you" or pending(t) == x["after"]


def waits_on(x, t):
    """Held message x waits on task t's wait, still open: news.take_kept leaves it for that wait's answer."""
    return bool(t and x.get("after")) and pending(t) == x["after"]


def rehome(held, tasks):
    """held_pass, first: a notice held behind a wait (`after`) for an agent the task has since replaced moves to its
    worker now, so it goes there once the wait is over."""
    for addr, items in list(held.items()):
        for x in [x for x in items if x.get("after")]:
            t = _cached(x.get("task"), tasks)
            to = (((t or {}).get("agents") or [{}])[-1] or {}).get("address")
            if to and to != addr:
                items.remove(x)
                held.setdefault(to, []).append(x)
        if not items:
            held.pop(addr, None)


def first(batch):
    """One agent's held messages in the order they go: answers first, the rest as they came."""
    return [x for x in batch if is_answer(x)] + [x for x in batch if not is_answer(x)]


# ---- edit --set final_check / review.rounds --------------------------------------------------------------------

REVIEW_SETS = ("final_check", "review_rounds")


def review_settings(s, t, sets):
    """Before edit's --set pairs: (Final check, review rounds) when they touch either on a running task, else None."""
    from .settings import SET_KEYS
    if t.get("state") != "running" or not any(SET_KEYS.get(str(p).split("=", 1)[0].strip().lower()) in REVIEW_SETS
                                              for p in sets or []):
        return None
    from .commands import review_limits
    from .review_records import final_check
    return final_check(s, t)[0], review_limits(s, t)[1]


def settings_note(s, t, before):
    """After edit's --set pairs: tells the task's worker its Final check or review rounds changed (held behind its open
    wait, so its answer comes first). -> words for edit's own line, "" when nothing changed or none runs."""
    if before is None:
        return ""
    from .commands import review_limits, workers
    from .review_records import final_check
    fc, rounds = final_check(s, t)[0], review_limits(s, t)[1]
    said = []
    if fc != before[0]:
        said.append("Final check is now " + ("on: once your review rounds are used, `reviewed` has your last fix reviewed "
                                             "once more" if fc else "off: once your review rounds are used, ready takes your "
                                             "last commit without another check (say in --details that it wasn't reviewed "
                                             "again)"))
    if rounds != before[1]:
        said.append(f"it may now use {rounds} review rounds (was {before[1]})")
    live = workers(s, t)
    if not said or not live:
        return ""
    note = f"Your Assistant changed {s.name(t)}'s review settings: " + "; ".join(said) + "."
    address = live[-1]["address"]
    behind = hold_behind(s, t, address, note)
    if behind:
        return (f" Its worker is told once you answer its wait {behind}." if behind != "answer"
                else " Its worker is told right after your answer.")
    from .news import NO_AGENT, hold, send_or_hold
    r = send_or_hold(address, note)
    if r == NO_AGENT:
        hold(address, note, "send", task=s.key(t))
    return f" Its worker {'is told' if r else 'could not be told'}."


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
