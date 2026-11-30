"""Which stalls happened, how long each lasted and how it ended (dmalis/shepherdr#536, "Stall history").

The quiet stall view (stalls.py) keeps only the stalls of now. This keeps every stall episode the same news pass found,
so "Work never stalls unseen" (#438) can be measured: `shepherdr-task stalls --since 7d` counts them by kind, with their
time to resolve and the longest ones.

- **What it records** is only what stall_of() already found in news_pass, plus what that pass already read of the task
  (its status, its archived flag, its wait's answer): no heuristic of its own, no hc call, no task-list write.
- **An episode** is one task stalled with one kind of mark ("quiet" or "late") over consecutive passes. A newer mark of
  the same kind is the same episode; another kind ends it and opens the next, and so does archiving the task (it
  can read quiet after, its worker's background work still going: then it never opens again). After a hole in the
  record (GAP_MS), the same mark is the same episode; anything else ends it "unseen" at its last sighting. Its record: the task's key
  ("<slug>#<id>"), its title, the kind, the newest mark, first seen, last seen (kept to within LAST_MS) and, once it
  ended, when and how (ENDS).
- **Two files** in `.stall-view/` beside the view's: `open.json` holds the episodes still open, and `history.json` the
  ended ones, appended once each and never changed after. Each is written atomically (a temp file, then a rename), and
  only when it changed. history.json is written before open.json, and an episode already in it is never added again,
  so a crash between the two can't count one twice.
- **Bounded:** at most HISTORY_MAX ended episodes, none ended over KEEP_MS ago, at most OPEN_MAX open ones, titles cut
  to TITLE characters; history.json is written under WRITE_BYTES (its oldest go first), and a file is read only up to
  BYTES, so a write never replaces a history it couldn't read. The command measures an open episode no pass saw for
  GAP_MS (its list unread) to its last sighting, as unseen.
- **Never holds up the news:** news_pass calls record() last, inside a try, after the news and the stall view are saved.
- Switched off (plugin `stalls`) it records nothing, and `shepherdr-task stalls` says so.
"""
import json
import os
import statistics

from . import wait_record
from .base import now, plugin_off, STORE

FOLDER = os.path.join(STORE, ".stall-view")
OPEN = os.path.join(FOLDER, "open.json")
HISTORY = os.path.join(FOLDER, "history.json")
VERSION = 1
HISTORY_MAX = 2000                 # ended episodes kept (a busy week has tens)
KEEP_MS = 30 * 24 * 3600_000       # an episode ended longer ago than this goes
OPEN_MAX = 200                     # as stalls.MAX: one per task stalled now
TITLE = 80
BYTES = 1024 * 1024                # the most a file is read; HISTORY_MAX entries of ~250 bytes fit well under it
WRITE_BYTES = BYTES * 9 // 10      # the most history.json is written (rotate()): long titles in another script fit too
LAST_MS = 60_000                   # last seen is saved again at most this often while an episode stays open
GAP_MS = 30 * 60_000               # no pass saw an open episode this long (the scheduler down, the plugin off): its
                                   # record has a hole: unless its mark is the same after it, it ends "unseen" at its
                                   # last sighting (and a new one opens if it is still stalled)

# How an episode ended, as stored, and as the command says it
ENDS = {"answered": "answered",        # its wait or ask was answered (shepherdr-task answer) while it was stalled
        "worked": "worked again",      # its agent did something again (or reported progress: a newer mark of a late one)
        "quiet": "went quiet",         # a late one whose agent then went quiet: the quiet one is its own episode
        "waiting": "waiting",          # it waits on someone now (a reply, a prompt, a stop)
        "ready": "ready",
        "done": "done",
        "archived": "archived",        # archived, or gone from its task list
        "unseen": "unseen",            # no pass saw it for GAP_MS: how it ended isn't known
        "open": "still open"}


def kind_of(mark):
    return str(mark).split(":", 1)[0]


def seen(t, v):
    """What news_pass already knows of a task it looked at, for an episode of it that ends now: (end, answered at, title).
    end is its status in ENDS's words; answered at the time its wait or ask was answered, else None."""
    if t.get("archived"):
        end = "archived"
    else:
        end = {"working": "worked", "needs": "waiting", "ready": "ready", "merging": "ready", "done": "done"}.get(
            v.get("status"), "waiting")
    w = t.get("wait") if isinstance(t.get("wait"), dict) else None
    a = t.get("ask") if isinstance(t.get("ask"), dict) else {}
    out = a.get("outcome") if isinstance(a.get("outcome"), dict) else {}
    times = [(wait_record.answered(w) or {}).get("at")]
    if out.get("how") in ("answered", "settled"):
        times.append(out.get("at"))
    times = [x for x in times if isinstance(x, (int, float))]
    return end, (max(times) if times else None), str(t.get("title") or "")[:TITLE]


def _read(path, empty):
    try:
        with open(path, "rb") as f:
            text = f.read(BYTES + 1)
        if len(text) > BYTES:
            return empty
        d = json.loads(text)
        return d if isinstance(d, dict) else empty
    except (OSError, ValueError):
        return empty


def load_open():
    d = _read(OPEN, {})
    o = d.get("open")
    return {k: v for k, v in o.items() if isinstance(v, dict)} if isinstance(o, dict) else {}


def load_history():
    d = _read(HISTORY, {})
    e = d.get("episodes")
    return [x for x in e if isinstance(x, dict)] if isinstance(e, list) else []


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _ended(key, ep, at, end):
    return {"key": key, "title": ep.get("title") or "", "kind": ep.get("kind"), "mark": ep.get("mark"),
            "first": ep.get("first"), "last": ep.get("last"), "ended": at, "end": end}


def step(opened, found, read, unknown, looked, at):
    """One news pass over the open episodes: (open now, the ones that ended). found: {key: (mark, words)}, stall_of's;
    read: the slugs of the lists this pass read; unknown: the keys herdr-core couldn't be asked about (left as they were);
    looked: {key: seen()} for every task this pass looked at. Pure: the files are record()'s."""
    opened = {k: dict(v) for k, v in opened.items()}
    ended = []
    for key, ep in list(opened.items()):
        last = ep.get("last") if isinstance(ep.get("last"), (int, float)) else 0
        if key.split("#", 1)[0] not in read or key in unknown:
            if at - last > KEEP_MS:  # a list no pass reads any more
                ended.append(_ended(key, ep, last, "unseen"))
                del opened[key]
            continue
        s = found.get(key)
        if (looked.get(key) or ("",))[0] == "archived":  # archived while stalled: ended, whatever its mark says now
            ended.append(_ended(key, ep, at, "archived"))
            del opened[key]
            continue
        if at - last > GAP_MS and not (s and str(s[0]) == ep.get("mark")):
            # a hole in the record (the scheduler down, the plugin off) and something changed in it: how and when it
            # ended isn't known. The same mark after it is the same stall: nothing happened meanwhile.
            ended.append(_ended(key, ep, last, "unseen"))
            del opened[key]
            if not s:
                continue
        elif s and kind_of(s[0]) == ep.get("kind"):
            if str(s[0]) != ep.get("mark"):
                ep["mark"] = str(s[0])
                ep["last"] = at
            elif at - last >= LAST_MS:
                ep["last"] = at
            continue
        if key not in opened:
            continue  # ended unseen above; a new episode opens below
        if s:  # still stalled, another kind: late then quiet, or quiet then active again but past its time
            end = "quiet" if kind_of(s[0]) == "quiet" else "worked"
        else:
            end, answered, _ = looked.get(key) or ("archived", None, "")
            if end != "archived" and answered and answered >= (ep.get("first") or 0):
                end = "answered"
        ended.append(_ended(key, ep, at, end))
        del opened[key]
    for key, (mark, _words) in found.items():
        if key not in opened and (looked.get(key) or ("",))[0] != "archived":
            opened[key] = {"kind": kind_of(mark), "mark": str(mark), "first": at, "last": at,
                           "title": (looked.get(key) or ("", None, ""))[2]}
    opened = dict(sorted(opened.items(), key=lambda kv: -(kv[1].get("first") or 0))[:OPEN_MAX])
    return opened, ended


def rotate(episodes, at):
    """The newest HISTORY_MAX, none ended over KEEP_MS ago, and the whole file under WRITE_BYTES (a title in another
    script is several bytes a character): never more than load() reads, so a write never drops what it can't read."""
    kept = [e for e in episodes if isinstance(e.get("ended"), (int, float)) and at - e["ended"] <= KEEP_MS]
    kept = sorted(kept, key=lambda e: e["ended"])[-HISTORY_MAX:]
    while kept and len(json.dumps({"version": VERSION, "episodes": kept}).encode()) > WRITE_BYTES:
        kept = kept[max(1, len(kept) // 10):]  # the oldest tenth goes
    return kept


def record(found, read, unknown, looked):
    """Keeps this pass's stall episodes (see step()). Returns how many ended now, or None when switched off."""
    if plugin_off("stalls"):
        return None
    at = now()
    old = load_open()
    opened, ended = step(old, found, read, unknown, looked, at)
    if ended:
        history = load_history()
        have = {(e.get("key"), e.get("first")) for e in history}
        new = [e for e in ended if (e["key"], e["first"]) not in have]
        rotated = rotate(history + new, at)
        if new or rotated != history:
            _write(HISTORY, {"version": VERSION, "episodes": rotated})
    if opened != old:
        _write(OPEN, {"version": VERSION, "open": opened})
    return len(ended)


# ---- shepherdr-task stalls ----------------------------------------------------------------------------------------------

UNITS = {"m": 60_000, "h": 3600_000, "d": 24 * 3600_000, "w": 7 * 24 * 3600_000}


def since_ms(text):
    """"7d", "24h", "90m", "2w" as ms; None when it isn't one."""
    t = str(text or "").strip().lower()
    if len(t) < 2 or t[-1] not in UNITS or not t[:-1].isdigit():
        return None
    return int(t[:-1]) * UNITS[t[-1]]


def episodes(since, at):
    """Every episode that was open at some time in the last `since` ms: the ended ones (oldest first), then the open
    ones, each with its length so far ("ms") and "end"."""
    out = [dict(e) for e in load_history() if (e.get("ended") or 0) >= at - since]
    for k, v in sorted(load_open().items(), key=lambda kv: kv[1].get("first") or 0):
        last = v.get("last") if isinstance(v.get("last"), (int, float)) else at
        if last < at - since:
            continue
        # no pass saw it for GAP_MS (its list unread, the scheduler down): measured to its last sighting, as unseen
        gone = at - last > GAP_MS
        out.append({"key": k, **v, "ended": last if gone else None, "end": "unseen" if gone else "open"})
    for e in out:
        e["ms"] = max(0, (e["ended"] or at) - (e.get("first") or at))
    return out


def summary(eps):
    """Counts by kind and by how they ended; the median and longest time to resolve (the ended ones whose end is known);
    the five longest episodes, open ones too."""
    by_kind, by_end = {}, {}
    for e in eps:
        by_kind[e.get("kind") or "?"] = by_kind.get(e.get("kind") or "?", 0) + 1
        by_end[e["end"]] = by_end.get(e["end"], 0) + 1
    resolved = [e["ms"] for e in eps if e["end"] not in ("open", "unseen")]
    return {"episodes": len(eps), "by_kind": by_kind, "by_end": by_end, "resolved": len(resolved),
            "median_ms": int(statistics.median(resolved)) if resolved else None,
            "longest_ms": max(resolved) if resolved else None,
            "longest": sorted(eps, key=lambda e: -e["ms"])[:5]}


def length(ms):
    if ms is None:
        return "-"
    m = round(ms / 60_000)
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if m else f"{h} h"


def cmd_stalls(args):
    """shepherdr-task stalls [--since 7d] [--json]: which stalls happened, read only."""
    since = since_ms(args.since)
    if since is None:
        from .base import Fail
        raise Fail(f"--since takes a length like 7d, 24h, 90m or 2w, not {args.since!r}.")
    if plugin_off("stalls"):
        if args.json:
            print(json.dumps({"off": True}))
        else:
            print("The stall view is off (Settings › Plugins › Stalls): no stall history is kept.")
        return 0
    at = now()
    s = summary(episodes(since, at))
    if args.json:
        print(json.dumps({"since": args.since, **s}))
        return 0
    if not s["episodes"]:
        print(f"No stalls in the last {args.since}.")
        return 0
    kinds = ", ".join(f"{n} {k}" for k, n in sorted(s["by_kind"].items(), key=lambda kv: -kv[1]))
    ends = ", ".join(f"{n} {ENDS.get(k, k)}" for k, n in sorted(s["by_end"].items(), key=lambda kv: -kv[1]))
    print(f"Stalls in the last {args.since}: {s['episodes']} ({kinds})")
    print(f"How they ended: {ends}")
    print(f"Time to resolve: median {length(s['median_ms'])}, longest {length(s['longest_ms'])}"
          f" ({s['resolved']} resolved)")
    print("Longest:")
    for e in s["longest"]:
        name = f"{e.get('title') or e['key']} ({e['key']})" if e.get("title") else e["key"]
        print(f"  {length(e['ms']):>12}  {e.get('kind') or '?':<5}  {ENDS.get(e['end'], e['end']):<12}  {name}")
    return 0
