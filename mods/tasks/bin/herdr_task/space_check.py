"""Is a schedule's space live on the machine that serves Shepherdr now? (dmalis/shepherdr#563)

A schedule stopped with its space (`space_paused`: the space was archived or removed) comes back only through a check of
that space against the serving machine's own list, read fresh through herdr-core's link (Resume, and Edit moving it to
another space). Its answer is one of:

- live: the space is in the serving machine's list for this machine (the one whose list holds the schedule, where its
  runs start), and not archived there;
- archived: the serving machine's list has it archived (spaces-chat's `archived`, the ids the web app shows that way);
- removed: it isn't in the serving machine's own list, and this machine is the serving one (a list on another machine
  can't show that one of this machine's spaces was removed: which of them it holds isn't recorded);
- unknown ("Can't check the space"): anything that leaves this unproven. The record of who serves (shepherdr.host) is
  missing for a machine without a service of its own, or out of date; that machine isn't linked from here or can't be
  reached; its service isn't running or doesn't serve now; the link answered for another core part way through; the
  list isn't there, names this space for a machine the serving one can't name, or this machine's spaces were never
  carried into it; or an archived id with the same id names another machine (an older host's words after Serve from
  moved the data: archived ids are never translated); or a list that may lack what changed after the schedule's stop:
  the host record's `unproven` (Serve from: a move while the host before was offline, carried on by every move after;
  the latest of every record of that host read here) is later than the stop, and the space is missing from the list or
  live in it but made before then.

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
    """Unproven. hint: what to do instead, when trying again later won't help."""

    def __init__(self, why, hint=None):
        super().__init__(why)
        self.hint = hint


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
    """The herdr-core id a machine name stands for in the serving machine's words (the web app's "vm/sp1"), or None when
    it names no machine so. Unknown when those words can't be read now."""
    ml, here = rpc([("machine.list", {}), ("doc.get", {"name": HOST_DOC})])
    links = _links(ml)
    if failed(here):
        raise Unknown(f"this machine's record of which machine serves Shepherdr couldn't be read ({_why(here)})")
    rec = _record(here)
    if not rec or rec["id"] == me:
        return (links.get(machine) or {}).get("id")
    on = next((n for n, m in links.items() if m.get("id") == rec["id"] and m.get("state") == "connected"), None)
    if not on:
        raise Unknown("the machine that serves Shepherdr can't be reached from here now")
    [node] = rpc([("doc.get", {"name": NODE_DOC, "on": on})])
    v = None if failed(node) else node.get("value")
    if not isinstance(v, dict) or v.get("id") != rec["id"] or not isinstance(v.get("links"), dict):
        raise Unknown(f"Shepherdr's service on {on} didn't say how it names machines")
    return v["links"].get(machine)


def check(space, now_ms, stopped_at=None, alias=None):
    """{"state": "live"|"archived"|"removed"|"unknown", "why": words, "name": the space's name or None, "host": the
    serving machine as named here (None: this one)} for `space` (a bare id) of this machine. stopped_at: when the
    schedule stopped with it (0: before that was recorded; a move passes 0: the new space's whole past counts), for
    Resume: a live answer must not predate what the list may lack. alias: the machine name the space was given with ("vm/sp1"): it must still name this machine in the same
    read of the serving machine's words."""
    try:
        return _check(str(space), now_ms, stopped_at, alias)
    except Unknown as e:
        return {"state": "unknown", "why": str(e), "name": None, "host": None, **({"hint": e.hint} if e.hint else {})}
    except Fail as e:
        return {"state": "unknown", "why": str(e).rstrip("."), "name": None, "host": None}


def _check(space, now_ms, stopped_at=None, alias=None):
    st, ml, here_rec = rpc([("server.status", {}), ("machine.list", {}), ("doc.get", {"name": HOST_DOC})])
    core = (st or {}).get("core") if not failed(st) else None
    if not isinstance(core, dict) or not core.get("id"):
        raise Unknown(f"herdr-core here didn't say who it is ({_why(st)})")
    me, my_name, links = str(core["id"]), str(core.get("name") or ""), _links(ml)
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
    if alias is not None and not alias.startswith("@"):
        # its words now: the serving machine's names (this machine's own link names when it serves)
        words = {n: m.get("id") for n, m in _links(ml2).items()} if host == me else (n2.get("links") if isinstance(n2.get("links"), dict) else {})
        bound = words.get(alias)
        if not (bound == me or (bound is None and alias == my_name)):
            raise Unknown(f"the serving machine doesn't name this machine {alias} now")
    out = _decide(space, doc.get("value"), n2, me, host, on)
    # the list may lack what changed before `lost`: a live space it shows, or one it doesn't have, says nothing about a
    # stop before then (only an archive it does show stands). The most cautious of every record of this host read here
    lost = _latest([rec, theirs, *map(_record, others)], host)
    if _gap(out["state"], stopped_at, out.get("made"), lost):
        raise Unknown("Shepherdr moved to the machine that serves it while the machine before may have been offline, "
                      "and its list of spaces may not hold what changed there, this space's archive or removal "
                      "included", hint="newer")
    out["seen"] = {"on": on, "host": host, "at": rec["at"] if rec else None,
                   "recs": [_seen(rec)] + ([_seen(theirs)] if on else []),
                   "state": out["state"], "stopped_at": stopped_at, "made": out.get("made"), "lost": lost}
    return out


def _latest(records, host):
    """The latest cut of these host records naming `host` (None: none has a gap)."""
    return max((c for c in (_cutoff(r) for r in records if r and r["id"] == host) if c is not None), default=None)


def _gap(state, stopped_at, made, lost):
    """Whether this answer can't stand for a stop before the list's cut: a space live in it but made before then, or
    one it doesn't have."""
    if state not in ("live", "removed") or stopped_at is None or lost is None or stopped_at >= lost:
        return False
    return not (state == "live" and isinstance(made, (int, float)) and made >= lost)


def _cutoff(r):
    """A host record's `unproven` (None: no gap), or for a record from before it was kept, its own time."""
    if "unproven" not in r:
        return r["at"]
    u = r["unproven"]
    return u if isinstance(u, (int, float)) and not isinstance(u, bool) else None


def _seen(r):
    return [r["id"], r["at"]] if r else None


def still(seen):
    """Inside the list's lock, before a save: the record of which machine serves Shepherdr is still the one checked (a
    Serve from meanwhile may have brought a list without that space), here and on the serving machine, the link to it
    names the same core, no machine linked from here says another one serves since, and no record of the serving
    machine read now (one that came back meanwhile) names a cut the answer can't stand for. Else Fail."""
    reqs = [("doc.get", {"name": HOST_DOC})] + ([("doc.get", {"name": HOST_DOC, "on": seen["on"]})] if seen["on"] else [])
    got = rpc(reqs + [("machine.list", {})])
    ml, got = got[-1], got[:-1]
    bad = any(failed(x) for x in got) or [_seen(_record(x)) for x in got] != seen["recs"] or failed(ml)
    if not bad:
        links = _links(ml)
        bad = bool(seen["on"]) and (links.get(seen["on"]) or {}).get("id") != seen["host"]
        connected = [n for n, m in links.items() if m.get("state") == "connected" and n != seen["on"]]
        others = list(map(_record, rpc([("doc.get", {"name": HOST_DOC, "on": n}) for n in connected]))) if connected and not bad else []
        bad = bad or any(r and r["id"] != seen["host"] and (seen["at"] is None or r["at"] > seen["at"]) for r in others)
        lost = max((c for c in (seen["lost"], _latest(others, seen["host"])) if c is not None), default=None)
        bad = bad or _gap(seen["state"], seen["stopped_at"], seen["made"], lost)
    if bad:
        raise Fail("Shepherdr's serving machine changed, or couldn't be read again, while the space was checked, so nothing "
                   "was changed: try again")


def replaced(core, run, now_ms):
    """Whether the Shepherdr service on that herdr-core (its id) runs as another process than `run` now, so what `run`
    opened can no longer finish: its node record, read fresh here or over a connected link, is alive and names another
    run. Anything less (no link, no answer, a stale record, no run in it, the same run) is no proof: False."""
    try:
        st, ml = rpc([("server.status", {}), ("machine.list", {})])
        me = ((st or {}).get("core") or {}).get("id") if not failed(st) else None
        if not me:
            return False
        at = {}
        if core != me:
            on = next((n for n, m in _links(ml).items() if m.get("id") == core and m.get("state") == "connected"), None)
            if not on:
                return False
            at = {"on": on}
        [node] = rpc([("doc.get", {"name": NODE_DOC, **at})])
    except Exception:  # anything unread is no proof
        return False
    v = None if failed(node) else node.get("value")
    return (isinstance(v, dict) and v.get("id") == core and isinstance(v.get("run"), str) and bool(v["run"])
            and v["run"] != run and isinstance(v.get("at"), (int, float)) and now_ms - v["at"] < NODE_STALE_MS)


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
    out = {"name": name, "host": on, "made": (member or {}).get("at")}
    # archived: in the list and named archived (Archive keeps a space in the list; Remove takes it out and may leave its
    # archived id behind, so an id there alone says nothing)
    if member:
        if places & set(archived):
            return {**out, "state": "archived", "why": "it is archived"}
        look_alike = [x for x in archived if x.split("/")[-1] == space and x not in places]
        if look_alike:
            raise Unknown(f"the serving machine's archived spaces name {look_alike[0]}, which may be this space in "
                          "another machine's words")
        return {**out, "state": "live", "why": "it is live"}
    if unclear:
        raise Unknown("the serving machine's list names this space for a machine it can't name")
    # absent: removed only from the serving machine's own list. Another machine's list carries this machine's spaces
    # over under a name an older core may have had, and keeps no record of which of them it holds: absence there proves
    # nothing
    if me != host:
        raise Unknown("the serving machine's list doesn't have it, and it can't show that a space of this machine was "
                      "removed", hint="move it to a live space")
    return {**out, "state": "removed", "why": "it was removed"}
