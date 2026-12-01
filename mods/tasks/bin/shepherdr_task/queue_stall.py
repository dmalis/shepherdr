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


# dmalis/shepherdr#745: a task it comes after that ended without landing its work holds it, as a CI job whose `needs:`
# didn't succeed never runs (GitHub Actions): it waits, says why, and its Assistant settles it at once (note()).
UNLANDED = "ended without merging"


def unlanded(p):
    """Whether p (a task here, or an after_ext entry: queues.ext_state keeps `unlanded`) is done without its work
    landing: closed unmerged (Mark as done on its unmerged branch or pull request, or Accept of a pull request closed on
    GitHub) when it had work: a pull request, or commits of its own (github.own_work keeps "own"; Mark as done reads it
    first, in merged_here). One that merged, or ended with nothing to land (nothing to merge, a ready with no commits,
    a worktree with no commits of its own), frees as ever. Commits of its own outweigh an earlier nothing to merge (a
    no-commit ready, then taken back to work and committed)."""
    if p.get("state") != "done" or p.get("merged"):
        return False
    if p.get("unlanded"):
        return True
    return bool(p.get("closed_unmerged") and (p.get("own") or (p.get("pr") and not p.get("nothing_to_merge"))))


def held_by(t, p, key):
    """Whether p, which t comes after (key: its id here, or its after_ext ref), ended without landing and still holds t:
    a start on t (go_past) lets it go."""
    return unlanded(p) and key not in (t.get("after_anyway") or [])


def unchecked(t, x):
    """An after_ext entry read done before #745 kept whether it landed (queues._unlanded): it waits to be read again,
    never freeing t on that old read."""
    return x.get("state") == "done" and "unlanded" not in x and x.get("ref") not in (t.get("after_anyway") or [])


def ext_holds(t, x):
    """A done after_ext entry that still holds t: it ended without merging, or it wasn't read since #745."""
    return held_by(t, x, x.get("ref")) or unchecked(t, x)


def untold_settle(t):
    """dmalis/shepherdr#745: the settle line (held_up's) of a task flagged for it, not told to its Assistant yet: its
    words, marked told (news.py says it once, even on a list's first look or after an earlier cause's wait was told)."""
    st = t.get("start_stall") or {}
    text = st.get("settle")
    if t.get("state") != "queued" or not text or t.get("attention") != text or st.get("told") == text:
        return None
    st["told"] = text
    return text


def go_past(s, t):
    """A start on t (shepherdr-task start, the person's or its Assistant's): what it comes after that ended without
    landing holds it no longer. Kept on t (after_anyway); their names, for the start's reply."""
    from .queues import refresh_ext
    refresh_ext(s, t)
    by = {x.get("id"): x for x in s.data["tasks"] if isinstance(x, dict)}
    held = [(i, by[i]) for i in t.get("after") or [] if i in by and held_by(t, by[i], i)]
    held += [(x.get("ref"), x) for x in t.get("after_ext") or [] if held_by(t, x, x.get("ref"))]
    if held:
        t["after_anyway"] = [*(t.get("after_anyway") or []), *(k for k, _ in held)]
        note(s, t, None)  # settled: its Needs you goes (the tick flags it again if something else holds it for good)
        s.dirty = True
    return [_named(p) for _, p in held]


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
        if not p or i in seen:
            continue
        if p.get("state") == "done":
            if held_by(t, p, i):  # dmalis/shepherdr#745
                found = (p, p, UNLANDED)
                break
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
            if held_by(t, x, x.get("ref")):  # dmalis/shepherdr#745
                found = (x, x, UNLANDED)
                break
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
    if direct is root and what == UNLANDED:
        return f"Waits: {_named(root)} {UNLANDED}"  # dmalis/shepherdr#745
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


def root_of(tasks, t):
    """For stuck() (a task that can't start): {who, what} of the task at the very root of it, its title (or ref) and
    what about it, short, for the app's row (core/tasks.js queueHeld). Kept as fields, never read back out of words: a
    title may hold anything."""
    what = own(t)
    if what:
        return {"who": t.get("title") or "", "what": what}
    found = blocked(tasks, t) if t.get("state") == "queued" else None
    if found:
        return found[1].get("root") or {"who": found[1].get("title") or found[1].get("ref") or "", "what": _short(found[2])}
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
        # the root's own {who, what} when it is a task elsewhere that said it (queues.ext_state), else it and what
        # about it; an older machine says only words: what about it is all of them, nothing cut
        r = found[1].get("root") or {"who": found[1].get("title") or found[1].get("ref") or "",
                                     "what": found[2] if found[1].get("stuck") else _short(found[2])}
        out = {"why": words(found), "who": r.get("who") or "", "what": r.get("what") or ""}
        if found[0] is found[1] and found[2] == UNLANDED:
            # dmalis/shepherdr#745: nothing frees it by itself: its Assistant hears at once how to settle it (note())
            ref = s.ref(t)
            out["settle"] = (f"{_named(found[1])} {UNLANDED}, so it waits. Start it anyway (shepherdr-task start {ref}), point "
                             f"it at another task (shepherdr-task edit {ref} --after <task>) or close it (shepherdr-task done {ref}).")
        return out
    return {"why": f"its machine is too busy ({held})"} if held else None


def prefetch_ext(s, budget=None):
    """The tick's questions to other machines about what queued tasks come after (queues.ext_state, at most EXT_EVERY
    each), after the pass's starts and with the list's lock let go, as its GitHub prefetch: never on the path that
    starts a task, so a machine that doesn't answer (a minute a call) holds up no start and no other shepherdr-task
    here. One call a pass (budget [n]), the longest unasked first, so one machine's tasks never keep another's
    unasked. The answers are kept only for a task still queued and still waiting for that task; the next pass starts
    what they let start. Under the lock the tick reads another folder's lists only (refresh_ext(machines=False))."""
    from . import queues
    from .base import Fail
    from .github import released
    budget = budget if budget is not None else [1]
    due = []
    for t in s.data["tasks"]:
        if t.get("state") != "queued" or t.get("archived"):
            continue
        for x in t.get("after_ext") or []:
            open_ = x.get("state") != "done" or ext_holds(t, x)  # #745: done without merging, or unread since, asked again
            if x.get("machine") and open_ and queues.now() - (x.get("checked") or 0) >= queues.EXT_EVERY:
                due.append((t["id"], x.get("ref"), x.get("machine"), dict(x)))
    due.sort(key=lambda d: d[3].get("checked") or 0)  # the longest unasked first (stable: list order among equals)
    due = due[:max(budget[0], 0)]
    budget[0] -= len(due)
    if not due:
        return
    with released(s):
        for _, _, _, x in due:
            try:
                st = queues.ext_state(x)
                x.pop("error", None)
                x["state"] = st or "gone"
                x.setdefault("unlanded", False)  # #745: read since (queues.refresh_ext)
            except Fail as e:
                x["error"] = str(e)
            x["checked"] = queues.now()
    for tid, ref, machine, x in due:  # the list read again: only where it still holds
        t = next((t for t in s.data["tasks"] if t.get("id") == tid), None)
        if not t or t.get("state") != "queued":
            continue
        for y in t.get("after_ext") or []:
            if y.get("ref") == ref and y.get("machine") == machine and (y.get("state") != "done" or ext_holds(t, y)):  # #745 too
                for k in ("state", "stuck", "root", "error", "checked", "unlanded"):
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
    from that since. Cleared when the cause goes. A cause that says how to settle it (held_up's `settle`: after a task that
    ended without merging) needs nobody to wait: Needs you at once, its Assistant told in those words."""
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
    if st.get("why") != why:
        # another cause: held up since the first one all the same; its words, and Needs you's, are the new one's
        if st.get("flagged") and t.get("attention") == st.get("attention"):
            t.pop("attention", None)  # the old cause's Needs you goes with it (flagged again below once due)
            t.pop("attention_at", None)
            s.dirty = True
        st = {**{k: v for k, v in cause.items() if v}, "since": st.get("since") or now()}
    if cause.get("settle") or now() - st["since"] >= STALL_MS:
        text = cause.get("settle") or f"Can't start: {why}"
        if t.get("attention") != text:
            t["attention"], t["attention_at"] = text, now() if cause.get("settle") else st["since"]  # #745: a new wait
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


def put_back(t, before):
    """The task as it was before a start that launched no agent (before_start()), with the setup its worktree is owed."""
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


def couldnt_start(t, before, e):
    """The tick's start of a queued task failed: begin() may have marked it Working, without its plan, before its agent
    was launched (a launch refused raises before any agent runs). It stays queued with its plan, and Needs you says why
    (its age kept while the words stay the same); the next round tries again, with the setup its worktree is owed."""
    put_back(t, before)
    text = f"Couldn't start: {e}"
    if before.get("attention") != text or not before.get("attention_at"):
        t["attention_at"] = now()
    t["attention"] = text
