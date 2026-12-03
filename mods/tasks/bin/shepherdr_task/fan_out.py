"""Fan-out: one event to its scope, once (docs/specs/layers/10-authority-fan-out-and-wakeups.md, 10a; communication.md,
"Authority" and the token rules). Delivery's one place that turns a scope (a task, a space, everything) into the agents
a message reaches; the contract (protocol.py) then decides how it reaches each (wake, next-turn, screen, held).

Pure: it reads the registry (kinds.json, the role profiles) and what it is given, and writes nothing.
    fan_out(event, agents, open=()) -> {to, same, supersedes, refused}
event: {kind, from (the caller), scope, payload, concerns?}; scope: {task, space} | {space} | {everything: true};
agents: [{address, space, task?}], every agent here; open: the open records [{id, kind, scope, payload}]."""

from .protocol import Contract, Party, canonical
from .protocol_gen import Act, Position, Refusal, Writes

WRONG_SCOPE, WRONG_SENDER = "wrong-scope", "wrong-sender"
_CONTRACT = []


def _contract():
    if not _CONTRACT:
        _CONTRACT.append(Contract.load())
    return _CONTRACT[0]


def _answer(to=(), same=None, supersedes=None, refused=None):
    return {"to": list(to), "same": same, "supersedes": supersedes, "refused": refused}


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
    """Who the event reaches, each once, in a stable order; same: the open record it repeats (nobody is told again);
    supersedes: the open record of the same cause it replaces; refused: wrong-sender (staff, or no known position) or
    wrong-scope (an Assistant beyond its own space; everything is the developer's or Shepherdr's)."""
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
    keys = k.get("coalesce") or ()
    same = supersedes = None
    for o in open:
        if o["kind"] != kind or canonical(o["scope"]) != canonical(scope):
            continue
        if canonical(o.get("payload") or {}) == canonical(payload):
            return _answer(same=o["id"])
        if keys and all(canonical((o.get("payload") or {}).get(x)) == canonical(payload.get(x)) for x in keys):
            supersedes = o["id"]
    concerns = event.get("concerns")
    to = set()
    for a in agents:
        p = Party(a["address"], profiles)
        if p.position not in k["to"] or not p.profile or kind not in p.profile["receives"] or not _in(scope, space, a):
            continue
        if k["act"] == Act.DIRECT and p.profile.get("writes") != Writes.CODE:
            continue  # a direct changes running work: only its writer, never a read-only reviewer
        if concerns and p.profile["role"] not in concerns:
            continue
        to.add(a["address"])
    return _answer(sorted(to), same, supersedes)
