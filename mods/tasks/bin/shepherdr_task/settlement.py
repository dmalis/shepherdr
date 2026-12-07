"""Settlement's cutover (core rebuild layer 10, part 10c; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10c"): every answer to a task's wait goes through the conversation store's settle, which asks Needs' may_settle
inside its own transaction, on the authority keys' copy committed there (authority.py), behind the switch
`settlement` (off).

- answer(s, t, wait, how, words, by_person, labels): the one path from an answer to settle. `shepherdr-task answer`
  (the page's cards, voice, the landing card's --land, --follow-up, --review-more, --final-check) calls it first,
  under its task list's lock, before today's wait record is written: a refusal stops the answer there, nothing
  written. Settled already: the same answer again is the first result (#731); another is refused with what won.
- record_wait(ref, t, wait): an open wait as its question in the store, under its natural key (ask_outbox's shape,
  the same bytes): the migration of one open wait.
- migrate(): every open wait of every task recorded so (the cutover's migration), each once; run again, nothing new.
- need_of(t, wait, space), caller_of(labels, by_person): the facts may_settle reads.

Today's wait record stays written after the settle (asks.cmd_answer): it carries the answer to its worker until 10d
moves the sends. Switch off, nothing here runs and every answer path is as before."""

import time

from . import authority, needs_rule, outbox
from .base import Fail

# dmalis/shepherdr#1174: an answer that finds the settings' copy behind the file waits a moment for it, rather than
# failing: ready() catches the copy up, so it is looked at again a few times (CATCH_UP_TRIES, CATCH_UP_S apart) before
# BEING_APPLIED is said. Turned down: queueing the answer, a second path beside kept_writes for the same answer.
CATCH_UP_TRIES = 4
CATCH_UP_S = 0.5


def _ready(path=None, storage=None):
    """None once a settle may read the settings' copy, after up to CATCH_UP_TRIES looks; else BEING_APPLIED."""
    no = None
    for i in range(CATCH_UP_TRIES):
        no = authority.ready(path, storage)
        if not no:
            return None
        if i + 1 < CATCH_UP_TRIES:
            time.sleep(CATCH_UP_S)
    return no

SWITCH = authority.SWITCH
STAFF = ("worker", "reviewer", "helper")


def on(path=None):
    return authority.on(path)


def space_of(t):
    """The task's space id, as its question is addressed (ask_outbox.record); None when it has none."""
    from .settings import bare
    return bare(t.get("space")) if t.get("space") else None


def caller_of(labels, by_person=False):
    """The caller check's answer, as may_settle reads it -> ({"position", "space"?}, its address as a sender). The
    developer by their own shell or card (vision_hold.by_person); an Assistant by its terminal's labels, its space
    from them, never from the task it answers; a task's own agents are staff; anything else can't be told apart and
    is refused as staff."""
    from .caller import role_of
    if by_person:
        return {"position": "developer"}, "developer"
    who = role_of(labels or {})
    if who.startswith("assistant:"):
        return {"position": "assistant", "space": who.split(":", 1)[1]}, who
    return {"position": "staff"}, who if ":" in who else "unplaced"


def need_of(t, wait, space):
    """The facts may_settle reads about task t's wait -> one or two needs, each of which must let the caller: a review
    decision Herdr asked (the ask's `review`: a round, a follow-up, Final check) is a decision, so Who decides reads it
    as it stands now; a hold When review isn't fully green or Who decides kept for the developer when it was asked
    (#730: the ask's `person`) is that hold too, read as its switch stands now; any other reply wait (a worker's typed
    ask, an inferred wait, a landing decision request) is the Assistant's question, handed up or not (moving up never
    changes who may settle it)."""
    a = t.get("ask") if isinstance(t.get("ask"), dict) and t["ask"].get("id") == wait else {}
    w = t.get("wait") if isinstance(t.get("wait"), dict) and t["wait"].get("id") == wait else {}
    up = {"up": "asked"} if isinstance(w.get("up"), dict) and not w["up"].get("settled") else {}
    # a landing decision request carries `review` too (landing.ask_fields), with its head as `landing`: no decision
    decision = bool(a.get("review")) and not a.get("landing")
    out = [{"source": "wait", **({"decision": True} if decision else {}), **up, "space": space}]
    if a.get("person"):
        out.append({"source": "hold", "hold": "review-not-green", "space": space})
    return out


def clear_refused(need, agent):
    """Layer 11b: may an agent (else the developer) clear a held command's need (Needs rows' source prompt, row 1)?
    -> may_settle's refusal words, else None."""
    from .protocol_gen import Position
    return needs_rule.refusal_words(needs_rule.may_settle(need, {"position": Position.STAFF if agent else Position.DEVELOPER}, {}))


def _judged(needs, caller, authority_now):
    """may_settle for each need -> the first refusal, else the last answer (they all let the caller)."""
    answers = [needs_rule.may_settle(n, caller, authority_now) for n in needs]
    return next((x for x in answers if not x["may"]), answers[-1])


def authority_for(copy, s, t):
    """The authority keys for task t now, resolved from the store's copy as settings.settings_for resolves the file
    (Everywhere, this machine, the repo or its space), then the task's own value where it has one."""
    from .settings import settings_for
    tasks = settings_for(s, t.get("space"), d=copy["settings"]).get("tasks") or {}
    own = t.get("set") if isinstance(t.get("set"), dict) else {}
    return {f"tasks.{f}": own.get(f, tasks.get(f)) for f in authority.FIELDS}


def record_wait(ref, t, wait, space, storage=None):
    """Task t's open wait `wait` as its question in the store (the migration of one open wait) -> its id. Recorded
    already (by the ask itself, or an earlier answer): the same message, nothing new."""
    from .ask_outbox import message_id, question_of
    mid = message_id(ref, wait)
    if outbox.state(mid, storage) is not None:
        return mid
    a = t.get("ask") if isinstance(t.get("ask"), dict) and t["ask"].get("id") == wait else None
    if a is None:
        w = t.get("wait") or {}
        a = {"id": wait, "q": w.get("why") or "Waits for a reply", "at": w.get("first") or 0}
    try:
        outbox.deliver(**question_of(ref, a, space or "none"), storage=storage)
    except outbox.Refused as e:
        if e.reason != outbox.Refusal.SAME_ID_OTHER_PRINT:   # recorded with its first words: that record stands
            raise
    return mid


def check(s, t, wait, labels, by_person=False, storage=None, path=None):
    """Before an answer does anything (its decision checked and kept, its words staged), whether the caller may settle
    t's wait as the store's copy stands now: Fail with who may, or BEING_APPLIED, and nothing is written. answer()
    decides again inside settle's transaction: this only keeps a refused answer from starting its side effects."""
    no = _ready(path, storage)
    if no:
        raise Fail(no)
    copy = authority.copy(storage)
    caller, _sender = caller_of(labels, by_person)
    got = _judged(need_of(t, wait, space_of(t)), caller, authority_for(copy, s, t) if copy else {})
    if not got["may"]:
        raise Fail(f"{needs_rule.refusal_words(got)} Nothing was answered.")


def answer(s, t, wait, how, words, labels, by_person=False, storage=None, path=None):
    """The answer to task t's wait through settle -> the conversation as the store keeps it. how: "answered" or
    "settled" (no answer needed). Fail with who may settle it when may_settle refuses; Fail with what won when it was
    settled already with another answer; Fail BEING_APPLIED while the settings' copy is behind the file, checked inside
    settle's transaction too (a save whose copy didn't commit), and caught up for the next try. Nothing is written on
    a refusal. The same answer again is the first result, so a retry after a failed save of the task's own record
    finishes it."""
    path = path or authority.default_path()
    no = _ready(path, storage)
    if no:
        raise Fail(no)
    ref, space = s.ref(t), space_of(t)
    record_wait(ref, t, wait, space, storage)
    from . import reconcile   # 10d: a question its task brought from another space is carried first, by its key
    mid = reconcile.current(ref, t, wait, storage)
    caller, sender = caller_of(labels, by_person)
    needs = need_of(t, wait, space)
    said = {}

    def may_settle(conversation, _sender, copy):
        # a hand-up's card is the developer's; the question itself, its own facts (the rule's settle sources)
        facts = needs if conversation == mid else [{"source": "hand-up", "space": space}]
        said[conversation] = _judged(facts, caller, authority_for(copy, s, t))
        return said[conversation]["may"]
    def settle():
        return outbox.settle(mid, outbox.How.NO_ANSWER_NEEDED if how == "settled" else outbox.How.ANSWERED,
                             words or "", by=sender, may_settle=may_settle, storage=storage,
                             ready=lambda copy: None if authority.current(copy, path) else authority.BEING_APPLIED)
    try:
        try:
            return settle()
        except outbox.NotReady:
            # dmalis/shepherdr#1174: a save landed between the look above and settle's transaction: caught up, once more
            if _ready(path, storage):
                raise
            return settle()
    except outbox.NotReady:
        authority.catch_up(path, storage)
        raise Fail(authority.BEING_APPLIED) from None
    except outbox.Refused as e:
        refused = next((x for x in said.values() if not x["may"]), None)
        if refused is None and e.reason in (outbox.Refusal.NOT_ALLOWED, outbox.Refusal.WRONG_SENDER):
            # the contract refused the sender before may_settle was asked (staff, another space's Assistant): the
            # words still name who may settle it, from the copy as it stands (words only: settle decided)
            copy = authority.copy(storage)
            refused = _judged(needs, caller, authority_for(copy, s, t) if copy else {})
        if refused and not refused["may"]:
            raise Fail(f"{needs_rule.refusal_words(refused)} Nothing was answered.") from None
        raise Fail(str(e)) from None
    except outbox.NotSaved as e:
        raise Fail(f"Not answered: the message store didn't save it ({e}). Run the same command again.") from None


# ---- the hand-up card recorded with the sends (layer 10d part 4) ---------------------------------------------------
CHANGES = "Sends this choice as your answer"   # what a card's choice changes (the contract's option.changes)


def hand_up_id(lead):
    return f"hand-up:{lead}"


def _hand_ups(lead, storage=None):
    """The records of the question led by `lead`, oldest first: hand-up:<lead>, then .2, .3 for each asked again in
    other words."""
    out, n, mid = [], 1, hand_up_id(lead)
    while (rec := outbox.state(mid, storage)) is not None:
        out.append(rec)
        n += 1
        mid = f"{hand_up_id(lead)}.{n}"
    return out


def _covers(had, covers, storage=None):
    """The questions a hand-up covers (10d part 5): its tasks' open waits as their questions, recorded first if they
    weren't, each as it stands now (a carried one by its newest id), then any its newest record covered that is still
    open (a task handed up before, by an earlier call). Left out: one already closed (the contract refuses covering it:
    settled once, never handed up again) and one asked in parts (one pick can't answer each part)."""
    out = []
    for ref, t, wait in covers or ():
        out.append(outbox.latest(record_wait(ref, t, wait, space_of(t), storage), storage))
    out += list(((had or {}).get("envelope", {}).get("payload") or {}).get("covers") or [])
    got = {c["id"]: c for c in outbox.messages_of(None, only=list(dict.fromkeys(out)), storage=storage)["conversations"]}
    return [q for q in dict.fromkeys(out) if q in got and got[q]["state"] in outbox.contract().live
            and "parts" not in (got[q].get("payload") or {})]


def record_hand_up(lead, title, body, choices, labels, covers=(), storage=None):
    """A hand-up's card as one `hand-up` record (`alert --task`), from the caller check's sender to the developer ->
    its record, or None (switched off). Its options are the card's own choices, cleaned as the card shows them
    (hand_up.choices_of), one or more (a one-choice card still takes words: the contract's hand-up options take one),
    none recommended (today's carry none); with none it is answered in words. covers: [(ref, task, wait)], the tasks'
    waits it holds now, each as its question (_covers). Asked again in the same words and covers: the same record; in
    others: a new one under the next id that supersedes it. Closed: its Assistant's or the card's take-back gives its
    questions back (take_back_hand_up); the developer's answer on each task's wait settles its question, and the last
    one settled takes the hand-up back in the same write (outbox.settle). Refused (another sender than an Assistant):
    outbox.Refused."""
    if not on():
        return None
    from .hand_up import choices_of
    from .protocol_gen import Need
    _caller, sender = caller_of(labels)
    picks = choices_of(choices)
    had = _hand_ups(lead, storage)
    last = had[-1] if had else None
    covered = _covers(last, covers, storage)
    payload = {"title": " ".join(str(title).split())[:300], "need": Need.DECISION.value,
               **({"options": [{"id": f"choice-{i}", "label": c, "changes": CHANGES} for i, c in enumerate(picks, 1)]}
                  if picks else {}),
               **({"covers": covered} if covered else {})}
    if last and last["envelope"].get("payload") == payload and (last["envelope"].get("body") or "") == (body or "") \
            and last["envelope"]["from"] == sender:
        return last
    mid = f"{hand_up_id(lead)}.{len(had) + 1}" if had else hand_up_id(lead)
    return outbox.deliver(mid, "hand-up", ["developer"], body or "", sender=sender, payload=payload,
                          supersedes=last["id"] if last else None, storage=storage)


def hand_up_refusal(lead, labels, storage=None):
    """Before a hand-up asked again changes its card: words when its newest record is another sender's (another
    space's Assistant: only the one that handed it up asks it again), else None (may, switched off, none recorded).
    The review's first blocker: refused before the task list is written, so its card keeps its words."""
    if not on():
        return None
    had = _hand_ups(lead, storage)
    _caller, sender = caller_of(labels)
    if had and had[-1]["envelope"]["from"] != sender:
        return (f"Not handed up: {had[-1]['envelope']['from']} handed this question up, and only it asks it again or "
                "takes it back. Nothing was changed.")
    return None


def take_back_hand_up(lead, labels, by_person=False, storage=None):
    """`alert --settled`: the newest record of the question led by `lead` closed through the store -> the
    conversation, or None (switched off, or none recorded). The Assistant's own take-back is its withdrawal through
    settle (the contract: only that conversation's Assistant); the developer's card (the service, no terminal) a
    take-back on its sender's behalf (outbox.take_back). Closed already: as it is. Called before the task list's
    take-back (needs.hand_up_settle), so a refusal (outbox.Refused) or a write that didn't save leaves the card up.
    Either way its questions are given back, open for the Assistant to answer (10d part 5: outbox.take_back)."""
    if not on():
        return None
    had = _hand_ups(lead, storage)
    if not had:
        return None
    from .protocol_gen import Position
    _caller, sender = caller_of(labels, by_person)
    mid = had[-1]["id"]
    if sender == Position.DEVELOPER:
        return outbox.take_back(mid, "Answered on its card", storage=storage)
    return outbox.take_back(mid, "Taken back", by=sender, storage=storage)   # closed already: as it is


def migrate(storage=None, tasks=None):
    """Every open wait of every task recorded as its question (the cutover's migration) -> {"recorded": [ids],
    "had": [ids]}. Each once: run again, nothing new. tasks: [(ref, task)] to read instead of every task list."""
    from .ask_outbox import message_id
    from . import task_store, wait_record
    if tasks is None:
        tasks = [(t["ref"], t) for t in task_store.tasks()]
    out = {"recorded": [], "had": []}
    for ref, t in tasks:
        for w in [x for x in (wait_record.open_wait(t), wait_record.open_ask(t)) if x]:
            if w.get("kind", wait_record.REPLY) != wait_record.REPLY or wait_record.answered(w) or w.get("outcome"):
                continue   # an ask has no kind (a reply wait); answered already, its worker yet to move on: no question   # a conflict, failing checks or a stop: no question to answer (shepherdr-task fix, resume)
            mid = message_id(ref, w["id"])
            if mid in out["recorded"] + out["had"]:
                continue
            had = outbox.state(mid, storage) is not None
            record_wait(ref, t, w["id"], space_of(t), storage)
            out["had" if had else "recorded"].append(mid)
    return out


def cmd_migrate(_args):
    """`shepherdr-task _settlement-migrate`: migrate(), its counts as JSON. Run when settlement is switched on (an
    answer records its own wait first either way, so a wait missed here is recorded when it is answered)."""
    import json
    got = migrate()
    print(json.dumps({"recorded": len(got["recorded"]), "had": len(got["had"])}))
    return 0
