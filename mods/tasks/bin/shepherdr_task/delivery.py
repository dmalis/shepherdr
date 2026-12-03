"""Delivery: what is said to a task's agent (reply, fix, stop), and the one way a message reaches it (tell)."""

import contextlib
import json
import shlex
import subprocess
import sys

from . import after_merge, durable, triage_fix
from .agent_state import back_to_work, held_at_start, workers
from .agents import BY_YOU, clear_stopped, detail, live_agents, NOT_TRUSTED, ready_turns, STATUSES
from .archive import unarchive
from .base import Fail, now, run
from .github import collision, collision_words
from .launch import default_space
from .output import say, view
from .settings import bare
from .store import open_store
from .task_records import NOT_STARTED


def tell(s, t, msg, args, person=False):
    """Sends the task's worker a message, or starts one with it when none is left. person: the person's own words
    (shepherdr-task reply), in at once even while it works (news.person_send). Returns (terminal, started)."""
    from .start_gate import just_started, start_again  # a later module's: imported when called
    unarchive(s, t)
    live = workers(s, t)
    held = live and held_at_start(t, live[-1])
    if held:
        raise Fail(f"{s.name(t)} hasn't started: its terminal waits on {held!r}. Answer that in its terminal; this "
                   "message wasn't sent, so it can't answer that prompt by mistake. Send it again once its agent is up.")
    fresh = None if live else just_started(t)
    if fresh:
        # #1053: its agent is still starting (its brief on the way): never a second one beside it.
        raise Fail(f"{s.name(t)} started its agent moments ago ({fresh['address']}); send this again once it is up.")
    if live:
        # While the person writes to it, the message waits for them (news.py's held_pass).
        from .news import NO_AGENT, person_send, send_or_hold
        r = (person_send if person else send_or_hold)(live[-1]["address"], msg)
        if not r:
            raise Fail(f"hc send to {live[-1]['address']} failed")
        if r != NO_AGENT:
            if clear_stopped(t):  # a message to it carries on
                s.dirty = True
            return live[-1]["address"], False
        # SHEP-324: its agent exited just now (a plain shell in front): never typed there; it starts again with it
    space = bare(args.space) if getattr(args, "space", None) else (t.get("space") or default_space())
    from .launch_gate import by_person  # dmalis/shepherdr#754: only the person's own words lift a provider's stop
    a, _ = start_again(s, t, space, getattr(args, "agent", None), getattr(args, "argv", None), message=msg,
                       by=by_person("write", args) if person else None)
    return a["address"], True


STOP_WAIT_S = 20  # one agent's hc interrupt at most (hc itself watches 10 s for its effect), all held delivery waiting


def cmd_stop(args):
    """The person's Stop (3.2, step 39): a pause, like pressing Esc. Its agent drops what it was doing (hc interrupt)
    and waits; the task and its agent stay as they are, the task says it was stopped by the person (stopped_by:
    "you") under Needs you, and the next message to it carries on from there."""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}); there is nothing to stop.")
        if getattr(args, "untrusted", False):
            # #1441: No on its CLI's folder-trust screen, which exits its agent: nothing to interrupt
            if t["state"] == "running":
                t["stopped_by"], t["stopped_why"], t["stopped_at"], t["stopped_turns"] = "you", NOT_TRUSTED, now(), {}
                t.pop("trust_ask", None)
                t.pop("retry", None)
                s.dirty = True
            v = view(s, t, [detail(k) for k in live_agents(s.key(t))])
            say(args, v, f"{s.name(t)} stopped: {NOT_TRUSTED} The next message to it starts it again.")
            return
        live = workers(s, t)
        # layer 8 (#832): Stop on a Ready task withdraws a merge on its way, here and in GitHub's queue
        from .landing import withdraw
        from .store import TaskState
        withdrawn = withdraw(t) if t["state"] == TaskState.READY else None
        if withdrawn:
            s.dirty = True
        if not live and withdrawn:
            return _merge_stopped(args, s, t, withdrawn)
        if not live:
            raise Fail(f"{s.name(t)} has no agent at work; there is nothing to stop. `shepherdr-task resume {s.ref(t)}` starts it again.")
        out = []
        # dmalis/shepherdr#591: the held list's lock from before the interrupt until the Stop is saved: a held pass
        # already sending finishes first (the interrupt stops what it started), one that comes meanwhile waits and then
        # reads the saved Stop (asks.held_back, answer_first.waiting), so no held message starts a turn in between. Every
        # held_messages() holder takes the task list's lock first, if at all, so this order never deadlocks; each
        # interrupt and each hc read is bounded (STOP_WAIT_S) as the rest of held delivery waits on it.
        from .base import hc_bounded
        from .news import held_messages
        with held_messages(), hc_bounded(STOP_WAIT_S):
            for k in live:
                try:
                    r = run(["hc", "interrupt", k["address"], "--json"], timeout=STOP_WAIT_S)
                except subprocess.TimeoutExpired:
                    r = subprocess.CompletedProcess([], 1, "", "hc interrupt didn't answer in time")
                try:
                    got = json.loads(r.stdout) if r.stdout.strip() else {}
                except ValueError:
                    got = {}
                out.append({"address": k["address"], "ok": r.returncode == 0, **({"outcome": got.get("outcome")} if isinstance(got, dict) and got.get("outcome") else {})})
            if not any(x["ok"] for x in out):
                raise Fail(f"Couldn't stop {s.name(t)}'s agent ({live[-1]['address']}): {(r.stderr or r.stdout).strip() or 'hc interrupt failed'}")
            triage_fix.block(s, t, "you stopped it")  # dmalis/shepherdr#235: a stopped Triage fix, even a Ready one, is blocked
            if t["state"] == "running":
                t["stopped_by"], t["stopped_why"], t["stopped_at"] = "you", BY_YOU, now()
                # its agents' turns now: a later one is the person's next message, and it carries on (agents.carried_on).
                # dmalis/shepherdr#591: only what this read says; an agent it couldn't read in time is left unknown, which
                # carries on only once it is at work again (never a turn read before the interrupt: that one may be the
                # very turn the interrupt stopped). So does one whose record gives no turn (hc get ran out of time and
                # detail() kept hc ls's record): a missing turn is never taken as 0.
                t["stopped_turns"] = {k["address"]: k["turn"] for k in map(detail, live_agents(s.key(t)))
                                      if k.get("address") and type(k.get("turn")) is int}
                t.pop("retry", None)
            from .reviewers import stop_hold
            stop_hold(t)   # dmalis/shepherdr#741: Ready or Working, no reviewer's wake until they carry it on
            s.dirty = True
            s.save()  # on disk before the lock goes (Store's own save on the way out comes after it)
        v = view(s, t, [detail(k) for k in live_agents(s.key(t))])
    say(args, {**v, "stopped": out, **({"withdrawn": t.get("merge_withdrawn")} if withdrawn else {})},
        f"{s.name(t)} stopped: its agent waits. The next message to it carries on." + (f" {withdrawn}" if withdrawn else ""))


def _merge_stopped(args, s, t, withdrawn):
    """Layer 8 (#832): Stop on a Ready task with no agent at work, whose merge withdraw() just withdrew."""
    triage_fix.block(s, t, "you stopped it")
    from .reviewers import stop_hold
    stop_hold(t)
    s.dirty = True
    s.save()
    v = view(s, t, [])
    say(args, {**v, "stopped": [], "withdrawn": t.get("merge_withdrawn")}, f"{s.name(t)} stopped. {withdrawn}")


@contextlib.contextmanager
def _says_went(went):
    """12e's final check: a task list's save that failed after its message reached its agent (went) says so, so the page
    marks it Not yet confirmed, never Not delivered with Send again, which would send it twice."""
    try:
        yield
    except durable.SaveError as e:
        e.went = bool(went)
        raise


def cmd_reply(args):
    """The person's message to a task (3.2: its reply box). To its agent when one runs. A stopped task carries on.
    With no agent left (it ended, crashed, or the task is Done) its agent starts again on its own session with the
    message: the same thread, and a Done task is Working again."""
    text = args.text if args.text is not None else sys.stdin.read()
    if not str(text).strip():
        raise Fail("Say what to tell it: shepherdr-task reply <id> \"<the message>\" (or pipe it in).")
    went = []
    with _says_went(went), open_store(args) as s:
        t = s.find(args.id)
        if t["state"] in NOT_STARTED:
            raise Fail(f"{s.name(t)} hasn't started: change what it will do (shepherdr-task edit {s.ref(t)} --prompt \"…\") or start it.")
        was = t["state"]
        # dmalis/shepherdr#48: a merged task stays done; what its agent commits now is offered as a follow-up
        kept = was == "done" and bool(t.get("merged"))
        if kept:
            text = f"{text}\n\n{after_merge.reply_note(s, t)}"
            t["ended_at"] = now()  # woken by the person: never ended again as a fresh Done (tick.end_done_pass)
            s.dirty = True
        elif was == "done":
            # as reopen: Working again (not merged: closed without it, or nothing to merge)
            for k in ("reviews", "review", "auto_merge", "merged", "nothing_to_merge", "accepted_at", "merge_asked", "merge_by", "landing_accepted", "landing_shown", "landing_local", "merge_queued", "closed_unmerged", "kept_why",
                      "quiet", "told", "told_sent", "waits_why", "closed_alone", "left_files", "attention"):
                t.pop(k, None)
            t["state"], t["reopened_at"] = "running", now()
            s.dirty = True
        sent, started = tell(s, t, str(text), args, person=True)
        went.append(sent)
        from .whole_words import keep   # dmalis/shepherdr#598: the task keeps the person's words whole
        if keep(t, "reply", text, "person"):
            s.dirty = True
        from .reviewers import carried_on
        if clear_stopped(t) | carried_on(t):   # dmalis/shepherdr#741: their word lifts a Stop's hold on a review wake
            s.dirty = True
        v = view(s, t)
    say(args, {**v, "terminal": sent, "new_agent": started, "reopened": was == "done" and not kept},
        f"{s.name(t)}: sent to {sent}" + (" (its agent started again)" if started else "")
        + (". It stays done (its change merged): what its agent commits now is offered as a follow-up." if kept else
           ". It is working again." if was == "done" else "."))


def withdraw_fix(s, t):
    """#1086: a fix asked for that no longer applies (done elsewhere, its agent told to stand down): its
    request goes, the problem it was for isn't raised again at the same commit (tick: fix_withdrawn), and
    a Ready task the fix took back to work is Ready again. Returns the problem it was for, or None."""
    problem = t.get("attention")
    if not (problem or t.get("fix_requested") or (t.get("back") and not t["back"].get("auto"))):
        return None
    if problem:
        t["fix_withdrawn"] = {"attention": problem, **({"head": t["attention_head"]} if t.get("attention_head") else {})}
    for k in ("attention", "attention_at", "attention_head", "handed_at", "fix_requested"):
        t.pop(k, None)
    (t.get("pr") or {}).pop("news", None)
    b = t.get("back")
    if t["state"] == "running" and b and not b.get("auto"):
        t["state"], t["ready_turns"] = "ready", ready_turns([detail(k) for k in live_agents(s.key(t))])
        from .wait_record import leave_working
        leave_working(t, now())  # feedback 5e26511521: a hidden ask ends with Ready, never back after it
        t.pop("back")
        if (t.get("progress") or {}).get("by") == "shepherdr":
            t.pop("progress")
    s.dirty = True
    return problem or "its fix"


def cmd_fix(args):
    if getattr(args, "withdraw", False):
        with open_store(args) as s:
            t = s.find(args.id)
            was = withdraw_fix(s, t)
            v = view(s, t)
        say(args, {**v, "withdrawn": was}, f"{s.name(t)}: " + (f"fix request withdrawn ({was})" if was else "no fix request to withdraw"))
        return
    with open_store(args) as s:
        t = s.find(args.id)
        if t.get("mode") != "worktree" or not t.get("worktree"):
            raise Fail(f"{s.name(t)} works in the folder itself; tell its agent what to fix.")
        problem = args.reason or t.get("attention") or "The pull request can't merge yet."
        main, wt, br, base = s.loc["folder"], t["worktree"], t["branch"], t.get("base") or "main"
        c = collision(s, t, fetch=True)
        msg = (f"Task {s.name(t)} can't merge yet: {problem}\n" + (f"{collision_words(c, s, t)}\n" if c else "") +
               f"Fix it in {wt}: for conflicts, rebase {br} onto {c['ref'] if c else base}; for failing checks, find out why and fix them. "
               f"Run the checks, commit, then run `shepherdr-task ready {t['id']} --folder {shlex.quote(main)}` to push the fix.")
        # Handed the problem: someone is on it while its agent starts (on_it()).
        t["fix_requested"] = t["handed_at"] = now()
        s.dirty = True
        sent, started = tell(s, t, msg, args)
        back_to_work(s, t, f"asked to fix: {problem}", f"Fixing: {problem}")
        v = view(s, t)
    say(args, {**v, "terminal": sent, "new_agent": started},
        f"{s.name(t)}: asked {sent} to fix it" + (" (a new agent)" if started else ""))
