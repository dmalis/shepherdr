"""The stalls news already found, kept for the app to show quietly (dmalis/shepherdr#488, "Quiet stall view").

news_pass() works out stall_of() for every Working task on each tick. This keeps what it found, nothing more:
`.stall-view/stalls.json` in the task store (a folder of its own: a task list is a `<slug>.json` at the store's top,
and a slug never holds a "/", so no list can ever be this file), one entry per task that is stalled now, by its key ("<slug>#<id>"), with stall_of's
own words and the time its mark names. The service reads the file as a cached snapshot (service/stalls.ts), outside
the tick and every task-list lock, so this file is the only thing the stall view ever reads from herdr-task.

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


def load():
    """(stalls, when they were last saved); ({}, 0) when there is no whole file."""
    try:
        with open(STALLS, "rb") as f:
            text = f.read(BYTES + 1)
        if len(text) > BYTES:
            return {}, 0
        d = json.loads(text)
        if isinstance(d, dict) and isinstance(d.get("stalls"), dict):
            return d["stalls"], int(d.get("at") or 0)
    except (OSError, ValueError, TypeError):
        pass
    return {}, 0


def keep(found, read, unknown):
    """Saves the stalls news_pass found, when they changed, and at least every FRESH_MS (so a reader can tell a file
    the tick still keeps from one it left: service/stalls.ts drops an older one). found: {key: (mark, words)}; read:
    the slugs of the lists this pass read; unknown: the keys herdr-core couldn't be asked about."""
    if plugin_off("stalls"):
        return False
    old, at = load()
    stalls = merge(old, found, read, unknown)
    if stalls == old and at and now() - at < FRESH_MS:
        return False
    os.makedirs(os.path.dirname(STALLS), exist_ok=True)
    tmp = f"{STALLS}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as f:
            json.dump({"version": VERSION, "at": now(), "stalls": stalls}, f)
        os.replace(tmp, STALLS)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True
