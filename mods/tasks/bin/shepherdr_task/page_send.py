"""The developer's own chat messages in Delivery's record (layer 12c; docs/specs/layers/12-the-page.md, "12c"): the
service's sends call this through `shepherdr-task chat-mark` (communication.md G1, the task-command bridge), so a
message from the page is recorded before its first try and each recipient's mark moves as the send goes. The typing
stays the service's held line (layers 9c and 9d); this module only keeps its record, through the outbox's own calls.

Interface:
  record(cid, to, body)            the message the page made as `chat:<cid>`, a `chat` from the developer to `to`, before
                                   it is typed -> its record. The same id again is the same message (Send again); a
                                   recipient whose mark failed is pending again, the others are left as they are.
  move(cid, to, how, ...)          its mark moved (to None: its one recipient): held (with its cause), typed (a try, started: herdr-core's answer said
                                   it began a turn), taken (the words were found in the agent's log after the try:
                                   box-watch's receipt, the bare chat's in-log evidence), failed (with why), unknown (with why: the
                                   service stopped while typing it, 12d) -> its record.
A move the store refuses (the mark went further already) leaves the record as it is.
"""
import json
import sys

from . import durable, outbox
from .protocol_gen import Kind, Mark, Position, Refusal


RECORD = "record"


def message_id(cid):
    """The page's own id for what it sent, as Delivery keeps it."""
    return f"chat:{cid}"


def record(cid, to, body, storage=None):
    mid = message_id(cid)
    had = outbox.state(mid, storage)
    # asked again (a reload, a second tab, Send again): its first record, made when it was first sent; other words
    # under the same id are deliver's to refuse, with its own words
    made = had["envelope"]["made"] if had and had["envelope"].get("body", "") == body else None
    rec = outbox.deliver(mid, Kind.CHAT.value, [to], body, sender=Position.DEVELOPER.value, made=made, storage=storage)
    if rec["marks"].get(to, {}).get("state") == Mark.FAILED.value:
        rec = outbox.mark(mid, to, Mark.PENDING, storage=storage)   # Send again: tried afresh, the same message
    return rec


# the moves the service makes, by the mark each moves to
MOVES = (Mark.HELD, Mark.TYPED, Mark.TAKEN, Mark.FAILED, Mark.UNKNOWN)


def move(cid, to, how, *, cause=None, why=None, started=False, storage=None):
    mid, how = message_id(cid), Mark(how)
    if to is None:   # its one recipient: a chat goes to one agent
        rec = outbox.state(mid, storage)
        if rec is None:
            raise outbox.Refused(Refusal.WRONG_TARGET, f"No message {mid} is recorded here. Nothing was changed.")
        to = next(iter(rec["marks"]))
    try:
        if how == Mark.HELD:
            return outbox.mark(mid, to, Mark.HELD, cause=cause, storage=storage)
        if how == Mark.TYPED:
            return outbox.typed(mid, to, started=started, storage=storage)
        if how == Mark.TAKEN:
            # box-watch found these words in the agent's log, newer than the receipt read before it went: the bare
            # chat's one evidence that it is in the agent's turn (it carries no id to find)
            seen = {"log": {"session": None, "file": None, "size": 0, "from": 0, "whole": False, "holds": True},
                    "rested": False, "cited": False}
            return outbox.confirm(mid, to, seen, storage=storage)[0]
        if how in (Mark.FAILED, Mark.UNKNOWN):
            # unknown (12d, #921): the service stopped while typing it; it may have gone in, and is never typed again
            return outbox.mark(mid, to, how, evidence={"why": why} if why else None, storage=storage)
    except outbox.Refused as e:
        if e.reason == Refusal.CLOSED:
            return outbox.state(mid, storage)
        raise
    raise ValueError(f"unknown move {how}")


def cmd_chat_mark(args):
    """`shepherdr-task chat-mark <how> <cid> [--to <address>]` -> {"ok", "marks"}, or {"error", "refused"} with exit 1.
    record reads the words from stdin, and needs --to."""
    try:
        if args.how == RECORD and not args.to:
            raise outbox.Refused(Refusal.INVALID, "Not sent: a message needs its recipient. Nothing was recorded.")
        if args.how == RECORD:
            rec = record(args.cid, args.to, sys.stdin.read())
        else:
            rec = move(args.cid, args.to, args.how, cause=args.cause, why=args.why, started=args.started)
    except outbox.Refused as e:
        print(json.dumps({"error": str(e), "refused": str(e.reason)}))
        return 1
    except durable.NotSaved as e:
        print(json.dumps({"error": f"Not sent: Shepherdr couldn't record it ({e}). Send it again in a moment.",
                          "refused": "not-saved"}))
        return 1
    print(json.dumps({"ok": True, "marks": (rec or {}).get("marks", {})}))
    return 0
