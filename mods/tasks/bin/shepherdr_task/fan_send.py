"""Delivery's live fan-out (core rebuild layer 10, part 10d; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d"): one event to its scope, once, recorded before anything is typed. fan_out.py decides who and whether;
this module is its one live caller: it reads the agents here and the records still owed, asks fan_out, and writes the
answer to the conversation store (outbox.deliver), so a send path types only what a record owes.

- agents_of(terminals): herdr-core's live terminals as fan_out's agents ({address, space, task?, terminal}).
- open_of(kind): the records of a kind still owed (a mark not final) and not superseded, in fan_out's `open` shape.
- send(event, agents, id=…): one record under its natural key, a pending mark per recipient; the record of the same
  cause it supersedes gets its untaken marks withdrawn in the same pass; refused (stale, wrong-scope, wrong-sender)
  or nobody in scope: nothing recorded. -> {record, same, supersedes, refused, owes}: owes, the recipients whose mark
  still waits for a try (pending, held or failed), so a pass that died before typing types it next time and one that
  typed it never types it again.
- trying(id, recipient, terminal): right before the paste, the try claimed on its mark (unknown), so a pass that dies
  after the paste never types it again (10d part 2); untried(id, recipient): the paste didn't go after it (failed, owed).
- typed(id, recipient): one try kept on its mark (outbox.typed: Not yet confirmed until evidence).
- terminals(sent, agents): the terminal each owed recipient is typed into.

Kinds that go through it so far: `setting` (the Assistants' setting news, assistant_settings.settings_pass, behind
`settlement`). A kind's fan-out scope is read back from its own envelope (SCOPES), never kept beside it."""

from . import fan_out, outbox
from .protocol_gen import Kind, Mark

OWED = (Mark.PENDING.value, Mark.HELD.value, Mark.FAILED.value)   # no try yet, or one to make again


def _payload_scope(scope):
    """fan_out's scope as a setting's payload names it (inform.schema.json): everywhere, project:<id>, task:<key>."""
    if scope.get("everything"):
        return "everywhere"
    return f"task:{scope['task']}" if scope.get("task") else f"project:{scope['space']}"


def _scope_of_setting(env):
    s = str((env.get("payload") or {}).get("scope") or "")
    if s == "everywhere":
        return {"everything": True}
    task = s[len("task:"):] if s.startswith("task:") else None
    return {"task": task} if task else {"space": s.partition(":")[2]}


SCOPES = {Kind.SETTING.value: _scope_of_setting}   # how each kind's record names its scope


def agents_of(terminals):
    """herdr-core's terminals (hc ls / hc get records, with labels) -> fan_out's agents: each live terminal an agent
    is placed in (caller.role_of), its space by id, never its folder."""
    from .caller import UNPLACED, role_of
    out = []
    for k in terminals or ():
        labels = k.get("labels") or {}
        who = role_of(labels)
        if k.get("state") != "live" or who == UNPLACED or not who:
            continue
        a = {"address": who, "space": labels.get("shepherdr.coordinator.space") or labels.get("shepherdr.space"),
             "terminal": k["address"]}
        if labels.get("shepherdr.task") and not who.startswith("assistant:"):
            a = {"address": who, "space": a["space"], "task": labels["shepherdr.task"], "terminal": k["address"]}
        out.append(a)
    return out


def open_of(kind, storage=None):
    """The records of `kind` still owed to someone (a mark not taken or withdrawn), none another record superseded,
    oldest first, as fan_out reads them: [{id, kind, scope, payload, body, to}]."""
    scope_of = SCOPES[str(kind)]
    rows = outbox.of_kind(kind, storage)
    gone = {env.get("supersedes") for _, env, _ in rows}
    final = {m.value for m in outbox.FINAL}
    out = []
    for mid, env, marks in rows:
        owed = [to for to, st in marks.items() if st not in final]
        if mid in gone or not owed:
            continue
        out.append({"id": mid, "kind": env["kind"], "scope": scope_of(env), "payload": env.get("payload") or {},
                    "body": env.get("body"), "to": owed})
    return out


def _owes(rec):
    return [to for to, m in (rec or {}).get("marks", {}).items() if m["state"] in OWED]


def send(event, agents, *, id, made=None, storage=None):
    """One event recorded once for everyone in its scope it reaches (fan_out) -> {record, same, supersedes, refused,
    owes}. id: its natural key (a retry passes the same). Nothing is typed here: the caller types each of `owes`."""
    kind = event["kind"]
    payload = dict(event.get("payload") or {})
    if kind == Kind.SETTING.value:
        payload["scope"] = _payload_scope(event["scope"])
    ev = dict(event, payload=payload)
    got = fan_out.fan_out(ev, agents, open_of(kind, storage))
    out = {"record": None, "same": got["same"], "supersedes": got["supersedes"], "refused": got["refused"], "owes": []}
    if got["refused"]:
        return out
    if got["same"]:
        rec = outbox.state(got["same"], storage)
        return dict(out, record=rec, owes=_owes(rec))
    if not got["to"]:
        return out
    rec = outbox.deliver(id, kind, got["to"], event.get("body") or "", sender=event["from"], payload=payload,
                         made=made, supersedes=got["supersedes"], storage=storage)
    if got["supersedes"]:
        withdraw(got["supersedes"], storage)
    return dict(out, record=rec, owes=_owes(rec))


def withdraw(id, storage=None):
    """A superseded record's marks that were never tried are withdrawn: the older is never typed after the newer (8f).
    A mark already typed stays as it is (it may have been read)."""
    rec = outbox.state(id, storage) or {}
    for to, m in rec.get("marks", {}).items():
        if m["state"] in OWED:
            outbox.mark(id, to, Mark.WITHDRAWN, storage=storage)


def trying(id, recipient, terminal, storage=None):
    """Right before the paste: the try claimed on its mark, `unknown` (a try made whose result isn't known yet), with
    where and when. A pass that dies between the paste and its typed mark leaves it so: never owed, so never typed
    again on its own, and read as Not yet confirmed (communication.md G3: Send again is someone's deliberate act). A
    mark that failed before goes back to pending first (Send again), as the marks only move forward."""
    rec = outbox.state(id, storage) or {}
    if (rec.get("marks", {}).get(recipient) or {}).get("state") == Mark.FAILED.value:
        outbox.mark(id, recipient, Mark.PENDING, storage=storage)
    return outbox.mark(id, recipient, Mark.UNKNOWN, evidence={"trying": {"at": outbox.now(), "to": terminal}},
                       storage=storage)


def untried(id, recipient, storage=None):
    """The paste didn't go after its claim (hc send failed, or the agent wasn't free after all): failed, owed again."""
    return outbox.mark(id, recipient, Mark.FAILED, storage=storage)


def typed(id, recipient, storage=None, **kw):
    """One try into the recipient's terminal, kept on its mark (Not yet confirmed until evidence: outbox.typed)."""
    return outbox.typed(id, recipient, storage=storage, **kw)


def terminals(sent, agents):
    """{recipient: its terminal} for each recipient `sent` still owes that is live here."""
    where = {a["address"]: a.get("terminal") for a in agents}
    return {to: where[to] for to in sent["owes"] if where.get(to)}
