"""A queued task that can't start says why (dmalis/shepherdr#706).

A queued task starts by itself once what it comes after is done (start_after.py). Some never can on their own, and
nothing said so: 24 tasks sat in Queued for days, each archived by hand, which holds a queued task until it is back
(#54's rule, kept: Archive means "set aside"). Now:

- **Its row says why** (`reason()` through queues.queue_reason, so `show`, `list` and a start say it; the app's row
  from `start_stall`, core/tasks.js queueHeld): archived, it won't start until it's back; after a task that can't start
  itself (archived before it started, its start failed, held up past STALL_MS), here or in another folder or on
  another machine (queues.ext_state keeps `stuck`); a task elsewhere that couldn't be checked.
- **Needs you after a while** (`note()`, from the tick): a queued task held up by one of those, or by its machine
  being too busy, keeps `start_stall` {why, since}; past STALL_MS it gets `attention` ("Can't start: ...", attention_at
  its since), which puts it in Needs you (agents.task_status, core/tasks.js place, wait_record) with its age, and it
  clears by itself when the cause goes. A task archived itself never does: the person set it aside.
- **A failed start stays queued** (`couldnt_start()`): begin() marks a task Working before its agent is launched, so a
  launch refused (no agent there, `hc run` failing) left it Working with no agent and its queue plan gone. It goes back
  to Queued with its plan, and Needs you says why; the next round tries again.
- **Triage** (`filing_gate.tasks_of`) counts a task not started as being fixed only while it can still start
  (`can_start`).

Reads only task records; no hc call. Only `note()` and `couldnt_start()` write, under the tick's lock."""

from .base import now

STALL_MS = 20 * 60000   # held up this long, a queued task needs the person (overdue.LIMITS' "after": 20 minutes too)
ARCHIVED = "Archived: it won't start until it's back in its list"
NOT_STARTED = ("todo", "queued", "scheduled")
START_FIELDS = ("state", "queue", "queued_at", "started", "held", "scheduled_for", "review_gate", "attention", "attention_at",
                "setup_failed")  # launch.setup_for pops it: a setup owed is owed again


def _title(t):
    return f'"{t.get("title") or ""}"'


def own(t):
    """What about task t itself keeps it from starting, as said after its title ("is archived"), or None."""
    if t.get("archived") and t.get("state") in NOT_STARTED:
        return "is archived"
    if t.get("state") == "queued" and t.get("attention") and not (t.get("start_stall") or {}).get("flagged"):
        return "couldn't start"  # couldnt_start(): its start itself failed
    return None


def blocked(tasks, t, by=None, memo=None, seen=()):
    """What holds queued task t up for good, past what it simply waits for: (what it comes after, the root, what about
    the root, said after its title), or None. A task it comes after that is Working, Ready or To do (the person's
    Start) can still be done: it holds nothing up for good. by, memo: one walk's index and answers (a chain shared by
    many is walked once)."""
    by = by if by is not None else {x.get("id"): x for x in tasks if isinstance(x, dict)}
    memo = memo if memo is not None else {}
    if t.get("id") in memo:
        return memo[t.get("id")]
    seen = {*seen, t.get("id")}
    found = None
    for i in t.get("after") or []:
        p = by.get(i)
        if not p or p.get("state") == "done" or i in seen:
            continue
        what = own(p)
        if what:
            found = (p, p, what)
            break
        if p.get("state") != "queued":
            continue
        deeper = blocked(tasks, p, by, memo, seen)
        if deeper:
            found = (p, deeper[1], deeper[2])
            break
        if (p.get("start_stall") or {}).get("flagged"):  # held up itself past its limit (its machine too busy)
            found = (p, p, f"is held up: {p['start_stall'].get('why')}")
            break
    if not found:
        for x in t.get("after_ext") or []:
            if x.get("state") in ("done", "gone"):
                continue
            if x.get("error"):
                found = (x, x, f"couldn't be checked: {x['error']}")
                break
            if x.get("stuck"):  # queues.ext_state: that task, in its own list, can't start either
                found = (x, x, x["stuck"])
                break
    memo[t.get("id")] = found
    return found


def _named(x):
    return _title(x) if x.get("title") else x.get("ref") or "a task in another folder"


def words(found):
    """blocked()'s answer in plain words: 'after "A2", which can't start: "A1" is archived'."""
    direct, root, what = found
    if direct is root:
        return f"after {_named(root)}, which {what}" + (" and won't start until it's back" if what == "is archived" else "")
    return f"after {_named(direct)}, which can't start: {_named(root)} {what}"


def stuck(tasks, t):
    """What about task t, in its own list, keeps it from ever starting by itself, as said after its title, for a task
    elsewhere that comes after it (queues.ext_state); None while it still can, or once it started."""
    what = own(t)
    if what:
        return what
    if t.get("state") != "queued":
        return None
    found = blocked(tasks, t)
    if found:
        return f"can't start: {_named(found[1])} {found[2]}"
    st = t.get("start_stall") or {}
    return f"is held up: {st.get('why')}" if st.get("flagged") else None


def _short(what):
    """What about a task, short, for the app's row: 'couldn't be checked: <why>' -> "couldn't be checked"."""
    return what.split(":")[0]


def _root(found):
    """blocked()'s root as {who, what}: a task elsewhere that couldn't be checked now says so (its last answer is
    stale); one elsewhere that said its own root (queues.ext_state) keeps it; an older machine says only words: what
    about it is all of them, nothing cut (forwarded whole, hop after hop); else the root and what about it, short."""
    r = found[1]
    who = r.get("title") or r.get("ref") or ""
    if r.get("error"):
        return {"who": who, "what": "couldn't be checked"}
    if r.get("root"):
        return {"who": r["root"].get("who") or "", "what": r["root"].get("what") or ""}
    return {"who": who, "what": found[2] if r.get("stuck") else _short(found[2])}


def root_of(tasks, t):
    """For stuck() (a task that can't start): {who, what} of the task at the very root of it, its title (or ref) and
    what about it, short, for the app's row (core/tasks.js queueHeld). Kept as fields, never read back out of words: a
    title may hold anything."""
    what = own(t)
    if what:
        return {"who": t.get("title") or "", "what": what}
    found = blocked(tasks, t) if t.get("state") == "queued" else None
    if found:
        return _root(found)
    return {"who": t.get("title") or "", "what": "is held up"}


def stuck_view(v):
    """stuck() from another machine's `show --json` view of a task: its own `stuck` (this patch there too), else, from
    an older one, archived before it started, or held up (Needs you)."""
    if "stuck" in v:
        return v["stuck"] or None
    if v.get("archived") and v.get("state") in NOT_STARTED:
        return "is archived"
    if v.get("state") == "queued" and v.get("status") == "needs":
        return "can't start"
    return None


def reason(s, t):
    """Why queued task t can't start by itself, for its row (queues.queue_reason), or None."""
    if t.get("archived"):
        return ARCHIVED
    found = blocked(s.data["tasks"], t)
    return words(found) if found else None


def can_start(tasks, t):
    """Whether a task not done yet can still start by itself, or is under way (filing_gate's "being fixed now")."""
    if t.get("state") not in NOT_STARTED:
        return True
    if own(t) or (t.get("start_stall") or {}).get("flagged"):
        return False
    return t.get("state") != "queued" or not blocked(tasks, t)


def held_up(s, t, held=None):
    """What holds queued task t up for good now, for note(): {why: in words, who, what: the root task and what about it
    (the app's short row line, core/tasks.js queueHeld)} for a task before it that can't start or couldn't be checked;
    {why} for its machine too busy (held: its row says that already). None when nothing does."""
    found = blocked(s.data["tasks"], t)
    if found:
        return {"why": words(found), **_root(found)}
    return {"why": f"its machine is too busy ({held})"} if held else None


def _ask(x):
    """One machine's answer about task x (a copy), for prefetch_ext. A failed one keeps no older stuck or root: the
    error is what's true now."""
    from . import queues
    from .base import Fail
    try:
        st = queues.ext_state(x)
        x.pop("error", None)
        x["state"] = st or "gone"
    except Fail as e:
        x["error"] = str(e)
        x.pop("stuck", None)
        x.pop("root", None)
    x["checked"] = queues.now()


GRACE_S = 3  # how long the pass's starts wait for other machines' answers (prefetch_ext); the rest come after them


def prefetch_ext(s, budget=None):
    """The tick's questions to other machines about what queued tasks come after (queues.ext_state, at most EXT_EVERY
    each, budget [n] calls this pass), with the list's lock let go, as its GitHub prefetch: a slow machine (a minute a
    call) never holds another shepherdr-task here. The longest unasked go first, all at once, side by side, so one
    that doesn't answer never keeps the others unasked. The pass's starts wait GRACE_S for them, no more: what a
    machine answers by then starts in this pass (as before); a slower answer comes after the starts (late(), the next
    pass starts what it lets start). An answer is kept only for a task still queued and still waiting for that task.
    Under the lock the tick reads another folder's lists only (refresh_ext(machines=False)). Returns what is still
    being asked, for late()."""
    from concurrent.futures import ThreadPoolExecutor, wait
    from . import queues
    from .github import released
    budget = budget if budget is not None else [3]
    due = []
    for t in s.data["tasks"]:
        if t.get("state") != "queued" or t.get("archived"):
            continue
        for x in t.get("after_ext") or []:
            if x.get("machine") and x.get("state") != "done" and queues.now() - (x.get("checked") or 0) >= queues.EXT_EVERY:
                due.append((t["id"], x.get("ref"), x.get("machine"), dict(x)))
    due.sort(key=lambda d: d[3].get("checked") or 0)  # the longest unasked first (stable: list order among equals)
    due = due[:max(budget[0], 0)]
    budget[0] -= len(due)
    if not due:
        return []
    pool = ThreadPoolExecutor(max_workers=len(due))
    with released(s):  # asked only once the lock is let go: a slow answer comes after the starts, without it
        asked = [(d, pool.submit(_ask, d[3])) for d in due]
        pool.shutdown(wait=False)
        wait([f for _, f in asked], timeout=GRACE_S)
    _keep(s, [d for d, f in asked if f.done()])
    return [(d, f) for d, f in asked if not f.done()]


def late(s, asking):
    """After the pass's starts: the answers prefetch_ext() didn't have in time, waited for with the lock let go."""
    from concurrent.futures import wait
    from .github import released
    if not asking:
        return
    with released(s):
        wait([f for _, f in asking])
    _keep(s, [d for d, _ in asking])


def _keep(s, due):
    """The answers, kept where they still hold: the list was read again after the lock came back."""
    for tid, ref, machine, x in due:
        t = next((t for t in s.data["tasks"] if t.get("id") == tid), None)
        if not t or t.get("state") != "queued":
            continue
        for y in t.get("after_ext") or []:
            if y.get("ref") == ref and y.get("machine") == machine and y.get("state") != "done":
                for k in ("state", "stuck", "root", "error", "checked"):
                    if k in x:
                        y[k] = x[k]
                    else:
                        y.pop(k, None)
                if x.get("title"):
                    y["title"] = x["title"]
                s.dirty = True


def note(s, t, cause):
    """The tick's look at a queued task that didn't start this pass: the cause (held_up(); None: nothing holds it up
    for good, it only waits for what it comes after) kept since when; past STALL_MS, Needs you with its words, its age
    from that since. Cleared when the cause goes."""
    st = t.get("start_stall") or {}
    why = (cause or {}).get("why")
    if not why:
        if st:
            if st.get("flagged") and t.get("attention") == st.get("attention"):
                t.pop("attention", None)
                t.pop("attention_at", None)
            t.pop("start_stall", None)
            s.dirty = True
        return
    fresh = {k: v for k, v in cause.items() if v}
    if any(st.get(k) != fresh.get(k) for k in ("why", "who", "what")):
        # another cause, or the same one said better (a machine there now sends its root): held up since the first
        # one all the same; its words, the row's and Needs you's, are the new ones
        st = {**fresh, "since": st.get("since") or now()}
    if now() - st["since"] >= STALL_MS:
        text = f"Can't start: {why}"
        if t.get("attention") != text:
            t["attention"], t["attention_at"] = text, st["since"]
            s.dirty = True
        st.update(flagged=True, attention=text)
    if st != t.get("start_stall"):
        t["start_stall"] = st
        s.dirty = True


def before_start(t):
    """What a start changes on the task, as it is before the tick's begin() (couldnt_start() puts it back), and whether
    its worktree was there already (begin()'s `had`)."""
    return {**{k: t[k] for k in START_FIELDS if k in t}, "_had": _has_worktree(t)}


def _has_worktree(t):
    import os
    return bool(t.get("worktree") and os.path.isdir(t["worktree"]))


def couldnt_start(t, before, e):
    """The tick's start of a queued task failed: begin() may have marked it Working, without its plan, before its agent
    was launched (a launch refused raises before any agent runs). It stays queued with its plan, and Needs you says why
    (its age kept while the words stay the same); the next round tries again, with the setup its worktree is owed."""
    for k in START_FIELDS:
        if k in before:
            t[k] = before[k]
        else:
            t.pop(k, None)
    t.pop("start_stall", None)
    if not before.get("_had") and _has_worktree(t) and t.get("mode") == "worktree":
        # its worktree was made by this start, its setup (Before the agent starts) never ran: the next start runs it
        # (launch.setup_for runs it again after a setup that failed; never sent to the agent, it only reads the flag)
        t["setup_failed"] = {"why": "its start was refused before its setup ran", "at": now()}
    text = f"Couldn't start: {e}"
    if before.get("attention") != text or not before.get("attention_at"):
        t["attention_at"] = now()
    t["attention"] = text
