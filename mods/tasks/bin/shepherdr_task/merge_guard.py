"""The one merge guard (dmalis/shepherdr#411, #327): every merge Herdr makes of a task goes through here.

#411: a hold that one kind of task needed (a Triage fix that must not merge while Triage is paused, nor locally) had to
be added in four places, and a first version missed three. Now there is one call per kind of merge:
- pr_merge(): the only `gh pr merge` of a task, whoever asks for it: ready's merge on its own (hand_in.finalize),
  the tick's (Merge once checks pass), shepherdr-task merge and Accept (all through merge_gate._merge_now), and the merge
  queue's requeues (github.queue_merge: tick.queue_pass, systemic.dropped and systemic.let_go). hold() runs first.
- local(): a merge here, in the folder (Accept's fast-forward, or its agent asked to merge): what holds it, or None.
The holds live in hold() and local(), in one place; a new one is added there and holds every path.

#327: a merge on its own went through while a check main didn't require had already failed at the pull request's
head, and main went red. A merge now never lands while Herdr knows a check is red at the commit it merges, required or
not: a red row holds it (pr_problem's words, so its agent hears it as any failed check), and a check Herdr saw red at
that commit and that runs again (a rerun, a run cut off at its time limit, or a run the description's edit started:
read()) holds it as running until it passes. A running check that was never red follows the merge setting as before
(github.merge_checks()). The record of what was red is kept per commit (note()), so what an earlier commit showed
never decides for a newer one, and hold() merges only on a view of GitHub at the very commit it merges.

Finding e84d70ba69: `ready --pr-body` edits the description, a workflow that runs on `edited` (the fork's
fork-check) starts again, and the same ready read the old failed run: "merging it failed: Checks failing". Herdr's own
edits are kept (edited()); for EDIT_RERUN_MS after one, at its commit, a red run started before it, of a workflow that
runs on `edited`, reads as running again until GitHub lists the new run (then github.latest_checks() takes that)."""

import os
import re

from . import github
from .base import git, now

RUNNING = "Checks are still running."  # commands.CHECKS_RUNNING: a wait, never a failure
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
EDIT_RERUN_MS = 5 * 60000  # GitHub lists the run an edit started within this; past it the old red run stands again


# ---- what is red, per commit ---------------------------------------------------------------------------------------

def key(c):
    """A check's identity: its workflow and its name (two workflows may have a job of the same name)."""
    return f"{c.get('workflowName') or ''}/{c.get('name') or c.get('context') or ''}"


def _word(c):
    return (c.get("conclusion") or c.get("state") or "").upper()


def red_row(c):
    """A check that failed (pr_problem()'s set: FAILURE, ERROR, CANCELLED, TIMED_OUT, ...)."""
    return _word(c) in github.BAD


def note(t, v):
    """Keeps what was red at the head v shows (v: a view as a merge reads it, after read()): pr["checks_at"] =
    {head, red: [key()]}. A check joins red when a row of it is red (or was, before an edit restarted it), and leaves
    it when a row of it passed, or when a whole read no longer lists it; a read that couldn't see every check keeps
    it. Another head starts afresh, but only the commit Herdr pushed when it pushed one: a merge is pinned to that one
    (merge_wait.pinned), and a view still at an older commit (GitHub catching up) never wipes its record. True when it
    changed."""
    pr, head = t.get("pr"), v.get("headRefOid")
    if not isinstance(pr, dict) or not head:
        return False
    pushed = (t.get("pushed") or {}).get("sha")
    if pushed and head != pushed:
        return False
    old = pr.get("checks_at") or {}
    red = set(old.get("red") or []) if old.get("head") == head else set()
    rows = [c for c in v.get("statusCheckRollup") or [] if isinstance(c, dict)]
    for c in rows:
        if red_row(c) or c.get("was_red"):
            red.add(key(c))
        elif _word(c) in PASSED:
            red.discard(key(c))
    if not v.get("checks_unknown"):
        red &= {key(c) for c in rows}
    new = {"head": head, "red": sorted(red)}
    if old == new:
        return False
    pr["checks_at"] = new
    return True


def known_red(t, v):
    """(rows red now, rows Herdr saw red at this head that run again now) of v."""
    rec = (t.get("pr") or {}).get("checks_at") or {}
    seen = set(rec.get("red") or []) if rec.get("head") and rec.get("head") == v.get("headRefOid") else set()
    rows = [c for c in v.get("statusCheckRollup") or [] if isinstance(c, dict)]
    red = [c for c in rows if red_row(c)]
    again = [c for c in rows if not red_row(c) and _word(c) not in PASSED and (c.get("was_red") or key(c) in seen)]
    return red, again


def unseen(t, v):
    """The checks Herdr saw red at v's head that a read which couldn't list every check (checks_unknown) leaves out:
    what they are now is unknown, so they hold the merge as running until a whole read shows them passed."""
    if not v.get("checks_unknown"):
        return []
    rec = (t.get("pr") or {}).get("checks_at") or {}
    if not rec.get("head") or rec.get("head") != v.get("headRefOid"):
        return []
    listed = {key(c) for c in v.get("statusCheckRollup") or [] if isinstance(c, dict)}
    return sorted(set(rec.get("red") or []) - listed)


# ---- the guard -----------------------------------------------------------------------------------------------------

def hold(t, head, v):
    """What holds task t's merge at commit head now, or None. v: its pull request as GitHub showed it just now (None:
    it couldn't be read). Triage's holds first (its pause, a fix that asks first: triage_fix.queue_hold), then the
    commit: v at another one than head never decides for head (an older commit's green authorizes nothing), then a
    check red at head (its failure's words), or one red there before that runs again (RUNNING)."""
    from .triage_fix import queue_hold
    held = queue_hold(t, head)
    if held:
        return held
    if not v:
        return f"Couldn't reach pull request #{(t.get('pr') or {}).get('number')} on GitHub."
    if not head or v.get("headRefOid") != head:
        from .merge_wait import WAITING
        return WAITING
    return red_words(t, v)


def red_now(t, v):
    """A check red at v's head now: its failure's words, else None (tick.refuse_queue takes such a pull request out of
    GitHub's merge queue, once per commit, as it does a failed group's)."""
    red, _ = known_red(t, v)
    return github.pr_problem({"statusCheckRollup": red}) if red else None


def red_words(t, v):
    """A check red at v's head: its failure's words (pr_problem()'s); one red there before that runs again, or that a
    partial read leaves out (unseen()): RUNNING."""
    red, again = known_red(t, v)
    if red:
        return github.pr_problem({"statusCheckRollup": red})
    if again or unseen(t, v):
        return RUNNING
    return None


def checks_wait(err):
    """A hold that only waits on GitHub's checks (they run, or GitHub hasn't shown the commit yet): try again later."""
    from .merge_wait import WAITING
    from .main_breaks import waits   # dmalis/shepherdr#730: its base red or unchecked: it merges once that is green
    from .pre_ready import waits as owed   # #934: its pre-ready checks run again on its base's newest commit first
    return err in (RUNNING, WAITING) or str(err or "").startswith("Couldn't reach") or waits(err) or owed(err)


# ---- dmalis/shepherdr#889: the merge commit's author is never a personal address ---------------------------------------

NO_REPLY = re.compile(r"^[^@\s]+@users\.noreply\.github\.com$", re.I)
# The words of the wait when no no-reply address can be found. They start "Couldn't reach", so commands.merge_waits() reads
# them as a wait (never its agent's merge failure); Accept and Merge keep the task merging (auto_merge) and the tick tries again.
AUTHOR_WAIT = "Couldn't reach a GitHub no-reply address"


def author_email(t, s, call):
    """-> (the email GitHub's merge commit names as its author, why not). With no author given, GitHub uses the
    account's primary email: the developer's personal address, public on every merge. So the merge always names one,
    always a GitHub no-reply address: the repo's own `git config user.email` when it is one, else the account's
    (`gh api user`: <id>+<login>@users.noreply.github.com). Neither: (None, why) and the merge waits (pr_merge)."""
    email, cause = no_reply(t.get("worktree") or (s.loc.get("folder") if s is not None else None), call)
    return (email, None) if email else (None, f"{AUTHOR_WAIT} to name as the merge's author ({cause}): it merges once it can.")


def no_reply(folder, call):
    """The one rule for a merge's author (#889): the repo's `git config user.email` in folder when it is a GitHub
    no-reply address, else the account's own from `gh api user`. -> (email, None) or (None, the cause)."""
    email = git(folder, "config", "user.email")[1] if folder else ""
    ok, out, err = (True, email, "") if NO_REPLY.match(email) else call("api", "user", "--jq", r'"\(.id)+\(.login)@users.noreply.github.com"')
    return (out, None) if ok and NO_REPLY.match(out) else (None, err or "its git email is not one")


def cmd_merge_author(_args):
    """`shepherdr-task _merge-author`: the author a `gh pr merge` typed in an agent's terminal names (guard.py's gh
    stand-in adds it as --author-email), by no_reply() for the folder it runs in. Prints it; else exit 1 and prints the
    refusal the stand-in relays, decided here with the rule's owner, not in the sh (on stdout too: the stand-in drops
    stderr, so nothing else can get into the address)."""
    email, cause = no_reply(os.getcwd(), github.gh)
    if not email:
        print("Shepherdr refused: `gh pr merge` without --author-email names the account's personal email as the merge "
              "commit's author, public on every merge, and no GitHub no-reply address was found to name instead:\n"
              f"  {AUTHOR_WAIT} to name as the merge's author ({cause})\n"
              "Set this repo's `git config user.email` to its no-reply address, or name it on the merge:\n"
              "  gh pr merge ... --author-email <id>+<login>@users.noreply.github.com")
        return 1
    print(email)
    return 0


def pr_merge(t, head, method="--squash", v=None, s=None, call=None, accept=False, forge=None):
    """The one `gh pr merge` of a task: at exactly head (--match-head-commit), never --delete-branch (#1045), and
    naming a no-reply author email (#889: author_email()). v: the
    view its caller just read and decided on; None: read here, fresh (s: as a merge reads it, edits and cut-off runs
    seen). call: the caller's gh (github.gh). forge: the GitHub port (GhCli(call) when None). accept: the person's own Accept. -> (ok, err, held): held when the guard
    kept it from asking GitHub (err says why)."""
    # layer 8: may it merge now? The holds, in their one order, are merge_gate.HOLDS (decide): Triage's first, before
    # any read (a paused Triage asks GitHub nothing), then the person's, then GitHub's view read once, its checks, its
    # base, its issue lines, an earlier queue entry, the repo's pre-ready checks on its base's newest commit
    from . import landing
    from .merge_gate import decide
    held, v = decide(s, t, head, v, accept, call, forge)
    if held:
        return False, held.words, True
    if s is not None:
        # dmalis/shepherdr#730: its landing record, on the task and in its description, before GitHub merges it
        why = landing.write(s, t, head, accept, call or github.gh)
        if why:
            return False, why, True
        why = landing.saved_first(s, t)   # on disk before GitHub merges: a failed save after it can't lose the record
        if why:
            return False, why, True
    email, why = author_email(t, s, call or github.gh)
    if why:
        return False, why, True   # a leak is worse than a wait: GitHub is never asked to merge without an author named
    from .github_port import GhCli, moved
    from .land_line import at_the_call
    if why := at_the_call(s, t, head, v, forge or GhCli(call)):
        return False, why, True   # layer 8 review: its base moved since decide (another task landed while this one saved)
    # the GitHub port: the one door's one call. dmalis/shepherdr#882: pinned to head, and to the branch it was decided
    # for (v's, which view_hold just held to its approval record) read again right before the call
    ok, err = (forge or GhCli(call)).merge(t["pr"]["repo"], t["pr"]["number"], head, email, method,
                                           base=(into := (v or {}).get("baseRefName")))
    if moved(err):
        # GitHub retargeted it since its view was read: #730's hold, the developer's Accept, its card showing that branch
        from . import landing
        landing.expire(t)
        return False, landing.base_held(t, moved(err), into), True
    if ok and s is not None:
        from .land_line import landed
        landed(s, t)   # out of the line to land (merged, or in GitHub's queue): the rows behind it say their new place
    return ok, err, False


def local(t, s=None, accept=False):
    """What holds a merge here, in the folder (Accept's fast-forward, or its agent asked to merge it), or None: a Triage
    fix merges only through its pull request (dmalis/shepherdr#235), where hold() holds it; and (s given, SD-576) every
    hold that is the person's, read now as at GitHub's merge (landing.persons: Ask me first, proof, review not fully
    green with no decision for its commit and base, On hold, the vision file), unless it is the person's own Accept."""
    from . import triage_fix
    if triage_fix.linked(t):
        return triage_fix.NO_PR
    if s is None or accept:
        return None
    from . import landing
    why = landing.persons(s, t) if landing.new(t) else landing.proof_missing(s, t)   # older tasks: Proof too
    return f"{s.name(t)} isn't merged here. {why.rstrip('.')}.{landing.TOLD}" if why else None


# ---- e84d70ba69: a check the description's edit starts again ------------------------------------------------------

def edited(t):
    """Herdr just changed its pull request's title, description or base on GitHub (an `edited` event)."""
    pr = t.get("pr")
    if isinstance(pr, dict):
        pr["edited"] = {"at": now(), **({"sha": (t.get("pushed") or {}).get("sha")} if (t.get("pushed") or {}).get("sha") else {})}


def _ms(stamp):
    from .checkwait import _ms as ms
    return ms(stamp)


def actions_row(c):
    """A check run of GitHub Actions (its link names a run; the REST read names the app)."""
    return "/actions/runs/" in (c.get("detailsUrl") or c.get("targetUrl") or "") or c.get("workflowName") == "github-actions"


def edit_workflows(s, t, sha):
    """(names of the workflows at sha that run on a pull request's `edited`, names of all of them), from the files at
    that commit here; kept on the pull request per commit. A workflow without a name: GitHub names it by its path."""
    pr = t.get("pr") or {}
    seen = pr.get("edit_runs") or {}
    if sha and seen.get("sha") == sha:
        return set(seen.get("on_edit") or []), set(seen.get("all") or [])
    main = s.loc["folder"]
    ref = sha if sha and github.git(main, "cat-file", "-e", f"{sha}^{{commit}}")[0] else (t.get("branch") or t.get("head"))
    ok, out, _ = github.git(main, "ls-tree", "--name-only", f"{ref}:{github.WORKFLOWS}") if ref else (False, "", "")
    on_edit, every = set(), set()
    for name in out.split() if ok else []:
        if not name.endswith((".yml", ".yaml")):
            continue
        text = github.git(main, "show", f"{ref}:{github.WORKFLOWS}/{name}")[1]
        m = re.search(r"^name:\s*['\"]?(.+?)['\"]?\s*$", text, flags=re.M)
        label = m.group(1).strip() if m else f"{github.WORKFLOWS}/{name}"
        every.add(label)
        if reruns_on_edit(text):
            on_edit.add(label)
    if sha:
        pr["edit_runs"] = {"sha": sha, "on_edit": sorted(on_edit), "all": sorted(every)}
    return on_edit, every


def reruns_on_edit(text):
    """A workflow file runs on a pull request's `edited`: its pull_request (or pull_request_target) event lists the
    type (types: [..., edited]); with no types it runs on opened, synchronize and reopened only."""
    lines = [ln.split(" #")[0].rstrip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    for i, ln in enumerate(lines):
        if ln[:1].isspace() or github._key(ln)[0] not in ("on", "true"):
            continue
        inline = github._key(ln)[1]
        if "{" in inline:
            # a flow mapping on one line: on: {pull_request: {types: [opened, edited]}}
            return bool(re.search(r"\b(pull_request|pull_request_target)\s*:\s*\{[^{}]*\btypes\s*:\s*\[[^\]]*\bedited\b", inline))
        body, _ = github._block(lines, i)
        j = 0
        while j < len(body):
            k, _rest = github._key(body[j])
            sub, end = github._block(body, j)
            j = end if end > j else j + 1
            if k not in github.PR_EVENTS:
                continue
            m = 0
            while m < len(sub):
                sk, sv = github._key(sub[m])
                inner, e = github._block(sub, m)
                m = e if e > m else m + 1
                if sk == "types" and "edited" in re.findall(r"[\w-]+", sv + " " + " ".join(inner)):
                    return True
        return False
    return False


def read(s, t, v):
    """v (a view of its pull request) as a merge should read it: within EDIT_RERUN_MS of Herdr's edit, at the edit's
    commit, a red Actions run started before the edit, of a workflow that runs on `edited` (or one these files can't
    name: the REST read's app name), reads as queued again (was_red: note() keeps it red, so it holds the merge until it
    passes)."""
    e = (t.get("pr") or {}).get("edited") or {}
    rows = v.get("statusCheckRollup") or []
    head = v.get("headRefOid")
    if not e.get("at") or now() - e["at"] >= EDIT_RERUN_MS or (e.get("sha") and e["sha"] != head):
        return v
    if not any(isinstance(c, dict) and red_row(c) and actions_row(c) for c in rows):
        return v
    on_edit, every = edit_workflows(s, t, head)
    if not on_edit:
        return v

    def restarted(c):
        if not (isinstance(c, dict) and red_row(c) and actions_row(c)):
            return False
        wf = c.get("workflowName") or ""
        if wf in every and wf not in on_edit:
            return False
        return (_ms(c.get("startedAt")) or _ms(c.get("completedAt"))) < e["at"]

    if not any(restarted(c) for c in rows):
        return v
    return {**v, "statusCheckRollup": [{**c, "status": "QUEUED", "conclusion": "", "startedAt": "", "completedAt": "",
                                        "was_red": True} if restarted(c) else c for c in rows]}
