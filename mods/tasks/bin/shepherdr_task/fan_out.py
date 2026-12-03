"""Fan-out: one event to its scope, once (docs/specs/layers/10-authority-fan-out-and-wakeups.md, 10a; communication.md,
"Authority" and the token rules). Delivery's one place that turns a scope (a task, a space, everything) into the agents
a message reaches; the contract (protocol.py) then decides how it reaches each (wake, next-turn, screen, held).

Pure: it reads the registry (kinds.json, the role profiles) and what it is given, and writes nothing.
    fan_out(event, agents, open=()) -> {to, same, supersedes, refused (stale, wrong-scope, wrong-sender), ends}
event: {kind, from (the caller), scope, payload, body?, concerns?}; scope: {task, space} | {space} | {everything: true};
agents: [{address, space, task?}], every agent here; open: the open records [{id, kind, scope, payload, body?, to}].
ends: for a resume, each recipient's own hold it ends (one resume message per task, naming it)."""

from .protocol import Contract, Party, canonical
from .protocol_gen import Act, Kind, Position, Refusal, Writes

WRONG_SCOPE, WRONG_SENDER, STALE = "wrong-scope", "wrong-sender", Refusal.STALE.value
_CONTRACT = []


def _contract():
    if not _CONTRACT:
        _CONTRACT.append(Contract.load())
    return _CONTRACT[0]


def _answer(to=(), same=None, supersedes=None, refused=None, ends=None):
    return {"to": list(to), "same": same, "supersedes": supersedes, "refused": refused, "ends": ends}


def _space_of(scope, agents):
    """The scope's space by its id: a task's from the agents on it (never a space the event claims for it), else the
    scope's own; None for everything."""
    if scope.get("everything"):
        return None
    if scope.get("task"):
        return next((a["space"] for a in agents if a.get("task") == scope["task"]), scope.get("space"))
    return scope.get("space")


def _in(scope, space, a):
    """Is agent a in the scope? By space id, never folder (8g); a task's scope holds its own agents and its space's
    Assistant (no task of its own)."""
    if scope.get("everything"):
        return True
    if scope.get("task"):
        return a.get("task") == scope["task"] or (not a.get("task") and a.get("space") == space)
    return a.get("space") == space


def fan_out(event, agents, open=()):  # noqa: A002: the records still open, the interface's word
    """Who the event reaches, each once, in a stable order, never its own sender; same: the open record it repeats
    (nobody is told again); supersedes: the open record of the same cause it replaces; ends: a resume's hold per
    recipient; refused: wrong-sender (staff, or no known position) or wrong-scope (an Assistant beyond its own space;
    everything is the developer's or Shepherdr's)."""
    c = _contract()
    kind, scope, payload = event["kind"], event["scope"], event.get("payload") or {}
    k = c.kinds[kind]
    profiles = c.builtin
    sender = Party(event["from"], profiles)
    space = _space_of(scope, agents)
    if sender.position not in (Position.DEVELOPER, Position.SHEPHERDR, Position.ASSISTANT):
        return _answer(refused=WRONG_SENDER)
    if sender.position == Position.ASSISTANT:
        own = next((a["space"] for a in agents if a["address"] == event["from"]), None)
        if space is None or own is None or space != own:
            return _answer(refused=WRONG_SCOPE)
    if kind == Kind.RESUME:
        return _release(payload.get("hold"), open)
    concerns = event.get("concerns")
    to = set()
    for a in agents:
        p = Party(a["address"], profiles)
        if a["address"] == event["from"] or p.position not in k["to"] or not p.profile or kind not in p.profile["receives"] or not _in(scope, space, a):
            continue
        if k["act"] == Act.DIRECT and p.profile.get("writes") != Writes.CODE:
            continue  # a direct changes running work: only its writer, never a read-only reviewer
        if concerns and p.profile["role"] not in concerns:
            continue
        to.add(a["address"])
    to = sorted(to)
    same, supersedes, stale = _cause(k, kind, scope, payload, event.get("body"), to, open)
    if stale:
        return _answer(refused=STALE)
    return _answer([] if same else to, same, supersedes)


def _cause(k, kind, scope, payload, body, to, open):  # noqa: A002
    """(same, supersedes) against the open records of this kind and scope. Only a kind's coalesce keys make a cause
    (a hold's: the one fan-out it came from, its group); a kind with neither is never the same as another message (a
    retry is the contract's duplicate, by its id). The same cause with the same words is the same record: nobody is
    told again. Changed words supersede it only when the newer reaches everyone the open one still owes, so no
    recipient loses an update (a narrower one is a record of its own). A payload with a `seq` (a setting's revision,
    10d) changed under the same keys is newer only with a higher seq: an older or equal one is stale (a replay never
    supersedes what is still owed, #955's follow-up). -> (same, supersedes, stale)"""
    keys = k.get("coalesce") or (("group",) if payload.get("group") else ())
    supersedes = None
    for o in open:
        op = o.get("payload") or {}
        if o["kind"] != kind or canonical(o["scope"]) != canonical(scope) or not keys \
                or any(canonical(op.get(x)) != canonical(payload.get(x)) for x in keys):
            continue
        if canonical(op) == canonical(payload) and canonical(o.get("body")) == canonical(body):
            return o["id"], None, False
        if _older(payload, op):
            return None, None, True
        if set(o.get("to") or ()) <= set(to):
            supersedes = o["id"]
    return None, supersedes, False


def _older(payload, was):
    """Whether payload, changed under the same cause as was, is no newer: both carry a seq and its is not higher."""
    a, b = payload.get("seq"), was.get("seq")
    return isinstance(a, int) and isinstance(b, int) and a <= b


def _release(hold, open):  # noqa: A002
    """A resume naming a hold, or the group of a wider one: each held task's writer once, with that task's own hold to
    end (ends), found from the open holds themselves, never from the scope, so a task that moved space while held is
    released too."""
    ends = {}
    for o in open:
        if o["kind"] == Kind.HOLD and hold in (o["id"], (o.get("payload") or {}).get("group")):
            for to in o.get("to") or ():
                ends[to] = o["id"]
    return _answer(sorted(ends), ends=dict(sorted(ends.items())))
