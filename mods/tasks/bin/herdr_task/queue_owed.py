"""A failed ready's merge queue entry, owed out (dmalis/shepherdr#576; A4 round 5, #298).

A ready that couldn't make GitHub show its pull request's `Part of #n` lines (issue_link.Unlinked, also after GitHub
refused its follow-up line: github.Unsaid) takes that pull request out of GitHub's merge queue. When GitHub couldn't say
or couldn't take it out, the dequeue is owed: `dequeue_owed` on the task, {"<repo>#<number>": when} for each pull request
it is owed for, so it stays on the pull request it belongs to whatever the task's `pr` says later (an older `true`, from
before, meant the task's own pull request).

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


UNSURE = "?"  # an older `true` no pull request can be named for, kept beside new ones until the tick says it


def key(number, repo):
    return f"{str(repo or '').lower()}#{int(number)}"


def owed(task):
    """[(number, repo)] the task owes a dequeue for. An older `true` is its own pull request's, but only one ready opened:
    a pull request it took (`taken`, which take_pr can point elsewhere) is no sure word on which one it was, and with
    none to name it is []: said, never acted on (owed_pass)."""
    o = task.get("dequeue_owed")
    if isinstance(o, dict):
        out = []
        for k in o:
            repo, _, n = str(k).rpartition("#")
            if repo and n.isdigit():
                out.append((int(n), repo))
        return out
    pr = task.get("pr") or {}
    sure = o and pr.get("number") and pr.get("repo") and not pr.get("taken")
    return [(int(pr["number"]), pr["repo"])] if sure else []


def owe(task, number, repo, at=None):
    """A dequeue owed for this pull request, kept beside any other one owed."""
    o = task.get("dequeue_owed")
    mine = dict(o) if isinstance(o, dict) else {key(n, r): now() for n, r in owed(task)} or ({UNSURE: now()} if o else {})
    mine.setdefault(key(number, repo), at or now())
    task["dequeue_owed"] = mine


def bind(task):
    """Before the task's pull request changes (commands.take_pr): an older `true` becomes the pull request it is owed for,
    so it stays there whatever `pr` says next. One it can't name stays as it is, said by the tick, never acted on."""
    if task.get("dequeue_owed") is True and owed(task):
        task["dequeue_owed"] = {key(n, r): now() for n, r in owed(task)}


def take_over(s, task, number, repo):
    """A task taking a pull request (commands.take_pr) takes over what another task still owes for it: its merge guard
    settles it before Herdr queues or merges it, and the other task's tick no longer touches the entry this one makes."""
    k = key(number, repo)
    for o in s.data["tasks"]:
        if o is task:
            continue
        bind(o)
        theirs = o.get("dequeue_owed")
        if isinstance(theirs, dict) and k in theirs:
            owe(task, number, repo, theirs.pop(k))
            if not theirs:
                o.pop("dequeue_owed")
            s.dirty = True


def still_owed(task):
    """The words a wait for GitHub's request limit (commands.merge_now) keeps when the task's pull request still owes
    its earlier entry out: "" when nothing is owed for it."""
    pr = task.get("pr") or {}
    if not pr.get("number") or key(pr["number"], pr.get("repo")) not in {key(n, r) for n, r in owed(task)}:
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


def hold(task):
    """The merge guard (merge_guard.pr_merge), before Herdr asks GitHub to merge or queue the task's pull request: a
    dequeue owed for it is settled first. None to go on, else the hold's words (a wait: waits())."""
    pr = task.get("pr") or {}
    if not task.get("dequeue_owed") or not pr.get("number"):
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
    owed for it. It never queues or merges anything; one it can't name (an older `true` with no pull request on the
    task) is said, never acted on another."""
    o = t.get("dequeue_owed")
    if (o is True and not owed(t)) or (isinstance(o, dict) and UNSURE in o):
        report.setdefault("github_error", []).append(
            f"{s.ref(t)}: a merge queue entry was owed out, but Herdr can't tell which pull request it was for; look on "
            "GitHub")
        if isinstance(o, dict):
            o.pop(UNSURE)
        if not isinstance(o, dict) or not o:
            t.pop("dequeue_owed", None)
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


def quiet(err):
    from . import ghbudget
    return ghbudget.limited(err) or str(err).startswith("GitHub didn't say")
