"""Tick: one pass over the tasks (start queued ones, finish merged ones, note the ones whose agent
stopped: nothing restarts an agent by itself)."""

import contextlib
import json
import os
import secrets
import subprocess
import time

from . import durable
from .base import Fail, git, guard, hc_json, later, now, PR_EVERY, run, SHELLS, STORE, stop_note
from .settings import check_automatic_agent, machine_name, worker_argv
from .agents import (
    agent_log, agent_running, busy_again, carried_on, clear_stopped, detail, error_words, GONE, held_ask, last_question, live_agents,
    mid_turn_agents, own_work, ready_turns, running_helpers, starting, status_word,
    task_status,
)
from .provider import provider_cut, provider_error
from .sessions import find_lost_logs, log_by_session, refresh_sessions
from . import github as github_mod, ghnews as ghnews_mod
from . import ghbatch, ghbudget
from .github import (_ASK, _unsettled, already_merged, answer, answered, BEHIND, none_coming_merges, checks_state, collision, collision_reason, CHECKS_NEVER, checks_missing, checks_since, drop_branch, merge_checks, expected_checks, finish, github, merged_here, needs_approval, note_checks, pr_for_branch, pr_merged, pr_pending, pr_problem,
                     pr_view, pr_wait, queue_dropped_why, released, queue_entry, queue_merge, queue_refusal, unqueue, tidy_done, tidy_due, update_main, watch_main)
from .launch import default_space
from .store import locate, read_list, Store, store_files
from .queues import machine_hold, refresh_ext, set_hold, waiting_ext, waiting_for
from .archive import archive_pass
from . import task_tmp
from . import after_merge, merged_sweep
from . import queue_stall  # dmalis/shepherdr#706
from . import provider_stop  # dmalis/shepherdr#754
from . import checkwait
from . import cutoff, issue_link, main_breaks, merge_guard, ready_again, wait_record
from .browsers import browser_pass
from .output import progress_clock, say
from .agent_state import back_to_work, workers
from .agent_word import agent_state, rests_clean, ASKING, RESTING, WORKING
from .start_gate import begin, Held
from .merge_gate import merge_failed, merge_now, merge_waits, MERGE_FAILED, restack
from .landing import CHECKS_WAIT
from . import stack
from .news import news_pass
from .ghnews import held_by_base, main_pass, pr_deliver, pr_news, PR_NEWS_EVERY, red_waits, resting
from .systemic import dropped, systemic_pass
from .waits import renewed, waits_now
from .merge_wait import carry, head_waits, mergeable_now, stale_verdict, WAITING as GITHUB_CATCHING_UP
from .scheduler import SCHEDULER
from .revive import record_pass


PR_WAIT_EVERY = 60000  # how often a pull request whose checks still run is read again, at most (ms)
PR_WAIT_MAX = 3 * 60000  # dmalis/shepherdr#201: and at least, once its checks have run a long while


def wait_every(t):
    """dmalis/shepherdr#201: how soon a pull request that waits (its checks run, GitHub catches up) is read again:
    a minute, then slower the longer it waits since it said ready (a quarter of that), up to PR_WAIT_MAX; further
    apart still while little of GitHub's hourly budget is left (ghbudget.slow())."""
    waited = now() - (t.get("ready_at") or now())
    return ghbudget.every(max(PR_WAIT_EVERY, min(PR_WAIT_MAX, waited // 4)))


def at_work(s, t):
    """Its agent is mid-turn (working, or asking): a task is never marked merged under it (SHEP-23);
    a later tick looks again."""
    return bool(mid_turn_agents(live_agents(s.key(t)), detail))


def holds_open(s, t):
    """A merge GitHub reports never closes the task under it (#802, #844): reopened after its pull
    request merged (until its agent says ready), or Working with its agent still there (its brief
    may go on after the merge: it says ready, or ends, and is done then)."""
    if t.get("kept_open"):
        return True
    live = [k for k in live_agents(s.key(t)) if agent_running(k)] if t["state"] == "running" else []
    if live and t.get("review_out"):
        # #1554: its agent said ready, refused only for being out of review rounds (Needs you): its work was done, so
        # its merge finishes it, unless its agent is at work again
        return any(agent_state(k).state is WORKING for k in live)
    return bool(live)


def merge_held(s, t):
    """Whether its pull request's merge waits to close the task (at_work(), holds_open()). #1124: once the task said
    ready on this pull request, its merge outranks an agent that only waits (idle, or asking the person): done, its
    running slot freed; only an agent mid-work still holds it, and a reopened task (kept_open) while its agent works.
    dmalis/shepherdr (Needs you only when it's yours): a merged task's ready never opens a second pull request (#48), so
    a reopened one held until ready sat Working, its rounds reset, until someone finished it by hand. Once its agent
    rests it is done again, merged; what it committed since is offered as a follow-up (finish()). Its folder holding
    anything not committed (an untracked draft too, which finish()'s cleanup doesn't look at) keeps it open.
    dmalis/shepherdr#1037: a pull request it took (`edit --pr`, after a ready that couldn't open its own) is its hand-in
    as a ready one is: merged anywhere, it is done once its agent rests, never held by an idle agent that said ready."""
    if t.get("kept_open"):
        return at_work(s, t) or unsaved_files(t)
    if t.get("ready_at") or t["pr"].get("taken"):
        return any(agent_state(k).state is WORKING for k in mid_turn_agents(live_agents(s.key(t)), detail))
    return at_work(s, t) or holds_open(s, t)


def unsaved_files(t):
    """Its worktree holds a change not committed, untracked files too (or can't be read): True."""
    wt = t.get("worktree")
    if not wt or not os.path.isdir(wt):
        return False
    ok, out, _ = git(wt, "status", "--porcelain")
    return not ok or bool(out.strip())


QUEUE_GRACE = 2 * 60000  # a pull request just queued may take a moment to show in GitHub's queue


QUEUE_REMOVED = "GitHub's merge queue removed it"


def queue_pass(s, t, v, report):
    """A pull request Herdr put in GitHub's merge queue that is still open: still in the queue (or set
    to join it), it stays Merging; the queue removed it (a check failed there, a conflict), it
    needs attention, with the queue's reason (#742, #802). Removed only because its checks there
    timed out (busy runners: #1041), it is queued again once by itself, at the same commit."""
    if v.get("state") != "OPEN":
        t.pop("merge_queued", None)
        return
    if now() - t["merge_queued"] < QUEUE_GRACE:
        return
    q = queue_entry(t)
    if not q or q["in"] or q["auto"] or q.get("state") == "MERGED":
        return
    since = t.pop("merge_queued")
    why = (q.get("reason") or "").strip().rstrip(".")
    head = v.get("headRefOid")
    # SHEP-270: dropped because its group failed (another pull request's doing: queued again once), or
    # because its base fails the same check (held until it is green again, the Assistant told once).
    if "failed_checks" in why.lower().replace(" ", "_") and dropped(s, t, v, since, report):
        return
    if "timed_out" in why.lower().replace(" ", "_") and head and t.get("requeued") != head and not pr_problem(v):
        ok, err = queue_merge(t, head, v, s)
        if ok:
            t["requeued"], t["merge_queued"] = head, now()
            report.setdefault("requeued", []).append(s.ref(t))
            return
        if merge_guard.checks_wait(err) or issue_link.waits(err):
            # dmalis/shepherdr#411: the guard held it only while its checks run (or, #298, its issue lines are missing on
            # GitHub): it merges by itself once they pass, its Accept kept
            t["auto_merge"] = t.get("auto_merge") or "checks"
            return
        why += f"; queuing it again failed: {err}"
    if queue_dropped_why(q.get("reason")) and head:
        # #1174: its own merge group failed (or conflicted) at this commit: never queued again as it is
        # (queue_refusal()); its agent hears to merge the base in (pr_news()).
        t["queue_out"] = {"head": head, "why": why, "at": now()}
    t["attention"], t["attention_at"] = QUEUE_REMOVED + (f": {why}." if why else "."), now()
    report["attention"].append(t["id"])


def refuse_queue(s, t, v, report):
    """#1174: a pull request put back in GitHub's merge queue from outside Herdr (an agent's or the
    Assistant's gh pr merge, GitHub's button) while it conflicts with its base, or at the commit whose
    merge group just failed, comes out again: each such try fails a merge group and costs every pull
    request behind it a new one. A failed group's commit is refused once (queued again after that, it
    is the person's call); a conflict always (the queue can't merge it). True when it took it out."""
    from .landing import queued_out
    # dmalis/shepherdr#327: a check red at its head; #730: a hold that is the person's (Ask me first, On hold)
    why = queue_refusal(t, v) or merge_guard.red_now(t, v) or queued_out(s, t, v)
    head = v.get("headRefOid")
    # SD-576 (dmalis/shepherdr#750): refused once per commit, reason and failed run: queued again after a hold was
    # cleared, or after a check that failed ran again and passed, a newer failing run at the same commit (the same
    # words) still takes it out (an older marker, the bare head, matches no reason)
    runs = sorted(str(c.get("detailsUrl") or f"{c.get('name') or c.get('context')}@{c.get('startedAt') or c.get('completedAt')}")
                  for c in merge_guard.known_red(t, v)[0])
    was = t.get("queue_refused")
    if not why or (v.get("mergeable") != "CONFLICTING" and isinstance(was, dict) and was.get("head") == head
                   and was.get("why") == why and (was.get("runs") or []) == runs):
        return False
    q = queue_entry(t)
    if not q or not (q["in"] or q["auto"]):
        return False
    ok, err = unqueue(q)
    if not ok:
        report.setdefault("github_error", []).append(f"{s.ref(t)}: couldn't take it out of the merge queue: {err}")
        return False
    t["queue_refused"] = {"head": head, "why": why, **({"runs": runs} if runs else {})}
    s.dirty = True
    report.setdefault("unqueued", []).append(s.ref(t))
    return True


def queued_hold(s, t, v):
    """A hold that is the person's on the commit queued, read now (landing.queued_out)."""
    from .landing import queued_out
    return queued_out(s, t, v)


def back_in_queue(s, t, report):
    """#1041: a pull request the merge queue removed, queued again by hand (gh pr merge --auto, GitHub's
    button): Merging again, its "removed" attention gone, once GitHub shows it in the queue."""
    if t.get("merge_queued") or not (t.get("attention") or "").startswith(QUEUE_REMOVED):
        return
    q = queue_entry(t)
    if q and (q["in"] or q["auto"]):
        t.pop("attention", None)
        t.pop("attention_at", None)
        t["merge_queued"] = now()
        s.dirty = True
        report.setdefault("requeued", []).append(s.ref(t))


def facts(s, t, report):
    """A worktree task whose own work merged anywhere is done (once its agent is between turns, and
    a Working one once its agent is gone or says ready); a pull request's problems need the person."""
    seen_pr(s, t)
    with guarded(report, "github_error", s.ref(t)):
        ready_again.green_seen(s, t, report)  # Stalls 2d: green on a pull request its worker opened before ready
    if t.get("pr"):
        pr = t["pr"]
        # dmalis/shepherdr#201: read in this pass's batch, it takes that answer even before its own time
        if now() - pr.get("checked", 0) < ghbudget.every(PR_EVERY) and not ghbatch.asked("view", pr.get("repo"), pr.get("number")):
            return
        pr["checked"] = now()
        s.dirty = True
        v = answer("view", pr.get("repo"), pr.get("number"))
        v = pr_view(t) if v is _ASK else v
        if not v:
            return
        note_checks(s, t, v)
        v = merge_guard.read(s, t, v)  # e84d70ba69: a red run its description's edit started again reads as running
        if merge_guard.note(t, v):  # dmalis/shepherdr#327: what is red at this head, kept until it passes
            s.dirty = True
        # #1106: its Accept card then says Accept, not "Accept and merge" (proof.evidence)
        if v.get("state") == "CLOSED":
            pr["closed"] = True
        else:
            pr.pop("closed", None)
        if v.get("state") == "MERGED":
            # dmalis/shepherdr#1120: the one place a merge lands on its task (GitHub's merge time, when it was seen)
            merged_sweep.land(s, t, v, report)
            return
        if (ready := t["state"] == "ready") and carry(s, t, v):
            report.setdefault("carried", []).append(s.ref(t))   # its base merged in on GitHub: its merge pinned there
        said = head_waits(t, v) if ready else None
        if t.get("landing_accepted"):
            from . import landing   # dmalis/shepherdr#923: what GitHub shows now, before any wait (its commit once it
            # is the one pushed): an Accept for another commit or branch ends with the merge it asked for, Working too
            landing.unbound_hold(t, v.get("headRefOid"), v.get("baseRefName"), s=s,
                                 said=said if ready else head_waits(t, v))
        if said == GITHUB_CATCHING_UP or (said and t.get("auto_merge")):
            # dmalis/shepherdr#74: the commit before its push is never read as its own: looked at again soon, and once that
            # lasts, its merge on its own says so (merge_now()), never held by what GitHub says of the other commit
            pr["checked"] = now() - PR_EVERY + wait_every(t)
            t["_pr_fresh"] = said != GITHUB_CATCHING_UP
            if stale_verdict(t, v.get("headRefOid")):
                s.dirty = True   # a red verdict of an older commit: its merge asks again, and says why it can't
            return
        v = mergeable_now(s, t, v)  # dmalis/shepherdr#97: GitHub's answer for the commit before its push is no conflict
        # merging by itself: only the base branch's required checks count (#1221), for its news too (a red optional
        # check sent to its agent would take it out of Ready, and the merge with it)
        if t.get("auto_merge"):
            v = merge_checks(t, v, now_=t["auto_merge"] == "auto")
        v = cutoff.read(s, t, v, rerun=True, report=report)  # a run cut off at its time limit runs again, once
        problem = pr_problem(v)
        if t["state"] == "ready" and main_breaks.out_of_queue(s, t, v, report):
            pass  # dmalis/shepherdr#730: its base red or unchecked: out of GitHub's queue, it merges by itself once green
        elif t.get("merge_queued") and (merge_guard.red_now(t, v) or queued_hold(s, t, v)) and refuse_queue(s, t, v, report):
            # dmalis/shepherdr#327: Herdr queued it and a check turned red at its head: out of GitHub's queue before
            # the queue can merge it; its check goes back to its agent as any failed one. SD-576 review round 1: and a
            # hold that is the person's since it was queued (Proof asked for, Merge = Ask me first, On hold)
            t.pop("merge_queued", None)
        elif t.get("merge_queued"):
            queue_pass(s, t, v, report)
        elif not refuse_queue(s, t, v, report):
            back_in_queue(s, t, report)
        if needs_approval(v):
            pr["needs_approval"] = True
        else:
            pr.pop("needs_approval", None)
        since, expect = checks_since(s, t, v), expected_checks(s, t, v.get("headRefOid"))
        # #1044, #1018: no checks yet (at its newest commit) while some will come is never "all passed".
        on_its_own = none_coming_merges(t)  # Merge on its own, or a merge asked for: no checks at all is nothing to wait for
        missing = checks_missing(v, since, expect, on_its_own)
        # SHEP-348: the mark on its row (running, failed, passed)
        word = checks_state(v, missing)
        checkwait.keep(s, t, v, missing, held=word == "failed" and held_by_base(s, t, v))  # dmalis/shepherdr#42: each check
        if word != pr.get("checks"):
            if word:
                pr["checks"] = word
            else:
                pr.pop("checks", None)
        t["_pr_fresh"] = not problem and not pr_pending(v) and not needs_approval(v) and not missing
        # Ready only once its checks are done and GitHub knows it can merge (SHEP-175): Working till then.
        if (v.get("mergeable") or "").upper() == "MERGEABLE" and v.get("headRefOid"):
            pr["mergeable_head"] = v["headRefOid"]  # #1151: its later brief UNKNOWNs are no wait
        from . import landing   # dmalis/shepherdr#882: Merge is Your Assistant decides: its checks finished, it decides
        # a hold saved for the person at ready is judged again by today's rule (#1116), never kept as it was
        asked = landing.rejudge(s, t) or landing.checks_done(s, t, v, word, missing)
        if asked:
            report.setdefault("landing", []).append({"task": s.ref(t), "wait": asked["id"]})
        if t["state"] == "ready":
            # dmalis/shepherdr#730: else what its last merge decision found on its base (red, unchecked), kept by the guard
            wait = pr_wait(v, since, expect, pr.get("mergeable_head"), on_its_own) or main_breaks.wait_line(t)
            if wait != pr.get("wait"):
                if wait:
                    pr["wait"] = wait
                else:
                    pr.pop("wait", None)
            if wait:
                pr["checked"] = now() - PR_EVERY + wait_every(t)
        with guarded(report, "github_error", s.ref(t)):
            pr_news(s, t, v, report)
            pr = t["pr"]   # dmalis/shepherdr#1146: read again when a rebase let the task list go (Store.released)
            # back at work from Ready, its fix pushed: told to say ready again (with a check that failed on it)
            ready_again.nudge(s, t, v, report, problem) or ready_again.green_nudge(s, t, v, report, word, problem)
        # Kept up to date while it is back at work too (a fix pushed: the problem goes away), so its
        # agent going quiet with the problem still there reads Needs you (on_it()).
        red = red_waits(t, v) if problem and problem.startswith("Checks failing") else None
        if red:
            problem = None  # dmalis/shepherdr#1146: no failure of its agent's yet: its row says what it waits for
            if pr.get("wait") != red:
                pr["wait"], s.dirty = red, True
        elif problem and problem.startswith("Checks failing") and held_by_base(s, t, v):
            problem = None  # SHEP-270: its base fails the same checks: no Needs you till it is green again
        w = t.get("fix_withdrawn")
        if w and problem == w.get("attention") and (v.get("headRefOid") or None) == w.get("head"):
            problem = None  # #1086: its fix was withdrawn: the same problem at the same commit isn't raised again
        elif w:
            t.pop("fix_withdrawn")
            s.dirty = True
        if problem and problem.startswith("It conflicts") and t["state"] == "ready":
            if resting(s, t):
                # #1357: a Ready task that conflicts with its base goes back to its resting agent at once (as
                # shepherdr-task fix does by hand): Working again, its card saying it rebases only now it was asked.
                report.setdefault("merge_failed", []).append({"task": s.ref(t), "why": problem, "to": merge_failed(s, t, problem)})
                return
            pr["checked"] = now() - PR_EVERY + wait_every(t)  # its agent mid-turn or asking: looked at again soon
        if t["state"] in ("ready", "running") and problem != t.get("attention"):
            if problem:
                t["attention"], t["attention_at"] = problem, now()
                # its pull request's commit then: one failed event per commit (automations.same_failure)
                if v.get("headRefOid"):
                    t["attention_head"] = v["headRefOid"]
                else:
                    t.pop("attention_head", None)
                t.pop("merge_queued", None)
                # SHEP-320: a conflict says on its card what it collided with, whatever the merge setting (pr_news
                # hands its agent the files)
                # #1357: never "its agent is rebasing" here: only merge_failed() (above) says so, once it was asked
                why = (collision_reason(collision(s, t, fetch=True), told=False) or
                       f"Conflicts with {t.get('base') or 'main'}") if problem.startswith("It conflicts") else None
                if why or t.get("auto_merge"):
                    # it was to merge by itself (or the person marked it as done): a failed merge, its agent's to
                    # fix (pr_news hands it the conflict or the failed check)
                    t["merge_failed"], t["merge_failed_at"] = why or problem, now()
                if why or t["state"] == "ready":
                    # dmalis/shepherdr#235: a handed-in Triage fix that conflicts or fails a check is blocked: the
                    # person's, never back to its agent
                    from .triage_fix import merge_failed as triage_blocked
                    triage_blocked(s, t, why or problem)
                report["attention"].append(t["id"])
            elif t.get("attention", "").startswith(("Checks failing", "It conflicts", "The pull request was closed", MERGE_FAILED, BEHIND)) \
                    or (t.get("attention") == CHECKS_NEVER and missing != "never"):
                t.pop("attention")
                t.pop("attention_head", None)
                t.pop("merge_failed", None)
                t.pop("merge_failed_at", None)
        if t["state"] == "ready" and t.get("auto_merge") and missing == "never" and not t.get("attention"):
            # Checks that should have started never did: it doesn't merge by itself (the person's Accept still can).
            t["attention"], t["attention_at"] = CHECKS_NEVER, now()
            report["attention"].append(t["id"])
    elif merged_here(s, t) and not at_work(s, t) and not t.get("kept_open"):
        # #989: reopened after its work merged (kept_open, until its agent says ready): its fix goes on.
        t["merged"] = True
        finish(s, t)
        report["done"].append(t["id"])
    elif t.get("own") and not at_work(s, t) and not holds_open(s, t) and now() - t.get("gh_checked", 0) >= PR_EVERY:
        # SHEP-59: its pull request squash-merged without the task knowing (opened by its agent), or a
        # Ready one whose work is already in its base: done, as ready would.
        t["gh_checked"] = now()
        s.dirty = True
        gone = already_merged(s, t) if t["state"] == "ready" else squash_merged(s, t)
        if gone is not None:
            t["merged"] = True
            if gone:
                watch_main(s, t, (gone.get("mergeCommit") or {}).get("oid"))
            finish(s, t)
            report["done"].append(t["id"])


PR_OPEN_EVERY = 3 * 60000  # how often a Working task's branch is looked up for a pull request its agent opened


def seen_pr(s, t):
    """#1176: a Working task's pull request its agent opened before ready: kept as pr_seen ({number, url, repo}), so
    the task page shows its number and its Pull request tab from then on (ready adopts it as the task's own pr)."""
    if t.get("pr") or t["state"] != "running" or t.get("mode") != "worktree" or not t.get("branch"):
        if t.pop("pr_seen", None):
            s.dirty = True
        return
    repo = github(s)
    if now() - t.get("pr_looked", 0) < ghbudget.every(PR_OPEN_EVERY) and not ghbatch.asked("branch", repo, t["branch"]):
        return
    t["pr_looked"] = now()
    s.dirty = True
    found = answer("branch", repo, t["branch"]) if repo else None
    found = pr_for_branch(t, repo) if found is _ASK else found
    if found:
        was = t.get("pr_seen") if (t.get("pr_seen") or {}).get("number") == found["number"] else {}
        # Stalls 2d: what was read on it (green_told, checked) kept while it is the same pull request
        t["pr_seen"] = {**was, "number": found["number"], "url": found["url"], "repo": repo}
    elif repo:
        t.pop("pr_seen", None)


def squash_merged(s, t):
    """A Working task's branch whose pull request (opened by its agent) merged at its tip: that
    pull request, recorded on the task, or None."""
    repo = github(s)
    found = pr_merged(t, repo, any_base=True) if repo else None
    if not found or found.get("headRefOid") != (t.get("own") or t.get("head")):
        return None
    t["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
    return {**t["pr"], "mergeCommit": found.get("mergeCommit")}


def back_pass(s, t, report):
    """A Ready task whose agent took up work again (a message from anyone in its chat) is Working
    again until its next ready (busy_again()); its Assistant hears it (news: working-again)."""
    live = live_agents(s.key(t))
    # Cheap while nothing works: hc ls alone; its records in full (roles) only then.
    if any(status_word(k) == "working" for k in live) and busy_again(t, mid_turn_agents(live, detail)):
        back_to_work(s, t, "its agent is at work again", auto=True)
        report.setdefault("working_again", []).append(s.ref(t))
        return
    # #1000: a whole turn between two passes (GitHub news woke it, it listed options and asked "pick
    # one" in its own terminal): never seen working, so the task stayed Ready and nobody heard. A
    # turn that asked or changed its branch takes it back to work: Needs you once it stays quiet
    # (settle_back() keeps it there). One that left nothing behind only moves its turns on.
    seen = t.get("ready_turns")
    if not isinstance(seen, dict) or t.get("merge_requested"):
        return
    turned = [k for k in live if status_word(k) in ("idle", "done") and k.get("address") in seen
              and (k.get("labels") or {}).get("shepherdr.role") != "reviewer" and (k.get("turn") or 0) > seen[k["address"]]]
    if not turned:
        return
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    moved = bool(wt and t.get("head") and os.path.isdir(wt)
                 and (git(wt, "rev-parse", "HEAD")[1] != t["head"] or git(wt, "status", "--porcelain", "--untracked-files=no")[1]))
    if moved or any(last_question(t, k["address"]) for k in turned):
        back_to_work(s, t, "its agent asked something" if not moved else "its agent changed its work", auto=True)
        report.setdefault("working_again", []).append(s.ref(t))
        return
    # #1108: a turn that left its own work running (a background job) isn't over yet: kept unrecorded, so a change
    # that work makes later is still this turn's and takes the task back to work
    if own_work(t, [detail(k) for k in turned], ready=True):
        return
    t["ready_turns"] = {**seen, **{k["address"]: k.get("turn") or 0 for k in turned}}
    s.dirty = True


def settle_back(s, t, report):
    """A Ready task its agent's own turn took back to work (back_pass(): a message in its chat,
    a background job's notice waking it) is Ready again once that turn ended with nothing new: its
    branch where it said ready, nothing uncommitted, no question asked, no work of its own left
    running (SHEP-133). Else it stays Working, and Needs you once its agent stays quiet."""
    b = t.get("back") or {}
    if t["state"] != "running" or not b.get("auto") or t.get("attention") or t.get("stopped_by"):
        return False
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not wt or not t.get("head") or not os.path.isdir(wt):
        return False
    live = [k for k in map(detail, live_agents(s.key(t))) if agent_running(k)]
    if not live or any(status_word(k) not in ("idle", "done") for k in live):
        return False
    ok, head, _ = git(wt, "rev-parse", "HEAD")
    if not ok or head != t["head"] or git(wt, "status", "--porcelain", "--untracked-files=no")[1]:
        return False
    if any(last_question(t, k.get("address")) for k in live) or own_work(t, live):
        return False
    if wait_record.open_ask(t):
        return False  # Stalls 2d: it asked its Assistant (shepherdr-task ask) and waits on the answer
    t["state"], t["ready_turns"] = "ready", ready_turns(live)
    if b.get("progress"):
        t["progress"] = b["progress"]
    else:
        t.pop("progress", None)
    t.pop("back", None)
    s.dirty = True
    report.setdefault("ready_again", []).append(s.ref(t))
    return True


def due_pass(s, report):
    """Scheduled tasks whose time has come (SHEP-38), a time passed while the machine was off too, join
    the queue in the order they were due: the queue below starts them (after their --after tasks),
    each once."""
    for t in s.data["tasks"]:
        if t["state"] == "scheduled" and (t.get("scheduled_for") or 0) <= now():
            t["state"], t["queued_at"] = "queued", t.get("scheduled_for") or now()
            t.pop("scheduled_for", None)
            s.dirty = True
            report.setdefault("due", []).append(s.ref(t))


from .heads_up import heads_up  # SHEP-320's heads-up; dmalis/shepherdr#533: once per collision, at its turn end


def prefetch(s):
    """#1490: what this turn's facts() will ask GitHub (a pull request's view, its required checks, its comments; a
    Working task's pull request opened by its agent), asked first with the list's lock let go: a few gh calls per
    task, seconds each on a busy machine, held every other shepherdr-task here (a status line) past its wait. Returns
    the answers for github.answered(); a task that changed meanwhile only asks again under the lock."""
    asks = []
    for t in s.data["tasks"]:
        if not (t.get("worktree") and t["state"] in ("running", "ready")):
            continue
        pr = t.get("pr")
        if pr:
            if pr.get("number") and pr.get("repo") and now() - pr.get("checked", 0) >= ghbudget.every(PR_EVERY):
                asks.append(json.loads(json.dumps(t)))
        elif t["state"] == "running" and t.get("mode") == "worktree" and t.get("branch") \
                and now() - t.get("pr_looked", 0) >= ghbudget.every(PR_OPEN_EVERY):
            asks.append(json.loads(json.dumps(t)))
    if not asks:
        return {}
    repo = github(s) if any(not t.get("pr") for t in asks) else None
    found = {}
    with released(s):
        # dmalis/shepherdr#201: once any is due, every pull request of these tasks in one query per repo, and every
        # Working one's branch in one list (each task then takes its answer this pass: facts(), seen_pr())
        ghbudget.look()
        # only the due ones (review): a hand-in never pulls in pull requests still inside their back-off
        found.update(ghbatch.ahead(json.loads(json.dumps(asks)), repo))
        for t in asks:
            pr = t.get("pr")
            if not pr:
                if repo and ("branch", repo, t["branch"]) not in found:
                    found[("branch", repo, t["branch"])] = pr_for_branch(t, repo)
                continue
            key = (pr["repo"], pr["number"])
            if ("view",) + key not in found:
                found[("view",) + key] = pr_view(t)
            v = found[("view",) + key]
            if not isinstance(v, dict):
                continue
            if t.get("auto_merge") and ("required",) + key not in found and any(_unsettled(c) for c in v.get("statusCheckRollup") or []):
                found[("required",) + key] = github_mod.required_checks(t)
            w = pr.get("watch") or {}
            if t["state"] == "ready" and v.get("state") == "OPEN" and (
                    w.get("since") != (t.get("ready_at") or 0) or now() - (w.get("checked") or 0) >= PR_NEWS_EVERY) \
                    and not ghnews_mod.unchanged(t, v):
                found[("comments",) + key] = ghnews_mod.pr_comments(pr["repo"], pr["number"])
    return found


def stack_pass(s, t, report):
    """#1403: a stacked task (its base another task's branch) whose base merged moves onto that branch's base: its task
    here says so at once, GitHub (a squash merge, its branch deleted on the remote) every few minutes."""
    ask = stack.due(t)
    if ask:
        t["base_looked"] = now()
        s.dirty = True
    gone = stack.merged_base(s, t, ask_github=ask)
    if not gone:
        return
    res = restack(s, t, gone["into"], gone["tip"], gone["how"])
    report.setdefault("restacked", []).append({
        "task": s.ref(t), "from": res["from"], "to": res["to"],
        **{k: res[k] for k in ("rebased", "conflict", "todo", "told", "pr_error") if res.get(k)}})


@contextlib.contextmanager
def guarded(report, key, who):
    """What runs in it never stops the tick: its error is said under `key` in the report (a list of `who`'s, or alone)."""
    try:
        yield
    except Exception as e:
        report.setdefault(key, []).append(f"{who}: {e}") if who else report.__setitem__(key, str(e))


def tick_store(s, report):
    """One folder's turn: Ready tasks back at work are Working again, merged tasks become done,
    auto-merges go when they can, and queued tasks start once what they wait for is done."""
    found = {}   # where it can't be read, each asks under the lock as before
    with guarded(report, "github_error", "prefetch"):
        found = prefetch(s)
    with guarded(report, "github_error", "vision base"):
        from .vision_hold import fetch_owed
        fetch_owed(s)  # dmalis/shepherdr#616: a pull request's base commit a merge waits for, with the lock let go
    with guarded(report, "github_error", "pre-ready"):
        from .pre_ready import run_owed
        run_owed(s)  # dmalis/shepherdr#934: the repo's checks on its base's newest commit a merge waits for, lock let go
    with answered(found):
        tick_turn(s, report)
    with guarded(report, "github_error", "merged"):
        merged_sweep.sweep(s, report)  # dmalis/shepherdr#1120: every not-done task's merged pull request, each minute
    with guarded(report, "github_error", "other machines"):
        queue_stall.prefetch_ext(s)  # dmalis/shepherdr#706: other machines asked after the starts, the lock let go


def claimed(s, t):
    """Layer 5 (#844, launch_claim.py): a start that died between its worker's launch and the list's save: its
    worker, live, is adopted (Working, its agent recorded), else its claim marked looked at for the next start. A
    queued one is reconciled by its own start (begin())."""
    from . import launch_claim
    from .start_gate import STARTING_MS
    if t["state"] == "queued" or not launch_claim.owed(t, STARTING_MS):
        return
    try:
        launch_claim.reconcile(t, s.name(t))
    except Fail:
        return   # herdr-core didn't answer: the claim stays for the next pass
    s.dirty = True


def tick_turn(s, report):
    for t in s.data["tasks"]:
        claimed(s, t)
        with guarded(report, "github_error", s.ref(t)):
            # dmalis/shepherdr#48: a merged task stays done, what came after its merge offered (after_merge.py)
            after_merge.unstick(s, t, report) if t["state"] in ("running", "ready") else after_merge.watch(s, t, report)
        if t["state"] == "ready":
            back_pass(s, t, report)
        if t["state"] == "ready" and not t.get("waits_why"):
            # a Ready card from before it said why it waits (dmalis/shepherdr#29): kept once, while that still holds
            why = waits_now(s, t)
            if why:
                t["waits_why"], s.dirty = why, True
        elif t["state"] == "ready" and (new := renewed(s, t)):
            # fork UI 15 (dmalis/shepherdr#184): a card kept in the old words ("Merge in this repo is …") says it again
            t["waits_why"], s.dirty = new, True
        elif t["state"] == "running" and (t.get("back") or {}).get("auto"):
            settle_back(s, t, report)
        if stack.stacked(t):
            with guarded(report, "github_error", s.ref(t)):
                stack_pass(s, t, report)
        if t.get("base_moved") or t.get("heads_up"):
            with guarded(report, "github_error", s.ref(t)):
                heads_up(s, t, report)
        if t.get("follow_ups") or t.get("landing_stale"):
            from .landing import follow_ups_pass
            follow_ups_pass(s, t, report)   # dmalis/shepherdr#730: each follow-up only as far as is confirmed (never raises)
        if t.get("dequeue_owed"):
            with guarded(report, "github_error", s.ref(t)):
                issue_link.owed_dequeue(s, t, report)  # dmalis/shepherdr#298: a failed ready's queue entry, out once GitHub answers
        # a crash mid-start: a round, no rows; dmalis/shepherdr#741: a Ready task's extra round (review-more) too
        if t["state"] in ("running", "ready") and (t.get("review_launches") or t.get("review_round")):
            try:
                from .reviewers import task_wake
                task_wake(s, t, report)   # dmalis/shepherdr#725: its reviewers are done while its worker sits idle
            except Exception as e:  # never stops the tick
                report.setdefault("reviewers_error", str(e))
        if t.get("worktree") and t["state"] in ("running", "ready"):
            facts(s, t, report)
            if t["state"] == "ready" and (t.get("pr") or {}).get("news"):
                with guarded(report, "github_error", s.ref(t)):
                    pr_deliver(s, t, report)
            if t["state"] == "ready" and t.get("auto_merge") and t.get("pr") and not t.get("attention") and t.get("_pr_fresh"):
                err = merge_now(s, t)
                if not err:
                    report["done"].append(t["id"])
                elif not merge_waits(err):
                    # 3.2 (step 37): a merge that fails goes back to its agent, in every mode
                    report.setdefault("merge_failed", []).append({"task": s.ref(t), "why": err, "to": merge_failed(s, t, err)})
                elif str(err).startswith(CHECKS_WAIT):
                    t["pr"]["wait"] = err   # dmalis/shepherdr#882: its row says it (agents.ready_wait, core's readyWait)
            t.pop("_pr_fresh", None)
    due_pass(s, report)
    from .start_after import unqueue_added
    for t in s.data["tasks"]:
        unqueue_added(s, t)   # dmalis/shepherdr#1176: one an older add --after queued waits for its start, in To do
    queued = sorted((t for t in s.data["tasks"] if t["state"] == "queued"), key=lambda t: t.get("queued_at") or 0)
    budget = [3]  # other machines asked this pass, at most
    schedules = {a["id"]: a for a in s.data.get("automations") or []}
    for t in queued:
        # dmalis/shepherdr#754: a run of a schedule its provider stopped waits for the person's Resume, whatever its pause
        # its schedule removed under a stop: the stop stays on the run until the person starts it (provider_stop.carry)
        if stop_holds(s, schedules.get(t.get("automation")), t) or t.get("stop_hold") \
                or t.get("archived"):  # dmalis/shepherdr#54: archived, it waits
            continue
        if t.get("stop_source"):  # dmalis/shepherdr#754: a run of its removed schedule stopped by its provider since
            from .launch_gate import noted, source_stop
            why = source_stop(s, t["stop_source"])
            if why:
                noted(s, t, why)
                continue
        waits = bool(waiting_for(s, t))
        # dmalis/shepherdr#706: another folder's read while one here waits too, so one there that can't start is
        # seen; another machine's is asked after the starts, the lock let go (queue_stall.prefetch_ext, tick_store)
        refresh_ext(s, t, budget=budget, machines=False)
        waits = waits or bool(waiting_ext(t))
        if waits:
            if t.pop("held", None):  # waits for something else now
                s.dirty = True
            queue_stall.note(s, t, queue_stall.held_up(s, t))  # dmalis/shepherdr#706: after one that can't start
            continue
        # Its machine too busy (HERD-40): it, and every one after it, waits with why.
        held = machine_hold()
        if (t.get("held") or None) != held:
            t["held"] = held
            if not held:
                t.pop("held")
            s.dirty = True
        if held:
            queue_stall.note(s, t, queue_stall.held_up(s, t, held))  # dmalis/shepherdr#706: Needs you after a while
            continue
        before = queue_stall.before_start(t)  # dmalis/shepherdr#706
        q = t.get("queue") or {}
        if stop_holds(s, schedules.get(t.get("automation")), t):  # dmalis/shepherdr#754: read again at its launch
            continue
        try:
            sp = q.get("space") or t.get("space") or default_space()
            argv = q.get("argv") or worker_argv(s, t, sp)
            check_automatic_agent(argv)
            auto = schedules.get(t.get("automation"))
            # dmalis/shepherdr#754: read once more after its worktree is made, right before its agent starts
            a = begin(s, t, argv, sp, q.get("parent"), hold=auto and (
                lambda: f"{provider_stop.words(auto)}: it waits for your Resume" if stop_holds(s, auto, t) else None))
        except Held:
            s.dirty = True  # back in the queue as it was, its plan kept: the person's Resume lets it go
            continue
        except Fail as e:
            # "Couldn't start: <e>", and still queued with its plan (begin() marks it Working before its launch)
            queue_stall.couldnt_start(t, before, e)
            s.dirty = True
            continue
        t.pop("start_stall", None)
        report["started"].append({"folder": s.loc["folder"], "id": t["id"], "ref": s.ref(t), "terminal": a["address"]})
    if s.data.get("systemic"):
        with guarded(report, "systemic_error", None):
            systemic_pass(s, report)
    if s.data.get("main_watch"):
        with guarded(report, "main_error", None):
            main_pass(s, report)


def lost_log(t, a):
    """An agent of task t that ended with no log recorded, not looked for yet (find_lost_logs())."""
    gone = a.get("ended") or (t.get("state") == "done" and (t.get("ended_at") or 0) > (t.get("done_at") or 0))
    return bool(gone and not a.get("log") and not a.get("log_looked"))


def lost_logs_pass(report, folder=None):
    """Finds the log of every ended task agent here whose session no pass saw (a short run), so its
    chat reads back after its terminal is gone (SHEP-26). Cheap once each was looked for."""
    for p in store_files(folder):
        d = read_list(p)
        tasks = (d or {}).get("tasks") or []
        if not d or not os.path.isdir(d.get("folder") or "") or not any(lost_log(t, a) for t in tasks for a in t.get("agents") or []):
            continue
        with Store(locate(d["folder"])) as s:
            for t in s.data["tasks"]:
                if any(lost_log(t, a) for a in t.get("agents") or []):
                    find_lost_logs(s, t)
                    report.setdefault("logs_found", []).append(s.ref(t))


# ---- Done tasks end their agents (as Shepherdr) -----------------------------------------------
# A Done task's worker and reviewer terminals end (their shells too) once the final news went
# and its agent is quiet; their sessions stay recorded on the task, so `resume` brings one back
# (which makes it running again). Ready tasks keep theirs. Only terminals labelled with that
# task's shepherdr.task key are touched. "ended_at" says a pass found nothing left of it.

DONE_GRACE_MS = 60000          # the done news and the agent's last words go first
DONE_WORKING_MS = 15 * 60000   # an agent still working this long after Done ends anyway
GUARD_MEMORY = 85              # memory in use (%) past which the guard acts (memory_guard())
GUARD_FILE = os.path.join(STORE, ".memory-guard.json")
GUARD_ALERT_EVERY_MS = 30 * 60000
GUARD_BACK_UNDER = 75          # memory (%) the guard's alert time is forgotten under: dips around GUARD_MEMORY keep it (#1047)


def at_rest_reviewer(t, k):
    """dmalis/shepherdr#544: a reviewer Herdr started (k: its hc get) says it is at rest (idle or done), or ended in an
    error its refusal is recorded for (review round 3: the watchdog leaves it running, so nothing else would end it)."""
    return rests_clean(k) or (status_word(k) == "error" and any(
        r.get("refused") and r.get("address") == k.get("address") for r in t.get("review_launches") or []))


def end_done(s, t, report, pressed=False):
    """Ends what is left of one Done task's agents now, or what may end: a shell at once, an agent
    once it's idle (or working past DONE_WORKING_MS); under memory pressure (pressed) every idle
    one at once. Returns the addresses it ended."""
    done_at = t.get("done_at") or 0
    if not pressed and now() - done_at < DONE_GRACE_MS:
        return []
    me = os.environ.get("HC_TERMINAL_ID")
    # dmalis/shepherdr#544: a reviewer Herdr started outlives its worker (a restart keeps its round): once its worker
    # ended, it ends with the task only once it says it is at rest (idle or done) or its agent has exited: never
    # mid-turn nor on a start screen with no status yet (the reviewer watchdog ends a frozen one), and the task's temp
    # folder, which it reads, stays until it has
    from .agents import orphans
    kept = orphans(s.key(t)) if t.get("review_launches") else []
    left = {k.get("address") for k in kept}
    live = [detail(k) for k in live_agents(s.key(t)) + kept]
    live = [k for k in live if k.get("address") != me and (k.get("labels") or {}).get("shepherdr.role") != "coordinator"]
    if not live:
        t["ended_at"] = now()
        s.dirty = True
        task_tmp.remove(s, t)  # nothing of it runs now: its temp folder goes (dmalis/shepherdr#216)
        return []
    refresh_sessions(s, t, live)
    ended = []
    for k in live:
        if k.get("address") in left and agent_running(k) and not at_rest_reviewer(t, k):
            continue   # review round 2: only on its word that it is at rest (no status yet: a start screen, the person's)
        if agent_running(k) and status_word(k) == "working" and now() - done_at < DONE_WORKING_MS:
            continue
        if quiet_hc("kill", k).returncode == 0:
            stop_note("end-done", task=s.ref(t), terminal=k["address"], status=status_word(k), pressed=pressed)
            ended.append(k)
    if ended:
        report.setdefault("ended", []).append({"task": s.ref(t), "terminals": [k["address"] for k in ended]})
    return ended


def end_done_pass(report, folder=None, pressed=False):
    """Every Done task here with agents left ends them (end_done()), and once none is left its
    worktree goes (tidy_done(), SHEP-161). Cheap when nothing's left: a task is looked at once after
    each time it became Done, and again only while its worktree is still on disk."""
    ending = lambda t: t.get("state") == "done" and (t.get("ended_at") or 0) <= (t.get("done_at") or 1)
    ended = []
    for p in store_files(folder):
        d = read_list(p)
        tasks = (d or {}).get("tasks") or []
        if not d or not os.path.isdir(d.get("folder") or "") or not any(ending(t) or tidy_due(t) for t in tasks):
            continue
        with Store(locate(d["folder"])) as s:
            for t in s.data["tasks"]:
                if ending(t):
                    ended += end_done(s, t, report, pressed)
                if not ending(t) and tidy_due(t):
                    with guarded(report, "tidy_error", s.ref(t)):
                        tidy_done(s, t, report)
    if ended:
        # Ended terminals leave hc's list too (a moment after: hc rm takes finished ones only).
        time.sleep(1)
        for k in ended:
            quiet_hc("rm", k)
    return [k["address"] for k in ended]


def quiet_hc(verb, k):
    """hc kill / rm of a Done task's terminal, asked as its parent: a parent that ends its own
    child has seen the news, so no "exited" note is typed into the Assistant (hc's caller)."""
    guard(["hc"])
    env = dict(os.environ)
    env.pop("HC_TERMINAL_ID", None)
    if k.get("parent"):
        env["HC_TERMINAL_ID"] = k["parent"]
    return subprocess.run(["hc", verb, k["address"]], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


_guard_label_checked = False
MEMORY_NEED = "memory"   # the memory guard's row's key (need_rows): one per machine


def clear_memory_alert():
    """The memory guard's alert label off the scheduler's terminal, if that is what it holds (an agent's own alert
    there is left alone)."""
    k = hc_json("get", SCHEDULER)
    try:
        a = json.loads(((k or {}).get("labels") or {}).get("shepherdr.alert") or "null")
    except ValueError:
        return
    if isinstance(a, dict) and a.get("about") and str(a.get("title", "")).startswith("Memory at "):
        run(["hc", "label", SCHEDULER, "shepherdr.alert="])
    from . import need_rows   # layer 7: its row, raised while the switch was on
    need_rows.clear_if_kept(MEMORY_NEED, "moved-on", "Memory is back under the limit.")


def memory_guard(report):
    """Past GUARD_MEMORY% memory in use, before oomd ends everything: idle agents of Done tasks
    end first (whatever their grace), then the person is told (an alert from the scheduler's
    terminal, once per 30 min while it stays high). HERD-40's hold keeps new tasks waiting."""
    from .machine import sample
    h = sample()
    try:
        with open(GUARD_FILE) as f:
            g = json.load(f)
    except (OSError, ValueError):
        g = {}
    if h["memory"] <= GUARD_MEMORY:
        # #1047: removed at every dip to 85%, memory hovering at 85-86% alerted each tick (every 15 s); the alert
        # time stays until memory is well under, so one toast per GUARD_ALERT_EVERY_MS while it stays near the limit
        if h["memory"] <= GUARD_BACK_UNDER:
            if g:
                try:
                    os.remove(GUARD_FILE)
                except OSError:
                    pass
            # SHEP-246: its alert is a state that is over now: the label goes too (it stayed for days, and a phone's
            # glance listed it as current); once per scheduler start too, for one left by a version before this
            global _guard_label_checked
            if g or not _guard_label_checked:
                _guard_label_checked = True
                clear_memory_alert()
        return
    ended = end_done_pass(report, pressed=True)
    if ended:
        h = sample()
    report["memory_guard"] = {"memory": h["memory"], "ended": ended}
    if ended:
        stop_note("memory-guard", memory=h["memory"], terminals=ended)
    if h["memory"] <= GUARD_MEMORY or now() - (g.get("alerted") or 0) < GUARD_ALERT_EVERY_MS:
        return
    from . import need_rows
    rows = need_rows.on()
    k = None if rows else hc_json("get", SCHEDULER)
    if not rows and (not k or k.get("state") != "live"):
        return
    agents = sum(1 for x in (hc_json("ls") or {}).get("terminals", []) if "/" not in x.get("address", "/")
                 and x.get("agent") and x.get("agent") not in SHELLS)
    alert = {"id": secrets.token_hex(4), "at": now(), "title": f"Memory at {h['memory']}%",
             "body": (f"Ended {len(ended)} finished agent{'s' if len(ended) != 1 else ''}. " if ended else "")
             + f"{agents} agents still run here. New tasks wait. Close apps or finish tasks before the system ends them all.",
             "about": True, "task": machine_name() or "This computer"}
    if rows:
        # layer 7: one row the guard keeps by its key (raised again, its words and count move on), never a label the
        # scheduler's other writers share
        need_rows.raise_need({"source": "machine", "id": MEMORY_NEED, "why": alert["title"], "body": alert["body"],
                              "about": True, "memory": True, "task": alert["task"]})
        g["alerted"] = now()
        report["memory_guard"]["alert"] = alert["title"]
    elif run(["hc", "label", SCHEDULER, "shepherdr.alert=" + json.dumps(alert, ensure_ascii=False, separators=(",", ":"))]).returncode == 0:
        need_rows.clear_if_kept(MEMORY_NEED, "moved-on", "Kept as a label again.")   # the switch off again: the label's words show
        g["alerted"] = now()
        report["memory_guard"]["alert"] = alert["title"]
    durable.write_json(GUARD_FILE, g)


# ---- stopped, never restarted (3.2, step 38) ----------------------------------------------------
# An agent that crashes, is cut off by its provider or hits its plan's limit is never started again by
# Shepherdr on its own, and a cut turn is never told to carry on. Its task is Stopped instead: the facts
# stopped_by ("error" | "limit"; "you" is the person's own Stop, shepherdr-task stop) and stopped_why (one
# plain line) are kept on the task, where every list of tasks shows them, and it counts as Needs you.
# A message to its agent, `resume` or `switch` clears them.
YOU_GRACE_MS = 15000  # after the person's Stop, its agent may read working a moment longer


def exited_early(s, t, mine):
    """dmalis/shepherdr#560: "Agent exited before it started: <what it said>" when its agent exited before it began (a
    startup error: no status, no turn, no session log), its terminal back at its shell; else None. Only reads."""
    from .agents import EXITED, exit_line, fit, HELPER_ROLES
    if str(t.get("stopped_why") or "").startswith(EXITED):
        return t["stopped_why"]  # read once: what the person types in that shell afterwards isn't what it said
    workers = [k for k in mine if k.get("state") in (None, "live") and (k.get("labels") or {}).get("shepherdr.role") not in HELPER_ROLES]
    if not workers or any(k.get("turn") or status_word(k) for k in workers):
        return None
    k = workers[-1]
    if agent_log(t, k["address"]):
        return None  # it began a session: a crash later on, or a reboot's fresh shell
    line = exit_line(run(["hc", "read", k["address"]]).stdout or "")
    return fit(f"{EXITED}: {line}" if line else EXITED, 200)


def stopped_now(s, t, mine):
    """(by, why) for a Working task whose agent can't go on by itself, or None: no agent of its own runs
    (crashed, its terminal gone or left a plain shell), it reports an error, or its log ends on a turn its
    provider cut off (out of allowance: its plan's limit)."""
    running = [k for k in mine if agent_running(k)]
    if not running:
        # dmalis/shepherdr#754: one whose log ends on its provider's cut was stopped by it, terminal or not, and in
        # its first moments too (its start's grace only waits out a terminal that isn't up yet)
        cut = gone_cut(s, t)
        return cut or (None if starting(t) else ("error", exited_early(s, t, mine) or GONE))
    workers = [k for k in running if (k.get("labels") or {}).get("shepherdr.role") != "reviewer"]
    if not workers or any(status_word(k) == "working" for k in workers):
        return None
    for k in workers:
        if held_ask(k["address"]):
            continue
        menu = limit_menu(t, k)   # dmalis/shepherdr#1148: Claude Code's usage-limit menu is the same stop as its error line
        if menu:
            return menu
        if not agent_log(t, k["address"]):
            refresh_sessions(s, t, [k])
        log = agent_log(t, k["address"])
        cut = provider_cut(log) if log else None
        if not cut:
            if status_word(k) == "error":
                return "error", error_words([k])
            continue
        if status_word(k) == "blocked" and provider_error(cut["text"], cut["code"], cut["status"])["passing"]:
            continue  # it asks the person something: theirs to answer
        return cut_stop(cut)
    return None


def limit_menu(t, k):
    """(by, why) of a plan limit when worker k, blocked, shows Claude Code's usage-limit menu on its screen (the one
    recognition: provider_stop.menu_stop), else None. Only read (agent_menu.menu_of): no key is pressed, nothing typed. A
    screen that can't be read keeps a limit stop the task already has while its agent still waits there."""
    st = k.get("status")
    # Claude Code reports its own dialogs (this menu among them) as blocked, "dialog open" (harness.py): those are read, so a
    # task's agent that asks a real question costs no screen read each pass. A menu its harness reports as resting (an idle
    # terminal) is looked for too, but at most every LOOK_MS per terminal, across ticks (provider_stop.looked)
    state = agent_state(k).state
    if state is ASKING:
        if isinstance(st, dict) and st.get("msg") not in (None, "dialog open"):
            return None
    elif state is not RESTING or not provider_stop.looked("look:" + str(k.get("address")), provider_stop.LOOK_MS):
        return None
    from .agent_menu import menu_of
    from .news import screen_raw, screen_text
    try:
        text = screen_text(screen_raw(k["address"]))
    except Exception:  # noqa: BLE001: a screen that can't be read is no menu
        text = ""
    if not text:
        return (t["stopped_by"], t.get("stopped_why")) if t.get("stopped_by") == "limit" else None
    return provider_stop.menu_stop(menu_of(text))


def cut_stop(cut):
    """(by, why) for a provider's cut of a turn: a plan's limit is "limit", anything else "error"."""
    f = provider_error(cut["text"], cut["code"], cut["status"])
    words = " ".join(str(cut.get("text") or "").split())
    why = f["reason"] + (f": {words[:160]}" if words and words.lower() != f["reason"].lower() else "")
    return ("limit" if f["reason"].startswith("Out of allowance") else "error"), why


def gone_cut(s, t):
    """dmalis/shepherdr#754: (by, why) when its last worker's log ends on a provider's stop (a plan's limit, a rate limit,
    a sign-out, a refusal), else None. For a task whose agent is gone before its stop was seen: a log not recorded yet
    is found by the agent's session, as refresh_sessions records it. While it starts, only its newest agent's own log
    counts (an earlier one's cut is the stop it was started again after)."""
    return last_cut(s, t)[0]


def last_cut(s, t):
    """gone_cut's (by, why), and the id of the log's line it is read from ((None, None) without a provider's stop)."""
    cut = restricted_cut(s, t)
    return (cut_stop(cut), cut.get("id")) if cut else (None, None)


def restricted_cut(s, t):
    """The provider's stop t's newest agent's log ends on (provider_cut's {id, text, at...}), or None."""
    last = (t.get("agents") or [None])[-1] or {}
    log = last.get("log")
    if not log and last.get("session"):
        log = log_by_session("codex" if last.get("agent") == "codex" else "claude", last["session"])
        if log:
            last["log"] = log
            s.dirty = True
    if not log and not starting(t):
        log = agent_log(t)
    cut = provider_cut(log) if log else None
    stop = cut_stop(cut) if cut else None
    return cut if stop and provider_stop.restricted(*stop) else None


def noted_cut(s, t, stop):
    """A schedule run's provider stop just put on t: the log line it is read from noted (renewed_stop)."""
    if t.get("automation") and provider_stop.restricted(*stop):
        cid = last_cut(s, t)[1]
        if cid:
            t["stopped_cut"] = cid


def renewed_stop(s, t):
    """dmalis/shepherdr#754: run t already stopped by its provider, and its log now ends on a later provider line than
    the one noted (`stopped_cut`; the same words too): a new stop on its schedule, so a Run now pressed on the earlier
    one waits again. With no line noted yet (an older list's stop), the line counts as a stop that is still open,
    never as a baseline: while its schedule's stop is open it is only noted (that stop holds), and once the person
    lifted it (or no Resume of it is known), a line from after their Resume (or of unknown time) is a new stop."""
    cut = restricted_cut(s, t)
    cid = cut.get("id") if cut else None
    if not cid or t.get("stopped_cut") == cid:
        return
    stop = cut_stop(cut)
    seen, t["stopped_cut"] = t.get("stopped_cut"), cid
    s.dirty = True
    if not seen:
        a = next((x for x in s.data.get("automations") or [] if t.get("automation") and x.get("id") == t["automation"]), None)
        if a and provider_stop.of(a):
            # a line read for the first time while the stop is open: no list noted which line the stop was, so it can't
            # be told apart from a newer one: it renews the stop's id (fail closed). A Run now or Resume pressed on the
            # earlier id is refused and says so (fire, space_resume.resume); the person's next press is on this one
            provider_stop.adopt(a)
            pause_restricted_schedule(s, t, *stop)
            return
        lifted = (a or {}).get("stop_lifted")
        seen = a and not provider_stop.of(a) and (not lifted or cut.get("at") is None or cut["at"] > lifted)
    if seen:
        t["stopped_by"], t["stopped_why"] = stop
        t["stopped_at"] = now()
        pause_restricted_schedule(s, t, *stop)


def stopped_pass(report):
    """Keeps stopped_by and stopped_why on every Working task here (see above), and takes them off once its
    agent is at work again. Reviewers are left alone. Also logs the moment a task's agents are all gone."""
    report.setdefault("stopped", [])
    for path in store_files():
        d = read_list(path)
        if not d or not os.path.isdir(d.get("folder") or ""):
            continue
        if not any(t.get("state") == "running" or t.get("stopped_by") or t.get("retry") for t in d.get("tasks") or []):
            continue
        # layer 5: each Working task's terminals read from herdr-core first (hc ls, seconds each on a busy core), with
        # the list let go: read in its lock, this pass held a big list for a minute (the holder found live, 2026-12-03)
        slug = os.path.basename(path)[:-5]
        seen = {f"{slug}#{t['id']}": [detail(k) for k in live_agents(f"{slug}#{t['id']}")]
                for t in d.get("tasks") or [] if t.get("state") == "running"}
        with Store(locate(d["folder"])) as s:
            for t in s.data["tasks"]:
                if t.pop("retry", None) is not None:  # an older version's provider retry: no longer made
                    s.dirty = True
                if t["state"] != "running":
                    if clear_stopped(t):
                        s.dirty = True
                    continue
                mine = seen.get(s.key(t))
                if mine is None:   # Working since the read above: read now
                    mine = [detail(k) for k in live_agents(s.key(t))]
                running = [k for k in mine if agent_running(k)]
                # SHEP-189: a running task whose agents were all running and now are not has gone
                # "stopped". Logged once at the moment it happens: which terminals, what Herdr saw.
                up = any((k.get("labels") or {}).get("shepherdr.role") != "reviewer" for k in running)
                if t.get("alive") and not up:
                    from .machine import sample
                    h = sample()
                    stop_note("gone", task=s.ref(t), memory=h["memory"], load=h["load"], terminals=[
                        {"address": k["address"], "state": k.get("state"), "status": status_word(k),
                         "foreground": (k.get("foreground") or {}).get("name"), "role": (k.get("labels") or {}).get("shepherdr.role")}
                        for k in mine if (k.get("labels") or {}).get("shepherdr.role") != "reviewer"])
                if bool(t.get("alive")) != up:
                    t["alive"] = up
                    s.dirty = True
                if t.get("stopped_by") == "you":
                    # theirs until its agent takes a new turn (their next message carries on)
                    if now() - (t.get("stopped_at") or 0) > YOU_GRACE_MS and carried_on(t, running):
                        clear_stopped(t)
                        s.dirty = True
                else:
                    want = stopped_now(s, t, mine)
                    have = (t.get("stopped_by"), t.get("stopped_why")) if t.get("stopped_by") else None
                    if want and have and provider_stop.restricted(*have) and not provider_stop.restricted(*want):
                        want = have  # dmalis/shepherdr#754: its provider's stop stays; a later "gone" doesn't hide it
                    if want != have:
                        if want:
                            t["stopped_by"], t["stopped_why"] = want
                            t.setdefault("stopped_at", now())
                            noted_cut(s, t, want)
                            pause_restricted_schedule(s, t, *want)
                            report["stopped"].append({"task": s.ref(t), "by": want[0], "why": want[1]})
                        else:
                            clear_stopped(t)
                        s.dirty = True
                    else:
                        owed_stop(s, t)
                        if t.get("automation") and have and provider_stop.restricted(*have):
                            renewed_stop(s, t)  # dmalis/shepherdr#754: a later line, its words the same
                # its reviewer too (feedback 8f54e1fcf7): one on its start screen pauses the clock; looked up only when a
                # clock is kept
                if t.get("progress") and s.write:
                    progress_clock(s, t, task_status(t, running, running_helpers(s.key(t)))[0])


def owed_stop(s, t):
    """dmalis/shepherdr#754: a run's provider stop kept on its task but not on its schedule (an older version's, made
    under a hand pause) goes on the schedule, at its own time; one the person lifted since with Resume doesn't."""
    a = next((x for x in s.data.get("automations") or [] if t.get("automation") and x.get("id") == t["automation"]), None)
    if a and provider_stop.owed(a, t):
        provider_stop.record(s, t, t["stopped_by"], t.get("stopped_why"), t.get("stopped_at") or now())


def stop_at_start(s, a):
    """dmalis/shepherdr#754: read at each automatic start's own decision (a reason that fires, a check's answer, a
    queued run), not only at the round's first scan: a run of schedule `a` its provider stopped since then (a slow
    round, a check that answered later) holds it now. True while a stop holds. Its runs' logs only, no terminal asked:
    the stop is the line its provider left there. The task is marked as stopped_pass marks it, so a Resume before the
    next round's pass stays the person's. Read every time, a stop already open or not: a newer one renews the stop's
    id, which a Run now pressed on the older one no longer matches."""
    for t in s.data.get("tasks") or []:
        if t.get("automation") != a.get("id") or t.get("state") != "running" or t.get("stopped_by") == "you":
            continue
        if provider_stop.restricted(t.get("stopped_by"), t.get("stopped_why")):
            owed_stop(s, t)  # already the task's: on the schedule unless the person lifted it
            renewed_stop(s, t)  # and a later line in its log, the same words too, is a new stop
            continue
        cut, cid = last_cut(s, t)
        if cut:
            t["stopped_by"], t["stopped_why"] = cut
            t["stopped_at"] = now()
            t["stopped_cut"] = cid
            pause_restricted_schedule(s, t, *cut)
            s.dirty = True
    return bool(provider_stop.of(a))


def launch_held(s, a, pressed=None):
    """dmalis/shepherdr#754: the launch check, right before any automatic start of schedule `a` (a fire, a batch's next
    fire, a queued run's start): its runs' logs read again now, then whether a provider's stop holds it. pressed: the
    stop id a Run now was pressed on, which lets only that start through, and only while that stop is the newest."""
    stop_at_start(s, a)
    return provider_stop.held(a, pressed)


def stop_holds(s, a, t):
    """Whether queued run t of schedule `a` waits for the person's Resume, its provider's stops read now."""
    return bool(a) and launch_held(s, a, provider_stop.pressed_on(s, a, t))


def pause_restricted_schedule(s, task, by, reason):
    """Avoid starting a fresh scheduled run in response to a provider limit or denial. dmalis/shepherdr#754: kept on
    the schedule whatever its pause, until the person's Resume (provider_stop)."""
    provider_stop.record(s, task, by, reason, now())


def folders_pass(report, folder):
    """Each folder with something waiting on it takes its turn (tick_store)."""
    for p in store_files(folder):
        d = read_list(p)
        tasks = (d or {}).get("tasks") or []
        if not d or not os.path.isdir(d.get("folder") or "") or not (d.get("main_watch") or d.get("systemic") or any(
                t.get("state") in ("queued", "scheduled", "ready") or (t.get("worktree") and t.get("state") == "running")
                # dmalis/shepherdr#48: a merged task whose branch is kept: its commits after the merge are watched
                or (t.get("worktree") and t.get("state") == "done" and t.get("merged"))
                or merged_sweep.asks(t) for t in tasks)):   # dmalis/shepherdr#1120: a not-done task's pull request
            continue
        with Store(locate(d["folder"])) as s:
            tick_store(s, report)


def ended_pass(report, folder=None):
    end_done_pass(report, folder)
    memory_guard(report)


# The tick, as a list of passes in the order they run: (the report's key for the pass's error, the pass as (report, folder)).
# A pass that raises is said under its key and the rest run; the key None is the folders' turn, whose errors are the tick's own.
PASSES = (
    ("record_error", lambda report, folder: record_pass(report)),  # each running agent's session noted on its terminal; nothing started
    ("stopped_error", lambda report, folder: stopped_pass(report)),
    ("recover_error", later("start_gate", "recover_pass")),   # dmalis/shepherdr#1118: an infrastructure stop, recovered
    ("carry_on_error", later("start_gate", "carry_on_pass")),   # dmalis/shepherdr#1148: a plan limit's stop, carried on
    ("reviewers_error", later("reviewers", "reviewer_pass")),   # #1439, #1450: a reviewer that never started or froze: its worker hears it
    ("archive_error", lambda report, folder: archive_pass(report, folder)),
    (None, folders_pass),
    ("daily_note_error", later("daily_note", "daily_pass", True)),   # dmalis/shepherdr#730: each repo's note of what landed, once
    ("switch_offer_error", later("switch_offer", "offer_pass")),     # dmalis/shepherdr#730: each repo's Assistant offers its switches
    ("news_error", lambda report, folder: news_pass(report, folder)),
    ("reconcile_error", later("reconcile", "sweep_pass")),   # layer 10d: the stored questions' safety sweep (settlement)
    ("receipts_error", later("receipts", "receipt_pass")),   # what was typed into an agent: Delivered once its log shows it took it
    ("replies_error", later("machines", "replies_pass")),
    ("ended_error", lambda report, folder: ended_pass(report, folder)),
    ("logs_error", lambda report, folder: lost_logs_pass(report, folder)),
    ("browser_error", lambda report, folder: browser_pass(report)),
    ("leftovers_error", later("leftovers", "leftover_pass")),        # SHEP-565: what finished tasks left running stops
    ("kept_error", later("kept_writes", "sweep_pass", True)),        # layer 5: an ask, answer or alert kept on a busy list
)


def cmd_tick(args):
    """Starts queued tasks that can go now and finds merged ones. Cheap when nothing waits; one
    at a time (a second tick while one runs does nothing)."""
    os.makedirs(STORE, exist_ok=True)
    lock = durable.Lock(os.path.join(STORE, ".tick.lock"), wait=0)  # held to the end of the tick
    if not lock.held:
        say(args, {"busy": True}, "Another tick is running.")
        return
    report = {"started": [], "done": [], "attention": [], "fired": []}
    if getattr(args, "machine", None) or getattr(args, "hold", None):
        try:
            set_hold(args.machine, json.loads(args.hold) if args.hold else None)
        except ValueError:
            pass
    from . import recovery
    hold = recovery.held()
    for key, run_pass in PASSES:
        if hold and key != "record_error":   # the recovery hold: only the Assistants' own pass (they revive)
            continue
        if key is None:
            run_pass(report, args.folder)   # each folder's turn: an error in it is the tick's own
            continue
        with guarded(report, key, None):
            run_pass(report, args.folder)
    say(args, report, "; ".join(f"{k}: {v}" for k, v in report.items() if v) or "Nothing to do.")
