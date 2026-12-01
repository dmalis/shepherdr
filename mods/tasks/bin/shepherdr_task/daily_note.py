"""dmalis/shepherdr#730, slice 4: the daily note. Once a day per repo, one message in that repo's Assistant chat about
the day before: what merged and how, what was deferred (with its follow-up), and what went on hold. Built only from what
the tasks already keep: their landing records (`landings`, landing.record), follow-ups (`follow_ups`) and holds
(`on_hold`). Nothing to tap, and nothing on a day with nothing to say.

- **When:** the scheduler's first pass after SEND_HOUR local time sends the day before's note (daily_pass, from the
  tick). A repo whose Assistant isn't live then gets it at a later pass that day; a day not sent by the next is dropped
  (only the newest finished day is ever sent, so a machine that was off never catches up with a pile).
- **Once:** STATE keeps the last day sent for each repo, written before the send and put back if the send fails, so a
  restart or a second tick never sends twice.
- **The setting** "Daily note" (`tasks.daily_note`, on by default): the repo's, then Everywhere's.
- **Room left:** a merge that waited on a red main (`red_wait_ms` on its landing record, once slice 3a keeps it) and
  reverts (`reverted` on a landing record) each have their line in the format; nothing writes either yet.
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
    from .landing import BY_WORDS, REVIEW_WORDS, deferred_words
    by = {"agent": "an agent's Merge"}.get(rec.get("by"), BY_WORDS.get(rec.get("by"), "Shepherdr")) if rec else None
    how = []
    if rec.get("review"):
        how.append("review " + REVIEW_WORDS.get(rec["review"], rec["review"]))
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


def space_for(d):
    """The space whose Assistant hears this repo's note: one sitting on its folder, else the newest task's space."""
    from .launch import core_spaces
    folder = os.path.realpath(str(d.get("folder") or ""))
    for x in core_spaces():
        if os.path.realpath(os.path.expanduser(str(x.get("folder") or ""))) == folder:
            return str(x["id"])
    spaces = [t.get("space") for t in sorted(d.get("tasks") or [], key=lambda t: t.get("done_at") or 0) if t.get("space")]
    return spaces[-1] if spaces else None


def tell(space, text):
    """The note to the space's live Assistant (held while the person writes to it). -> sent"""
    from .launch import coordinator_in
    from .news import hold
    to = coordinator_in(space) if space and "/" not in space else None
    if not to:
        return False
    esc = text.replace("<", "‹").replace(">", "›")
    hold(to, f'<shepherdr-news event="daily-note">{esc}</shepherdr-news>', "news")
    return True


def read_state():
    try:
        with open(STATE) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def daily_pass(report, folder=None, at=None):
    """Each repo's note for the day before, once (see the module's head). Never raises."""
    from .store import read_list, store_files
    day = due_day(at)
    if not day:
        return
    st = read_state()
    for p in store_files(folder):
        d = read_list(p)
        where = (d or {}).get("folder")
        if not d or not where or st.get(where, "") >= day or not os.path.isdir(where):
            continue
        try:
            if not on(where, d):
                continue
            text = note(d, day)
            if not text:
                st[where] = day   # nothing to say: that day is done
                write_state(st)
                continue
            space = space_for(d)
            before = st.get(where)
            st[where] = day
            write_state(st)   # kept first: a crash after the send never sends it again
            try:
                sent = tell(space, text)
            except Exception:  # noqa: BLE001
                sent = False
            if not sent:
                st[where] = before
                if before is None:
                    st.pop(where, None)
                write_state(st)
                continue
            report.setdefault("daily_note", []).append(os.path.basename(where))
        except Exception as e:  # noqa: BLE001: never stops the tick
            report.setdefault("daily_note_error", []).append(f"{os.path.basename(where)}: {e}")
