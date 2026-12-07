"""The Merge gate: merge and accept, the one merge path (_merge_now), and the pull request and base a task rides on."""

import json
import os
import shlex
import sys

from . import cutoff, ghbudget, issue_link, land_line, main_breaks, merge_guard, pre_ready, stack, triage_fix
from .agent_state import back_to_work, workers
from .agents import busy_again, detail, live_agents
from .base import Fail, git, now
from .delivery import tell
from .github import (
    archived as repo_archived, checks_missing, checks_since, collision, collision_reason, collision_words, drop_branch,
    expected_checks, finish, gh, github, github_unreachable, landed, merge_checks, merge_method, merged_here, mid_turn,
    needs_approval, none_coming_merges, note_checks, pr_adopt, pr_for_branch, pr_pending, pr_problem, pr_view, queue_refusal,
    remote_of, update_main, watch_main,
)
from .launch import base_ref, current_base
from .merge_wait import after_refusal, blocked_waits, carry, head_waits, mergeable_waits, pinned, WAITING as GITHUB_CATCHING_UP
from .output import say, view
from .settings import merge_policy, space_base
from .store import open_store


def set_base(s, t, base, space=None, new=False, args=None):
    """--base: the branch a worktree task branches from and merges into (its pull request's base).
    Without it a new task takes its space's base branch (Shepherdr settings > Tasks > Base branch,
    as Shepherdr's space.base: captured when added, so a later change only touches new tasks);
    unset, the folder's current branch, kept unmarked. "" goes back to the folder's. A started task moves onto it
    (restack(): what it did is returned)."""
    if base is None:
        own = space_base(s, space) if new and t.get("mode") == "worktree" else ""
        main = s.loc["folder"]
        if own and own != current_base(main):
            try:
                base_ref(main, own)
            except Fail as e:
                raise Fail(f"This repo's base branch is {own} (Shepherdr settings > Tasks > Base branch), but: {e} "
                           "Change the setting, or pass --base.")
            t["base"], t["base_set"], t["base_by"] = own, True, "space"
        return
    base = base.strip()
    if t.get("worktree"):
        # #1403: a started task moves: its pull request retargeted, its own commits rebased onto the new base
        if t.get("mode") != "worktree":
            raise Fail("--base is for tasks in a worktree; this one works in the folder itself.")
        if t["state"] == "done":
            raise Fail(f"{s.name(t)} is done; its base can't change now.")
        main = s.loc["folder"]
        base = base or current_base(main)
        if base == t.get("base"):
            return None
        base_ref(main, base)
        return restack(s, t, base, args=args)
    t.pop("base_by", None)
    if not base:
        t.pop("base", None)
        t.pop("base_set", None)
        return
    if t.get("mode") != "worktree":
        raise Fail("--base is for tasks in a worktree; this one works in the folder itself.")
    main = s.loc["folder"]
    base_ref(main, base)
    if base == current_base(main):
        t.pop("base", None)
        t.pop("base_set", None)
    else:
        t["base"], t["base_set"] = base, True


def restack(s, t, into, tip=None, how=None, args=None):
    """#1403: moves a task onto base `into` (stack.move): its record and pull request, and its branch rebased when
    nobody works there now (its own agent asking is fine). What is left (a conflict, uncommitted work, an agent
    mid-turn) goes to its agent: a Ready one back to work with it. Returns what stack.move() did."""
    me = os.environ.get("HC_TERMINAL_ID")
    me = bool(me and any(a.get("address") == me for a in t.get("agents") or []))
    busy = bool(t.get("worktree")) and not me and mid_turn(s, t)
    res = stack.move(s, t, into, tip, rebase=not busy)
    res["how"] = how
    left = res.get("conflict") or res.get("todo")
    if not res.get("command") or me or not (left or res.get("rebased")):
        return res
    msg = stack.words(s, t, res, how)
    if left and t["state"] == "ready":
        t["fix_requested"] = t["handed_at"] = now()
        try:
            tell(s, t, msg, args)
        except Fail as e:
            t["attention"], t["attention_at"] = f"Its base moved to {into}, and its agent couldn't be told: {e}", now()
            return res
        back_to_work(s, t, f"its base moved to {into}", f"Moving onto {into}")
        res["told"] = True
    elif t["state"] == "running":  # a resting Ready one's agent isn't woken for a move that went through
        live = workers(s, t)
        if live:
            from .news import send_or_hold
            res["told"] = bool(send_or_hold(live[-1]["address"], msg))
    return res


def moved_words(s, t, res):
    """edit's line about a started task's move."""
    if not res:
        return ""
    line = f" It now merges into {res['to']}"
    if res.get("rebased"):
        line += f"; its branch was rebased onto {res['to']} (only its own commits)"
    elif res.get("conflict") or res.get("todo"):
        why = f"conflicts in {', '.join(res['conflict'][:5])}" if res.get("conflict") else res["todo"]
        line += (f"; its branch wasn't rebased ({why}): in {t.get('worktree')}, run `git fetch` and `{res['command']}`"
                 + (" (its agent was told)" if res.get("told") else ""))
    if res.get("pr_error"):
        line += f"; its pull request couldn't be retargeted: {res['pr_error']}"
    return line + "."


PR_FIELDS = "number,url,state,isCrossRepository,headRefName,headRefOid,baseRefName,mergeCommit"


def take_pr(s, t, number, *, ready=False, check=False):
    """--pr <n> (#1155, #1195): the task takes a pull request that is already open (a person's, a bot's,
    one its agent opened on another branch) instead of opening its own. Its review, checks news and
    Accept work on that one; ready pushes to the branch it took, protected by a lease, and leaves its
    description as it is (pr["branch"], as #828's). Before its worktree is made, the worktree starts from
    that branch and takes its base; after, the task's branch must already hold its latest commit.
    "" lets go of a pull request taken this way (ready opens the task's own again).
    check (dmalis/shepherdr#401): only refused as a new task's add --pr would be; returns GitHub's view (with its
    title), the task and its repo unchanged."""
    if number is None:
        return
    number = str(number).strip().lstrip("#")
    if not number:
        if (t.get("pr") or {}).get("taken"):
            t.pop("pr")
        return
    if not number.isdigit():
        raise Fail(f"--pr takes a pull request's number, like 42; not {number!r}.")
    if t.get("mode") != "worktree":
        raise Fail("--pr is for tasks in a worktree; this one works in the folder itself.")
    repo = github(s)
    if not repo:
        frozen = repo_archived(s)  # dmalis/shepherdr#385
        raise Fail(github_unreachable(s) or (f"Its GitHub repo {frozen} is archived (read-only): no pull request there can "
                                             "take a push or merge." if frozen else "--pr needs a folder whose remote is on GitHub."))
    ok, out, err = gh("pr", "view", number, "--repo", repo, "--json", PR_FIELDS + (",title" if check else ""))
    try:
        v = json.loads(out) if ok else None
    except ValueError:
        v = None
    if not isinstance(v, dict) or not v.get("number"):
        raise Fail(f"Couldn't find pull request #{number} in {repo}: {err or out or 'no answer'}")
    n, head, into = v["number"], v.get("headRefName") or "", v.get("baseRefName") or "main"
    merged = ready and v.get("state") == "MERGED" and head == t.get("branch")
    if v.get("state") != "OPEN" and not merged:
        raise Fail(f"Pull request #{n} is {str(v.get('state') or 'not open').lower()}: only an open one can be taken.")
    if v.get("isCrossRepository"):
        raise Fail(f"Pull request #{n} comes from a fork: Herdr can't push to its branch. Leave --pr out, so ready "
                   "opens the task's own.")
    if head == (t.get("base") or "main"):
        raise Fail(f"Pull request #{n} is from this task's base branch. Use the task's own branch.")
    mine = t.get("pr") or {}
    if not merged and mine.get("number") == n and mine.get("repo") == repo:
        return
    other = next((o for o in s.data["tasks"] if o is not t and o.get("state") != "done"
                  and (o.get("pr") or {}).get("number") == n and (o.get("pr") or {}).get("repo") == repo), None)
    if other:
        raise Fail(f"Pull request #{n} is already {s.ref(other)}'s.")
    if check:
        return v
    main, wt = s.loc["folder"], t.get("worktree")
    if wt or merged:
        if into != (t.get("base") or "main"):
            raise Fail(f"Pull request #{n} merges into {into}, and {s.name(t)} into {t.get('base') or 'main'}: its "
                       "worktree's base can't change now. Take it in a new task (add --pr).")
        if merged:
            tip = branch_tip(s, t)
            if tip and not git(main, "merge-base", "--is-ancestor", tip, v.get("headRefOid") or "-")[0]:
                remote = remote_of(main)
                git(main, "fetch", "--quiet", remote, into)
                if not in_base(s, t) and not landed(s, t):
                    raise Fail(f"Pull request #{n} is merged, but this branch still has work outside {into}.")
        elif head != t.get("branch"):
            remote = remote_of(main)
            git(main, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{head}:refs/remotes/{remote}/{head}")
            if not git(main, "merge-base", "--is-ancestor", v.get("headRefOid") or "-", t["branch"])[0]:
                raise Fail(f"{t['branch']} doesn't hold pull request #{n}'s latest commit, so its commits can't go on {head}. "
                           f"Merge it in first (git fetch {remote} {head}, then git merge FETCH_HEAD), commit, and run "
                           "this again.")
    else:
        if (t.get("base") or into) != into and t.get("base_by") != "space":
            raise Fail(f"Pull request #{n} merges into {into}, not {t['base']}: leave --base out.")
        set_base(s, t, into)
    t["pr"] = {"number": n, "url": v.get("url"), "repo": repo, "taken": True,
               **({"branch": head, "lease": v.get("headRefOid")} if head and head != t.get("branch") else {})}
    for k in ("pr_note", "merge_queued"):
        t.pop(k, None)
    s.dirty = True
    return v if merged else None


# ---- decide: may this merge now? (layer 8, docs/specs/layers/8-the-review-ledger.md, "The gate") --------------------
# The holds as one ordered list: a new hold is one entry, and its place in the list is its order. Each is (reason, owner:
# who ends it, until: what ends it, the hold: (s, t, head, v, accept, call) -> its words or None). READ is where GitHub's
# view is read when the caller gave none: the holds before it ask GitHub nothing (a paused Triage asks nothing at all).

READ = "read"


def _triage(s, t, head, v, accept, call, forge):
    return triage_fix.queue_hold(t, head)


def _landing(s, t, head, v, accept, call, forge):
    from . import landing
    return landing.merge_hold(s, t, head, accept)


def _vision(s, t, head, v, accept, call, forge):
    from .vision_hold import merge_hold
    return merge_hold(s, t, head, accept, call)


def _checks(s, t, head, v, accept, call, forge):
    from . import landing
    # #923 (layer 8): the person's Accept is bound to this read before the checks' own wait (a read of another head)
    return landing.accept_hold(s, t, v, accept) or merge_guard.hold(t, head, v) or landing.view_hold(t, v, accept, s)


def _main_red(s, t, head, v, accept, call, forge):
    # #934: every hold before it let it through, and its own checks at head are done (none red: the checks hold above):
    # the record names the person's Accept, which passes this hold
    return main_breaks.hold(s, t, (v or {}).get("baseRefName"), (v or {}).get("headRefOid") or head,
                            own_green=bool(v) and v.get("headRefOid") == head and not pr_pending(v))


def _issue(s, t, head, v, accept, call, forge):
    from . import github as g
    return issue_link.merge_hold(t, call or g.gh, s is not None and issue_link.required(s, t))


def _queue_owed(s, t, head, v, accept, call, forge):
    from .queue_owed import hold
    return hold(t, s)


def _up_to_date(s, t, head, v, accept, call, forge):
    from .land_line import hold
    return hold(s, t, head, v, forge)


def _pre_ready(s, t, head, v, accept, call, forge):
    if s is None or not isinstance(t.get(pre_ready.KEY), dict):
        return None
    # layer 8: on the base's newest commit read from the branch, never the view's baseRefOid (it lags: #1005)
    return pre_ready.hold(t, head, forge.tip(t["pr"]["repo"], (v or {}).get("baseRefName") or t.get("base") or "main"))


HOLDS = (
    ("triage", "person", "Triage resumes, or its fix's hold is lifted", _triage),                 # #235, #721
    ("landing", "person", "the person's Accept, or its Assistant's landing decision", _landing),  # #730, #882
    ("vision", "person", "the person's Accept of the vision file's change", _vision),             # #616
    READ,
    ("checks", "worker", "its checks pass at the commit it merges, into the branch it was decided for", _checks),  # #327
    ("main-red", "github", "its base's newest commit is green, or the person's own Accept", _main_red),  # #730, #934
    ("issue", "worker", "its description names its issue on GitHub", _issue),                     # #298
    ("queue-owed", "shepherdr", "an earlier merge queue entry is out", _queue_owed),             # #576
    ("up-to-date", "shepherdr", "its head has its base's newest commit, its turn in line", _up_to_date),  # #832
    ("pre-ready", "shepherdr", "the repo's pre-ready checks pass on its base's newest commit", _pre_ready),  # #934
)

Hold = __import__("collections").namedtuple("Hold", "reason owner words until")


def decide(s, t, head, v=None, accept=False, call=None, forge=None):
    """May task t merge at commit head now? -> (None, v): go, on the view v it read (or was given); (Hold, v): the first
    hold of HOLDS that holds, its owner the worker's when its words aren't a wait (a failure goes back to its worker).
    v None: read here, at READ, as a merge reads it (edits and cut-off runs seen). The holds still keep their own words
    on the task (base_wait, waits_why) as they did; the record and the merge itself are merge_guard.pr_merge's.
    forge: the GitHub port (GhCli(call) when None)."""
    from .github_port import GhCli
    from .land_line import held_before
    forge, before = _Once(forge or GhCli(call)), True
    for entry in HOLDS:
        if entry == READ:
            if v is None:
                v = _view(s, t)
            continue
        reason, owner, until, held = entry
        before = before and reason != "up-to-date"
        words = held(s, t, head, v, accept, call, forge)
        if words:
            if before:
                held_before(t, words)   # out of the line to land while a hold before it holds it (#832)
            return Hold(reason, owner if merge_waits(words) else "worker", words, until), v
    return None, v


class _Once:
    """The GitHub port, each base's newest commit read once per decision (land_line's hold and the pre-ready one)."""

    def __init__(self, forge):
        self.forge, self.tips = forge, {}

    def tip(self, repo, branch):
        if (repo, branch) not in self.tips:
            self.tips[(repo, branch)] = self.forge.tip(repo, branch)
        return self.tips[(repo, branch)]

    def __getattr__(self, name):
        return getattr(self.forge, name)


def _view(s, t):
    from . import github as g
    v = g.pr_view(t)
    if v and s is not None:
        v = merge_guard.read(s, t, v)
        merge_guard.note(t, v)
        v = cutoff.read(s, t, v)
    return v


def merge_waits(err):
    """A merge that only waits (checks running, an approval, GitHub's queue) or couldn't be asked just now: no failure."""
    from .triage_fix import ASKS, PAUSED, RISK  # RISK: dmalis/shepherdr#721, its issue held for a ban risk
    from .review_risk import HELD  # dmalis/shepherdr#266: parked for the person's Accept, never its agent's to fix
    from .vision_hold import HELD as VISION_HELD  # dmalis/shepherdr#616: the same, for a change to the vision file
    from . import landing   # dmalis/shepherdr#730: the person's holds, and its landing record not yet written
    return err in (IN_QUEUE, CHECKS_RUNNING, WAITS_APPROVAL, GITHUB_CATCHING_UP, PAUSED, RISK, ASKS, HELD, VISION_HELD,
                   landing.HELD) \
        or str(err).startswith("Couldn't reach") or str(err).startswith(landing.RECORD_WAITS) \
        or str(err).startswith(landing.CHECKS_WAIT) \
        or ghbudget.limited(err) or ghbudget.transient(err) \
        or issue_link.waits(err) \
        or pre_ready.waits(err) \
        or land_line.waits(err) \
        or main_breaks.waits(err)  # dmalis/shepherdr#201: GitHub's request limit; #298: its issue lines (it merges once


def note_merge_failed(t, why):
    t["merge_failed"], t["merge_failed_at"] = " ".join(str(why).split())[:300], now()
    for k in ("attention", "attention_at", "attention_head", "merge_queued", "merge_requested"):
        t.pop(k, None)


def merge_failed(s, t, why, args=None):
    """Hands a failed merge to the task's agent (see above). Returns the agent told, or None when none could be
    (then it needs the person: its attention says why)."""
    note_merge_failed(t, why)
    from .triage_fix import merge_failed as triage_blocked
    if triage_blocked(s, t, why):
        return None  # dmalis/shepherdr#235: a Triage fix whose merge failed is blocked, never handed back to its agent
    main, wt, br, base = s.loc["folder"], t.get("worktree"), t.get("branch"), t.get("base") or "main"
    c = collision(s, t, fetch=True) if str(why).startswith("It conflicts") else None
    if c:
        # SHEP-320: the card says what collided, and its agent gets the files and the base's commits
        t["merge_failed"] = collision_reason(c)
    msg = (f"Task {s.name(t)} couldn't be merged: {why}\n" + (f"{collision_words(c, s, t)}\n" if c else "") +
           f"Fix it in {wt}: for conflicts, rebase {br} onto {c['ref'] if c else base} (or merge it in) and resolve them; for failing "
           f"checks, find out why and fix them. Run the checks, commit, then run `shepherdr-task ready {t['id']} --folder "
           f"{shlex.quote(main)}` to hand it in again" + (   # #882: an Accept covers only its own commit (hand_in.finalize)
               ": the person's Accept was for this commit, and the new one lands as its Merge setting says." if
               t.get("landing_accepted") else
               ": the merge already asked for then goes through by itself." if t.get("merge_asked") else "."))
    t["fix_requested"] = t["handed_at"] = now()
    s.dirty = True
    try:
        sent, _ = tell(s, t, msg, args)
    except Fail as e:
        t["attention"], t["attention_at"] = f"{why} (and its agent couldn't be told: {e})", now()
        return None
    back_to_work(s, t, f"its merge failed: {why}", f"Fixing: {why}")
    return sent


def local_merge_msg(s, t):
    main, wt, br, base = s.loc["folder"], t["worktree"], t["branch"], t.get("base") or "main"
    q = shlex.quote
    return (f"Merge task {s.name(t)} now:\n"
            f"1. In {wt}: commit any remaining work, then rebase {br} onto {base} (git rebase {base}) and resolve conflicts.\n"
            f"2. Run the project's checks (tests, build, lint) and fix what fails.\n"
            # SD-576: never git by hand: the command reads the caller and the holds again, at the moment it lands
            f"3. Merge into {base}: shepherdr-task merge {s.ref(t)} --folder {q(main)} --rebased (it checks the person's switches and holds again, then fast-forwards {base} to {br}). If it refuses, stop and tell the person what it said; never merge it by hand, and don't stash or reset their work.\n"
            f"4. Clean up: git -C {q(main)} worktree remove {q(wt)} && git -C {q(main)} branch -d {br}\n"
            f"5. Run: shepherdr-task done {s.ref(t)} --folder {q(main)}")


MERGE_FAILED = "GitHub didn't merge it"  # a merge that failed: never in the way of the next try


CHECKS_RUNNING = merge_guard.RUNNING  # "Checks are still running."


WAITS_APPROVAL = "It waits for an approving review."  # #743: not a problem, it merges once approved


IN_QUEUE = "It is in GitHub's merge queue."  # #802: merging, done once GitHub merged it


def merge_now(s, t, accept=False):
    """Merges the task's pull request on GitHub and tidies up here. Returns why it
    couldn't, or None when it's merged (and the task done). A base branch with GitHub's merge
    queue (#742, #801, #802): the pull request joins the queue and the task stays Merging until
    GitHub merged it (the tick finishes it then, and deletes its branch there).
    dmalis/shepherdr#201: GitHub refusing for its hourly request limit is never a failure: it waits, its card says when
    it merges (ghbudget.wait_words()), and the tick merges it once the limit resets."""
    err = _merge_now(s, t, accept)
    # "Couldn't reach" is the limit only while the budget its pull request's read spends is out (not REST's alone)
    until = ghbudget.held(["pr", "view"])
    if err and (ghbudget.limited(err) or (err.startswith("Couldn't reach") and until)):
        from .queue_owed import still_owed
        err = ghbudget.wait_words(until) + still_owed(t, s)  # dmalis/shepherdr#576: an old entry still out there is said
        t["pr"]["wait"] = err
        if ghbudget.limited(t.get("attention")):
            t.pop("attention", None)
            t.pop("attention_at", None)
        s.dirty = True
    return err


def _merge_now(s, t, accept=False):
    from .triage_fix import merge_hold
    n, repo = str(t["pr"]["number"]), t["pr"]["repo"]
    held = merge_hold(s, t, accept=accept)  # dmalis/shepherdr#235: a Triage fix waits while Triage is paused, Accept included
    if held:
        if accept:  # dmalis/shepherdr#721: the Accept still takes the reviewer's risk, so it merges after Resume or once a hold is lifted
            from . import review_risk
            review_risk.accepted(t)
        return held
    if accept:
        from . import review_risk  # dmalis/shepherdr#266: the person's Accept takes the risk, kept before any wait
        review_risk.accepted(t)
        from . import vision_hold  # dmalis/shepherdr#616: a vision change the person accepted merges, checks pending or not
        vision_hold.asked(s, t)  # for the one pair its card showed: merged only while GitHub still shows that pair
    until = ghbudget.held(["pr", "merge"])
    if until:
        return ghbudget.wait_words(until)  # nothing asked of GitHub till the budget a merge spends resets
    v = pr_view(t)
    s.dirty = True
    if not v:
        # dmalis/shepherdr#1166: gh signed out where it ran: its cause and fix said, while it waits as any unreachable read
        why = ghbudget.signed_out_met()
        return f"Couldn't reach pull request #{n} on GitHub." + (f" {why}" if why else "")
    note_checks(s, t, v)
    v = merge_guard.read(s, t, v)  # e84d70ba69: a red run its description's edit started again reads as running
    merge_guard.note(t, v)  # dmalis/shepherdr#327: what is red at this head, kept until it passes
    from . import vision_hold
    held = vision_hold.settle(s, t, v)  # dmalis/shepherdr#616: an Accept for a pair GitHub no longer shows
    if held:
        return held
    if v.get("state") == "CLOSED" and accept:
        # #1106: closed on GitHub, on purpose: the person's Accept closes the task, nothing merged (its branch stays on
        # GitHub with the closed pull request).
        t["closed_unmerged"] = True
        finish(s, t, even_if_busy=True)
        return None
    if v.get("state") != "MERGED":
        from . import vision_hold  # dmalis/shepherdr#616: the person's Accept of the very push its card showed held
        from .github_port import GhCli
        carry(s, t, v, GhCli(gh))   # its base merged into the commit pushed, on GitHub: pinned to that head now
        vpin = vision_hold.pin(t, v, accept)
        said = None if vpin else head_waits(t, v)  # dmalis/shepherdr#74: nothing read, nor merged, at another commit than the one pushed
        from . import landing  # dmalis/shepherdr#923: the person's Accept binds this head (once GitHub shows the one
        # pushed) into this branch (always), before any wait
        if held := landing.unbound_hold(t, v.get("headRefOid"), v.get("baseRefName"), accept, s, said):
            return held
        if said:
            if said != GITHUB_CATCHING_UP and not accept:
                # dmalis/shepherdr#266: a commit its risk line wasn't read for parks for the person, never its worker
                # dmalis/shepherdr#616: a commit pushed after ready that changes the vision file parks for the person
                # too; #730: landing.py's, which an older task's risk line goes through as before
                held = landing.merge_hold(s, t, v.get("headRefOid")) or vision_hold.merge_hold(s, t, v.get("headRefOid"))
                if held:
                    return held   # parked for the person, or GitHub didn't say its base: tried again, never its worker
            if said != GITHUB_CATCHING_UP:
                said = t["attention"] = f"{MERGE_FAILED}: {said}"
                t["attention_at"] = now()
            return said
        if mergeable_waits(s, t, v):  # dmalis/shepherdr#97: GitHub still works out whether the commit pushed merges
            return GITHUB_CATCHING_UP
        held = merge_hold(s, t, v, accept)  # dmalis/shepherdr#235: merge=ask merges only on the Accept, at its commit
        if held:
            return held
        # only the base branch's required checks hold a merge (#1221); merge "on its own" (also a merge by hand) none
        # beyond them
        on_its_own = (t.get("auto_merge") or merge_policy(s, t)) == "auto"
        v = merge_checks(t, v, now_=on_its_own)
        v = cutoff.read(s, t, v)  # a run cut off at its time limit runs again by itself (the tick), never a failure first
        problem = pr_problem(v) or queue_refusal(t, v)
        if problem:
            # #1174: never into GitHub's merge queue while it conflicts, nor again at the commit whose
            # merge group just failed there.
            t["attention"], t["attention_at"] = problem, now()
            t.pop("merge_queued", None)
            return problem
        if t.get("merge_queued"):
            return IN_QUEUE
        # #1044: no checks yet while some will come is never "none set up": it merges once they ran.
        # dmalis/shepherdr#357: a merge the person asked for counts Actions' "no run on its way" as Merge on its own does
        # (none_coming_merges()). Optional checks still running still hold it (merge_checks()).
        if pr_pending(v) or checks_missing(v, checks_since(s, t, v), expected_checks(s, t, v.get("headRefOid")),
                                           none_coming_merges(t)) == "waiting":
            return CHECKS_RUNNING
        if needs_approval(v):
            t["pr"]["needs_approval"] = True
            return WAITS_APPROVAL
        t["pr"].pop("needs_approval", None)
        if blocked_waits(s, t, v):  # dmalis/shepherdr#74: a required check GitHub doesn't list on its new commit yet
            return GITHUB_CATCHING_UP
        # #1045: never --delete-branch. gh deletes the branch right after its merge call whenever it
        # doesn't know the base has a merge queue (a ruleset's queue, an older gh): GitHub only queued
        # it, and a pull request whose branch goes is closed and leaves the queue. Its branch on GitHub
        # goes below, once GitHub says it merged (drop_branch()).
        try:
            method = merge_method(repo)
        except Fail as e:
            return str(e)
        if v.get("mergeStateStatus") == "DRAFT" or t.get("pr_draft"):
            # #1155: opened as a draft (ready --draft): the person's Accept takes it out of draft first; GitHub
            # merges no draft.
            gh("pr", "ready", n, "--repo", repo)
        # dmalis/shepherdr#411: the one merge guard, at the exact commit it merges (Triage's holds, #235; a check known
        # red there, #327)
        # dmalis/shepherdr#298 (final check): s, so the guard reads tasks.issue_required now (v is given: nothing reread)
        ok, err, held = merge_guard.pr_merge(t, vpin or pinned(t, v), method, v, s, call=gh, accept=accept)
        if held:
            return err
        # Merged, or only queued (or set to merge by itself)? Asked again; a one-off GitHub error can
        # also come after the merge went through.
        again = pr_view(t)
        if (again or {}).get("state") == "MERGED":
            v = again
        elif not ok and again and (held := landing.unbound_hold(t, again.get("headRefOid"), again.get("baseRefName"),
                                                                accept, s, head_waits(t, again))):
            return held   # dmalis/shepherdr#923: the refusal's reread shows another head or branch: the Accept ends
        elif ok:
            # Open after gh said yes: GitHub's merge queue has it (merges once the queue's checks pass).
            t["merge_queued"] = now()
            t.pop("attention", None)
            t["pr"]["checked"] = 0
            return IN_QUEUE
        elif after_refusal(s, t, again, err):  # dmalis/shepherdr#74: refused only while GitHub catches up
            return GITHUB_CATCHING_UP
        else:
            t["attention"], t["attention_at"] = f"{MERGE_FAILED}: {err}", now()
            # The next tick reads the pull request at once (merged by hand meanwhile: done).
            t["pr"]["checked"] = 0
            return t["attention"]
    watch_main(s, t, ((v.get("mergeCommit") or {}).get("oid")) if v.get("state") == "MERGED" else None)
    update_main(s, t)
    # Its branch on GitHub goes now that it merged (the repo may have deleted it already: fine).
    drop_branch(s, t)
    t["merged"] = True
    from .merged_sweep import note
    note(t, v)  # dmalis/shepherdr#48 and #1120: the commit GitHub merged (--match-head-commit), when it merged it
    finish(s, t, even_if_busy=True)
    return None


def archived_pr(s, t):
    """dmalis/shepherdr#385: a task in an archived GitHub repo merges here only when GitHub (still readable) says no pull
    request of its is open there: one is refused, with why (merging here would leave it open), and so is no answer.
    #923: into any branch (anywhere), as own_open_pr finds one: an Accept never merges here behind one into another."""
    frozen = repo_archived(s)
    if not frozen:
        return
    number = (t.get("pr") or t.get("pr_seen") or {}).get("number") or (pr_for_branch(t, frozen, strict=True, anywhere=True) or {}).get("number")
    if number:
        raise Fail(f"{s.name(t)} has pull request #{number} on {frozen}, which is archived (read-only): it can't take a "
                   "push or merge there, and merging here would leave it open; nothing merged. The person unarchives the "
                   "repo on GitHub, or closes that pull request, then try again.")


def own_open_pr(s, t, anywhere=False):
    """#988: a task with no pull request on record, in a GitHub repo: the open one for its branch (its
    agent opened it, ready never knew) is recorded on the task, so it merges there, never here behind
    it. Refused (nothing merged) when GitHub can't be asked, or when that pull request isn't at the
    branch's newest commit here (merging it would leave work out). None when there is none."""
    repo = github(s)
    if not repo:
        why = github_unreachable(s)
        if why:
            raise Fail(f"Couldn't ask GitHub whether {s.name(t)} has a pull request ({why}); nothing merged. Try again.")
        archived_pr(s, t)
        return None
    # dmalis/shepherdr#201: only GitHub's own "none" lets it merge here; a call it refused or held for its request limit
    # (or any failed call) is no answer, else an open pull request its agent made would be passed by
    found = pr_for_branch(t, repo, strict=True, anywhere=anywhere)
    if not found:
        return None
    if found.get("headRefOid") != branch_tip(s, t):
        raise Fail(f"{s.name(t)} has pull request #{found['number']} open on GitHub, but not at its branch's newest commit "
                   f"here; nothing merged. Its agent pushes it (shepherdr-task ready), then try again.")
    t["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
    if (into := found.get("baseRefName")) and into != (t.get("base") or "main"):
        from .landing import SHOWN
        t[SHOWN] = into   # #882: into another branch (anywhere): its card names it, and an Accept is for that one
    s.dirty = True
    return t["pr"]


def merge_rebased(args):
    """SD-576 (dmalis/shepherdr#750): local_merge_msg's step 3, the fast-forward its agent was asked for, after its
    rebase: only a merge here that was asked (Accept or Merge), only from the person or the task's own agent in its own
    terminal, and only while the holds read now allow it (the person's own ask passes the holds that are theirs, an
    agent's meets them all). Fast-forwards its base to the branch, else says why and changes nothing."""
    from .launch import caller_labels
    from .vision_hold import by_person
    with open_store(args) as s:
        t = s.find(args.id)
        if t.get("mode") != "worktree" or not t.get("worktree") or t.get("pr"):
            raise Fail(f"{s.name(t)} has no merge here to finish.")
        if not t.get("merge_requested") or t["state"] == "done":
            raise Fail(f"{s.name(t)} isn't merged: no merge here was asked for it (Accept or Merge). Stop and tell the "
                       "person; never merge it by hand.")
        if not by_person(args) and (getattr(args, "by_agent", False) or caller_labels().get("shepherdr.task") != s.key(t)):
            raise Fail(f"{s.name(t)} isn't merged: only its own agent, in its own terminal, finishes the merge it was "
                       "asked for, or the person.")
        held = merge_guard.local(t, s, accept=t.get("merge_by") == "person")
        if held:
            raise Fail(f"{held} Stop and tell the person; never merge it by hand.")
        main, br, base = s.loc["folder"], t["branch"], t.get("base") or "main"
        from . import landing  # dmalis/shepherdr#923: only the accepted commit's own change, rebased, lands: the tip
        # checked here is the commit the base moves to (a commit added since lands nothing of it), against its base
        # branch's commit read once (refs/heads: a tag of its name is never what it is compared with)
        tip, at = branch_tip(s, t), git(main, "rev-parse", "--verify", "-q", f"refs/heads/{base}^{{commit}}")[1]
        if unbound := landing.unbound_here(s, t, lambda a, b: landing.same_change(main, a, b, at), tip):
            from .overrides import Stale
            raise Stale(f"{unbound} Stop and tell the person; never merge it by hand.")
        if not (tip and at) or not git(main, "merge-base", "--is-ancestor", at, tip)[0]:
            raise Fail(f"{s.name(t)} isn't merged: {br} doesn't hold {base} yet. Rebase it onto {base} first (step 1).")
        ok, cur, _ = git(main, "symbolic-ref", "--short", "HEAD")
        # its reflog names the branch as a merge of it by name would (landing.merged_in reads it)
        ff = ok and cur == base
        done, _, err = git(main, *(["merge", "--ff-only", tip] if ff else ["fetch", ".", f"{tip}:refs/heads/{base}"]),
                           env={"GIT_REFLOG_ACTION": f"merge {br}" if ff else f"fetch . {br}:{base}"})
        if not done:
            raise Fail(f"{s.name(t)} isn't merged: git refused to fast-forward {base} ({' '.join(err.split())[:300]}). "
                       "Stop and tell the person; don't stash or reset their work.")
        s.dirty = True
        v = view(s, t)
    say(args, {**v, "fast_forwarded": base}, f"{s.name(t)}: {base} fast-forwarded to {br}. Next: clean up (step 4), then done.")


def cmd_merge(args):
    if getattr(args, "rebased", False):
        return merge_rebased(args)
    error = None
    with open_store(args) as s:
        t = s.find(args.id)
        if t.get("mode") != "worktree" or not t.get("worktree"):
            raise Fail(f"{s.name(t)} works in the folder itself; there is nothing to merge.")
        sent, started, how = None, False, "agent"
        from . import landing
        from .vision_hold import by_person
        # dmalis/shepherdr#730 (#274): an agent's Merge of a task that waits for the person is refused, as its Accept is
        no = landing.refused(s, t, args)
        if no:
            raise Fail(f"{s.name(t)} isn't merged. {no}")
        t["merge_by"] = "person" if by_person(args) else "agent"   # its landing record's Merged by
        if t.get("pr") or own_open_pr(s, t):
            # On GitHub: Shepherdr merges the pull request itself (squash), then tidies up here.
            how = "github"
            # SHEP-320: asked once; a failed try fixed by its agent merges at its next ready without a second ask
            t["merge_asked"] = now()
            error = merge_now(s, t)
            if error == IN_QUEUE:
                how, error = "queue", None
            elif error in (CHECKS_RUNNING, GITHUB_CATCHING_UP):
                error += " Merge again when they pass."
            elif error == WAITS_APPROVAL:
                error += " Merge again once it's approved."
            elif error and (ghbudget.limited(error) or ghbudget.transient(error)) and t["state"] == "ready":
                # dmalis/shepherdr#201: asked to merge, it merges by itself once GitHub's limit resets
                t["auto_merge"] = t.get("auto_merge") or "checks"
                how, error = "limit", None
            elif main_breaks.waits(error) and t["state"] == "ready":
                # dmalis/shepherdr#730: asked to merge while its base is red: it merges by itself once that is green
                t["auto_merge"] = t.get("auto_merge") or "checks"
                how, held, error = "base", error, None
                s.dirty = True
            elif error and not merge_waits(error):
                sent = merge_failed(s, t, error, args)
                error += f" Its agent ({sent}) was asked to fix it and hand it in again." if sent else ""
        else:
            held = merge_guard.local(t, s, accept=by_person(args))
            if held:
                raise Fail(held)  # dmalis/shepherdr#411: the one guard for a merge here (#235; SD-576: the person's holds)
            from .landing import local_record
            local_record(s, t, accept=by_person(args))  # dmalis/shepherdr#730: its landing record, first
            landing.rebasing(s, t)
            t["merge_requested"] = now()
            s.dirty = True
            sent, started = tell(s, t, local_merge_msg(s, t), args)
        v = view(s, t)
    if how == "limit":
        say(args, {**v, "merged": False, "waits": t["pr"].get("wait")},
            f"{s.name(t)}: {t['pr'].get('wait')}. It merges by itself then.")
        return
    if how == "base":
        say(args, {**v, "merged": False, "waits": held}, f"{s.name(t)}: {held}. It merges by itself once that is green.")
        return
    if error:
        say(args, {**v, "error": error}, None) if args.json else print(f"shepherdr-task: {error}", file=sys.stderr)
        sys.exit(1)
    text = f"{s.name(t)}: pull request #{t['pr']['number']} merged; done." if how == "github" else \
        f"{s.name(t)}: pull request #{t['pr']['number']} is in GitHub's merge queue; done once GitHub merges it." if how == "queue" else \
        f"{s.name(t)}: merge asked of {sent}" + (" (a new agent)" if started else "")
    say(args, {**v, "terminal": sent, "new_agent": started, "merged": how == "github", "queued": how == "queue"}, text)


def branch_tip(s, t):
    """The task branch's last commit here (else the one it said ready at), or None."""
    ok, tip, _ = git(s.loc["folder"], "rev-parse", "--verify", "--quiet", f"refs/heads/{t.get('branch')}")
    return (tip if ok and tip else None) or t.get("head") or None


def in_base(s, t):
    """Its branch holds nothing its base branch doesn't, here or on its remote: no commits of its
    own, or it only caught up with its base (`git merge --ff-only main` or `git rebase origin/main`
    while the local main is behind: SHEP-23, #737). Nothing to merge, and never merged."""
    tip, main, base = branch_tip(s, t), s.loc["folder"], t.get("base") or "main"
    return bool(tip) and (tip == t.get("start") or any(
        git(main, "merge-base", "--is-ancestor", tip, ref)[0] for ref in (base, f"refs/remotes/{remote_of(main)}/{base}")))


def ff_merge(s, t, tip=None):
    """Lands a task's branch in its base branch here when that is a fast-forward (the base is
    checked out in the main folder and the branch already holds it: exactly the tested work, no
    new combination). Returns whether it did; git refuses to touch uncommitted files.
    dmalis/shepherdr#730: with a landing record, exactly the commit it names (the branch's tip when it was written).
    #923 (layer 8): else exactly tip, the commit its caller checked (branch_tip: refs/heads, never a tag of its name),
    by its commit, never its name; a branch moved since either is its agent's to merge."""
    main, br, base = s.loc["folder"], t.get("branch"), t.get("base") or "main"
    ok, cur, _ = git(main, "symbolic-ref", "--short", "HEAD")
    what = t.get("landing_local") or tip or branch_tip(s, t)
    if not (br and what and git(main, "merge-base", "--is-ancestor", f"refs/heads/{base}", what)[0]):
        return False
    if branch_tip(s, t) != what:
        return False   # its branch moved since its record or its check: its agent merges it, the record says which commit
    if ok and cur == base:
        return git(main, "merge", "--ff-only", what)[0]
    # A base not checked out here (a task's own --base): its branch moves forward to the task's
    # (git refuses unless it's a fast-forward, or when another worktree has it checked out).
    return git(main, "fetch", ".", f"{what}:refs/heads/{base}")[0]


def _chat_yes(t, args):
    """The developer's chat yes this Accept names (--chat-yes), checked -> {id, words, at}, or None when it names none."""
    if getattr(args, "chat_yes", None) is None:
        return None
    from . import chat_yes
    return chat_yes.check(t, args.chat_yes)


def closed_words(s, t):
    """#1173 (item 5): what accept's refusal adds for a task whose own pull request closed without merging (its work
    landed in another one, say): the command that marks it done, the person's call, so the refusal is no dead end."""
    pr = t.get("pr") or {}
    if not pr.get("closed") or t.get("done_at"):   # only on refusing a task that isn't Ready: never a Done one
        return ""
    return (f" Its pull request #{pr.get('number')} was closed without merging: if its work landed another way, "
            f"`shepherdr-task done {s.ref(t)}` marks it done, on the person's word.")


def cmd_accept(args):
    """The person's Accept on a Ready task (the one thing they do in the Tasks panel): Done at
    once when there is nothing to merge, else merged first, as the merge settings say how: a pull
    request is squash-merged on GitHub (or merges once its checks pass); a local branch is
    fast-forwarded when it can be, else its agent merges it (rebase, checks) and marks it done."""
    error, how, sent, started, back, held = None, "done", None, False, False, ""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] != "ready":
            raise Fail(f"{s.name(t)} isn't ready ({t['state']}); only a Ready task can be accepted.{closed_words(s, t)}")
        from . import vision_hold  # dmalis/shepherdr#616: a vision hold is the person's own Accept, for the pair its card shows
        from . import landing  # dmalis/shepherdr#730 (#274): a merge that waits for the person is theirs alone to accept
        # #882: an Accept that names a card (the app's): a pull request its agent opened that ready never knew, recorded
        # before its card is checked (into any branch: its card names it), and kept when it is refused (Stale)
        found = (getattr(args, "card", False) or getattr(args, "commit", None)) and t.get("mode") == "worktree" \
            and t.get("worktree") and not t.get("pr") and own_open_pr(s, t, anywhere=True)
        # a chat yes: the developer's own message in its Assistant's chat, checked here (chat_yes.py), never the caller's word
        chat = _chat_yes(t, args)
        no = vision_hold.refused(s, t, args) or landing.refused(s, t, args, chat=bool(chat))
        if no:
            from .overrides import Stale
            raise (Stale if found else Fail)(f"{s.name(t)} isn't accepted. {no}")
        # Its agent at work again since it said ready: never accepted half done. Working again
        # (saved), and refused after the store is.
        if busy_again(t, [detail(k) for k in live_agents(s.key(t))]):
            back = back_to_work(s, t, "its agent is at work again", auto=True)
        # One its agent opened itself, which ready couldn't open again ("already exists"): adopted.
        elif (not t.get("pr") and "already exists" in (t.get("attention") or "")
              and (repo := github(s)) and pr_adopt(t, repo)):
            t.pop("attention", None)
            s.dirty = True
        # A pull request's problems are read fresh (merge_now()): one fixed since, or a merge that
        # failed once, doesn't stand in the way. Without one, only a failed try doesn't.
        elif t.get("attention") and not t.get("pr") and not t["attention"].startswith(("Couldn't ask for the merge", MERGE_FAILED)):
            raise Fail(f"{s.name(t)} needs attention first: {t['attention']}")
    if back:
        raise Fail(f"{s.name(t)} is working again: its agent took up more work after it said ready. Accept it once it says ready again.")
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] != "ready":
            raise Fail(f"{s.name(t)} isn't ready ({t['state']}); only a Ready task can be accepted.")
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        # dmalis/shepherdr#882: the record checked again under the lock it is saved under, with a pull request found
        # since on record first (as above)
        wt and not t.get("pr") and own_open_pr(s, t, anywhere=True)
        if stale := landing.card_moved(t, args) or landing.red_main_moved(s, t, args) or landing.hold_moved(t, args):
            from .overrides import Stale
            raise Stale(f"{s.name(t)} isn't accepted. {stale}")
        # its chat yes checked again under this lock: a new Ready since needs a new yes
        chat = _chat_yes(t, args)
        t.pop("attention", None)
        t["accepted_at"] = now()
        if chat:
            t["accepted_chat"] = chat   # the developer's words, kept with the Accept they made
        else:
            t.pop("accepted_chat", None)
        s.dirty = True
        # dmalis/shepherdr#730: who accepted (its landing record says), and the commit the person accepted: kept, so a
        # merge that first waits on its checks still merges it (landing.merge_hold), never another commit
        t["merge_by"] = "person" if chat or vision_hold.by_person(args) else "agent"
        # #882: the one approval record its card shows (landing.card: its commit, and the branch it merges into), the
        # one its Accept sent when it named one (landing.card_moved: never another)
        # (#923: a vision pair's --head is that commit too, never another)
        # layer 8: a red base's Accept (--red-main) passes that red base only; every other hold reads as for Herdr's own
        red = bool(getattr(args, "red_main", None))
        if t["merge_by"] == "person" and (head := landing.card(t)["head"]):
            t["landing_accepted"] = {"head": head, "base": landing.card(t)["into"], **({"only": landing.RED_MAIN} if red else {}),
                                     # layer 8: from the card that showed its On hold (refused/held_moved checked it)
                                     **({"held": landing.hold_mark(t)} if getattr(args, "on_hold", None) and landing.hold_mark(t) else {})}
        if not wt:
            # Worked in the folder itself: nothing to merge.
            finish(s, t)
        elif t.get("pr"):
            how = "github"
            t["merge_asked"] = now()  # SHEP-320: as cmd_merge
            vision_hold.offer(t, getattr(args, "head", None), getattr(args, "base", None))
            # SD-576: the person's Accept passes their own holds; an agent's meets them all, read now at the merge
            error = merge_now(s, t, accept=t["merge_by"] == "person" and not red)
            if error == IN_QUEUE:
                how, error = "queue", None
            elif error in (CHECKS_RUNNING, WAITS_APPROVAL, GITHUB_CATCHING_UP):
                # Accepted: it merges by itself once they pass, or once it's approved (Merging).
                t["auto_merge"], how, error = "checks", "approval" if error == WAITS_APPROVAL else "checks", None
            elif issue_link.waits(error):
                # dmalis/shepherdr#298: accepted; it merges once GitHub shows its issue lines (its agent's ready adds them);
                # #576: or once a failed ready's old queue entry is out
                t["auto_merge"], how, held, error = "checks", "link", error, None
            elif main_breaks.waits(error) or pre_ready.waits(error) or land_line.waits(error) \
                    or str(error).startswith(merge_guard.AUTHOR_WAIT):
                # dmalis/shepherdr#730: accepted while its base is red or unchecked: it merges by itself once that is green
                # (#889: or while no no-reply address can be found to name as the merge's author: once one can)
                t["auto_merge"], how, held, error = "checks", "base", error, None
                t["pr"]["wait"] = held   # its answer says why
            elif error == triage_fix.PAUSED:
                # dmalis/shepherdr#235: accepted while Triage is paused: it merges on Resume if its checks still pass
                t["auto_merge"], how, error = "checks", "paused", None
            elif error == triage_fix.RISK:
                # dmalis/shepherdr#721: accepted while its issue is held for a ban risk: it merges once the hold is lifted
                t["auto_merge"], how, error = "checks", "risk", None
            elif error and (ghbudget.limited(error) or ghbudget.transient(error)):
                # dmalis/shepherdr#201: accepted, it merges by itself once GitHub's request limit resets (layer 8: or
                # once GitHub's passing failure is gone)
                t["auto_merge"] = t.get("auto_merge") or "checks"
                how, error = "limit", None
            elif error and not merge_waits(error):
                # 3.2: the merge failed: back to its agent, which fixes it and hands it in again
                t.pop("accepted_at", None)
                sent = merge_failed(s, t, error, args)
                error += f" Its agent ({sent}) was asked to fix it and hand it in again." if sent else ""
        elif merge_guard.local(t, s, accept=t["merge_by"] == "person"):
            # dmalis/shepherdr#411: the one guard for a merge here (#235: never a Triage fix; SD-576: the person's holds)
            raise Fail(merge_guard.local(t, s, accept=t["merge_by"] == "person"))
        elif unbound := landing.unbound_here(s, t, tip=(tip := branch_tip(s, t))):
            # dmalis/shepherdr#923: its branch moved since the commit the person accepted: nothing merged, asked again
            # (layer 8: tip, read once here, is the commit its fast-forward below lands, or nothing)
            from .overrides import Stale
            raise Stale(unbound)
        elif merged_here(s, t) or in_base(s, t):
            # Its own work already in the base branch, or none of its own: nothing to merge.
            t["merged"] = merged_here(s, t)
            if not t["merged"]:
                t["nothing_to_merge"] = True
            finish(s, t, even_if_busy=True)
        elif landing.local_record(s, t, accept=t["merge_by"] == "person", exact=True, tip=tip) or ff_merge(s, t, tip):
            # dmalis/shepherdr#730: its landing record (None) first, kept for its agent's merge below too
            how = "merged"
            t["merged"] = True
            finish(s, t, even_if_busy=True)
        else:
            how = "agent"
            landing.rebasing(s, t)   # #730: its record says its agent rebases it before it lands
            t["merge_requested"] = now()
            sent, started = tell(s, t, local_merge_msg(s, t), args)
        v = view(s, t)
    if error:
        say(args, {**v, "error": error}, None) if args.json else print(f"shepherdr-task: {error}", file=sys.stderr)
        sys.exit(1)
    text = {"done": f"{s.name(t)} accepted: done.",
            "merged": f"{s.name(t)} accepted: merged into {t.get('base') or 'main'}; done.",
            "github": f"{s.name(t)} accepted: pull request #{(t.get('pr') or {}).get('number')} " +
                      ("was closed on GitHub, so nothing merged; done." if t.get("closed_unmerged") else "merged; done.") +
                      (f" Its worktree {t.get('worktree')} and branch were kept: {t['kept_why']}." if t.get("closed_unmerged")
                       and t.get("kept_why") else ""),  # dmalis/shepherdr#326 (final check)
            "checks": f"{s.name(t)} accepted: it merges once its checks pass.",
            "paused": f"{s.name(t)} accepted: Triage is paused for this repo, so it merges once Triage resumes and its checks pass.",
            "risk": f"{s.name(t)} accepted: its issue is held for a possible ban risk, so it merges only once that hold is "
                    "lifted and its checks pass (shepherdr-task triage status lists every hold).",  # dmalis/shepherdr#721
            "approval": f"{s.name(t)} accepted: it merges once it's approved.",
            "link": f"{s.name(t)} accepted: " + (held if "Part of #" not in held else
                                                 "it merges once its pull request names its issue on GitHub (Part of #n; "
                                                 "its agent's ready adds it)."),
            "limit": f"{s.name(t)} accepted: {(t.get('pr') or {}).get('wait')}, by itself.",
            "base": f"{s.name(t)} accepted. {held}; it merges by itself once that clears.",
            "queue": f"{s.name(t)} accepted: pull request #{(t.get('pr') or {}).get('number')} is in GitHub's merge queue; done once GitHub merges it.",
            "agent": f"{s.name(t)} accepted: merge asked of {sent}" + (" (a new agent)" if started else "")}[how]
    say(args, {**v, "accepted": how, "terminal": sent, "new_agent": started}, text)
