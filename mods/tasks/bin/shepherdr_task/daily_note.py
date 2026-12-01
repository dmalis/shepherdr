"""dmalis/shepherdr#730, slice 4: the daily note. Once a day per repo, one message in that repo's Assistant chat about
the day before: what merged and how, what was deferred (with its follow-up), and what went on hold. Built only from what
the tasks already keep: their landing records (`landings`, landing.record), follow-ups (`follow_ups`) and holds
(`on_hold`). Nothing to tap, and nothing on a day with nothing to say.

- **When:** the scheduler's first pass after SEND_HOUR local time sends the day before's note (daily_pass, from the
  tick). A repo whose Assistant isn't live then gets it at a later pass that day; a day not sent by the next is dropped
  (only the newest finished day is ever sent, so a machine that was off never catches up with a pile).
- **Where:** only to the live Assistant of a space on that repo (one on a subfolder counts: assistant_for); with none,
  the note waits. Never to another project's Assistant.
- **Once:** STATE keeps each repo's day and the note's mark (held_marks), written before the send and put back if the
  send fails. A note whose hold was lost before it reached the Assistant (its terminal gone, the hold run out) goes
  again, that day, to the repo's Assistant then (switch_offer.delivery, at most TRIES in all); once delivered it is done.
- **The setting** "Daily note" (`tasks.daily_note`, on by default): the repo's, then Everywhere's.
- **A red main:** a merge's landing record keeps how long its task waited on its red base branch (`red_wait_ms`,
  systemic's holds and When main breaks', a stretch counted once: landing.red_wait). Reverts (`reverted` on a landing
  record) have their line too; nothing writes it yet.
"""

import json
import os
import time
import types
from datetime import date, datetime, timedelta

from .base import STORE, now

KEY = "daily_note"
DEFAULT = True
SEND_HOUR = 8
STATE = os.path.join(STORE, ".daily-note.json")
MAX_LINES = 30   # a note never grows past this many task lines: the rest is counted


# ---- the day -------------------------------------------------------------------------------------------------------

def day_of(ms):
    return datetime.fromtimestamp(ms / 1000).date().isoformat()


def bounds(day):
    """The day's local start and end, in ms."""
    d = date.fromisoformat(day)
    start = time.mktime(datetime(d.year, d.month, d.day).timetuple())
    nxt = d + timedelta(days=1)
    return int(start * 1000), int(time.mktime(datetime(nxt.year, nxt.month, nxt.day).timetuple()) * 1000)


def due_day(at=None):
    """The day whose note is due at `at` (ms): yesterday, once it is SEND_HOUR here; else None."""
    t = datetime.fromtimestamp((at if at is not None else now()) / 1000)
    return (t.date() - timedelta(days=1)).isoformat() if t.hour >= SEND_HOUR else None


# ---- what the day had ----------------------------------------------------------------------------------------------

def _within(ms, lo, hi):
    return isinstance(ms, (int, float)) and lo <= ms < hi


def merged_on(t, lo, hi):
    """The task's landing record if it merged within [lo, hi) (its done time, else its record's), else None."""
    if not t.get("merged"):
        return None
    recs = [r for r in t.get("landings") or [] if isinstance(r, dict)]
    rec = recs[-1] if recs else None
    at = t.get("done_at") or (rec or {}).get("at")
    return (rec or {}) if _within(at, lo, hi) else None


def _title(t):
    return " ".join(str(t.get("title") or "a task").split())[:90]


def _pr(t):
    n = (t.get("pr") or {}).get("number")
    return f" (#{n})" if n else ""


def merge_line(t, rec):
    from .landing import BAN_LANDED, BY_WORDS, REVIEW_WORDS, deferred_words
    by = {"agent": "an agent's Merge"}.get(rec.get("by"), BY_WORDS.get(rec.get("by"), "Shepherdr")) if rec else None
    how = []
    if rec.get("review"):
        how.append("review " + REVIEW_WORDS.get(rec["review"], rec["review"]))
    if rec.get("ban_risk"):   # Ban risk: My Assistant decides (dmalis/shepherdr#730)
        how.append(f"ban risk flagged: {rec['ban_risk']}; {BAN_LANDED}")
    if by:
        how.append("merged by " + by)
    wait = rec.get("red_wait_ms")
    if isinstance(wait, (int, float)) and wait >= 60000:
        how.append(f"waited {duration(wait)} on a red main")
    line = f"- Merged: {_title(t)}{_pr(t)}" + (f": {'; '.join(how)}" if how else "")
    out = [line]
    if rec.get("deferred"):
        out.append("  Deferred: " + "; ".join(deferred_words(d) for d in rec["deferred"]))
    if rec.get("reverted"):
        out.append(f"  Reverted: {rec['reverted']}")
    return out


def hold_line(t, lo, hi):
    from .landing import UNDECIDED
    h = t.get("on_hold")
    if not isinstance(h, dict) or not _within(h.get("at"), lo, hi) or t.get("state") == "done":
        return None
    return f"- On hold: {_title(t)}{_pr(t)}: {' '.join(str(h.get('why') or UNDECIDED).split())[:200]}"


def duration(ms):
    m = int(ms // 60000)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def note(d, day):
    """The note for task list d (as read_list gives it) on `day`, or None when the day had nothing to say."""
    lo, hi = bounds(day)
    merges, holds = [], []
    for t in d.get("tasks") or []:
        if not isinstance(t, dict):
            continue
        rec = merged_on(t, lo, hi)
        if rec is not None:
            merges.append((t.get("done_at") or rec.get("at") or 0, merge_line(t, rec)))
        h = hold_line(t, lo, hi)
        if h:
            holds.append((t["on_hold"]["at"], [h]))
    if not merges and not holds:
        return None
    rows = [x for _, x in sorted(merges, key=lambda m: m[0])] + [x for _, x in sorted(holds, key=lambda m: m[0])]
    lines = [line for row in rows[:MAX_LINES] for line in row]
    if len(rows) > MAX_LINES:
        lines.append(f"- And {len(rows) - MAX_LINES} more.")
    name = os.path.basename(str(d.get("folder") or "").rstrip("/")) or "this repo"
    word = datetime.fromisoformat(day).strftime("%A %-d %B")
    head = f"What landed in {name} on {word}: {count(len(merges), 'merge')}" + (
        f", {count(len(holds), 'task')} on hold" if holds else "") + "."
    return "\n".join([head, *lines])


def count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}" if n else f"no {word}s"


# ---- sending -------------------------------------------------------------------------------------------------------

def on(folder, d=None):
    """tasks.daily_note for this folder (its repo's, then Everywhere's), else DEFAULT."""
    try:
        from .settings import settings_for
        from .store import locate
        v = settings_for(types.SimpleNamespace(loc=locate(folder))).get("tasks", {}).get(KEY)
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return DEFAULT
    return DEFAULT if v is None else v is not False



def assistant_for(folder):
    """The live Assistant of a space on this repo (a space on one of its subfolders counts), or None: then the note
    waits for one. Never another project's Assistant."""
    from .settings import read_settings
    from .switch_offer import assistants, same
    return next((addr for addr, _k, _space, where in assistants(read_settings()) if same(where, folder)), None)


def mark_of(folder, day):
    return f"daily-note:{folder}:{day}"


def read_state():
    try:
        with open(STATE) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st):
    tmp = f"{STATE}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def daily_pass(report, folder=None, at=None):
    """Each repo's note for the day before, once (see the module's head). Never raises."""
    from .store import read_list, store_files
    from .switch_offer import delivery, send
    day = due_day(at)
    if not day:
        return
    st = read_state()
    for p in store_files(folder):
        d = read_list(p, archived=True)   # dmalis/shepherdr#821: a task archived since landing still says it landed
        where = (d or {}).get("folder")
        if not d or not where or not os.path.isdir(where):
            continue
        try:
            was = st.get(where)
            last = was if isinstance(was, str) else str(was.get("day") or "") if isinstance(was, dict) else ""
            if last > day:
                continue
            if last == day:
                step = delivery(was)   # an older entry (the day alone) is done
                if step == "sent":
                    st[where] = {"day": day, "done": True}
                    write_state(st)
                if step != "send":
                    continue
            if not on(where, d):
                continue
            text = note(d, day)
            if not text:
                st[where] = {"day": day, "done": True}   # nothing to say: that day is done
                write_state(st)
                continue
            to = assistant_for(where)
            if not to:
                continue   # no Assistant on this repo yet: a later pass that day
            tries = int(was.get("tries") or 0) if isinstance(was, dict) and last == day else 0
            st[where] = {"day": day, "mark": mark_of(where, day), "tries": tries + 1}
            write_state(st)   # kept first: a crash after the send never sends it twice (its mark says it was lost)
            try:
                send(to, "daily-note", text, st[where]["mark"])
            except Exception:  # noqa: BLE001
                if was is None:
                    st.pop(where, None)
                else:
                    st[where] = was
                write_state(st)
                continue
            report.setdefault("daily_note", []).append(os.path.basename(where))
        except Exception as e:  # noqa: BLE001: never stops the tick
            report.setdefault("daily_note_error", []).append(f"{os.path.basename(where)}: {e}")
