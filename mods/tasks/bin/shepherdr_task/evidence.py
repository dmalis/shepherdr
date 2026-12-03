"""Delivery's evidence rule: when one recipient's mark may turn taken, and when a message with no evidence may be
typed again on its own (docs/specs/communication.md, "The marks" and G3; layer 9, #833, #598, #657).
service/protocol/evidence.ts is the same rule in TypeScript; both play protocol/cases/evidence.json alike.

Interface:
  judge(mark, now) -> {"taken", "by", "retype", "why"}
    mark: {"bare": the text carried no id (the developer's own chat), "tries": every try not yet resolved, each
           {"log": {"session", "file", "size"} it was typed under, or None, "started": herdr-core's answer to that
           very try said it started a turn}}
    now:  {"log": the recipient's log as read now, {"session", "file", "size", "from" (where the read began),
           "whole" (read to its end), "holds" (this id is in it)}, or None; "rested": a turn ended after the last
           try; "cited": the recipient used this id in a typed command}
    taken: evidence tied to this message and recipient, by turn-started, in-log or cited, in that order. Nothing else
           counts: a later turn, or a move to working, never does.
    retype: no evidence, and the log covers every try and lacks the id, so the agent never had it.
    why: else, the first reason it may not be typed again (Unconfirmed); None when taken or retype.

Pure: it reads nothing and writes nothing. The send gate (part 9c) reads the log and herdr-core's answer, asks this,
and moves the mark through the outbox (layer 7's mark()).
"""
from .protocol_gen import Evidence, Unconfirmed


def _verdict(taken=False, by=None, retype=False, why=None):
    return {"taken": taken, "by": by, "retype": retype, "why": why}


def judge(mark, now):
    tries = mark["tries"]
    log = now["log"]
    if any(t["started"] for t in tries):
        return _verdict(True, Evidence.TURN_STARTED)
    if log is not None and log["holds"]:
        return _verdict(True, Evidence.IN_LOG)
    if now["cited"]:
        return _verdict(True, Evidence.CITED)
    if not tries:
        return _verdict(retype=True)  # nothing was typed yet
    if mark["bare"]:
        return _verdict(why=Unconfirmed.BARE_TEXT)  # no id in its text: its absence proves nothing
    if log is None or any(t["log"] is None for t in tries):
        return _verdict(why=Unconfirmed.NO_LOG)
    if any((t["log"]["session"], t["log"]["file"]) != (log["session"], log["file"]) for t in tries):
        return _verdict(why=Unconfirmed.LOG_REPLACED)
    if any(log["size"] < t["log"]["size"] for t in tries):
        return _verdict(why=Unconfirmed.LOG_SHRUNK)
    if not log["whole"] or log["from"] > min(t["log"]["size"] for t in tries):
        return _verdict(why=Unconfirmed.PART_READ)  # every try keeps its place: read from the earliest
    if not now["rested"]:
        return _verdict(why=Unconfirmed.NOT_RESTED)
    return _verdict(retype=True)
