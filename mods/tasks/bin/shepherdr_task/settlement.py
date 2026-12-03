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

from . import authority, needs_rule, outbox
from .base import Fail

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
    """The facts may_settle reads about task t's wait: a hold When review isn't fully green keeps for the developer
    (#730: the ask's `person`) is that hold; any other reply wait is the Assistant's question (a worker's typed ask,
    an inferred wait, a landing decision request, a review decision), handed up or not (moving up never changes who
    may settle it)."""
    a = t.get("ask") if isinstance(t.get("ask"), dict) and t["ask"].get("id") == wait else {}
    if a.get("person"):
        return {"source": "hold", "hold": "review-not-green", "space": space}
    w = t.get("wait") if isinstance(t.get("wait"), dict) and t["wait"].get("id") == wait else {}
    up = w.get("up") if isinstance(w.get("up"), dict) and not w["up"].get("settled") else None
    return {"source": "wait", **({"up": "asked"} if up else {}), "space": space}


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


def answer(s, t, wait, how, words, labels, by_person=False, storage=None, path=None):
    """The answer to task t's wait through settle -> the conversation as the store keeps it. how: "answered" or
    "settled" (no answer needed). Fail with who may settle it when may_settle refuses; Fail with what won when it was
    settled already with another answer; Fail BEING_APPLIED while the settings' copy is behind the file (caught up
    for the next try). Nothing is written on a refusal."""
    no = authority.ready(path, storage)
    if no:
        raise Fail(no)
    ref, space = s.ref(t), space_of(t)
    mid = record_wait(ref, t, wait, space, storage)
    caller, sender = caller_of(labels, by_person)
    need = need_of(t, wait, space)
    said = {}

    def may_settle(conversation, _sender, copy):
        if copy is None:
            raise outbox.Refused(outbox.Refusal.NOT_ALLOWED, authority.BEING_APPLIED)
        # a hand-up's card is the developer's; the question itself, its own facts (the rule's settle sources)
        facts = need if conversation == mid else {"source": "hand-up", "space": space}
        said[conversation] = needs_rule.may_settle(facts, caller, authority_for(copy, s, t))
        return said[conversation]["may"]
    try:
        return outbox.settle(mid, outbox.How.NO_ANSWER_NEEDED if how == "settled" else outbox.How.ANSWERED,
                             words or "", by=sender, may_settle=may_settle, storage=storage)
    except outbox.Refused as e:
        refused = next((x for x in said.values() if not x["may"]), None)
        if refused is None and e.reason in (outbox.Refusal.NOT_ALLOWED, outbox.Refusal.WRONG_SENDER):
            # the contract refused the sender before may_settle was asked (staff, another space's Assistant): the
            # words still name who may settle it, from the copy as it stands (words only: settle decided)
            copy = authority.copy(storage)
            refused = needs_rule.may_settle(need, caller, authority_for(copy, s, t) if copy else {})
        if refused and not refused["may"]:
            raise Fail(f"{needs_rule.refusal_words(refused)} Nothing was answered.") from None
        raise Fail(str(e)) from None
    except outbox.NotSaved as e:
        raise Fail(f"Not answered: the message store didn't save it ({e}). Run the same command again.") from None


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
            if w.get("kind", wait_record.REPLY) != wait_record.REPLY:   # an ask has no kind: a reply wait
                continue   # a conflict, failing checks or a stop: no question to answer (shepherdr-task fix, resume)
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
