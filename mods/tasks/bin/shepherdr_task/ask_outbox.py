"""A worker's typed ask in layer 7's outbox (docs/specs/layers/7-alerts-then-the-outbox.md, "Part 2: the outbox"): the
one real flow that records its messages there, behind the `outbox` switch. ask_wait.py keeps the ask's old path (its
.asks-told.json) and asks this module for the outbox's side:

- record(ask_id): the ask as a `question` from its worker to its space's Assistant, under its natural key.
- before_send(batch), never_held(batch): the news pass's side: no ask's line is typed before its row is committed, and
  none goes to the six-hour held queue (it stays in the news outbox, sent again until it reaches an Assistant).
- typed(ask_id), starting(ask_id, to, space), unreachable(batch): its Assistant's mark moved (switch on).
- told_at(ref, ask_id), held(ref, ask_id), starting_asks(): what the marks say, read whatever the switch says.
- held_words(look): a held ask said with its cause and since when, for wait-for.
- went(batch): the news pass's side again (layer 9b, 7b's follow-up): lines whose question went in already (typed or
  taken, or its receipt kept in the old file): a pass that died after the receipt and before its news outbox's save
  never types them again.
- conversation(ref, ask_id), arrived(ref, since): the store's own reads for wait-for (messages_of)."""

import re
import time

from . import durable, outbox
from .protocol_gen import AnswerOutcome, HeldCause, Kind, Mark


def _ask_task(ask_id):
    """(its task's key, the task, the ask record) of the ask with this id, from the task store, else None. An answered
    ask a newer one replaced keeps its record on the newer one's `prev`."""
    from . import task_store
    for t in task_store.tasks(archived=True):
        a = t.get("ask")
        if not isinstance(a, dict):
            continue
        if a.get("id") == ask_id:
            return t["ref"], t, a
        if isinstance(a.get("prev"), dict) and a["prev"].get("id") == ask_id:
            return t["ref"], t, a["prev"]
    return None


def message_id(ref, ask_id):
    """The ask's question in the outbox: its natural key (communication.md, "The record")."""
    return f"question:{ref}:{ask_id}"


def live_id(ref, ask_id):
    """The ask's question as it stands now: its natural key, or the question a move carried it to (layer 10d,
    reconcile.py), so wait-for, its receipts and its answer's mark never read a carried question as gone. A store that
    can't be read: the natural key."""
    mid = message_id(ref, ask_id)
    try:
        return outbox.latest(mid)
    except Exception:  # noqa: BLE001
        return mid


def _slug(label, taken):
    s = re.sub(r"[^a-z0-9]+", "-", str(label).lower()).strip("-")[:36] or "choice"
    out, n = s, 2
    while out in taken:
        out, n = f"{s}-{n}", n + 1
    taken.add(out)
    return out


def record(ask_id):
    """The ask recorded as a `question` from its worker to its space's Assistant, under its natural key, before its line
    is typed -> its record, or None (switched off, or no task has it). The same ask recorded again is the same message:
    ask records it after its save, and the news pass again before it tells it, so a crash between the task's save and
    the row's commit is recorded once, by the next pass."""
    if not outbox.on():
        return None
    got = _ask_task(ask_id)
    if not got:
        return None
    ref, t, a = got
    from .launch import default_space
    from .settings import bare
    return outbox.deliver(**question_of(ref, a, bare(t.get("space")) if t.get("space") else default_space()))


def question_of(ref, a, space):
    """The ask a (a typed ask, or a wait made answerable: its id, q, choices and at) as its question message, deliver's
    arguments: one shape for record() and settlement's migration (settlement.record_wait), so both record the same
    bytes under its natural key."""
    q = " ".join(str(a.get("q") or "").split()) or "(no words)"
    payload = {"need": "decision", "title": q[:300]}
    choices = [str(c) for c in a.get("choices") or [] if str(c).strip()]
    if 2 <= len(choices) <= 8:
        taken = set()
        payload["options"] = [{"id": _slug(c, taken), "label": c[:40], "changes": "not said by the asker"} for c in choices]
    # #833 (Feedback 60): its context under the question; a body is never limited (protocol's `invalid`)
    body = f"{q}\n\n{a['context']}" if a.get("context") else q
    return {"id": message_id(ref, a["id"]), "kind": Kind.QUESTION.value, "to": [f"assistant:{space}"], "body": body,
            "re": f"task:{ref}", "sender": f"worker:{ref}", "payload": payload, "made": outbox.iso(int(a.get("at") or 0))}


def before_send(batch):
    """The news pass is about to type batch: each typed ask's line in it recorded first (switch on). -> the lines whose
    row couldn't be committed: they aren't typed this pass, and stay in the news outbox for the next."""
    if not outbox.on():
        return []
    from .news import ask_of
    out = []
    for x in batch:
        i = ask_of(x)
        if not i:
            continue
        try:
            record(i)
        except outbox.Refused:
            pass   # recorded already with other words (the ask was edited): its first row stands, the line goes
        except durable.NotSaved:
            out.append(x)
    return out


def never_held(batch):
    """batch's typed ask lines, switch on: never into the held queue, which drops a line when its Assistant's terminal
    ends or after six hours; the news outbox keeps them while the ask is open, sent to whichever Assistant is there."""
    if not outbox.on():
        return []
    from .news import ask_of
    return [x for x in batch if ask_of(x)]


def _mark(ask_id, state, cause=None, evidence=None):
    """The ask's question recorded (record) and its Assistant's mark moved -> whether the outbox holds it now (False:
    not switched on, no task has it, or the write didn't commit). A move the outbox refuses (it went further already)
    changes nothing; a write that didn't commit is said. typed: one try kept (outbox.typed)."""
    try:
        rec = record(ask_id)
        if rec is None:
            return False
        if state == Mark.TYPED:
            outbox.typed(rec["id"], rec["envelope"]["to"][0])
        else:
            outbox.mark(rec["id"], rec["envelope"]["to"][0], state, cause=cause, evidence=evidence)
        return True
    except outbox.Refused:
        return True
    except durable.NotSaved as e:
        from .ask_wait import say
        say(f"Your question {ask_id}: its delivery wasn't recorded in the message store ({e}); kept in the old file.")
        return False


def typed(ask_id):
    """Its line went into its Assistant's terminal -> whether the outbox recorded it."""
    return _mark(ask_id, Mark.TYPED)


def cited(ref, ask_id):
    """Its Assistant answered it by the ask's id (`shepherdr-task answer --wait <id>`): evidence 3, cited, that the
    question reached it, judged by Delivery (outbox.confirm). Switch off, or not recorded: nothing."""
    _confirm(live_id(ref, ask_id), None)


def _confirm(mid, to):
    """mid's mark for `to` (None: its one recipient) checked against evidence 3, cited; never stops the command. Behind
    layer 9's switch too (safe-delivery), not only the store's."""
    from .send_gate import on as safe_delivery
    if not outbox.on() or not safe_delivery():
        return
    try:
        rec = outbox.state(mid)
        if rec and rec["marks"]:
            outbox.confirm(mid, to or next(iter(rec["marks"])), {"log": None, "rested": False, "cited": True})
    except (outbox.Refused, durable.NotSaved):
        pass


# ---- the answer's mark (layer 9d, U2's delivery mark: #861) ----------------------------------------------------------
ANSWER_OPEN = re.compile(r'<shepherdr-answer task="([^"]+)" wait="([0-9a-f]{16})"')


def answer_id(ref, ask_id):
    """The answer to the ask's question: settle's closing message (outbox's natural key)."""
    return f"answer:{live_id(ref, ask_id)}"


def answers_typed(text, to=None):
    """The held queue typed text into a worker's terminal: each <shepherdr-answer> in it that the store holds as the
    answer to its ask (settle wrote it) gets one try on its worker's mark (typed), tied to the ask's id. A store that
    can't record it, or no such answer: nothing, and the send stands. Behind safe-delivery too."""
    from .send_gate import on as safe_delivery
    if not outbox.on() or not safe_delivery():
        return
    for ref, ask_id in dict.fromkeys(ANSWER_OPEN.findall(str(text or ""))):
        try:
            if outbox.state(answer_id(ref, ask_id)):
                # (task "Delivered once the agent acts": into terminal `to`, known in its log by its wait id, so
                # receipts.py confirms it once the worker took it, whether or not its wait-for returns it)
                outbox.typed(answer_id(ref, ask_id), f"worker:{ref}", **({"to": to} if to else {}),
                             logged_as=f'wait="{ask_id}"')
        except (outbox.Refused, durable.NotSaved):
            pass


def answer_reached(ref, ask_id):
    """Its worker's wait-for returned the answer: evidence 3, cited (it used the ask's id and got the answer)."""
    _confirm(answer_id(ref, ask_id), f"worker:{ref}")


def answer_typed_at(ref, ask_id):
    """When the answer first went into its worker's terminal by its mark (typed, or taken after a try), else None."""
    try:
        rec = outbox.state(answer_id(ref, ask_id))
    except Exception:  # noqa: BLE001 - a read never stops wait-for
        return None
    m = (rec or {}).get("marks", {}).get(f"worker:{ref}")
    tries = ((m or {}).get("evidence") or {}).get("tries") or []
    return tries[0].get("at") if tries else None


def starting(ask_id, to=None, space=None):
    """Its Assistant was started again with it as its first message: held until it takes it up (ask_wait.confirm)."""
    return _mark(ask_id, Mark.HELD, cause=HeldCause.STARTING, evidence={"to": to} if to else {"space": space})


def unreachable(batch):
    """The news pass found no live Assistant in these lines' space: each typed ask among them is held, cause no-agent,
    "no live Assistant reachable", visible to its worker's wait-for with since when."""
    from .news import ask_of
    for x in batch:
        i = ask_of(x)
        if i:
            _mark(i, Mark.HELD, cause=HeldCause.NO_AGENT)


def went(batch):
    """batch's typed ask lines that went in already: their question was told after this very line was queued (read
    whatever the switch says), so a pass that died before saving the news outbox never types it again. A line queued
    after it was told (the ask is the task's wait again, after a conflict) is a new telling, and goes."""
    from .ask_wait import find, retold_at, told_at
    from .news import ask_of
    out = []
    for x in batch:
        i = ask_of(x)
        got = find(i) if i else None
        # #965: a retry is told by its own record (its first telling is older than the retry's line)
        at = (retold_at(i) if x.get("retry") else told_at(i, got[3])) if i and (x.get("retry") or got and got[3]) else None
        if at and at >= (x.get("at") or 0):
            out.append(x)
    return out


def conversation(ref, ask_id):
    """The ask's question as the store keeps it (messages_of's shape), else None (an unreadable store too: wait-for
    reads it beside today's record, never instead of it)."""
    try:
        got = outbox.messages_of(only=[live_id(ref, ask_id)])["conversations"]
    except Exception:  # noqa: BLE001
        return None
    return got[0] if got else None


def stored(ref, ask_id):
    """The ask as the store closed it, in wait-for's words: {"state": answered | settled | closed, "answer"?,
    "answered_at"?}, else None (open there, or not kept)."""
    c = conversation(ref, ask_id)
    if not c or not c.get("closed"):
        return None
    a = c["closed"].get("answer") or {}   # the winning answer, a hand-up card's too
    how = c["closed"]["how"]
    said = how == AnswerOutcome.ANSWERED
    words = " · ".join(x for x in (a.get("label") or a.get("pick"), a.get("words")) if x) or None
    return {"state": "answered" if said else "settled" if how == AnswerOutcome.NO_ANSWER_NEEDED else "closed", **({"answer": words, "answered_at": c["closed"]["at"]} if said else {})}


def arrived(ref, since):
    """What the store recorded to ref's worker since then (ms), oldest first: each message with its sender and text
    (#833: a wait that returned on a message said neither)."""
    me = f"worker:{ref}"
    try:
        convs = outbox.messages_of(f"task:{ref}", since=since, limit=1000)["conversations"]
    except Exception:  # noqa: BLE001 - never stops the wait
        return []
    # each with its mark's state for the worker (#833: a row still held for it never reads as arrived)
    return sorted(({**m, "state": m["marks"][me].get("state")} for c in convs for m in c["messages"]
                   if me in m["marks"] and m["at"] >= since), key=lambda m: m["at"])


def _mark_of(ref, ask_id):
    rec = outbox.state(live_id(ref, ask_id))
    return next(iter(rec["marks"].values()), None) if rec and rec["marks"] else None


def told_at(ref, ask_id):
    """When its line reached its Assistant by the outbox's mark (typed or taken), else None."""
    m = _mark_of(ref, ask_id)
    return m["since"] if m and m["state"] in (Mark.TYPED.value, Mark.TAKEN.value) else None


def held(ref, ask_id):
    """(its held cause, since when) when the outbox holds it, else None."""
    m = _mark_of(ref, ask_id)
    return (m["cause"], m["since"]) if m and m["state"] == Mark.HELD.value and m.get("cause") else None


def starting_asks():
    """{ask id: {"to" | "space"}} of the questions held while their Assistant starts with them."""
    out = {}
    for mid, _to, m in outbox.held(HeldCause.STARTING, Kind.QUESTION):
        ev = m.get("evidence") or {}
        out[mid.rsplit(":", 1)[1]] = {**({"to": ev["to"]} if ev.get("to") else {}),
                                      **({"space": ev["space"]} if ev.get("space") else {})}
    return out


def held_words(got):
    """A queued ask the outbox holds (ask_wait.look's `held`), said with its cause and since when; None when it isn't."""
    cause, since = got.get("held"), got.get("held_since")
    if not cause:
        return None
    at = time.strftime("%H:%M", time.localtime(since / 1000)) if since else "a while"
    why = ("no live Assistant reachable in its space" if cause == HeldCause.NO_AGENT.value
           else "its Assistant is starting with it" if cause == HeldCause.STARTING.value else f"held ({cause})")
    return f"queued: {why}, since {at}; it goes once it can"
