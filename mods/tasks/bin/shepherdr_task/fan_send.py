"""Delivery's live fan-out (core rebuild layer 10, part 10d; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d"): one event to its scope, once, recorded before anything is typed. fan_out.py decides who and whether;
this module is its one live caller: it reads the agents here and the records still owed, asks fan_out, and writes the
answer to the conversation store (outbox.deliver), so a send path types only what a record owes.

- agents_of(terminals): herdr-core's live terminals as fan_out's agents ({address, space, task?, terminal}): a task's
  agent by its task's key (worker:SHOP-4, caller.role_of), in the space launch labelled it with (10d part 4).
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
- newest(kind, scope, keys): the newest record of a cause, whatever its marks (a setting keyed by its own change).

Kinds that go through it so far, behind `settlement`: `setting` (the Assistants' setting news,
assistant_settings.settings_pass) and `heads-up` (a worker's base moved and now conflicts, heads_up.py, 10d part 3).
A kind's fan-out scope is read back from its own envelope (SCOPES), never kept beside it."""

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


def _scope_of_task(env):
    """A kind sent to one task names it in its `re`, its task's conversation (task:<key>, or task:<key>.2 for a start
    that replaced one never tried): a heads-up's."""
    return {"task": str(env.get("re") or "").partition(":")[2].split(".")[0]}


SCOPES = {Kind.SETTING.value: _scope_of_setting,   # how each kind's record names its scope
          Kind.HEADS_UP.value: _scope_of_task}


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
        # a task's agent: its space from launch's own label (shepherdr.task.space), its task by its key, as its
        # address names it (caller.task_of: the label carries the list's own key)
        space = (labels.get("shepherdr.coordinator.space") or labels.get("shepherdr.space")
                 or labels.get("shepherdr.task.space"))
        a = {"address": who, "space": space, "terminal": k["address"]}
        if labels.get("shepherdr.task") and not who.startswith("assistant:"):
            a = {"address": who, "space": space, "task": who.partition(":")[2], "terminal": k["address"]}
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


def newest(kind, scope, keys, storage=None):
    """The newest record of `kind` for this scope whose payload holds these coalesce keys' values, whatever its marks
    -> (its id, its envelope), else None. A setting's record is keyed by its own change (10d part 3): the same words as
    its newest record are that change, whatever the file's revision moved for."""
    scope_of = SCOPES[str(kind)]
    for mid, env, _marks in reversed(outbox.of_kind(kind, storage)):
        p = env.get("payload") or {}
        if scope_of(env) == scope and all(p.get(k) == v for k, v in keys.items()):
            return mid, env
    return None


def _never_tried(rec):
    """Every mark withdrawn, none ever tried: the record was taken back before anyone could have read it."""
    marks = (rec or {}).get("marks", {}).values()
    return bool(marks) and all(m["state"] == Mark.WITHDRAWN.value and not (m.get("evidence") or {}).get("tries")
                               and not (m.get("evidence") or {}).get("trying") for m in marks)


def _owes(rec):
    return [to for to, m in (rec or {}).get("marks", {}).items() if m["state"] in OWED]


def send(event, agents, *, id, made=None, storage=None):
    """One event recorded once for everyone in its scope it reaches (fan_out) -> {record, same, supersedes, refused,
    owes}. id: its natural key (a retry passes the same): one recorded under it already is that record, whatever its
    words now (a heads-up names the base's newest, which moves while its collision stays the same). re: the
    conversation it names (a heads-up's task, required by the contract). Nothing is typed here: the caller types
    each of `owes`."""
    kind = event["kind"]
    had, base, n = outbox.state(id, storage), id, 1
    while had is not None and _never_tried(had):
        # withdrawn before any try (a newer record of its cause superseded it): the cause back again is told anew,
        # under the next id of its key (as a carried question's .2), never taken as told (the review's blocker)
        n += 1
        id = f"{base}.{n}"
        had = outbox.state(id, storage)
    if had is not None:
        return {"record": had, "same": id, "supersedes": None, "refused": None, "owes": _owes(had)}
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
    rec = outbox.deliver(id, kind, got["to"], event.get("body") or "", event.get("re"), sender=event["from"],
                         payload=payload, made=made, supersedes=got["supersedes"], storage=storage)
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


def withdraw_open(kind, scope, storage=None):
    """Every record of `kind` still owed in this scope, its untried marks withdrawn (10d part 5: a held heads-up whose
    collision cleared, or whose task left Working, is never typed after) -> their ids. A try made stays as it is."""
    out = [r["id"] for r in open_of(kind, storage) if r["scope"] == scope]
    for mid in out:
        withdraw(mid, storage)
    return out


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
