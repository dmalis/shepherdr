"""A worker's typed ask, from queued to answered (task "Messages held while a dialog is open").

`shepherdr-task ask` keeps the question on its task; the news pass tells its Assistant once the Assistant can take it
(idle, no dialog of its own open, no one writing to it: news.typing), under the ask's id, and records here when that
line went (TOLD in the news state). A worker that asked a busy Assistant read "asked" and resent by hand when nothing
came back; `shepherdr-task wait-for <its ask's id>` now says it is queued, then delivered, and returns with the answer
(or how it closed). Only reads: the task lists and the news state, never a terminal."""

import json
import os
import re
import sys
import time

TOLD = "asks_told"          # news state: {ask id: when its line went to its Assistant}
KEEP_MS = 7 * 24 * 3600000  # a record this old is dropped
ASK_ID = re.compile(r"[0-9a-f]{16}")   # asks.cmd_ask: secrets.token_hex(8)
PAUSE_S = 2
# why it returned: the answer came (done, as helper_wait's WHY), the time ran out, the ask closed unanswered
WHY = {"done": 0, "timeout": 3, "gone": 4}


def told(state, batch, got, now):
    """The news pass sent batch (got: what news_send returned) to its Assistant: each typed ask's line in it is
    delivered when it reached the agent itself (True, or "restarted": its Assistant started with it)."""
    from .news import ask_of
    rec = state.setdefault(TOLD, {})
    for x in batch if got is True or got == "restarted" else []:
        if ask_of(x):
            rec.setdefault(ask_of(x), now)
    for k in [k for k, at in rec.items() if not isinstance(at, (int, float)) or now - at >= KEEP_MS]:
        rec.pop(k)


def told_at(ask_id):
    """When the ask's line went to its Assistant, else None."""
    from .news import NEWS
    try:
        with open(NEWS) as f:
            at = (json.load(f).get(TOLD) or {}).get(ask_id)
    except (OSError, ValueError, AttributeError):
        return None
    return at if isinstance(at, (int, float)) else None


def find(ask_id):
    """(its task's key, the task, the ask record) of the ask with this id, else None. An answered ask a newer one
    replaced keeps its outcome on the newer one's `prev` (wait_record.new_ask)."""
    from .store import read_list, store_files
    for p in store_files():
        d = read_list(p)
        for t in (d or {}).get("tasks") or []:
            a = t.get("ask") if isinstance(t, dict) else None
            if not isinstance(a, dict):
                continue
            key = f"{os.path.basename(p)[:-5]}#{t.get('id')}"
            if a.get("id") == ask_id:
                return key, t, a
            if isinstance(a.get("prev"), dict) and a["prev"].get("id") == ask_id:
                return key, t, a["prev"]
    return None


def answer_of(t, ask_id):
    """The answer's words its task kept (whole_words.keep, by `shepherdr-task answer`), else None."""
    rows = [r for r in t.get("said_to") or [] if isinstance(r, dict) and r.get("wait") == ask_id and r.get("how") == "answer"]
    return rows[-1].get("words") if rows else None


def look(ask_id):
    """The ask now: {"state": queued | delivered | answered | settled | closed, ...}, or None when no list has it."""
    got = find(ask_id)
    if not got:
        return None
    key, t, a = got
    out = (a.get("outcome") or {}) if isinstance(a.get("outcome"), dict) else {}
    at = told_at(ask_id)
    now = {"wait": ask_id, "task": key, **({"told_at": at} if at else {})}
    if out.get("how") == "answered":
        return {**now, "state": "answered", "answer": answer_of(t, ask_id)}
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
        if got["state"] != last and got["state"] in SAYS:
            say(f"wait-for: your question (wait {ask_id}) is {SAYS[got['state']]}.")
        last = got["state"]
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
    return (f"wait-for: no answer in {timeout} s; it is still {st}. Wait again (in the foreground), or end your turn: "
            "the answer comes as a <shepherdr-answer> message.")


def cmd_wait_for_ask(args, timeout):
    """`shepherdr-task wait-for <ask id>`: waits for the worker's own ask's answer."""
    from .asks import caller
    mine = caller().get("shepherdr.task") or None
    say(f"wait-for: waiting for the answer to your question (wait {args.name}), at most {timeout} s.")
    got = wait(args.name, timeout, mine)
    print(json.dumps(got), flush=True)
    say(line(got, timeout))
    return WHY[got["why"]]
