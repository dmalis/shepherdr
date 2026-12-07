"""Every wait that holds work up now, kept for the app's one quiet list of overdue waits (dmalis/shepherdr#597; plugin
stalls, beside the stalls of #488 in the same `.stall-view/stalls.json`: stalls.py keeps both).

Each wait is one row, by its source and its instance, read only from what Herdr already recorded:

- **stopped**: a running task that stopped (`stopped_by`: its agent, a limit, or the person's Stop): since `stopped_at`, its
  cause `stopped_why`.
- **waiting**: a task's open inferred wait (wait_record.py): since its `began` ("One wait, one since": its run of waits,
  kept across retries and restarts; else its `first`), its cause its own words (a stock
  "Waits for a reply" says nothing of why: none).
- **reviewer**: a reviewer left on its start screen for the person (reviewers.py's watch, `asked`): since `asked_at`,
  its cause the start screen it named (trust, hooks, a sign-in); a screen nobody can place is no cause.
- **held** / **ask**: a message held for an agent (news.py HELD), by its address and the id news.hold gave it (one
  held before ids: its time, a short digest of its words and its place among the same). A request from another space or
  machine (`<shepherdr-assistant …>`, tell-assistant) is an ask, one row per request id (news.request_id), shown once:
  its delivery is the wait. Its space is where it goes (the service names it). Its cause is what held_pass saw holding
  it this pass (saw()), else what it kept on the message (news.kept_why, also from another process or before a
  restart); none when nothing was seen. No message's words ever go in a row, but for a request's subject: the first
  line of its words, without markup, at most SUBJECT characters, with the space and task that asked (task "Handoff
  rows say what").
- **schedule**: a due run a schedule's gate holds (schedule_gate.py): its check still running, or its failed check's
  reasons waiting to be checked again, since those reasons first waited (`first`, kept from a fold or a gap and across
  retries; else `checking.since`), one run at a time waiting on the last (`folded.since`), or its `--gap` after the
  last run (`spaced.since`). Paused, off, a run not due yet, or a check that found nothing is no wait.
- **after**: a task not started yet that waits on a task in another folder or on another machine (`after_ext`):
  since its `since` (queues.set_after).

The stalls of a Working task (went quiet, far past its time) are stall_of()'s, kept as before (stalls.py): the service
makes their rows. A row with no start time on record (one from before these fields) is since when Shepherdr first saw
it, and says so (`observed`). Nothing here decides how long is too long: the service shows each kind from its own limit
(service/stalls.ts LIMITS). No hc call, no lock and no task-list write here: only what news_pass already read.

The app's list is bounded (PER of a kind in a space, fewer to fit stalls.BYTES), the rest counted. Every wait is kept
too, unbounded, in `.stall-view/waits.json` (stalls.keep), and `shepherdr-task overdue` lists every one past its limit
(LIMITS, the service's own): the overflow line names it, so no wait is hidden unseen."""
import hashlib
import json

from .base import now

KINDS = ("stopped", "waiting", "reviewer", "held", "ask", "schedule", "after")
TASK_KINDS = ("stopped", "waiting", "after")  # a task's own waits: its task record says when they clear
WORDS = 160          # a row's words at most
PER = 50             # rows at most of each kind in each space (else list), the oldest kept: what isn't due yet never
                     # crowds out another kind's, nor one space another's (the service applies each kind's limit
                     # after); the newest past it are counted on the last kept (`more`). stalls.keep lowers it to fit
                     # BYTES. Settings says it (service/next.ts, the Stalls hint)
LIMITS = {"stopped": 0, "waiting": 5, "reviewer": 5, "held": 5, "ask": 5, "schedule": 5, "after": 20}  # minutes:
                     # when each kind shows (service/stalls.ts LIMITS, pinned by test_stalls)
HELD_MAX = 2 * 1024 * 1024   # the held messages' file read whole only up to this
ASK_TAG = "<shepherdr-assistant "
SUBJECT = 80         # a request's subject at most

_saw = {}  # what held_pass saw holding each address this pass: {address: {"why", "task", "space"}}
_off = [None]  # the plugin switch as the last Found read it (None: none yet, saw() reads it once): off, saw() keeps nothing


def cut(words, n=WORDS):
    w = " ".join(str(words or "").split())
    return w[:n].rstrip() if w else None


def row(rid, kind, since, what, cause=None, task=None, space=None, lst=None):
    out = {"id": rid, "kind": kind, "since": since if isinstance(since, (int, float)) and since > 0 else None,
           "what": cut(what) or "", "cause": cut(cause)}
    if task:
        out["task"] = cut(task)
    if space:
        out["space"] = cut(space)
    if lst:
        out["list"] = cut(lst)
    return out


def of_task(s, t, v):
    """This task's wait now: stopped, or its open inferred wait. At most one, as its row shows one. v: news_state's."""
    if t.get("archived"):
        return []
    key, title = s.key(t), t.get("title")
    space = t.get("space")
    # every confirmed stop, the person's own (Stop, No on its folder trust) too: it waits for them to carry it on
    if t.get("state") == "running" and t.get("stopped_by"):
        at = t.get("stopped_at")
        return [row(f"stopped:{key}:{at or ''}", "stopped", at, title, t.get("stopped_why"), key, space, s.slug)]
    from .wait_record import answered, open_wait, STOCK
    w = open_wait(t)
    # Tasks grouped by who's up: parked by the person on purpose (wait_record.waits_on): no one's overdue wait
    if w and ((w.get("on") or {}).get("whose")) == "parked":
        return []
    # answered or settled (`answer`, `alert --settled`: a settled hand-up) it is Shepherdr's, quiet, until its agent is
    # seen past it: no overdue row meanwhile. A hand-up still standing on it is the person's, and keeps its row
    up = w.get("up") if w and isinstance(w.get("up"), dict) else None
    if w and ((up and up.get("settled")) or (answered(w) and not up)):
        w = None
    if w and t.get("state") in ("running", "ready") and w.get("kind") in ("reply", "attention", "stopped"):
        why = " ".join(str(w.get("why") or "").split())
        return [row(f"wait:{w['id']}", "waiting", w.get("began") or w.get("first"), title, None if why in STOCK else why, key, space, s.slug)]
    after = [x for x in t.get("after_ext") or [] if isinstance(x, dict) and x.get("state") not in ("done", "gone")]
    if after and t.get("state") in ("todo", "queued"):
        # each dependency its own wait, from its own time, named: a new one never hides an older, overdue one
        out = []
        for x in after:
            on = f'“{x["title"]}”' if x.get("title") else "a task"
            where = f" on {x['machine']}" if x.get("machine") else " in another folder"
            out.append(row(f"after:{key}:{x.get('machine') or ''}:{x.get('ref') or ''}", "after", x.get("since"), title,
                           f"after {on}{where}", key, space, s.slug))
        return out
    return []


def of_schedules(s):
    """The due runs this list's schedules hold now (schedule_gate.py), one row per schedule."""
    from .automations import starts_runs
    out, on = [], {}
    for a in s.data.get("automations") or []:
        if not isinstance(a, dict) or a.get("paused") or a.get("space_paused"):
            continue
        gate = a.get("checking") or a.get("retry") or a.get("folded") or a.get("spaced")
        if not gate:
            continue
        # its settings read once per space this pass, and only for a schedule its gate holds
        if a.get("space") not in on:
            try:
                on[a.get("space")] = starts_runs(s, a)
            except Exception:  # its settings unreadable: no row, never a failed pass
                on[a.get("space")] = False
        if not on[a.get("space")]:
            continue
        base, task = f"schedule:{s.slug}:{a.get('id')}", None
        # its run waits from when its reasons first did (schedule_gate keeps `first` from a fold or a gap into its check
        # and across a failed check's retries, and drops it when a run starts or a check finds nothing); a retry from
        # before `first` has no start on record
        if a.get("checking"):
            c = a["checking"] or {}
            since, cause, what = c.get("first") or c.get("since"), "its check is still running", "check"
        elif a.get("retry"):
            f = a.get("check_failing") or {}
            said = cut(str(f.get("message") or "").strip().splitlines()[0] if str(f.get("message") or "").strip() else "", 100)
            since, cause, what = (a["retry"] or {}).get("first"), "its check failed" + (f": {said}" if said else ""), "retry"
        elif not a.get("folded"):
            gap = a.get("gap")
            since, cause = (a["spaced"] or {}).get("since"), "it waits out its gap after the last run" + (
                f" ({gap} minutes)" if isinstance(gap, int) and gap > 0 else "")
        else:
            since, cause, what = (a["folded"] or {}).get("since"), "its last run is still open", "fold"
            from .automations import run_ended
            r = next((r for r in reversed(a.get("runs") or []) if r.get("task") and not r.get("error")), None)
            if r and run_ended(s, r) in ("working", "queued"):
                try:
                    task = f"{s.slug}#{int(str(r['task']).rsplit('-', 1)[-1])}"
                except ValueError:
                    task = None
        # its pending reasons, by when they first waited: the same wait while the gate moves them on (folded, checking,
        # a retry), a new one for the next reasons once a run takes these
        out.append(row(f"{base}:{since or ''}", "schedule", since, a.get("title") or "A schedule", cause, task, a.get("space"), s.slug))
    return out


def saw(address, k, why):
    """held_pass's observation (one hook point): what held `address`'s messages this pass (None: nothing it could
    name), with its terminal's task and space from its labels. Kept in this process for keep() later in the pass."""
    if _off[0] is None:  # a delivery pass of its own (no news pass in this process): the switch read once
        from .base import plugin_off
        _off[0] = plugin_off("stalls")
    if _off[0]:
        return
    labels = (k or {}).get("labels") or {}
    _saw[address] = {"why": why, "task": labels.get("shepherdr.task"),
                     "space": labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space")}


HELD_WHY = {"typing": "the person is writing to it", "busy": "its agent is busy", "asking": "it is on a question",
            "dialog": "not delivered: it waits on its own dialog, which only you may answer in its terminal",
            "other": "another program is in front of it", "stopped": "its agent stopped: kept for its next agent",
            "answer": "an answer before it waits for its go", "shell": "its agent exited: nothing is typed into its shell",
            "starting": "its agent hasn't begun yet: nothing is typed until it has",  # layer 9c, the send gate
            # dmalis/shepherdr#1172: never a promise to a terminal that is gone
            "ended": "its Assistant ended: it goes to the space's next Assistant once one runs",
            "unread": "Shepherdr couldn't read its terminal: it tries again"}  # layer 9d: kept, never dropped as gone


def _attr(tag, name):
    import html
    import re
    m = re.search(rf'\s{name}="([^"]*)"', tag)
    return html.unescape(m.group(1)) if m else None


def subject(body):
    """A request's subject, safe to show: the first line of its words (inside its tag), without markup, at most
    SUBJECT characters; None when it has none."""
    import html
    import re
    inner = body[body.find(">") + 1:] if ">" in body else ""
    inner = inner.rsplit("</shepherdr-assistant", 1)[0]
    for ln in inner.splitlines():
        ln = html.unescape(re.sub(r"<[^>]*>", " ", ln))
        ln = " ".join(re.sub(r"^[\s#>*\-]+", "", ln).split())
        if ln:
            return ln if len(ln) <= SUBJECT else ln[:SUBJECT - 1].rstrip() + "\u2026"
    return None


def of_held(tasks):
    """The messages held for agents now (news.py HELD). tasks: {key: (title, state, space)} of the lists this pass
    read: one kept for a task that ended (done, archived, removed) waits on nothing any more and is no row."""
    from .news import HELD
    try:
        with open(HELD, "rb") as f:
            text = f.read(HELD_MAX + 1)
        held = json.loads(text) if len(text) <= HELD_MAX else {}
    except (OSError, ValueError):
        held = {}
    out, asks = [], set()
    for addr, items in (held.items() if isinstance(held, dict) else []):
        if not isinstance(items, list):
            continue
        seen = _saw.get(addr) or {}
        n = {}
        for x in items:
            if not isinstance(x, dict) or not isinstance(x.get("at"), (int, float)):
                continue
            # its instance: the id news.hold gave it; one held before ids, its time and a short digest of its words
            # (never the words), then its place among the same
            if isinstance(x.get("id"), str) and x["id"]:
                inst = x["id"][:32]
                n[inst] = 0
            else:
                inst = f"{x['at']}:{hashlib.sha256(str(x.get('text') or '').encode()).hexdigest()[:8]}"
                n[inst] = n.get(inst, -1) + 1
            key = x.get("task") or seen.get("task")
            t = tasks.get(key) if key else None
            if x.get("task") and (not t or t[1] in ("done", "gone") or t[3]):
                continue
            body = str(x.get("text") or "")
            ask = body.startswith(ASK_TAG)
            said = seen.get("why") or x.get("held_why")
            why = HELD_WHY.get(said) if said else ("its agent stopped: kept for its next agent"
                                                   if x.get("task") and not seen else None)
            rid = f"held:{addr}:{inst}:{n[inst]}"
            more = {}
            if ask:
                tag = body[:body.find(">") + 1] if ">" in body else ""
                frm = _attr(tag, "space") or _attr(tag, "machine") or "another space"
                by = tasks.get(_attr(tag, "task") or "")
                req = _attr(tag, "id")
                if req:
                    # one request is one row, however often it was held (copies from before news.hold kept one): its first
                    if req in asks:
                        continue
                    asks.add(req)
                    rid = f"ask:{req}"
                sub = subject(body)
                what = sub or f"A request from {frm}" + (f" for {t[0]}" if t else "")
                more = {"from": cut(frm), **({"by": cut(by[0])} if by and by[0] else {})}
            else:
                what = f"A message for {t[0]}" if t else "A message for an Assistant" if not key else "A message for a task's agent"
            out.append({**row(rid, "ask" if ask else "held", x["at"], what, why, key,
                              (t[2] if t else None) or seen.get("space")), **more})
    return out


def of_reviewers(tasks):
    """The reviewers left on their start screen for the person (reviewers.py's watch)."""
    from .reviewers import STATE
    from .reviewer_start import WAITS
    try:
        with open(STATE, "rb") as f:
            text = f.read(HELD_MAX + 1)
        state = json.loads(text) if len(text) <= HELD_MAX else {}
    except (OSError, ValueError):
        return []
    out = []
    for addr, seen in (state.items() if isinstance(state, dict) else []):
        if not isinstance(seen, dict) or seen.get("asked") not in WAITS or seen.get("told"):
            continue
        key = seen.get("task")
        t = tasks.get(key) if key else None
        what = f"The reviewer of {t[0]}" if t else f"Reviewer {seen.get('name') or addr}"
        # its start screen's own reason (trust, hooks, a sign-in); a screen nobody can place says no cause
        cause = seen.get("asked_why") if seen["asked"] == "startup" else None
        out.append(row(f"reviewer:{addr}:{seen.get('asked_at') or ''}", "reviewer", seen.get("asked_at"), what, cause,
                       key, t[2] if t else None))
    return out


class Found:
    """What one news pass found: rows by id, the tasks it read ({key: (title, state, space, archived)}), and whether
    it read every list (then the machine's own rows, held messages and reviewers, are read again too)."""

    def __init__(self, full):
        from .base import plugin_off
        self.rows, self.tasks, self.full, self.error = {}, {}, full, None
        # switched off (plugin stalls) it reads nothing: no task, schedule, held message or reviewer is looked at
        self.off = _off[0] = plugin_off("stalls")

    def add(self, rows):
        for r in rows:
            r["id"] = str(r["id"])[:160]
            self.rows[r["id"]] = r

    def _safe(self, fn, *a):
        # a record it can't read is no row: never a failed news pass (news_pass keeps what it says in its report)
        if self.off:
            return
        try:
            fn(*a)
        except Exception as e:
            self.error = str(e)

    def seen(self, s, t):
        """A task of a list this pass read (also one herdr-core couldn't be asked about): its name for other rows."""
        if not self.off:
            self.tasks[s.key(t)] = (t.get("title") or "", t.get("state"), t.get("space"), bool(t.get("archived")))

    def task(self, s, t, v):
        self._safe(lambda: self.add(of_task(s, t, v)))

    def schedules(self, s):
        self._safe(lambda: self.add(of_schedules(s)))

    def machine(self):
        if self.full and not self.off:
            self._safe(lambda: self.add(of_held(self.tasks)))
            self._safe(lambda: self.add(of_reviewers(self.tasks)))
        _saw.clear()


def merge(old, found, read, unknown, at):
    """The waits now, by id: those found this pass, plus the old ones of tasks herdr-core couldn't be asked about (as
    stalls.merge), and, in a pass over one folder, those of lists it didn't read and the machine's own rows. A pass over
    every list keeps no other list's rows: a project that is gone has no waits. Only a task's own wait (TASK_KINDS) is
    carried for a task herdr-core couldn't be asked about: a held message or a reviewer is its own file's to clear. A
    row with no start time takes the time an earlier pass first saw it (observed), else now. All of them: stalls.keep
    bounds the app's (bounded), and keeps every one for `shepherdr-task overdue`."""
    old = {k: v for k, v in (old or {}).items() if isinstance(v, dict)}
    out = {}
    for k, v in old.items():
        lst, mine = v.get("list"), v.get("kind") in TASK_KINDS
        if mine and v.get("task") in unknown and (not lst or lst in read) or not found.full and (not lst or lst not in read):
            out[k] = v
    for k, v in found.rows.items():
        v = dict(v)
        was = old.get(k) or {}
        if not v.get("since"):
            v["since"], v["observed"] = (was.get("since") if was.get("observed") and was.get("since") else at), True
        out[k] = v
    return out


def bounded(rows, per, at=None):
    """rows {id: row} oldest first, at most `per` of each kind in each space (else list): the newest past it give way,
    counted on the last row kept of that kind and space (`more`, with what earlier bounds counted). With `at`, only
    those past their kind's limit then are counted: the count is what `shepherdr-task overdue` lists beyond the page's
    (the rows kept are older, so the last one kept shows whenever any of these would)."""
    out, scopes = {}, {}  # scopes: {(space, kind): [rows kept, the last one's id, how many more]}
    for k, v in sorted(rows.items(), key=lambda kv: kv[1].get("since") or 0):
        sc = scopes.setdefault((v.get("space") or v.get("list") or "", v.get("kind")), [0, None, 0])
        sc[2] += v["more"] if isinstance(v.get("more"), int) and v["more"] > 0 else 0
        if sc[0] < per:
            sc[0], sc[1] = sc[0] + 1, k
            out[k] = {x: y for x, y in v.items() if x != "more"}
        elif at is None or late(v, at):
            sc[2] += 1
    for _, last, more in scopes.values():
        if more and last:
            out[last]["more"] = more
    return out


def late(v, at):
    """Whether row `v` is past its kind's limit at `at` (LIMITS, the service's own)."""
    return (isinstance(v, dict) and v.get("kind") in LIMITS and isinstance(v.get("since"), (int, float))
            and at - v["since"] >= LIMITS[v["kind"]] * 60000)


def overdue(rows, at):
    """The rows past their kind's limit at `at`, oldest first."""
    return sorted((v for v in (rows or {}).values() if late(v, at)), key=lambda v: v["since"])


def cmd_overdue(args):
    """shepherdr-task overdue [--space S] [--json]: every wait on this machine past its limit, oldest first, unbounded
    (the app's list shows the oldest of each kind in each space and counts the rest; its line names this command)."""
    from .base import plugin_off
    from .stall_history import length
    from .stalls import FRESH_MS, load_all
    if plugin_off("stalls"):
        print(json.dumps({"off": True}) if args.json else "The stall view is off (Settings › Plugins › Stalls): no waits are kept.")
        return 0
    rows, at = load_all()
    t = now()
    stale = not at or t - at > 3 * FRESH_MS
    rows = [v for v in overdue(rows, t) if not args.space or args.space in (v.get("space"), v.get("list"))]
    if args.json:
        print(json.dumps({"at": at, "stale": stale, "waits": rows}))
        return 0
    if stale:
        print("Not saved lately: the scheduler keeps this list while it runs. What it last saw:" if at else
              "Nothing kept yet: the scheduler keeps this list while it runs.")
    if not rows:
        print("No overdue waits" + (f" in {args.space}." if args.space else "."))
        return 0
    print(f"{len(rows)} overdue wait{'s' if len(rows) != 1 else ''}, oldest first:")
    for v in rows:
        where = v.get("space") or v.get("list") or ""
        seen = " (first seen by Shepherdr)" if v.get("observed") else ""
        print(f"  {length(t - v['since']):>12}{seen}  {v['kind']:<8}  {v.get('what') or '-'}" + (f"  [{where}]" if where else ""))
        print(f"  {'':>12}  {'':<8}  {v.get('cause') or 'cause unknown'}")
    return 0
