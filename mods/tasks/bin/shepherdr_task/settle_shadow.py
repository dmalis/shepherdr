"""Settlement's shadow (layer 9b, docs/specs/layers/9-safe-delivery-and-settlement.md, "Part 9b"): today's answer
path stays the one the developer and agents rely on, and settle computes beside it on the same inputs, behind the
`safe-delivery` switch (off), until layer 10 moves every answer path to settle (rebuild.md, "Settlement's cutover,
pinned"). Every difference between the two is logged here, for the cutover to explain each one.

- answered(ref, ask_id, how, words, by): `shepherdr-task answer` saved how (answered or settled) on a typed ask: settle
  its question in the store too (switch on, the question recorded there); a refusal or a failed write is a difference.
- differs(kind, id, today, settle): one difference, logged once in a row (wait-for polls, and says each once).
- read(): the log, oldest first.

The log is STORE/.settle-shadow.jsonl, its last KEEP lines; a log line never stops the work it records."""

import json
import os

from . import durable, outbox
from .base import now, plugin_on, STORE

SWITCH = "safe-delivery"
FILE = ".settle-shadow.jsonl"
KEEP = 500


def on():
    return plugin_on(SWITCH)


def _path():
    return os.path.join(STORE, FILE)


def read():
    try:
        with open(_path()) as f:
            return [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError):
        return []


def differs(kind, id, today, settle):
    """Logs one difference: kind (answer, wait-for), the message id, what today's path said, what settle said."""
    try:
        rows = read()
        if rows and [rows[-1].get(k) for k in ("kind", "id", "today", "settle")] == [kind, id, today, settle]:
            return
        rows = rows[-(KEEP - 1):] + [{"at": now(), "kind": kind, "id": id, "today": today, "settle": settle}]
        durable.write(_path(), "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    except Exception:  # noqa: BLE001 - a log line never stops the answer it records
        pass


def answered(ref, ask_id, how, words, by):
    """Today's answer to ref's typed ask (how: answered or settled), settled in the store too -> the conversation, or
    None (switched off, the question not recorded there, or settle disagreed: logged)."""
    if not on():
        return None
    from .ask_outbox import message_id
    mid = message_id(ref, ask_id)
    try:
        if outbox.state(mid) is None:
            return None
        return outbox.settle(mid, outbox.How.NO_ANSWER_NEEDED if how == "settled" else outbox.How.ANSWERED,
                             words or "", by=by)
    except outbox.Refused as e:
        differs("answer", mid, how, str(e))
    except durable.NotSaved as e:
        differs("answer", mid, how, f"not saved: {e}")
    return None


def state_of(conv):
    """What wait-for says of a conversation the store closed: answered, settled (no answer needed) or closed."""
    how = (conv.get("closed") or {}).get("how")
    return "answered" if how == outbox.How.ANSWERED else "settled" if how == outbox.How.NO_ANSWER_NEEDED else "closed"
