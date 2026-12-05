"""An answer reaches the worker first (dmalis/shepherdr#580).

A task's wait for its Assistant (Herdr's used-up review wait, review_decide.wait; the worker's own typed ask; a reply
wait Herdr inferred from a quiet worker, such as "Out of review rounds") is decided by an answer (`shepherdr-task answer
--wait <id>`), often with a second command beside it: `review-more` adds the round the answer is about. That round's
notice went to the resting worker at once and started its turn, and the answer was then held until that turn ended: the
worker acted on half the decision. So:

- While the task has such a wait open and unanswered, review-more's notice, and an `edit --set` of its Final check or
  review rounds (`settings_note`), is held behind it (`hold_behind`, the entry's `after`). `answer` takes them into its
  own held entry, right after its words (`gather`): one message, one turn, wherever they were held. Once the wait is
  settled or closes without an answer they go on their own (`waiting`), to the task's worker now (`rehome`); a task the
  person stopped keeps them until they carry it on, as its answers. An inferred wait they wait behind becomes a typed
  ask by Herdr under its own id (`answerable`), so Herdr's next pass keeps it answerable.
- dmalis/shepherdr#591: only the answer a save committed goes. `answer` stages one entry per wait (`stage`, its
  `token` saved with the answer); a rerun takes an unsaved try's entry back, and its notices with it. The token is
  read from the list on disk, also from the wait before (`prev`) when a newer wait took the record before it went. The
  person's Stop holds the held list's lock from its interrupt to its save (delivery.cmd_stop): no held message starts a
  turn in between.
- An answer held for a worker goes before anything else held for it (`first`); nothing else goes while it can't
  (news.held_pass), and a message for that worker meanwhile is held behind it (`answer_held`, news.send_or_hold); a
  notice behind it joins its own entry (`hold_behind`).
- A settings notice is only ever held news: held_pass's guards (its turn, a question card, the person typing) apply.
- A worker's restart never takes what still waits on an open wait (news.take_kept): it comes with the answer.
- `answer --wait <id> --review-more` (or `--final-check on|off`) does both in one command (asks.cmd_answer, `decide`).

Nothing here reads a screen or types: it orders what Herdr already holds for an agent (AGENTS.md "Nothing that risks
a ban")."""

import os

from .base import Fail, now
from . import wait_record

ANSWER = "<shepherdr-answer"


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
    from .news import held_item, held_messages
    with held_messages() as held:
        if wid:
            answerable(t)
            held.setdefault(address, []).append(held_item(text, "news", task=s.key(t), after=wid))
            return wid
        # behind an answer still held for it: inside that answer's own entry, so it goes, or waits, with it
        x = next((x for x in held.get(address) or [] if is_answer(x)), None)
        if x is None:  # it went out just now: the caller sends this one after it, as nothing were in its way
            return None
        x["text"] += "\n\n" + text
        if x.get("gate"):
            # dmalis/shepherdr#591: kept as its own entry too (it waits out the person's Stop, as settings_note's), so an
            # answer whose save never came gives it back (prune), and a rerun of it carries it (stage)
            x.setdefault("notices", []).append(held_item(text, "news", task=s.key(t), stop=True))
    return "answer"


def answerable(t):
    """An inferred reply wait (Out of review rounds) something now waits behind becomes a typed ask by Herdr under its
    own id, as review_decide.wait's is: Herdr's next pass would replace it once review-more clears review_out, and the
    answer to its id would be refused."""
    w = wait_record.open_wait(t)
    if not w or w.get("typed") or wait_record.open_ask(t):
        return
    wait_record.new_ask(t, {"id": w["id"], "q": w.get("why") or "Out of review rounds", "at": now(), "by": "herdr",
                            "first": w.get("first"), "deadline": w.get("deadline")})
    w.update(typed=True, mark=f"ask:{w['id']}")


def _take(held, pick):
    """The entries `pick` chooses, taken out of the held list `held` (any address)."""
    out = []
    for addr, items in list(held.items()):
        mine = [x for x in items if pick(x)]
        if mine:
            out += mine
            items[:] = [x for x in items if x not in mine]
            if not items:
                held.pop(addr)
    return out


def gather(held, key, wait):
    """The notices held behind task `key`'s wait `wait`, from any of its agents' addresses (a worker restarted since),
    taken out of the held list `held`, oldest first (the entries, as they were): they go inside the answer's own entry,
    which keeps them (`notices`) to give back should its answer never take (`prune`)."""
    out = _take(held, lambda x: x.get("task") == key and x.get("after") == wait)
    return sorted(out, key=lambda x: x.get("at") or 0)


def stage(held, addr, key, wait, line, notice, token):
    """`answer`'s one held entry for task `key`'s wait `wait`, at `addr`, before its task list is saved: its words
    (`line`), what waited behind that wait (gather), and its own decision's notice. `gate` and `token`: it goes only once
    the list holds this very answer (unsaved). dmalis/shepherdr#591: an entry an earlier try staged for the same wait is
    taken back first (its save never came: the wait is still unanswered, or this command would have been refused), its
    gathered notices kept for this one, so a rerun, the same words or changed ones, holds one entry, the one it saves."""
    stale = _take(held, lambda x: x.get("task") == key and x.get("gate") == wait)
    notices = sorted([n for x in stale for n in x.get("notices") or []] + gather(held, key, wait),
                     key=lambda x: x.get("at") or 0)
    unit = "\n\n".join([line, *(n["text"] for n in notices), *([notice] if notice else [])])
    from . import news
    news.hold(addr, unit, "news", task=key)  # held_messages is reentrant: this same list
    for x in reversed(held.get(addr) or []):
        if x.get("text") == unit and not x.get("gate"):
            x.update(gate=wait, token=token, **({"notices": notices} if notices else {}))
            break


def stage_wake(held, addr, key, wait, line, token):
    """dmalis/shepherdr#1121: the wake of task `key`'s wait `wait` whose condition held (wait_until.wake), one held
    answer at `addr`, gated as `answer`'s is: it goes only once the task list holds the clearing with this token
    (unsaved), so a lost save never sends it and the next pass stages it again; an earlier try's entry for the same
    clearing is taken back first. An answer of the Assistant's still held for that wait stays as it is."""
    _take(held, lambda x: x.get("task") == key and x.get("gate") == wait and x.get("wake"))
    from . import news
    news.hold(addr, line, "news", task=key)
    for x in reversed(held.get(addr) or []):
        if x.get("text") == line and not x.get("gate"):
            x.update(gate=wait, token=token, wake=True)
            break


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
    if not x.get("after") and not x.get("stop"):
        return False
    t = _cached(x.get("task"), tasks)
    if not t:
        return True  # dmalis/shepherdr#591: its task can't be read, so neither can its Stop: it waits
    if t.get("state") != "running":
        return False
    # "stop": a review settings notice on its own waits out the person's Stop too, as an answer does (asks.held_back)
    return t.get("stopped_by") == "you" or bool(x.get("after")) and pending(t) == x["after"]


def answers_to(t, wid):
    """The answers task t's list holds to its wait `wid`: its wait's, its ask's outcome, and those of the wait and the
    ask before them (`prev`: replaced since the answer, dmalis/shepherdr#591)."""
    def rec(x):
        return x if isinstance(x, dict) else {}
    w, a = rec(t.get("wait")), rec(t.get("ask"))
    out = [r["answer"] for r in (w, rec(w.get("prev"))) if r.get("id") == wid and wait_record.answered(r)]
    # dmalis/shepherdr#1121: a condition that cleared on it (wait_until.wake): its wake's token
    out += [r["on"]["until"]["cleared"] for r in (w, rec(w.get("prev"))) if r.get("id") == wid
            and isinstance((rec(rec(r.get("on")).get("until"))).get("cleared"), dict)]
    for r in (a, rec(a.get("prev"))):
        if r.get("id") == wid and isinstance(r.get("outcome"), dict) and r["outcome"].get("how") in ("answered", "settled"):
            out.append(r["outcome"])
    return out


def saved(t, wid, token=None):
    """Whether task t's list holds the answer to its wait `wid`: the one held entry `token` carries (stage), so a
    try whose save failed never goes on a later save of other words or another decision (dmalis/shepherdr#591). An entry
    held before tokens (no token) takes any answer to it."""
    return any(not token or r.get("token") == token for r in answers_to(t, wid))


def unsaved(x, tasks=None):
    """Held answer x (its `gate`: the wait it answers) whose decision its task list doesn't hold yet: `answer` holds it
    before the save, so a crash after the save never loses it, and it goes only once that save is on disk. Read from
    the list on disk only (dmalis/shepherdr#591: a record in memory is no proof of a save, nor is a list that can't be
    read). -> "wait" (the save may still come, a rerun saves it, or the list couldn't be read), "drop" (that wait is
    over, or answered, without it: the answer never took), or None (saved, or not gated)."""
    wid = x.get("gate")
    if not wid:
        return None
    t = _cached(x.get("task"), tasks)
    if not t:
        return "wait"
    if saved(t, wid, x.get("token")):
        return None
    w, a = wait_record.open_wait(t), wait_record.open_ask(t)
    return "wait" if (w and w["id"] == wid and not wait_record.answered(w)) or (a and a["id"] == wid) else "drop"


def prune(items, tasks):
    """held_pass, first: one agent's held entries without the answers that never took (unsaved: "drop"), each one's
    gathered notices given back as they were (dmalis/shepherdr#591): they go on their own now, as when their wait
    closes unanswered."""
    out = []
    for x in items:
        if unsaved(x, tasks) == "drop":
            out += x.get("notices") or []
        else:
            out.append(x)
    return out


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
                from .ask_closed import sent_to
                sent_to(x.get("text"), to, via=addr)  # dmalis/shepherdr#653: its notices are for the new worker too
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
    from .settings import review_limits
    from .review_records import final_check
    return final_check(s, t)[0], review_limits(s, t)[1]


def settings_note(s, t, before):
    """After edit's --set pairs: tells the task's worker its Final check or review rounds changed (held behind its open
    wait, so its answer comes first). -> (words for edit's own line, "" when nothing changed; the worker's address for
    edit's held pass once the list is saved, or None)."""
    if before is None:
        return "", None
    from .settings import review_limits
    from .agent_state import workers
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
    if not said:
        return "", None
    note = f"Your Assistant changed {s.name(t)}'s review settings: " + "; ".join(said) + "."
    # its worker now, else its last one (a crash: the answer takes it from there), else the task itself
    live = workers(s, t)
    address = (live[-1]["address"] if live else ((t.get("agents") or [{}])[-1] or {}).get("address")) or f"task:{s.key(t)}"
    behind = hold_behind(s, t, address, note)
    if behind:
        return (f" Its worker is told once you answer its wait {behind}." if behind != "answer"
                else " Its worker is told right after your answer."), None
    # never typed at once: held as news, so held_pass's guards hold it (its turn, a question or permission card, the
    # person typing to it, their Stop: `waiting`), and kept for the task's next agent when none runs
    from .news import held_item, held_messages
    with held_messages() as held:
        held.setdefault(address, []).append(held_item(note, "news", task=s.key(t), stop=True))
    return (" Its worker is told once it rests." if live else " Its next agent is told."), address if live else None


# ---- answer --review-more / --final-check -----------------------------------------------------------------------

def decide(s, t, more, final, me, wait=None, why=None):
    """`answer --review-more` / `--final-check on|off`: the decision recorded on the task before its answer settles the
    wait (in the same lock: a refusal records nothing). -> (words for the answer itself, the notice that goes right after
    it or None, what to read back: (rounds wanted or None, final check wanted or None))."""
    words, notice, rounds, fc = [], None, None, None
    if more:
        from .review_ledger import add_round
        rounds, notice = add_round(s, t, me, wait, why)   # why: the answer, its recommendation at the cap
        words.append(f"one review round added, {rounds} in all")
    if final is not None:
        from . import review_records
        from .settings import set_task
        if not review_records.on(t):
            raise Fail(f"Final check doesn't apply to {s.name(t)} (its reviews aren't recorded by Herdr). Nothing was "
                       "answered.")
        from . import overrides   # dmalis/shepherdr#617: a task's Final check is the person's
        refused = (f"A task's Final check is the person's to change: {s.name(t)}'s stays as its settings say, and "
                   "nothing was answered. Answer with a round (as your settings allow) or a follow-up issue, or hand it "
                   "up to them.")
        auth = overrides.final_check_auth(s, t, final, me, refused)
        fc = final == "on"
        set_task(t, "final_check", final)
        said = " ".join(str(why or "").split())   # the person's own words, as they answered, whole (#598)
        overrides.keep(t, ["final_check"], {**auth, **({"words": said} if said else {})})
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
    from .settings import review_limits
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
