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
# why it returned: the answer came (done, as helper_wait's WHY), the time ran out, a message to the caller ended the
# wait before it (#1144: a wait lasts up to 9 minutes), the ask closed unanswered
WHY = {"done": 0, "timeout": 3, "message": 3, "gone": 4}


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
        for part in ("told", "pending", "retold"):
            rec[part] = rec.get(part) if isinstance(rec.get(part), dict) else {}
        yield rec
        now = int(time.time() * 1000) if now is None else now
        for part in ("told", "retold"):
            rec[part] = {k: at for k, at in rec[part].items() if isinstance(at, (int, float)) and now - at < KEEP_MS}
        rec["pending"] = {k: v for k, v in rec["pending"].items() if isinstance(v, dict) and now - (v.get("at") or 0) < KEEP_MS}
        durable.write_json(p, rec)


def ids_in(text):
    """The typed asks' wait ids in a message's text (its lines' opening tags)."""
    return [m.group(1) for tag in TYPED_OPEN.findall(str(text or "")) for m in [WAIT_ATTR.search(tag)] if m]


def note(ids, now, to=None, space=None):
    """These asks' lines reached their Assistant now; with to (its new address) or space: it was started again with
    them as its first message, so they are delivered only once it takes them up (confirm). Layer 7's outbox switched
    on: the ask's question's mark records it (typed; held, cause starting), and the file isn't written, but for one
    whose mark couldn't be committed after its line went: the file keeps that receipt, which every reader reads too."""
    ids = [i for i in dict.fromkeys(ids) if i]
    if not ids:
        return
    from . import ask_outbox, outbox
    if outbox.on():
        ids = [i for i in ids if not (ask_outbox.starting(i, to, space) if to or space else ask_outbox.typed(i))]
        if not ids:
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


def retold(ids, now):
    """#965: these asks' lines, sent again by the delivery check (news.py, delivery_check.py), were typed in now: kept
    apart from told, which keeps the first time, so the check knows its retry went: the newest one (a landing decision
    request is sent again each Late after, delivery_check.step's every; any other ask once, so it never sends it
    again)."""
    ids = [i for i in dict.fromkeys(ids) if i]
    if ids:
        with record(now) as rec:
            for i in ids:
                rec["retold"][i] = now


def retold_at(ask_id):
    """#965: when its retry was typed in, else None."""
    try:
        with open(record_path()) as f:
            at = ((json.load(f) or {}).get("retold") or {}).get(ask_id)
    except (OSError, ValueError, AttributeError):
        return None
    return at if isinstance(at, (int, float)) else None


def told(batch, got, now):
    """The news pass sent batch (got: what news_send returned) to its Assistant: a typed ask's line in it is delivered
    when it was typed in (True); "restarted": its Assistant started again with it, delivered once it takes it up;
    "held" or False: not yet (the held queue's pass or a later news pass records it)."""
    from .news import ask_of
    if got is True:
        note([ask_of(x) for x in batch], now)
        retold([ask_of(x) for x in batch if x.get("retry")], now)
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
    from .ask_outbox import starting_asks
    for i, v in starting_asks().items():
        pending.setdefault(i, v)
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
        from . import ask_outbox
        at = ask_outbox.told_at(ref, ask_id)
        if at:
            return at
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
        from . import ask_outbox
        h = ask_outbox.held(ref, ask_id)
        if h:
            now.update(held=h[0], held_since=h[1])
    # layer 9b: the store's settle needs no live recipient; until the cutover the task's own record stands, and a
    # disagreement is logged (settle_shadow)
    from .ask_outbox import stored as stored_
    stored = stored_(ref, ask_id) if ref else None
    # dmalis/shepherdr#1174: settled to wait until a condition holds (answer --waits-on --until) is not over for its
    # worker: it is woken, by a <shepherdr-answer>, once that holds (wait_until.wake); told settled, it went on early
    from . import wait_record
    w = wait_record.open_wait(t)
    held = wait_record.open_until(w) if w and w.get("id") == ask_id else None
    if held and "settled" in ((stored or {}).get("state"), out.get("how")):
        return {**now, "state": "parked", "until": wait_record.until_words(held)}
    if stored and not out:
        return {**now, **stored, **_typed(ref, ask_id)}
    if stored and stored["state"] != {"answered": "answered", "settled": "settled"}.get(out.get("how"), "closed"):
        from .settle_shadow import differs
        differs("wait-for", f"question:{ref}:{ask_id}", out.get("how"), stored["state"])
    if out.get("how") == "answered":
        at_ = out.get("at")
        return {**now, "state": "answered", "answer": answer_of(t, ask_id),
                **({"answered_at": at_} if isinstance(at_, (int, float)) else {}), **_typed(ref, ask_id)}
    if out.get("how") == "settled":
        return {**now, "state": "settled"}
    if out:
        return {**now, "state": "closed", "how": out.get("how")}
    return {**now, "state": "delivered" if at else "queued"}


def _typed(ref, ask_id):
    """Layer 9d, U2's delivery mark (#861): {"answer_typed_at": when the answer first went into its worker's terminal,
    by its mark}, or {} when no mark says so."""
    from .ask_outbox import answer_typed_at
    at = answer_typed_at(ref, ask_id) if ref else None
    return {"answer_typed_at": at} if at else {}


def say(text):
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


SAYS = {"queued": "queued: your Assistant can't take it yet (busy, or its own dialog is open); it goes once it can",
        "delivered": "delivered to your Assistant; waiting for its answer",
        "parked": "parked by your Assistant until what it waits on happens: you are woken then, by a <shepherdr-answer> "
                  "message"}


def held_words(got):
    """A queued ask the outbox holds, said with its cause and since when; None when it isn't held."""
    from .ask_outbox import held_words as words
    return words(got)


def wait(ask_id, timeout, mine=None, clock=None, sleep=None):
    """Polls the ask until it is answered or closed, or timeout seconds, or a message to the caller: its last look, with
    "why" (and "messages", who wrote, when one ended it). Its pauses are an hc wait on the caller's own terminal."""
    from . import helper_wait
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    end, last, woke = clock() + timeout, None, []
    from .base import now as wall
    since, found = wall(), find(ask_id)
    ref = found[3] if found else None
    while True:
        got = _with_arrived(look(ask_id), ref, since)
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
            if ref and mine is not None:
                # layer 9d: its own worker asked by the ask's id and has how it closed (evidence 3, cited); another
                # caller's look (the person's shell, the end-to-end runner) is no evidence the worker has it
                from .ask_outbox import answer_reached
                answer_reached(ref, ask_id)
            return {**got, "why": "done"}
        if got["state"] == "closed":
            return {**got, "why": "gone"}
        if woke:
            return {**got, "why": "message", "messages": [helper_wait.sender(m["from"]) for m in woke]}
        if clock() >= end:
            return {**got, "why": "timeout"}
        came = helper_wait.pause(min(PAUSE_S, max(0.1, end - clock())), sleep)
        if came:
            woke.append(came)


def _with_arrived(got, ref, since):
    """got with "arrived": what the store recorded to its worker while it waited (#833), when anything did."""
    if got is None or not ref:
        return got
    from .ask_outbox import arrived
    came = arrived(ref, since)
    return {**got, "arrived": came} if came else got


def line(got, timeout):
    st = got.get("state")
    if got.get("why") == "message":
        return (f"wait-for: a message for you ended the wait: your question is still {held_words(got) or st}. Read your "
                "message, then wait again (or end your turn): the answer comes as a <shepherdr-answer> message.")
    if st == "answered":
        return "wait-for: answered: its words are in the JSON's \"answer\" (they come as a <shepherdr-answer> message too)."
    if st == "settled":
        return "wait-for: your Assistant settled it: nothing more is needed."
    if st == "closed":
        return f"wait-for: your question closed unanswered ({got.get('how')}): ask again if you still need it."
    if st == "parked":
        return (f"wait-for: your Assistant parked it until {got.get('until')}: you are woken then, by a "
                "<shepherdr-answer> message. End your turn now.")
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
    said = line(got, timeout)
    from .helper_wait import came_in  # #833 (Feedback 57): what came in meanwhile, its words and sender
    more = came_in(got)
    say(f"{said} {more}" if more else said)
    return WHY[got["why"]]
