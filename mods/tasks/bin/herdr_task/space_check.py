"""Is a schedule's space live on the machine that serves Shepherdr now? (dmalis/shepherdr#563)

A schedule stopped with its space (`space_paused`: the space was archived or removed) comes back only through a check of
that space against the serving machine's own list, read fresh through herdr-core's link (Resume, and Edit moving it to
another space). Its answer is one of:

- live: the space is in the serving machine's list for this machine (the one whose list holds the schedule, where its
  runs start), and not archived there;
- archived: the serving machine's list has it archived (spaces-chat's `archived`, the ids the web app shows that way);
- removed: it isn't in the list, and the list is known to be complete for this machine;
- unknown ("Can't check the space"): anything that leaves this unproven. The record of who serves (shepherdr.host) is
  missing for a machine without a service of its own, or out of date; that machine isn't linked from here or can't be
  reached; its service isn't running or doesn't serve now; the link answered for another core part way through; the
  list isn't there, names this space for a machine the serving one can't name, or this machine's spaces were never
  carried into it; or an archived id with the same id names another machine (an older host's words after Serve from
  moved the data: archived ids are never translated).

Nothing here writes. Reads go through herdr-core's API in Shepherdr's session (carry_over.rpc, guarded like every hc
call), each step a call of its own, so the before and after reads of the link and of the serving machine's own node
record pin the answer to the core that gave it.
"""

from .base import Fail, SESSION

HOST_DOC, NODE_DOC, DOC = "shepherdr.host", "shepherdr.node", "shepherdr"
NODE_STALE_MS = 3 * 60_000  # core/host.js NODE_STALE: an older node record says its service is gone
TIMEOUT_S = 20


def rpc(calls):
    """herdr-core's API in Shepherdr's session (the one seam tests fake): [(method, params)] -> each result or {"error"}."""
    from .carry_over import rpc as session_rpc
    return session_rpc(SESSION, calls, timeout=TIMEOUT_S)


def failed(x):
    return not isinstance(x, dict) or ("error" in x and len(x) == 1)


def _why(x):
    e = (x or {}).get("error") if isinstance(x, dict) else None
    e = e if isinstance(e, dict) else {}
    return str(e.get("message") or (e.get("data") or {}).get("kind") or "no answer")[:160]


class Unknown(Exception):
    pass


def _links(ml):
    if failed(ml):
        raise Unknown(f"herdr-core here didn't list its machines ({_why(ml)})")
    return {str(m["name"]): {"id": m.get("id"), "state": m.get("state")} for m in ml.get("machines") or []
            if isinstance(m, dict) and m.get("name") and not m.get("temporary")}


def _record(d):
    v = None if failed(d) else d.get("value")
    return v if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"] and isinstance(v.get("at"), (int, float)) else None


def whoami():
    """This machine's herdr-core {id, name} in Shepherdr's session."""
    [st] = rpc([("server.status", {})])
    core = (st or {}).get("core") if not failed(st) else None
    if not isinstance(core, dict) or not core.get("id"):
        raise Fail(f"herdr-core here didn't say who it is ({_why(st)}).")
    return {"id": str(core["id"]), "name": str(core.get("name") or "")}


def named_here(machine, me):
    """The herdr-core id a machine name stands for in the serving machine's words (the web app's "vm/sp1"), or None."""
    try:
        ml, here = rpc([("machine.list", {}), ("doc.get", {"name": HOST_DOC})])
        links, rec = _links(ml), _record(here)
        if not rec or rec["id"] == me:
            return (links.get(machine) or {}).get("id")
        on = next((n for n, m in links.items() if m.get("id") == rec["id"] and m.get("state") == "connected"), None)
        if not on:
            return None
        [node] = rpc([("doc.get", {"name": NODE_DOC, "on": on})])
        v = None if failed(node) else node.get("value")
        if not isinstance(v, dict) or v.get("id") != rec["id"] or not isinstance(v.get("links"), dict):
            return None
        return v["links"].get(machine)
    except (Unknown, Fail):
        return None


def check(space, now_ms):
    """{"state": "live"|"archived"|"removed"|"unknown", "why": words, "name": the space's name or None, "host": the
    serving machine as named here (None: this one)} for `space` (a bare id) of this machine."""
    try:
        return _check(str(space), now_ms)
    except Unknown as e:
        return {"state": "unknown", "why": str(e), "name": None, "host": None}
    except Fail as e:
        return {"state": "unknown", "why": str(e).rstrip("."), "name": None, "host": None}


def _check(space, now_ms):
    st, ml, here_rec = rpc([("server.status", {}), ("machine.list", {}), ("doc.get", {"name": HOST_DOC})])
    core = (st or {}).get("core") if not failed(st) else None
    if not isinstance(core, dict) or not core.get("id"):
        raise Unknown(f"herdr-core here didn't say who it is ({_why(st)})")
    me, links = str(core["id"]), _links(ml)
    rec = _record(here_rec)
    if failed(here_rec):
        raise Unknown(f"this machine's record of which machine serves Shepherdr couldn't be read ({_why(here_rec)})")
    host = rec["id"] if rec else me
    on = None
    if host != me:
        on = next((n for n, m in links.items() if m.get("id") == host), None)
        if on is None:
            raise Unknown("this machine has no link to the machine that serves Shepherdr, so it can't read its list of spaces")
        if links[on].get("state") != "connected":
            raise Unknown(f"{on}, the machine that serves Shepherdr, can't be reached now")
    at = {"on": on} if on else {}
    where = on or "this machine"
    # a newer record on any machine linked from here: this one's is out of date (Serve from moved while it was away)
    connected = [n for n, m in links.items() if m.get("state") == "connected" and n != on]
    others = rpc([("doc.get", {"name": HOST_DOC, "on": n}) for n in connected]) if connected else []
    newer = [r for r in map(_record, others) if r and r["id"] != host and (not rec or r["at"] > rec["at"])]
    if newer:
        raise Unknown("another machine says Shepherdr is served from somewhere else now, and this machine's record "
                      "hasn't caught up")
    [node1] = rpc([("doc.get", {"name": NODE_DOC, **at})])
    doc, their_rec = rpc([("doc.get", {"name": DOC, **at}), ("doc.get", {"name": HOST_DOC, **at})])
    node2, ml2 = rpc([("doc.get", {"name": NODE_DOC, **at}), ("machine.list", {})])
    for x in (node1, doc, their_rec, node2):
        if failed(x):
            raise Unknown(f"{where} didn't answer ({_why(x)})")
    if on and (_links(ml2).get(on) or {}).get("id") != host:
        raise Unknown(f"the link to {on} changed while checking")
    n1, n2 = node1.get("value"), node2.get("value")
    if not (isinstance(n1, dict) and isinstance(n2, dict) and n1.get("id") == host and n2.get("id") == host):
        raise Unknown(f"Shepherdr's service on {where} didn't say it is the machine that serves" if on or rec else
                      "no machine is named as serving Shepherdr, and its service doesn't run here")
    if not n2.get("serving") or now_ms - (n2.get("at") or 0) >= NODE_STALE_MS:
        raise Unknown(f"Shepherdr's service on {where} isn't running, or doesn't serve now")
    theirs = _record(their_rec)
    if on and not theirs or theirs and theirs["id"] != host:
        raise Unknown(f"{where} doesn't agree that it serves Shepherdr")
    return _decide(space, doc.get("value"), n2, me, host, on)


def _decide(space, value, node, me, host, on):
    value = value if isinstance(value, dict) else {}
    spaces = value.get("spaces")
    if not isinstance(spaces, list):
        raise Unknown("the serving machine's list of spaces isn't there")
    names = {str(k): str(v) for k, v in (node.get("links") or {}).items()} if isinstance(node.get("links"), dict) else {}

    def owner(machine):
        """The herdr-core id a machine name in the serving machine's words stands for (None: it can't say)."""
        if machine in (None, "", "local"):
            return host
        if isinstance(machine, str) and machine.startswith("@"):
            return machine[1:] or None
        return names.get(machine) if isinstance(machine, str) else None

    mine = None if me == host else next((n for n, i in names.items() if i == me), None)
    places = {space} if me == host else {f"@{me}/{space}"} | ({f"{mine}/{space}"} if mine else set())
    member, unclear = None, False
    for x in spaces:
        if not isinstance(x, dict) or str(x.get("id")) != space:
            continue
        o = owner(x.get("machine"))
        if o == me:
            member = x
        elif o is None:
            unclear = True
    bar = value.get("spaces-chat")
    archived = bar.get("archived") if isinstance(bar, dict) else None
    archived = [str(x) for x in archived] if isinstance(archived, list) else []
    name = (member or {}).get("name") or None
    out = {"name": name, "host": on}
    if places & set(archived):
        return {**out, "state": "archived", "why": "it is archived"}
    look_alike = [x for x in archived if x.split("/")[-1] == space]
    if look_alike:
        raise Unknown(f"the serving machine's archived spaces name {look_alike[0]}, which may be this space in another "
                      "machine's words")
    if member:
        return {**out, "state": "live", "why": "it is live"}
    if unclear:
        raise Unknown("the serving machine's list names this space for a machine it can't name")
    # absent: removed only when this machine's spaces are known to be in the list (the serving machine's own, or ones it
    # carried over from this machine: spaces.imported, in its words)
    imported = value.get("spaces.imported")
    imported = imported if isinstance(imported, list) else []
    if me != host and not (mine and mine in imported):
        raise Unknown("the serving machine's list doesn't hold this machine's spaces yet")
    return {**out, "state": "removed", "why": "it was removed"}
