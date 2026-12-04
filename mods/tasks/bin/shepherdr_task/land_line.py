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
Only a real conflict (or what a rebase there can't do) goes to its worker. The same when GitHub's own rule asks for it
(mergeStateStatus BEHIND: "Require branches to be up to date before merging"), whatever this setting says. Turned
down: GitHub's update-branch (a merge commit Herdr never pushed: the merge is pinned to the commit Herdr pushed, and
its worker's next push would be refused), and handing every behind branch to its worker (one that can't start, the
safety wall or a stopped task, left the developer merging on GitHub by hand)."""
import os

from .base import now

KEY = "land_line"   # {since: when it joined, turn?: the base commit its worker was asked to bring it up to date with}
SETTING = "tasks.land_up_to_date"
UNREAD = "Waits: its base's newest commit couldn't be read on GitHub"
IN_LINE = "Waits its turn to land: "
UPDATED = "Brought up to date with "   # bring_up's wait: its checks run on the rebased commit, then it lands
PUSH_WAIT = "Couldn't reach GitHub to push"   # bring_up's push didn't go out: tried again (merge_gate.merge_waits)
AT_WORK = "Waits: its agent is at work in its folder; Herdr brings it up to date once that turn ends"


def on(s, t):
    """Land only up to date for the task's repo (its own value, then Everywhere's), default on."""
    try:
        from . import effective_settings as E
        return E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING).value is not False
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return True


def waits(err):
    return str(err or "").startswith((IN_LINE, UPDATED, PUSH_WAIT)) or err in (UNREAD, AT_WORK)


def leave(t, turn=False):
    """Out of the line: a hold before this one holds it (a turn stays: its checks run after its rebase), or it lands."""
    if isinstance(t.get(KEY), dict) and (turn or not t[KEY].get("turn")):
        t.pop(KEY)


def _said(t, words):
    """Its row says what it waits for (pr.wait, agents.ready_wait); a go takes this hold's words away."""
    pr = t.get("pr") or {}
    if words:
        pr["wait"] = words
    elif waits(pr.get("wait")):
        pr.pop("wait")
    return words


def _ahead(s, t, repo, base):
    """This list's tasks waiting to land on repo's base before t: the one whose turn it is, then by when each joined.
    Only a Ready one whose merge is on its way (a Stop withdrew none), or one whose worker brings it up to date."""
    from .landing import MERGE_ON_ITS_WAY
    from .store import TaskState
    order = lambda x: (not x[KEY].get("turn"), x[KEY].get("since") or 0)
    return sorted((x for x in (getattr(s, "data", None) or {}).get("tasks") or [] if x is not t and isinstance(x.get(KEY), dict)
                   and (x.get("pr") or {}).get("repo") == repo and (x.get("base") or "main") == base and order(x) < order(t)
                   and (x.get("state") == TaskState.READY and any(x.get(k) for k in MERGE_ON_ITS_WAY)
                        or x[KEY].get("turn") and x.get("state") == TaskState.RUNNING)), key=order)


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
        t[KEY], s.dirty = {"since": now()}, True
    ahead = _ahead(s, t, repo, base)
    if ahead:
        return _said(t, f"{IN_LINE}{_nth(len(ahead) + 1)} in line, after {s.name(ahead[0])}")
    tip, has = look(forge, repo, into, head)
    if has is None:
        return _said(t, UNREAD)
    if has or forge.has_queue(repo, into):   # GitHub's merge queue checks it on the base's newest commit itself
        leave(t, turn=True)
        return _said(t, None)
    t[KEY]["turn"], s.dirty = tip, True
    words = bring_up(s, t, head, into, tip)
    _said(t, words if waits(words) else None)
    return words


def bring_up(s, t, head, into, tip):
    """Its turn came and it is behind into's newest commit tip: Herdr rebases its branch onto it in its own worktree
    and pushes (stack.rebase_branch: its review rounds and the person's Accept of head carry over, the same own changes
    on a new base). -> UPDATED's wait (its checks run again, then it lands), AT_WORK while its agent is mid-turn there,
    PUSH_WAIT's when the push didn't go out; a conflict, or what a rebase there can't do, its worker's words."""
    from . import stack
    from .base import git
    from .github import base_tip_ref, mid_turn
    if t.get("worktree") and mid_turn(s, t):
        return AT_WORK
    ref, wt = base_tip_ref(s, t, fetch=True), t.get("worktree")
    at = git(wt, "rev-parse", "HEAD")[1] if wt and os.path.isdir(wt) else ""
    res = ({"todo": f"{into} isn't in its folder to rebase onto"} if not ref else
           {"todo": f"its folder is at {at[:7] or 'no commit'}, not at {head[:7]}, the commit that lands"} if at and at != head else
           stack.rebase_branch(s, t, ref))
    new = res.get("rebased")
    if new and res.get("pr_error"):
        return f"{PUSH_WAIT} its branch, rebased onto {into}: {res['pr_error']}"
    if new and new != head and (t.get("pushed") or {}).get("sha") == new:
        a = t.get("landing_accepted")
        if isinstance(a, dict) and a.get("head") == head:
            a["head"] = new   # the person's Accept of head: the same work on its new base (as review_ledger.moved_reviewed)
            a.pop("seen", None)
        return f"{UPDATED}{into} ({tip[:7]}): its checks run again on {new[:7]}, then it lands as its Merge setting says."
    if res.get("conflict"):
        why = f"it conflicts with {into}'s newest commit ({tip[:7]}) in {', '.join(res['conflict'][:5])}"
    else:
        why = (f"Herdr couldn't bring it up to date with {into}'s newest commit ({tip[:7]}) itself: "
               f"{res.get('todo') or 'its pushed branch is not the one rebased'}")
    return (f"It is behind {into}, and {why}. Rebase onto {into}, resolve what conflicts, run the checks, commit, and "
            "hand it in again.")


def at_the_call(s, t, head, v, forge):
    """hold() asked again with the base read afresh, right before the merge call (merge_guard.pr_merge): another task
    may have landed while this one wrote its landing record. GitHub's merge pins no base, so a merge in the moment after
    this read is caught only by the repo's "Require branches to be up to date before merging"."""
    return hold(s, t, head, v, forge)
