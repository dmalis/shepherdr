"""A worker's typed ask, from queued to answered (task "Messages held while a dialog is open").

`shepherdr-task ask` keeps the question on its task; the news pass tells its Assistant once the Assistant can take it
(idle, no dialog of its own open, no one writing to it: news.typing), under the ask's id, and records here when that
line reached it: typed in by the news pass or the held queue's pass, or, when its Assistant was started again with it
as its first message, once that Assistant took it up (confirm). A worker that asked a busy Assistant read "asked" and
resent by hand when nothing came back; `shepherdr-task wait-for <its ask's id>` now says it is queued, then delivered,
and returns with the answer (or how it closed). Reads the task lists and its own record; confirm reads an Assistant's
hc get, never presses anything."""

import contextlib
import json
import os
import re
import sys
import time

from . import durable

KEEP_MS = 7 * 24 * 3600000  # a record this old is dropped
ASK_ID = re.compile(r"[0-9a-f]{16}")   # asks.cmd_ask: secrets.token_hex(8)
# a typed ask's line (news.typed_line): its opening tag, and the wait id in it
TYPED_OPEN = re.compile(r'<shepherdr-news [^>]*\bask="typed"[^>]*>')
WAIT_ATTR = re.compile(r'\bwait="([0-9a-f]{16})"')
PAUSE_S = 2
# why it returned: the answer came (done, as helper_wait's WHY), the time ran out, the ask closed unanswered
WHY = {"done": 0, "timeout": 3, "gone": 4}


def record_path():
    """Its own record beside the news state: {"told": {ask id: when it reached its Assistant}, "pending": {ask id:
    {"to" | "space", "at"}}} (pending: its Assistant was started again with it, not yet taken up)."""
    from .news import NEWS
    return os.path.join(os.path.dirname(NEWS), ".asks-told.json")


@contextlib.contextmanager
def record(now=None):
    """The record under its lock (the news pass and the held queue's pass may both write it)."""
    p = record_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with durable.Lock(p + ".lock"):
        try:
            with open(p) as f:
                rec = json.load(f)
        except (OSError, ValueError):
            rec = {}
        rec = rec if isinstance(rec, dict) else {}
        for part in ("told", "pending"):
            rec[part] = rec.get(part) if isinstance(rec.get(part), dict) else {}
        yield rec
        now = int(time.time() * 1000) if now is None else now
        rec["told"] = {k: at for k, at in rec["told"].items() if isinstance(at, (int, float)) and now - at < KEEP_MS}
        rec["pending"] = {k: v for k, v in rec["pending"].items() if isinstance(v, dict) and now - (v.get("at") or 0) < KEEP_MS}
        durable.write_json(p, rec)


def ids_in(text):
    """The typed asks' wait ids in a message's text (its lines' opening tags)."""
    return [m.group(1) for tag in TYPED_OPEN.findall(str(text or "")) for m in [WAIT_ATTR.search(tag)] if m]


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


def _slug(label, taken):
    s = re.sub(r"[^a-z0-9]+", "-", str(label).lower()).strip("-")[:36] or "choice"
    out, n = s, 2
    while out in taken:
        out, n = f"{s}-{n}", n + 1
    taken.add(out)
    return out


def record_ask(ask_id):
    """Layer 7's outbox (the `outbox` switch): the ask recorded as a `question` from its worker to its space's
    Assistant, under its natural key, before its line is typed -> its record, or None (switched off, or no task has
    it). The same ask recorded again is the same message: ask records it after its save, and the news pass again before
    it tells it, so a crash between the task's save and the row's commit is recorded once, by the next pass."""
    from . import outbox
    if not outbox.on():
        return None
    got = _ask_task(ask_id)
    if not got:
        return None
    ref, t, a = got
    from .launch import default_space
    from .settings import bare
    from .protocol_gen import Kind
    q = " ".join(str(a.get("q") or "").split()) or "(no words)"
    payload = {"need": "decision", "title": q[:300]}
    choices = [str(c) for c in a.get("choices") or [] if str(c).strip()]
    if 2 <= len(choices) <= 8:
        taken = set()
        payload["options"] = [{"id": _slug(c, taken), "label": c[:40], "changes": "not said by the asker"} for c in choices]
    space = bare(t.get("space")) if t.get("space") else default_space()
    return outbox.deliver(message_id(ref, ask_id), Kind.QUESTION.value, [f"assistant:{space}"], q, re=f"task:{ref}",
                          sender=f"worker:{ref}", payload=payload, made=outbox.iso(int(a.get("at") or 0)))


def _mark(ask_id, state, cause=None, evidence=None):
    """The ask's question, recorded (record_ask), and its Assistant's mark moved. A move the outbox refuses (it went
    further already) changes nothing; a write that didn't commit is said, and the mark stays as it was (not yet
    confirmed). -> whether the outbox took it (False: switched off, or no task has the ask)."""
    from . import outbox
    try:
        rec = record_ask(ask_id)
        if rec is None:
            return False
        outbox.mark(rec["id"], rec["envelope"]["to"][0], state, cause=cause, evidence=evidence)
    except outbox.Refused:
        pass
    except durable.NotSaved as e:
        say(f"Your question {ask_id}: its delivery wasn't recorded ({e}); it shows as not yet confirmed.")
    return True


def _outbox_mark(ref, ask_id):
    """The ask's Assistant's mark in the outbox (read whatever the switch says), else None."""
    from . import outbox
    rec = outbox.state(message_id(ref, ask_id))
    return next(iter(rec["marks"].values()), None) if rec and rec["marks"] else None


def unreachable(batch, now):
    """The news pass found no live Assistant in these lines' space: each typed ask among them is held, cause no-agent,
    "no live Assistant reachable", visible to its worker's wait-for with since when (layer 7's outbox, switch on)."""
    from .news import ask_of
    from .protocol_gen import HeldCause, Mark
    for x in batch:
        i = ask_of(x)
        if i:
            _mark(i, Mark.HELD, cause=HeldCause.NO_AGENT)


def note(ids, now, to=None, space=None):
    """These asks' lines reached their Assistant now; with to (its new address) or space: it was started again with
    them as its first message, so they are delivered only once it takes them up (confirm). Layer 7's outbox switched
    on: the ask's question's mark records it (typed; held, cause starting), and the file isn't written."""
    ids = [i for i in dict.fromkeys(ids) if i]
    if not ids:
        return
    from . import outbox
    if outbox.on():
        from .protocol_gen import HeldCause, Mark
        for i in ids:
            if to or space:
                _mark(i, Mark.HELD, cause=HeldCause.STARTING, evidence={"to": to} if to else {"space": space})
            else:
                _mark(i, Mark.TYPED)
        return
    with record(now) as rec:
        for i in ids:
            if i in rec["told"]:
                continue
            if to or space:
                rec["pending"].setdefault(i, {**({"to": to} if to else {"space": space}), "at": now})
            else:
                rec["told"][i] = now
                rec["pending"].pop(i, None)


def told(batch, got, now):
    """The news pass sent batch (got: what news_send returned) to its Assistant: a typed ask's line in it is delivered
    when it was typed in (True); "restarted": its Assistant started again with it, delivered once it takes it up;
    "held" or False: not yet (the held queue's pass or a later news pass records it)."""
    from .news import ask_of
    if got is True:
        note([ask_of(x) for x in batch], now)
    elif got == "restarted":
        for x in batch:
            note([ask_of(x)], now, space=x.get("space"))


def took_it_up(k):
    """An Assistant started with a first message has taken it up: it works on it, or finished a turn (not at a start
    screen, a trust or sign-in prompt before it read anything)."""
    if not k or k.get("state") != "live":
        return False
    st = ((k.get("status") or {}).get("state")) or None
    try:
        turn = int(k.get("turn") or 0)
    except (TypeError, ValueError):
        turn = 0
    return st == "working" or (st == "idle" and turn >= 1)


def confirm(now, get=None, coordinator=None):
    """Each news pass: an ask whose Assistant was started again with it is delivered once that Assistant took it up.
    Only reads hc get."""
    from .launch import coordinator_in
    from .news import hc_json
    get, coordinator = get or (lambda a: hc_json("get", a)), coordinator or coordinator_in
    try:
        with open(record_path()) as f:
            pending = (json.load(f) or {}).get("pending") or {}
    except (OSError, ValueError, AttributeError):
        pending = {}
    # layer 7's outbox: the questions held while their Assistant starts (read whatever the switch says)
    from . import outbox
    from .protocol_gen import HeldCause, Kind
    for mid, _to, m in outbox.held(HeldCause.STARTING, Kind.QUESTION):
        ev = m.get("evidence") or {}
        pending.setdefault(mid.rsplit(":", 1)[1], {**({"to": ev["to"]} if ev.get("to") else {}),
                                                   **({"space": ev["space"]} if ev.get("space") else {})})
    seen, done = {}, []
    for i, v in pending.items():
        to = v.get("to") or (coordinator(v["space"]) if v.get("space") else None)
        if to and (seen[to] if to in seen else seen.setdefault(to, took_it_up(get(to)))):
            done.append(i)
    note(done, now)


def told_at(ask_id, ref=None):
    """When the ask's line reached its Assistant, else None: its question's mark in layer 7's outbox (typed or taken),
    then the file. ref: its task's key, which names the question."""
    if ref:
        from .protocol_gen import Mark
        m = _outbox_mark(ref, ask_id)
        if m and m["state"] in (Mark.TYPED.value, Mark.TAKEN.value):
            return m["since"]
    try:
        with open(record_path()) as f:
            at = ((json.load(f) or {}).get("told") or {}).get(ask_id)
    except (OSError, ValueError, AttributeError):
        return None
    return at if isinstance(at, (int, float)) else None


def find(ask_id):
    """(its task's key, the task, the ask record, the task's ref) of the ask with this id, else None. An answered ask a
    newer one replaced keeps its outcome on the newer one's `prev` (wait_record.new_ask)."""
    from .store import is_task_list, read_list, store_files
    from .task_store import prefix_of
    for p in store_files():
        d = read_list(p)
        for t in (d or {}).get("tasks") or []:
            a = t.get("ask") if isinstance(t, dict) else None
            if not isinstance(a, dict):
                continue
            key = f"{os.path.basename(p)[:-5]}#{t.get('id')}"
            ref = f"{prefix_of(d)}-{t.get('id')}" if is_task_list(d) else None
            if a.get("id") == ask_id:
                return key, t, a, ref
            if isinstance(a.get("prev"), dict) and a["prev"].get("id") == ask_id:
                return key, t, a["prev"], ref
    return None


def answer_of(t, ask_id):
    """The answer's words its task kept (whole_words.keep, by `shepherdr-task answer`), else None."""
    rows = [r for r in t.get("said_to") or [] if isinstance(r, dict) and r.get("wait") == ask_id and r.get("how") == "answer"]
    return rows[-1].get("words") if rows else None


def look(ask_id):
    """The ask now: {"state": queued | delivered | answered | settled | closed, ...}, or None when no list has it. An
    answered one has its words and `answered_at`, when the answer was saved (ms): the end-to-end run's U2 counts only a
    commit after it as the answer's effect (test/e2e/README.md)."""
    got = find(ask_id)
    if not got:
        return None
    key, t, a, ref = got
    out = (a.get("outcome") or {}) if isinstance(a.get("outcome"), dict) else {}
    at = told_at(ask_id, ref)
    now = {"wait": ask_id, "task": key, **({"told_at": at} if at else {})}
    if not at and not out and ref:
        # layer 7's outbox: held, with its cause and since when ("no live Assistant reachable": no-agent)
        m = _outbox_mark(ref, ask_id)
        if m and m.get("cause"):
            now.update(held=m["cause"], held_since=m["since"])
    if out.get("how") == "answered":
        at_ = out.get("at")
        return {**now, "state": "answered", "answer": answer_of(t, ask_id),
                **({"answered_at": at_} if isinstance(at_, (int, float)) else {})}
    if out.get("how") == "settled":
        return {**now, "state": "settled"}
    if out:
        return {**now, "state": "closed", "how": out.get("how")}
    return {**now, "state": "delivered" if at else "queued"}


def say(text):
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


SAYS = {"queued": "queued: your Assistant can't take it yet (busy, or its own dialog is open); it goes once it can",
        "delivered": "delivered to your Assistant; waiting for its answer"}


def held_words(got):
    """A queued ask the outbox holds, said with its cause and since when; None when it isn't held."""
    from .protocol_gen import HeldCause
    cause, since = got.get("held"), got.get("held_since")
    if not cause:
        return None
    at = time.strftime("%H:%M", time.localtime(since / 1000)) if since else "a while"
    why = ("no live Assistant reachable in its space" if cause == HeldCause.NO_AGENT.value
           else "its Assistant is starting with it" if cause == HeldCause.STARTING.value else f"held ({cause})")
    return f"queued: {why}, since {at}; it goes once it can"


def wait(ask_id, timeout, mine=None, clock=None, sleep=None):
    """Polls the ask until it is answered or closed, or timeout seconds: its last look, with "why"."""
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    end, last = clock() + timeout, None
    while True:
        got = look(ask_id)
        if got is None:
            return {"wait": ask_id, "state": "unknown", "why": "gone"}
        if mine is not None and got["task"] != mine:
            from .base import Fail
            raise Fail("That question isn't your task's: wait-for takes the id your own shepherdr-task ask printed.")
        shown = (got["state"], got.get("held"))
        if shown != last and got["state"] in SAYS:
            say(f"wait-for: your question (wait {ask_id}) is {held_words(got) or SAYS[got['state']]}.")
        last = shown
        if got["state"] in ("answered", "settled"):
            return {**got, "why": "done"}
        if got["state"] == "closed":
            return {**got, "why": "gone"}
        if clock() >= end:
            return {**got, "why": "timeout"}
        sleep(min(PAUSE_S, max(0.1, end - clock())))


def line(got, timeout):
    st = got.get("state")
    if st == "answered":
        return "wait-for: answered: its words are in the JSON's \"answer\" (they come as a <shepherdr-answer> message too)."
    if st == "settled":
        return "wait-for: your Assistant settled it: nothing more is needed."
    if st == "closed":
        return f"wait-for: your question closed unanswered ({got.get('how')}): ask again if you still need it."
    if st == "unknown":
        return "wait-for: no task list has that question: check the id your shepherdr-task ask printed."
    return (f"wait-for: no answer in {timeout} s; it is still {held_words(got) or st}. Wait again (in the foreground), "
            "or end your turn: the answer comes as a <shepherdr-answer> message.")


def cmd_wait_for_ask(args, timeout):
    """`shepherdr-task wait-for <ask id>`: waits for the worker's own ask's answer."""
    from .asks import caller
    mine = caller().get("shepherdr.task") or None
    say(f"wait-for: waiting for the answer to your question (wait {args.name}), at most {timeout} s.")
    got = wait(args.name, timeout, mine)
    print(json.dumps(got), flush=True)
    say(line(got, timeout))
    return WHY[got["why"]]
