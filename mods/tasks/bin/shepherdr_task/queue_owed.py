"""A failed ready's merge queue entry, owed out (dmalis/shepherdr#576; A4 round 5, #298).

A ready that couldn't make GitHub show its pull request's `Part of #n` lines (issue_link.Unlinked, also after GitHub
refused its follow-up line: github.Unsaid) takes that pull request out of GitHub's merge queue. When GitHub couldn't say
or couldn't take it out, the dequeue is owed: `dequeue_owed` on the task, {"<repo>#<number>": when} for each pull request
it is owed for, so it stays on the pull request it belongs to whatever the task's `pr` says later (an older `true`, from
before, names none: it becomes the task's notice, `queue_unsure`, and nothing acts on it: migrate()).

It is settled (out of the queue and off merging by itself, as GitHub says when asked again) before Herdr asks GitHub to
merge or queue that pull request (merge_guard.pr_merge: until then the guard holds it, saying the old entry may still be
active), and by the tick once GitHub answers (owed_pass). A read of its description settles nothing: what the description
says is no word on the queue. Nothing here queues or merges anything."""

import json

from .base import now

# reads of the queue per settling: out of the queue, then off merging by itself (GitHub keeps auto-merge on a pull
# request it takes out of its queue), then GitHub's word that both are off
READS = 3
HOLD = ("Pull request #{n}'s earlier entry in GitHub's merge queue may still be active (Herdr couldn't take it out: "
        "{err}): Herdr takes it out once GitHub answers, then merges it as asked.")


NOTICE = "queue_unsure"  # an older `true`'s notice on the task (migrate())
UNSURE_WORDS = ("An earlier entry in GitHub's merge queue may still be active: a failed ready couldn't take it out, and "
                "Herdr's older record doesn't say which pull request it was. Look on GitHub.")


def key(number, repo):
    return f"{str(repo or '').lower()}#{int(number)}"


def owed(task):
    """[(number, repo)] the task owes a dequeue for. An older `true` names none: its task's `pr` may have changed since
    (--pr, --pr "" and a pull request found again, take_pr), so it is the task's notice, never acted on (migrate())."""
    o = task.get("dequeue_owed")
    out = []
    for k in o if isinstance(o, dict) else ():
        repo, _, n = str(k).rpartition("#")
        if repo and n.isdigit():
            out.append((int(n), repo))
    return out


def owe(task, number, repo, at=None):
    """A dequeue owed for this pull request, kept beside any other one owed."""
    migrate(task)  # an older `true` (or this change's earlier "?" record) names none: the task's notice, beside this one
    o = task.get("dequeue_owed")
    mine = dict(o) if isinstance(o, dict) else {}
    mine.setdefault(key(number, repo), at or now())
    task["dequeue_owed"] = mine


def take_over(s, task, number, repo):
    """The merge guard (hold()), for a task whose pull request another task of the store still owes out (it took it with
    --pr, or found it again by its branch): this task takes it over and settles it before Herdr queues or merges it, and
    the other task's tick no longer touches the entry this one makes."""
    k = key(number, repo)
    for o in (getattr(s, "data", None) or {}).get("tasks") or ():
        if o is task:
            continue
        theirs = o.get("dequeue_owed")
        if isinstance(theirs, dict) and k in theirs:
            owe(task, number, repo, theirs.pop(k))
            if not theirs:
                o.pop("dequeue_owed")
            s.dirty = True


def still_owed(task, s=None):
    """The words a wait for GitHub's request limit (merge_gate.merge_now) keeps when the task's pull request still owes
    its earlier entry out, by this task or another of the store (s: the guard takes that over once it is asked): ""
    when nothing is owed for it."""
    pr = task.get("pr") or {}
    tasks = [task, *((getattr(s, "data", None) or {}).get("tasks") or ())]
    if not pr.get("number") or key(pr["number"], pr.get("repo")) not in {key(n, r) for o in tasks for n, r in owed(o)}:
        return ""
    return (f" Pull request #{pr['number']}'s earlier entry in GitHub's merge queue may still be active: Herdr takes it "
            "out once GitHub answers, then merges it as asked.")


def _settled(task, number, repo):
    o = task.get("dequeue_owed")
    if isinstance(o, dict):
        o.pop(key(number, repo), None)
        if not o:
            task.pop("dequeue_owed")
    else:
        task.pop("dequeue_owed", None)
    pr = task.get("pr") or {}
    if pr.get("number") == number and key(number, pr.get("repo")) == key(number, repo):
        task.pop("merge_queued", None)  # the entry it marked is out: GitHub's queue and the task agree


def read(number, repo):
    """GitHub's word on the pull request's queue: {"id", "state", "in", "auto"}, and None, why when it didn't give each
    of them (a field left out is no "not in the queue")."""
    from . import github
    owner, _, name = str(repo).partition("/")
    ok, out, err = github.gh("api", "graphql", "-f", f"query={github.QUEUE_QUERY}", "-f", f"owner={owner}",
                             "-f", f"name={name}", "-F", f"n={number}")
    try:
        p = json.loads(out)["data"]["repository"]["pullRequest"] if ok else None
    except (ValueError, TypeError, KeyError):
        p = None
    if not isinstance(p, dict) or not p.get("id") or not p.get("state") or \
            not isinstance(p.get("isInMergeQueue"), bool) or "autoMergeRequest" not in p:
        return None, (err or "").strip() or "GitHub didn't say whether it is in its merge queue"
    return {"id": p["id"], "state": p["state"], "in": p["isInMergeQueue"], "auto": bool(p["autoMergeRequest"])}, None


def settle(task, number, repo):
    """Out of GitHub's merge queue and off merging by itself, until GitHub says both are off (or it isn't open any
    more): then nothing is owed for it. -> (None when settled, else why not: GitHub's words; whether it took anything
    out). What was owed stays until it settles."""
    from . import github
    took = False
    for _ in range(READS):
        q, err = read(number, repo)
        if q is None:
            return err, took
        if q["state"] != "OPEN" or not (q["in"] or q["auto"]):
            _settled(task, number, repo)
            return None, took
        ok, _, err = github.gh("api", "graphql", "-f", f"query={github.DEQUEUE if q['in'] else github.NO_AUTO}",
                               "-f", f"id={q['id']}")
        if not ok:
            return (err or "").strip() or "GitHub refused", took
        took = True
    return "GitHub still shows it in its merge queue", took


def out_of_queue(task, number, repo):
    """A failed ready's pull request out of GitHub's merge queue now, or owed. Words for the person when it couldn't,
    else ""."""
    if not number or not repo:
        return ""  # no pull request on GitHub to take out
    owe(task, number, repo)
    err = settle(task, number, repo)[0]
    return "" if err is None else (f" Its entry in GitHub's merge queue may still be active ({err}): Herdr takes it out "
                                   "once GitHub answers, and makes no merge or queue request for it till then.")


def hold(task, s=None):
    """The merge guard (merge_guard.pr_merge), before Herdr asks GitHub to merge or queue the task's pull request: a
    dequeue owed for it, by this task or another of the store (s), is settled first. None to go on, else the hold's
    words (a wait: waits())."""
    pr = task.get("pr") or {}
    if not pr.get("number"):
        return None
    if s is not None:
        take_over(s, task, pr["number"], pr.get("repo"))
    if not task.get("dequeue_owed"):
        return None
    mine = key(pr["number"], pr.get("repo"))
    for number, repo in owed(task):
        if key(number, repo) == mine:
            err = settle(task, number, repo)[0]
            if err is not None:
                return HOLD.format(n=number, err=err)
    return None


def waits(err):
    """A merge held only for an owed dequeue (hold()'s words)."""
    head, _, tail = HOLD.partition("{err}")
    return str(err or "").endswith(tail) and head.split("{n}")[-1] in str(err or "")


def owed_pass(s, t, report):
    """The tick, for a task that owes a dequeue: each pull request owed out once GitHub answers, then nothing more is
    owed for it. It never queues or merges anything; one it can't name (an older record) becomes the task's notice
    (migrate()), never acted on, on this pass, before its merge on its own (tick.py). news.py's pass tells it (untold())."""
    if migrate(t):
        report.setdefault("github_error", []).append(f"{s.ref(t)}: {UNSURE_WORDS}")
        s.dirty = True
    for number, repo in owed(t):
        err, took = settle(t, number, repo)
        s.dirty = True
        if took:
            report.setdefault("unqueued", []).append(s.ref(t))
        if err is not None and (took or not quiet(err)):
            # GitHub's request limit, or no answer at all, before anything was asked of it: the next pass asks again
            report.setdefault("github_error", []).append(f"{s.ref(t)}: couldn't take pull request #{number} out of the "
                                                        f"merge queue: {err}")


# this change's earlier saved shape: dequeue_owed kept "?" (with "?said" or "?shown") beside the owed pull requests,
# and may have put UNSURE_WORDS on the task's attention line
EARLIER = ("?", "?said", "?shown")


def migrate(t):
    """A record that names no pull request as the task's own notice: `queue_unsure`, {"at": when, "told": when its
    news line was queued (news.py)}. That is an older `dequeue_owed: true`, or this change's earlier "?" keys and the
    attention line they set. A field of its own, never `attention`: no other problem replaces or clears it (a failing
    check, a conflict handed back to its agent), and it holds no merge of the pull request the task has now
    (dmalis/shepherdr#624). Its card shows it beside any other problem, until someone says they checked GitHub
    (`shepherdr-task queue-checked`, its card's button): Herdr can't confirm it gone itself, since it doesn't know which pull
    request it was. -> True when it changed the task."""
    o = t.get("dequeue_owed")
    if o is True:
        t.pop("dequeue_owed")
    elif isinstance(o, dict) and any(k in o for k in EARLIER):
        for k in EARLIER:
            o.pop(k, None)
        if not o:
            t.pop("dequeue_owed")
        if t.get("attention") == UNSURE_WORDS:
            t.pop("attention")
            t.pop("attention_at", None)
    else:
        return False
    t.setdefault(NOTICE, {"at": now()})
    return True


def untold(t):
    """The task's notice, not told to its space's Assistant yet (news.py's pass tells it, once)."""
    n = t.get(NOTICE)
    return isinstance(n, dict) and not n.get("told")


def news_words(ref):
    """The notice's news line, after its title (news.news_line)."""
    return (f"{UNSURE_WORDS} Herdr doesn't touch it, and its card shows this until it's checked. Tell the person in a "
            f"line; once they say they checked GitHub, run shepherdr-task queue-checked {ref} (or they press I checked GitHub "
            "on its card).")


def cmd_queue_checked(args):
    """The person checked GitHub for the earlier merge queue entry an older record couldn't name (unsure()): the
    task's notice is cleared."""
    from .output import say, view
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        migrate(t)  # an earlier record no pass has turned into the notice yet
        had = bool(t.pop(NOTICE, None))
        s.dirty = s.dirty or had
        v = view(s, t)
    say(args, v, f"{s.name(t)}: noted, the earlier merge queue entry was checked." if had
        else f"{s.name(t)} has no earlier merge queue entry to check.")


def quiet(err):
    from . import ghbudget
    return ghbudget.limited(err) or str(err).startswith("GitHub didn't say")
