"""What lands is what was checked (layer 8, dmalis/shepherdr#832; docs/specs/layers/8-the-review-ledger.md, "What lands
is what was checked"): the Merge gate's up-to-date hold and the line it keeps.

GitHub's merge pins only the head. Two pull requests that each passed alone merged one after the other, and main went
over its code budget: the second's checks ran on a main without the first. With Land only up to date on (the setting
SETTING, Everywhere or a repo, default on) a task lands only while its head has its base's newest commit in its history,
read from the branch itself (GhCli.tip, never baseRefOid): its green checks at head then ran on exactly what lands. One
task of a list per repo and base is brought up to date at a time: tasks that reach this hold join the line (KEY); the
first behind its base gets its turn (its worker's words: rebase, check, hand in again) and keeps it while its worker
works; the rest wait, their place on their row. A base with GitHub's merge queue lands through it as before (its
entries are checked on the newest commit there). Turned down: needing a queue (GitHub has one only for organisations'
repos), and asking every task behind to rebase at once (each base move would wake them all)."""
from .base import now

KEY = "land_line"   # {since: when it joined, turn?: the base commit its worker was asked to bring it up to date with}
SETTING = "tasks.land_up_to_date"
UNREAD = "Waits: its base's newest commit couldn't be read on GitHub"
IN_LINE = "Waits its turn to land: "


def on(s, t):
    """Land only up to date for the task's repo (its own value, then Everywhere's), default on."""
    try:
        from . import effective_settings as E
        return E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING).value is not False
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return True


def waits(err):
    return str(err or "").startswith(IN_LINE) or err == UNREAD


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
    is off); else a wait with its place in line, UNREAD, or at its turn its worker's words to bring it up to date."""
    if s is None or not on(s, t):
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
    _said(t, None)
    return (f"It is behind {into}'s newest commit ({tip[:7]}), and Land only up to date merges only a branch that has "
            f"it, so its checks ran on what lands. Its turn to land came: rebase onto {into}.")


def at_the_call(s, t, head, v, forge):
    """hold() asked again with the base read afresh, right before the merge call (merge_guard.pr_merge): another task
    may have landed while this one wrote its landing record. GitHub's merge pins no base, so a merge in the moment after
    this read is caught only by the repo's "Require branches to be up to date before merging"."""
    return hold(s, t, head, v, forge)
