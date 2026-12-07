"""An Assistant's old addresses (dmalis/shepherdr#1172): which space each Assistant terminal served, kept after it ends.

A space's Assistant is started again under a new terminal (a restart, an exit, a crash), and herdr-core forgets the old
one (`hc rm`, or later on its own). A message still addressed to the old one (a held answer, a reply to its from=, a
tell-assistant to its target) then reached nobody: "no live Assistant", or held as unread for days. This record lets
each of those go to the space's Assistant running now instead.

The reach map's probe sees every live Assistant on every machine it reaches (machines.probe: note), and held_pass sees
the ones it delivers to (note_one). Each is kept by its address: a bare one (t14) for this machine, `<core id>/t14` for
another machine (its core id, the one name that doesn't change with the route). Kept KEEP_MS after it was last seen
live. One record, one writer each pass; readers never need hc."""
import os

from . import durable
from .base import STORE, json_dict, now

FILE = os.path.join(STORE, ".old-addresses.json")   # {address: {"space": id, "at": ms last seen live}}
KEEP_MS = 30 * 86400000


def key(address, core_id=None):
    """The record's key: this machine's address as it is, another machine's behind its core id."""
    return f"{core_id}/{address}" if core_id else str(address)


def note(seen):
    """seen: {key: space} of Assistants live now: each kept (or kept longer). Older ones past KEEP_MS go."""
    seen = {k: v for k, v in (seen or {}).items() if k and v}
    if not seen:
        return
    os.makedirs(STORE, exist_ok=True)
    with durable.Lock(FILE + ".lock"):
        t = now()
        d = {k: v for k, v in json_dict(FILE).items()
             if isinstance(v, dict) and v.get("space") and t - (v.get("at") or 0) < KEEP_MS}
        if all((d.get(k) or {}).get("space") == v and t - (d[k].get("at") or 0) < 3600000 for k, v in seen.items()):
            return   # nothing new within the hour: no write each pass
        d.update({k: {"space": v, "at": t} for k, v in seen.items()})
        durable.write_json(FILE, d)


def note_one(address, space, core_id=None):
    note({key(address, core_id): space})


def note_graph(graph):
    """The reach map's live Assistants (machines.nodes), each under its key."""
    from .machines import nodes, route_text
    seen = {}
    for n in nodes(graph):
        cid = None if not route_text(n["route"]) else (n["node"].get("core") or {}).get("id")
        if route_text(n["route"]) and not cid:
            continue
        for a in n["node"].get("assistants") or []:
            if a.get("address") and a.get("space"):
                seen[key(a["address"], cid)] = a["space"]
    note(seen)


def space_of(address, core_id=None):
    """The space the Assistant once at this address served, or None (never an Assistant seen here, or long ago)."""
    v = json_dict(FILE).get(key(address, core_id))
    return v.get("space") if isinstance(v, dict) and now() - (v.get("at") or 0) < KEEP_MS else None
