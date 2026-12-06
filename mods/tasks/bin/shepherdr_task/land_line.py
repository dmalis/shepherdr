"""What lands is what was checked (layer 8, dmalis/shepherdr#832; docs/specs/layers/8-the-review-ledger.md, "What lands
is what was checked"): the Merge gate's up-to-date hold and the line it keeps.

GitHub's merge pins only the head. Two pull requests that each passed alone merged one after the other, and main went
over its code budget: the second's checks ran on a main without the first. With Land only up to date on (the setting
SETTING, Everywhere or a repo, default on) a task lands only while its head has its base's newest commit in its history,
read from the branch itself (GhCli.tip, never baseRefOid): its green checks at head then ran on exactly what lands. One
task of a list per repo and base is brought up to date at a time: tasks that reach this hold join the line (KEY); the
first behind its base gets its turn and keeps it until it lands; the rest wait, their place on their row. A base with
GitHub's merge queue lands through it as before (its entries are checked on the newest commit there). Turned down:
needing a queue (GitHub has one only for organisations' repos), and asking every task behind to rebase at once (each
base move would wake them all).

dmalis/shepherdr#1062: at its turn Herdr brings it up to date itself (bring_up): its branch rebased onto the base's
newest in its own worktree, no agent, and pushed; its checks run again there and it lands as its Merge setting says.
Only a real conflict (or what a rebase there can't do) goes to its worker.
dmalis/shepherdr#1146: a rebase of Herdr's own whose push didn't go out is tried again (never "its folder is at another
commit"), until PUSH_LIMIT; a base that couldn't be fetched into the folder is waited for. The same when GitHub's own rule asks for it
(mergeStateStatus BEHIND: "Require branches to be up to date before merging"), whatever this setting says. Turned
down: GitHub's update-branch (a merge commit Herdr never pushed: the merge is pinned to the commit Herdr pushed, and
its worker's next push would be refused), and handing every behind branch to its worker (one that can't start, the
safety wall or a stopped task, left the developer merging on GitHub by hand).

The line never circles (the landing queue deadlocked for hours, each task "3rd in line, after" the next): line() is the
one order of a repo's base, read from the line's record on each task (KEY) and never from a task's own view. A head
cleared to land keeps its place until it lands: it once left the line at the go, and the merge call's second ask
(at_the_call) put it back at the end, so every head in turn went to the back and none landed. Only what is waiting to
land is in line (Ready, its merge on its way, no failure on it): one that can't land (sent back to its worker, a
failure on it, withdrawn) steps aside, and one past STALL at the head steps aside to the end with its cause on its row,
so the rest go on. Every row's place is written from the same order at once. Turned down: a lock or claim file per
base (the task list's own lock already serializes every scheduler's tick, and a second record of the order could
disagree with this one)."""
import os

from .base import now

KEY = "land_line"   # {since: when it joined, turn?: the base commit it was brought up to date with, at?: when it became
#                     the head, aside?: {at, why}: it stepped aside from the head after STALL}
STALL = 90 * 60 * 1000   # a head that holds the line this long without landing steps aside (VISION promise 1)
LEFT = "land_line_left"   # {since, keep?}: its place when it left the line; back at it only when keep() says so
SETTING = "tasks.land_up_to_date"
UNREAD = "Waits: its base's newest commit couldn't be read on GitHub"
IN_LINE = "Waits its turn to land: "
UPDATED = "Brought up to date with "   # bring_up's wait: its checks run on the rebased commit, then it lands
PUSH_WAIT = "Couldn't reach GitHub to push"   # bring_up's push didn't go out: tried again (merge_gate.merge_waits)
AT_WORK = "Waits: its agent is at work in its folder; Herdr brings it up to date once that turn ends"
UNFETCHED = "Waits: its base's newest commit couldn't be fetched into its folder"
PUSH_LIMIT = 30 * 60 * 1000   # a push of one rebase failing this long is said to its worker (a hook of the repo's)


def on(s, t):
    """Land only up to date for the task's repo (its own value, then Everywhere's), default on."""
    try:
        from . import effective_settings as E
        return E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING).value is not False
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return True


def keep(t):
    """What took t out of the line was a verdict of an older head (merge_wait.stale_verdict): it comes back at its old
    place, once, not at the end."""
    if isinstance(t.get(LEFT), dict):
        t[LEFT]["keep"] = True


def waits(err):
    return str(err or "").startswith((IN_LINE, UPDATED, PUSH_WAIT)) or err in (UNREAD, AT_WORK, UNFETCHED)


def leave(t, turn=False):
    """Out of the line: a hold before this one holds it (a turn stays only with turn False: its checks run after its
    rebase), or the setting is off."""
    if isinstance(t.get(KEY), dict) and (turn or not t[KEY].get("turn")):
        t.pop(KEY)


def held_before(t, words):
    """A hold before this one holds t (merge_gate.decide): out of the line. The head keeps its turn only while it waits
    for its checks after its rebase; held for anything else (the person's hold, a failure) it steps aside."""
    from .landing import CHECKS_WAIT
    from .merge_guard import RUNNING
    from .merge_wait import WAITING
    leave(t, turn=not (words in (RUNNING, WAITING) or str(words or "").startswith(CHECKS_WAIT)))


def _said(t, words):
    """Its row says what it waits for (pr.wait, agents.ready_wait); a go takes this hold's words away."""
    pr = t.get("pr") or {}
    if words:
        pr["wait"] = words
    elif waits(pr.get("wait")):
        pr.pop("wait")
    return words


def waiting(x):
    """In line to land: Ready, its merge on its way (a Stop withdrew none), not merged nor in GitHub's merge queue (which
    orders it from there), no failure on it. One sent back to its worker
    (Working), or with a failure that needs someone (attention), can't land: it holds no place."""
    from .landing import MERGE_ON_ITS_WAY
    from .store import TaskState
    return isinstance(x.get(KEY), dict) and x.get("state") == TaskState.READY and not x.get("merged") \
        and not x.get("attention") and not x.get("archived") and not x.get("merge_queued") \
        and any(x.get(k) for k in MERGE_ON_ITS_WAY)


def line(s, repo, base, t=None, at=None):
    """The one order of the tasks waiting to land on repo's base, head first: the one whose turn it is, then by when
    each joined (then its id, so two never tie). t: the task asking, in line whatever it waits on. Kept true as it is
    read, for every task at once: one that can't land leaves the line (a turn it held with it), only the head keeps a
    turn, and a head that held it past STALL steps aside to the end with its cause (aside), so the rest go on."""
    at = at or now()
    same = [x for x in (getattr(s, "data", None) or {}).get("tasks") or []
            if isinstance(x.get(KEY), dict) and (x.get("pr") or {}).get("repo") == repo and (x.get("base") or "main") == base]
    if t is not None and isinstance(t.get(KEY), dict) and not any(x is t for x in same):
        same.append(t)   # the task asking is in line, even read from a list it isn't saved in yet
    for x in same:
        if x is not t and not waiting(x):
            x[LEFT] = {"since": x.pop(KEY).get("since")}   # its place, back only if what took it out proves stale (keep)
            s.dirty = True
    order = lambda x: (not x[KEY].get("turn"), x[KEY].get("since") or 0, str(x.get("id") or ""))  # noqa: E731
    members = sorted((x for x in same if KEY in x), key=order)
    if len(members) > 1 and at - (members[0][KEY].get("at") or at) > STALL:
        head = members[0]
        why = " ".join(str(((head.get("pr") or {}).get("wait")) or "cause unknown").split())[:200]
        head[KEY] = {"since": at, "aside": {"at": at, "why": why}}
        members, s.dirty = members[1:] + [head], True
    for i, x in enumerate(members):
        if i and (x[KEY].get("turn") or x[KEY].get("at")):   # one turn per base: the head's
            x[KEY].pop("turn", None)
            x[KEY].pop("at", None)
            s.dirty = True
        elif not i and not x[KEY].get("at"):   # its limit runs from when it became the head (its hold asked or not)
            x[KEY]["at"], s.dirty = at, True
    return members


def place(s, members, i):
    """Its row's words at place i of the line (never the head's): its place, and the task right before it."""
    words, aside = f"{IN_LINE}{_nth(i + 1)} in line, after {s.name(members[i - 1])}", members[i][KEY].get("aside")
    if isinstance(aside, dict):   # VISION promise 1: a stall says since when and its cause
        words += f". It held the head for {STALL // 60000} minutes without landing and stepped aside: {aside['why']}"
    return words


def _places(s, members, t):
    """Every other row that shows a place in line says its place in this same order now (never two orders on screen),
    and one that stepped aside says so, whatever it showed before."""
    for i, x in enumerate(members):
        if x is t or not (str((x.get("pr") or {}).get("wait") or "").startswith(IN_LINE) or i and x[KEY].get("aside")):
            continue
        words = place(s, members, i) if i else None
        if (x.get("pr") or {}).get("wait") != words:
            _said(x, words)
            s.dirty = True


def landed(s, t):
    """GitHub merged t (or its merge queue took it): out of the line, and every row behind it says its new place now."""
    if isinstance(t.get(KEY), dict):
        t.pop(KEY)
        s.dirty = True
        _places(s, line(s, t["pr"]["repo"], t.get("base") or "main"), None)


def look(forge, repo, base, head):
    """(base's newest commit, whether head has it in its history): each None when GitHub didn't say."""
    tip = forge.tip(repo, base)
    return tip, forge.contains(repo, head, tip) if tip else None


def _nth(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def hold(s, t, head, v, forge):
    """The Merge gate's hold: None when task t may land at head (its head has its base's newest commit, or the setting
    is off and GitHub doesn't ask for it); else a wait with its place in line, UNREAD, or at its turn bring_up's."""
    if s is None or not (on(s, t) or (v or {}).get("mergeStateStatus") == "BEHIND"):
        leave(t, turn=True)
        return _said(t, None)
    repo, base, into = t["pr"]["repo"], t.get("base") or "main", (v or {}).get("baseRefName") or t.get("base") or "main"
    if not isinstance(t.get(KEY), dict):
        left = t.pop(LEFT, None)
        back = isinstance(left, dict) and left.get("keep") and left.get("since")
        t[KEY], s.dirty = {"since": back or now()}, True
    members = line(s, repo, base, t)
    _places(s, members, t)
    i = next(n for n, x in enumerate(members) if x is t)
    if i:
        return _said(t, place(s, members, i))
    tip, has = look(forge, repo, into, head)
    if has is None:
        return _said(t, UNREAD)
    if not has and forge.has_queue(repo, into):   # GitHub's merge queue checks it on the base's newest commit itself
        leave(t, turn=True)
        return _said(t, None)
    if t[KEY].get("turn") != tip:   # its turn, on this base commit (its limit runs from when it became the head)
        t[KEY]["turn"] = tip
        t[KEY].pop("aside", None)
        s.dirty = True
    if has:   # the head keeps its place until it lands (or is in GitHub's merge queue): the merge call asks again
        return _said(t, None)
    words = bring_up(s, t, head, into, tip)
    if str(words).startswith(UPDATED):
        t[KEY]["at"] = now()   # it moved on: its limit runs again while its checks run on the rebased commit
    _said(t, words if waits(words) else None)
    return words


def _only_moved(t, head, at):
    """True when commit `at` is `head` moved by Herdr's own rebases alone (t["moved_heads"]): one not pushed yet."""
    got = {head}
    for m in t.get("moved_heads") or []:
        if isinstance(m, dict) and m.get("from") in got:
            got.add(m.get("to"))
    return at != head and at in got


def _push(s, t):
    """Pushes the rebased branch its folder is at, as stack.rebase_branch does: {} or {pr_error}."""
    from .github import pr_push
    pr = t.get("pr") or {}
    if not pr.get("number") or not pr.get("repo") or pr.get("branch"):
        return {}
    try:
        pr_push(s, t, pr["repo"])
    except Exception as e:  # noqa: BLE001: said as the rebase's own push failure is
        return {"pr_error": str(e)}
    return {}


def bring_up(s, t, head, into, tip):
    """Its turn came and it is behind into's newest commit tip: Herdr rebases its branch onto it in its own worktree
    and pushes (stack.rebase_branch: its review rounds and the person's Accept of head carry over, the same own changes
    on a new base). -> UPDATED's wait (its checks run again, then it lands), AT_WORK while its agent is mid-turn there,
    PUSH_WAIT's when the push didn't go out (tried again at the next look, PUSH_LIMIT long), UNFETCHED when there was
    nothing newer here to rebase onto; a conflict, or what a rebase there can't do, its worker's words."""
    from . import stack
    from .base import git
    from .github import base_tip_ref, mid_turn
    if t.get("worktree") and mid_turn(s, t):
        return AT_WORK
    ref, wt = base_tip_ref(s, t, fetch=True), t.get("worktree")
    at = git(wt, "rev-parse", "HEAD")[1] if wt and os.path.isdir(wt) else ""
    unpushed = bool(at) and _only_moved(t, head, at)
    res = ({"todo": f"{into} isn't in its folder to rebase onto"} if not ref else
           {"todo": f"its folder is at {at[:7] or 'no commit'}, not at {head[:7]}, the commit that lands"}
           if at and at != head and not unpushed else
           stack.rebase_branch(s, t, ref))
    new = res.get("rebased")
    if unpushed and new == at and not res.get("pr_error"):
        res.update(_push(s, t))
    if new and new == head and not res.get("pr_error"):
        return UNFETCHED
    failed = None
    if new and res.get("pr_error"):
        f = t.get("push_failed")
        if not isinstance(f, dict) or f.get("head") != head:
            f = t["push_failed"] = {"head": head, "since": now()}
            s.dirty = True
        if now() - f["since"] < PUSH_LIMIT:
            return f"{PUSH_WAIT} its branch, rebased onto {into}: {res['pr_error']}"
        failed = f"its push has failed for {PUSH_LIMIT // 60000} minutes: {res['pr_error']}"
    if not failed and new and new != head and (t.get("pushed") or {}).get("sha") == new:
        t.pop("push_failed", None)
        a = t.get("landing_accepted")
        if isinstance(a, dict) and a.get("head") == head:
            a["head"] = new   # the person's Accept of head: the same work on its new base (as review_ledger.moved_reviewed)
            a.pop("seen", None)
        return f"{UPDATED}{into} ({tip[:7]}): its checks run again on {new[:7]}, then it lands as its Merge setting says."
    if res.get("conflict"):
        why = f"it conflicts with {into}'s newest commit ({tip[:7]}) in {', '.join(res['conflict'][:5])}"
    else:
        why = (f"Herdr couldn't bring it up to date with {into}'s newest commit ({tip[:7]}) itself: "
               f"{failed or res.get('todo') or 'its pushed branch is not the one rebased'}")
    return (f"It is behind {into}, and {why}. Rebase onto {into}, resolve what conflicts, run the checks, commit, and "
            "hand it in again.")


def at_the_call(s, t, head, v, forge):
    """hold() asked again with the base read afresh, right before the merge call (merge_guard.pr_merge): another task
    may have landed while this one wrote its landing record. GitHub's merge pins no base, so a merge in the moment after
    this read is caught only by the repo's "Require branches to be up to date before merging"."""
    return hold(s, t, head, v, forge)
