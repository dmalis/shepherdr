"""The stalls news already found, kept for the app to show quietly (dmalis/shepherdr#488, "Quiet stall view").

news_pass() works out stall_of() for every Working task on each tick. This keeps what it found, nothing more:
`.stall-view/stalls.json` in the task store (a folder of its own: a task list is a `<slug>.json` at the store's top,
and a slug never holds a "/", so no list can ever be this file), one entry per task that is stalled now, by its key ("<slug>#<id>"), with stall_of's
own words and the time its mark names. The service reads the file as a cached snapshot (service/stalls.ts), outside
the tick and every task-list lock, so this file is the only thing the stall view ever reads from shepherdr-task.

- Nothing new is worked out here: no heuristic, no hc call, no task-list write.
- Written atomically (a temp file, then a rename), and only when it changed, so a reader never sees half of one.
- Bounded: at most MAX entries, each word cut to WORDS characters; an old file is read only up to BYTES.
- Saved last in news_pass, after the news file and its outbox: slow or failing, it never holds up what was sent.
- A failure here never stops the news (news_pass calls keep() inside a try).
- Switched off (plugin `stalls` in this machine's plugins_off) it writes nothing; a file left behind goes stale and the
  service drops it."""
import json
import os

from .base import now, plugin_off, STORE

STALLS = os.path.join(STORE, ".stall-view", "stalls.json")
WAITS = os.path.join(STORE, ".stall-view", "waits.json")  # every overdue wait, unbounded: `shepherdr-task overdue` (overdue.py)
VERSION = 1
MAX = 200
WORDS = 200
BYTES = 128 * 1024     # the largest whole file (service/stalls.ts STALLS_MAX): MAX entries of WORDS fit well under it
FRESH_MS = 5 * 60000   # saved again at least this often while the tick runs (service/stalls.ts STALE_MS is 3 times it)


def entry(stall):
    """stall_of()'s (mark, words) as kept: its words, and since when ("quiet:<ms>", "late:<ms>")."""
    mark, words = stall
    try:
        since = int(str(mark).split(":", 1)[1])
    except (IndexError, ValueError):
        since = None
    return {"mark": str(mark), "words": str(words)[:WORDS], "since": since}


def merge(old, found, read, unknown):
    """The stalls now: those found this pass, plus the old ones of lists this pass didn't read (another folder's,
    in a pass for one folder) or of tasks herdr-core couldn't be asked about (unknown: kept as they were)."""
    out = {k: v for k, v in (old or {}).items()
           if isinstance(v, dict) and (k.split("#", 1)[0] not in read or k in unknown)}
    out.update({k: entry(s) for k, s in found.items()})
    return dict(sorted(out.items(), key=lambda kv: -(kv[1].get("since") or 0))[:MAX])


def load(waits=False):
    """(stalls, when they were last saved); ({}, 0) when there is no whole file. waits: (stalls, at, waits), with the
    overdue waits kept beside them (overdue.py; {} in a file from before them)."""
    try:
        with open(STALLS, "rb") as f:
            text = f.read(BYTES + 1)
        if len(text) <= BYTES:
            d = json.loads(text)
            if isinstance(d, dict) and isinstance(d.get("stalls"), dict):
                w = d.get("waits") if isinstance(d.get("waits"), dict) else {}
                return (d["stalls"], int(d.get("at") or 0)) + ((w,) if waits else ())
    except (OSError, ValueError, TypeError):
        pass
    return ({}, 0, {}) if waits else ({}, 0)


def keep(found, read, unknown, waits=None):
    """Saves the stalls news_pass found, when they changed, and at least every FRESH_MS (so a reader can tell a file
    the tick still keeps from one it left: service/stalls.ts drops an older one). found: {key: (mark, words)}; read:
    the slugs of the lists this pass read; unknown: the keys herdr-core couldn't be asked about. waits: the overdue
    waits this pass found (overdue.Found, dmalis/shepherdr#597), kept beside them; None keeps the file's as they were."""
    if plugin_off("stalls"):
        return False
    from .overdue import PER, bounded, merge as merge_waits
    old, at, old_waits = load(waits=True)
    every_old, every_at = load_all()
    stalls = merge(old, found, read, unknown)
    if waits is not None:
        # from every wait kept, so one past the app's bound keeps its first sighting too
        every = merge_waits(every_old if every_at else old_waits, waits, read, unknown, now())
        if every != every_old or not every_at or now() - every_at >= FRESH_MS:
            # the full list never holds up the app's (a full disk, a quota): the old one stays, and the pass says so
            try:
                write(WAITS, json.dumps({"version": VERSION, "at": now(), "waits": every}))
            except (OSError, TypeError, ValueError) as e:
                said = f"every overdue wait wasn't saved ({type(e).__name__}: {e}); shepherdr-task overdue shows the last list"
                waits.error = "; ".join(x for x in (getattr(waits, "error", None), said) if x)
        kept = bounded(every, PER, now())
    else:
        kept = old_waits
    if stalls == old and kept == old_waits and at and now() - at < FRESH_MS:
        return False
    def text():
        return json.dumps({"version": VERSION, "at": now(), "stalls": stalls, **({"waits": kept} if kept else {})})
    out = text()
    # a file over BYTES is read as none at all: each space's newest waits give way first, counted (overdue.bounded);
    # every one stays in WAITS
    per = PER
    while len(out) > BYTES and kept:
        per = per * 3 // 4
        kept = bounded(kept, per, now()) if per else {}
        out = text()
    write(STALLS, out)
    return True


def write(path, text):
    """Whole or not at all: a temp file, then a rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_all():
    """(every overdue wait kept, when it was saved); ({}, 0) when there is no whole file. Read only by shepherdr-task
    overdue and keep(), never by the service (its reads stay bounded: STALLS)."""
    try:
        with open(WAITS) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("waits"), dict):
            return d["waits"], int(d.get("at") or 0)
    except (OSError, ValueError, TypeError):
        pass
    return {}, 0
