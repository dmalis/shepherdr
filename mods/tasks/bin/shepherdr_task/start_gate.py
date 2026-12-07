"""The Start gate: add, edit, start, resume and switch, and the one way an agent is begun again (start_again)."""

import copy
import os
import re

from . import brief_rounds, launch_claim, sandbox, triage_fix, urgent
from .agent_state import back_to_work
from .agents import agent_running, clear_stopped, detail, fit, live_agents, STATUSES
from .archive import unarchive
from .base import Fail, git, now, run, stop_note
from .launch import (
    brief, caller_space, default_branch, default_space, DETACHED, folder_for, handoff, launch, name_tabs, parent_for,
    resume_argv, set_branch, setup_for, space_for_folder, tab_title, task_tabs,
)
from .merge_gate import moved_words, set_base, take_pr
from .output import say, view
from .queue_stall import go_past
from .queues import add_after, after_names, after_texts, dropped_after, parse_after, queue_reason, set_after
from .scheduler import ensure_scheduler
from .sessions import refresh_sessions
from .settings import (
    agent_argv, agent_key, AGENTS, argv_compact, argv_for, bare, check_automatic_agent, compact_own, require_task_cli,
    reviewer_pick, SET_BY, set_opts, set_task, task_settings, worker_argv, worktrees_on,
)
from .start_after import first_start, follow_move, moved_to, wake
from .store import bare_by_mistake, locate, open_store, Store
from .task_records import NOT_STARTED
from .when import when_from


def cmd_add(args):
    prompt = args.prompt or ""
    if args.prompt_file:
        with open(args.prompt_file) as f:
            prompt = f.read()
    at = scheduled_at(args)  # refused before anything is added
    if getattr(args, "start", False) and at:
        raise Fail("--start starts it now; --at or --in start it later: give one of them.")
    from . import launch_gate
    with open_store(args) as s:
        from .channel import runs_here  # dmalis/shepherdr#848: a project runs on one channel only
        no = runs_here(s.loc["folder"])
        if no:
            raise Fail(no)
        repo = s.loc["kind"] == "repo"
        wrong = None if repo else bare_by_mistake(s.loc["folder"])
        if wrong:
            raise Fail(wrong)
        if args.worktree and not repo:
            raise Fail("Worktrees need a git repo; this folder isn't one.")
        # The person's setting wins: worktrees off for this repo means in the folder, --worktree or not.
        mode = "here" if args.here or not worktrees_on(s) else "worktree"
        from .brief_check import shared_only
        from .store import quoted
        if (like := shared_only(prompt, s.data["tasks"])):
            raise Fail(f"This brief has no words of its own: all of it is in the brief of {quoted(like)}, which says more. "
                       "It holds only the rules several briefs share, so nothing was added. Add what this task is to do "
                       "and try again.")
        t = s.new(args.title.strip(), prompt, mode)
        if triage_fix.adding():
            # dmalis/shepherdr#235: a fix Triage adds, linked in this same write (before its brief is read for settings)
            t["triage_fix"] = dict(triage_fix.adding())
        launch_gate.added(t, "triage" if t.get("triage_fix") else launch_gate.caller(args))
        space = bare(args.space) if args.space else (space_for_folder(s.loc["folder"], caller_space()) or caller_space())
        if space:
            # the space it is for, from the start (3.2: a task not started yet shows there, and `edit --space` moves it)
            t["space"] = bare(space)
        set_opts(t, args, s, space)
        from . import overrides   # dmalis/shepherdr#617: its Review, Merge... are the person's to set
        asked = overrides.guard_new(s, t, args)
        # dmalis/shepherdr#215, #617: a brief's words set no Review rounds now (its Settings lines win)
        rounds = brief_rounds.apply(t, prompt)
        set_base(s, t, args.base, space, new=True)
        set_branch(s, t, getattr(args, "branch", None))
        take_pr(s, t, getattr(args, "pr", None))
        detached_refusal(s, t)
        heads = brief_words(t, "This brief", (s.ref(t),))  # dmalis/shepherdr#306: its hand-in and shepherdr-task lines work as written
        set_notes(t, args)
        urgent.mark(s, t, getattr(args, "urgent", None))  # dmalis/shepherdr#119
        after = after_texts(args.after)  # #386: a repeated --after keeps every one
        if after:
            set_after(s, t, *parse_after(s, after))
        if at:
            # Started later by the scheduler, with no caller to ask: its space is kept now.
            schedule(s, t, at, {"space": space or default_space()}, args)
        # dmalis/shepherdr#1176: --after alone queues nothing. Adding permits no work (docs/specs/deep-modules.md, "A start
        # intent is recorded when work is authorized"): it stays in To do, also once its --after tasks are done, until
        # a start (or add --start) queues it behind them. Turned down: #54's add --after that queued at once, which
        # started a task the Assistant had only added for later.
        if getattr(args, "start", False) and t["state"] == "todo":
            launch_gate.intend(t, "now", args=args)  # saved before any launch (add_start); To do: the queue leaves it
        v = view(s, t)
        waits = queue_reason(s, t) if t["state"] == "queued" else None
        if t["state"] == "queued":
            v.update(queued=True, **({"reason": waits} if waits else {}))
        warn = shared_branch_warning(s, t)
        if warn:
            v["warning"] = warn
        if heads:
            v["brief_heads_up"] = heads
        # SHEP-335: what it got from its repo's settings (or Everywhere's), so the Assistant knows the repo's, not its own
        got = [x for x in task_settings(s, t) if x["by"] and x["by"] != "task" and x["label"] in ("Review", "Merge", "Proof", "Agent")]
    from .applied_once import done   # layer 9d: its --re record, once the task is saved (before add --start's start)
    done(args, {"key": s.ref(t)})
    if getattr(args, "start", False):
        return add_start(args, s.ref(t))
    if at or t["state"] == "queued":
        ensure_scheduler_quietly()
    if t["state"] == "queued" and not waits:
        wake()  # nothing left to wait for: the scheduler's next round starts it now
    said = "; ".join(f"{x['label']} {x['text'].split(':')[0]} ({SET_BY[x['by']]})" for x in got)
    own = overrides.assistant_words(t, short=True)   # 10b part 2 (#920): what its own Assistant set, plainly
    v["ref"] = s.ref(t)
    say(args, v, f"{s.name(t)} added (its key, for commands only: {s.ref(t)})" + (f": {v['why']}" if at else "")
        # Feedback f073dac835: an Assistant ran only add and said its worker would do it. A plain add starts nothing,
        # with start-intent's switch on or off (off, nothing starts a To do task either): it says so, and how
        + ("" if at or t["state"] != "todo" else f"\nNot started: nothing starts it until a start (shepherdr-task start "
                                                  f"{s.name(t)}, or add --start to add and start in one)"
                                                  + (", also once the tasks it comes after are done. Started, it waits for "
                                                     "them and then begins by itself." if after else "."))
        + (f"\nIt is queued ({waits}) and starts by itself when it can: no start needed." if waits else
           "\nIt is queued and starts by itself in a moment: no start needed." if t["state"] == "queued" else "")
        + (f"\nIts settings: {said}." if said else "")
        + (f"\nSet by the Assistant (listed on its Start card and hand-in): {own}." if own else "")
        + (f"\nIts brief names {rounds} review round{'s' if rounds > 1 else ''}: its Review rounds are {rounds} "
           "(--set review.rounds sets others)." if rounds else "")
        + (f"\n{asked}" if asked else "")
        + (f"\nHeads-up: {v['warning']}" if v.get("warning") else "")
        + (f"\nHeads-up: {heads}" if heads else ""))


def brief_words(t, what, own=()):
    """dmalis/shepherdr#306: refused when its brief hands in another way than the task can; else a heads-up for the
    shepherdr-task lines this one doesn't have ("" when none). Its own prompt, before a schedule run's rules (run_rules)."""
    from .brief_check import RUN_RULES_START, refuse
    brief = (t.get("prompt") or "").split(RUN_RULES_START)[0]
    return refuse(brief, what, schedule=bool(t.get("automation")), worktree=t.get("mode") == "worktree",
                  taken_pr=bool((t.get("pr") or {}).get("taken")), own=own)


def edit_brief_words(args):
    """dmalis/shepherdr#306: brief_words for the task as this edit would leave it, read before the edit moves,
    restacks or saves anything (a refusal changes nothing). None when the edit leaves its brief and hand-in alone."""
    pr = getattr(args, "pr", None)
    if args.prompt is None and not args.prompt_file and not args.here and not args.worktree and pr is None:
        return None
    with open_store(args, write=False) as s:
        t, own = dict(s.find(args.id)), (s.ref(s.find(args.id)),)
    if args.prompt is not None:
        t["prompt"] = args.prompt
    elif args.prompt_file:
        with open(args.prompt_file) as f:
            t["prompt"] = f.read()
    if args.here or args.worktree:
        t["mode"] = "here" if args.here else "worktree"
    if pr is not None:
        t["pr"] = {"taken": True} if str(pr).strip().lstrip("#") else None
    return brief_words(t, "This brief", own)


def detached_refusal(s, t):
    """#1533: a worktree task with no base of its own takes the folder's checked-out branch; on a detached commit
    there is none to merge into (its pull request can't open), so it's refused at add."""
    if t.get("mode") != "worktree" or t.get("base") or t.get("pr") or s.loc["kind"] != "repo":
        return
    if not git(s.loc["folder"], "symbolic-ref", "--quiet", "HEAD")[0]:
        raise Fail(DETACHED.format(folder=s.loc["folder"]))


def shared_branch_warning(s, t):
    """#1443: a task added to work in the folder itself while the folder is on another branch than the repo's main line:
    its reviews and ready check the folder's branch, so work it does on a branch of its own goes unseen. Said at add."""
    if t.get("mode") == "worktree" or s.loc["kind"] != "repo":
        return None
    main = s.loc["folder"]
    ok, here, _ = git(main, "symbolic-ref", "--quiet", "--short", "HEAD")
    line_ = default_branch(main)
    if not line_ or (ok and here == line_):
        return None
    on = here if ok else "a detached commit"
    return (f"{main} is on {on}, not {line_}, and this task works in the folder itself, so its reviews and ready check "
            f"{on}. For a branch of its own, add it with --worktree; if its agent makes its own branch, point the task at it "
            f"once started: shepherdr-task edit {s.ref(t)} --branch <that branch>.")


def add_start(args, ref):
    """add --start (Start, decision 7), after the add's own write saved the task and its intent: start's own start of
    it, in a second write, so no worker runs for a task not saved. A start that fails keeps the task (To do, its
    intent kept) and names its key; a provider's stop holds it queued (Held)."""
    import argparse
    # the add set its agent, picks, branch and pull request on the task already: the start takes them from there
    go = argparse.Namespace(**{**vars(args), **dict.fromkeys(("model", "effort", "speed", "permission", "compact", "argv",
                                                              "agent", "at", "in_", "branch", "pr")), "now": False})
    said = None
    try:
        with open_store(args) as s:
            t = s.find(ref)
            said = f"{s.name(t)} added (its key, for commands only: {ref}). "
            got = start_in(s, t, go, first=True)
    except Fail as e:
        raise type(e)(f"{said or ''}It couldn't start: {e} `shepherdr-task start {ref}` starts it.") from e
    told(args, s, t, *got, said=said)


def scheduled_at(args):
    """--at / --in as a moment (ms), or None when neither was given."""
    at, within = getattr(args, "at", None), getattr(args, "in_", None)
    if at is None and within is None:
        return None
    return when_from(at, within)


def schedule(s, t, at, plan=None, args=None):
    if t["state"] not in ("todo", "scheduled", "queued"):
        raise Fail(f"{s.name(t)} has already started ({STATUSES.get(t['state'], t['state'])}); only a task not started yet can be scheduled.")
    q = plan or t.get("queue") or {}
    check_automatic_agent(q.get("argv") or worker_argv(s, t, q.get("space") or t.get("space")))
    t["state"], t["scheduled_for"] = "scheduled", at
    from . import launch_gate
    launch_gate.intend(t, "at", args=args)
    if plan is not None:
        t["queue"] = plan
    for k in ("queued_at", "held"):
        t.pop(k, None)
    s.dirty = True


def unschedule(t):
    """Back to To do, as if never scheduled (a task that isn't scheduled is left as it is)."""
    if t["state"] != "scheduled":
        return
    t["state"] = "todo"
    for k in ("scheduled_for", "queue", "queued_at", "held", "start_intent"):  # its intent taken back with it
        t.pop(k, None)


def ensure_scheduler_quietly():
    try:
        ensure_scheduler(quiet=True)
    except Exception:
        pass


def set_notes(t, args):
    """--start-notes / --finish-notes: this task's own, replacing its folder's ("" goes back to the folder's)."""
    for which in ("start", "finish"):
        v = getattr(args, f"{which}_notes", None)
        if v is not None and v.strip():
            t[f"{which}_notes"] = v.strip()
        elif v is not None:
            t.pop(f"{which}_notes", None)


def _conversation(s, t, space, text, launched=None):
    """Layer 10d part 3, behind `settlement`: the task's own conversation recorded before its agent is launched with
    the brief, and that try kept once it was (task_conversation.py). A store that can't be written never stops a
    start: what names the conversation later records it first (ensure)."""
    from . import durable, task_conversation
    from .settings import bare
    try:
        if launched is None:
            task_conversation.record(s.ref(t), t, bare(space) if space else None, text)
        elif launched.get("address"):
            task_conversation.typed(s.ref(t), launched["address"], bare(space) if space else "none", text)
    except (Exception, durable.SaveError):  # noqa: BLE001: the start goes on as before
        pass


class Held(Fail):
    """begin()'s `hold` said no right before its agent's launch: the task waits in the queue again, as it was."""


def begin(s, t, argv, space, parent=None, hold=None, by=None, pressed=None):
    """Starts the task's first agent. Returns its record. hold: for an automatic start, read right before the agent is
    launched, after its folder and worktree are made (dmalis/shepherdr#754: a provider's stop logged meanwhile): words
    put the task back in the queue, its plan kept, and raise Held with them. by, pressed: the person's own action that
    releases a provider's stop for this launch (launch_gate); the gate reads the stop again after the brief too, and a
    refusal there puts the task back the same way."""
    from .launch_gate import may_start
    from .triage import start_refusal
    # layer 3d: a first worker needs a start intent; a queued run of Triage's schedule: its Pause and plugin hold (#235)
    no = may_start(t) or start_refusal(s, t)
    if no:
        raise Fail(no)
    # layer 5 (#844): an earlier launch whose save was lost: its worker, live, is adopted and nothing starts again;
    # gone, this start keeps what that one saved (launch_claim.py)
    adopted = launch_claim.reconcile(t, s.name(t))
    if adopted:
        s.dirty = True
        return adopted
    had_claim, was = bool(t.get("launching")), copy.deepcopy(t)
    from .queue_stall import before_start, put_back
    before, plan = before_start(t), ({"argv": argv, "space": space, "parent": parent} if t.get("state") == "queued" or hold else None)
    reviewer_pick(s, t, space)
    t["state"], t["started"] = "running", now()
    # Its brief teaches `reviewed`: ready waits for a review of its final commit (review_refusal).
    t["review_gate"] = True
    for k in ("queue", "queued_at", "attention", "held", "scheduled_for"):
        t.pop(k, None)
    # dmalis/shepherdr#48: a follow-up never does: its prepared branch is its work
    if t.get("mode") == "worktree" and not t.get("worktree") and not t.get("follows") and not worktrees_on(s, space):
        t["mode"] = "here"
    triage_fix.mode_refusal(s, t)  # dmalis/shepherdr#235: a Triage fix works in a worktree, merged by pull request
    had = bool(t.get("mode") == "worktree" and t.get("worktree") and os.path.isdir(t["worktree"]))
    folder_for(s, t)
    # Settings > Tasks > Before the agent starts: run first in a new worktree, in the agent's terminal (launch.py).
    setup = setup_for(s, t, space, had)
    preflight(s, t, argv)   # what its brief and settings need, read once its folder is there (start_preflight.py)
    if t.get("mode") != "worktree" and s.loc["kind"] == "repo" and not (had_claim and t.get("folder_start")):
        # The folder's commit as it starts: still there, and nothing tracked changed, at ready means
        # it changed nothing, so there is nothing to review (review_refusal, #744).
        t["folder_start"] = git(s.loc["folder"], "rev-parse", "HEAD")[1] or None
        # dmalis/shepherdr (Needs you only when it's yours): and its branch (unchanged_folder())
        t["folder_branch"] = git(s.loc["folder"], "rev-parse", "--abbrev-ref", "HEAD")[1] or None
    parent = parent_for(parent, space)
    why = hold() if hold else None
    if why:
        plan = before.get("queue") or plan
        put_back(t, before)
        t["state"], t["queue"] = "queued", plan
        t["queued_at"] = t.get("queued_at") or now()
        s.dirty = True
        raise Held(why)
    from .launch_gate import Refused
    try:
        # dmalis/shepherdr#754: the gate reads the stop again inside launch(), after the brief is written
        text = brief(s, t, parent, space, argv)
        _conversation(s, t, space, text)   # layer 10d: its conversation recorded before its agent gets the brief
        # layer 5 (#844, 3d's must-keep): this launch's claim saved and confirmed with what the start decided (its
        # worktree, its brief's frozen settings, its space) before its worker starts; a save that fails raises here,
        # and nothing starts (launch_claim.py)
        launch_claim.claim(s, t, before, bare(space))
        a = launch(s, t, argv, space, text, parent=parent, setup=setup, by=by, pressed=pressed)
        launch_claim.done(t)
        _conversation(s, t, space, text, a)
        return a
    except Refused as e:
        launch_claim.done(t)
        said = {k: t[k] for k in ("attention", "attention_at") if k in t}
        put_back(t, before)
        if plan:
            t["state"], t["queue"] = "queued", before.get("queue") or plan
            t["queued_at"] = t.get("queued_at") or now()
        t.update(said)  # its row says why, and since when (launch_gate.refuse)
        s.dirty = True
        held = Held(str(e))
        held.save_store = True  # a command's store keeps the refusal on its row (Store.__exit__)
        raise held
    except Exception:
        launch_claim.undo(s, t, was)   # nothing started: the task as it was, its new worktree kept
        raise


def tilde(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p.startswith(home + os.sep) else p


def cmd_setup_failed(args):
    """A task's setup command (Settings > Tasks > Before the agent starts) failed in its terminal, so its agent
    didn't start (launch.SETUP_SH): the task waits for the person with why, its output's last line and where
    the rest is. Starting it again runs the setup again."""
    tail = ""
    try:
        with open(args.log, errors="replace") as f:
            lines = [ln.strip() for ln in f.read()[-20000:].splitlines() if ln.strip()]
        tail = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", lines[-1])[:160] if lines else ""
    except OSError:
        pass
    with open_store(args) as s:
        t = s.find(args.id)
        t["setup_failed"] = {"code": args.code, "log": args.log, "at": now()}
        # Its agent never started: never "already running" (just_started) when it's started again at once.
        for ag in (t.get("agents") or [])[-1:]:
            ag.setdefault("ended", now())
        t["attention"] = (f"Its setup before the agent failed (exit {args.code})" + (f": {tail}" if tail else "") +
                          f". The agent didn't start. Full output: {tilde(args.log)}. Fix the setup in Settings › Tasks "
                          f"› Before the agent starts (or the worktree), then start it again.")
        t.pop("attention_at", None)
        s.dirty = True


# #1053: an agent just launched still shows its shell for a moment (agent_running() says no): a task
# whose agent started this recently is starting, never started a second time.
STARTING_MS = 120000


def just_started(t):
    """The agent its queue or a start launched moments ago, while it is Working: its record, or None."""
    fresh = [a for a in t.get("agents") or [] if now() - (a.get("at") or 0) < STARTING_MS and not a.get("ended")]
    return fresh[-1] if t.get("state") == "running" and fresh else None


def other_worktree(s, folder):
    """#1210: the work tree `folder` is in, when that is another worktree of this repo than its own folder (a start
    there --here would run in the repo's folder instead), else None."""
    if not folder or s.loc.get("kind") != "repo":
        return None
    ok, top, _ = git(os.path.realpath(os.path.expanduser(folder)), "rev-parse", "--show-toplevel")
    top = os.path.realpath(top) if ok and top else None
    return top if top and top != os.path.realpath(s.loc["folder"]) else None


def cmd_start(args):
    with open_store(args) as s:
        from .channel import runs_here  # dmalis/shepherdr#848: a project runs on one channel only
        no = runs_here(s.loc["folder"])
        if no:
            raise Fail(no)
        t = s.find(args.id)
        got = start_in(s, t, args)
    told(args, s, t, *got)


def start_in(s, t, args, first=False):
    """start's checks, then scheduled, queued or begun: the one start of `start` and `add --start` (first: its own
    add's, which keeps the tasks it comes after, never going past them). Returns told()'s (v, reason, a, anyway,
    argv, space); refusals raise before anything is begun."""
    live = [k for k in map(detail, live_agents(s.key(t))) if agent_running(k)] or [a for a in [just_started(t)] if a]
    # layer 5 (#844): a start whose save was lost after its launch: the worker its claim launched, live (also while
    # it still shows its startup shell), is recorded and nothing starts again (launch_claim.py)
    adopted = launch_claim.reconcile(t, s.name(t))
    if adopted:
        s.dirty = True
        live = [adopted]
    if live:
        e = Fail(f"{s.name(t)} is already running ({live[0]['address']}). Use switch or resume.")
        e.save_store = bool(adopted)   # an adopted worker stays recorded
        raise e
    if t["state"] == "done":
        raise Fail(f"{s.name(t)} is done. Reopen it first.")
    unarchive(s, t)  # dmalis/shepherdr#706: a start puts it back to work, so back in its list (archived, it never starts)
    from . import launch_gate  # dmalis/shepherdr#754: only the person's own start lifts a provider's stop
    by = launch_gate.by_person("start", args)
    if by and t.pop("stop_hold", None):
        t.pop("attention", None)
        t.pop("attention_at", None)
        s.dirty = True
    if args.here:
        t["mode"] = "here"
    elif args.worktree and worktrees_on(s):
        t["mode"] = "worktree"
    if t.get("mode") != "worktree":
        other = other_worktree(s, getattr(args, "folder", None))
        if other:
            raise Fail(f"{other} is another worktree of {s.loc['folder']}: a start in the folder itself (--here) runs in "
                       f"{s.loc['folder']}, never there. Start it without --here to give it a worktree of its own.")
    set_branch(s, t, getattr(args, "branch", None))
    take_pr(s, t, getattr(args, "pr", None))
    q = t.get("queue") or {}
    # --space, the one it was queued with or added for, its repo's own space (#1209: its news go to that space's Assistant), the caller's
    space = bare(args.space) if args.space else (q.get("space") or t.get("space") or space_for_folder(s.loc["folder"], caller_space()) or default_space())
    # 3.2: started on any pick: its model, effort, speed and permission mode are kept on the task (as edit's)
    picked = False
    for flag in ("model", "effort", "speed", "permission", "compact"):
        if getattr(args, flag, None) is not None:
            set_task(t, flag, getattr(args, flag))
            picked = True
    if picked:
        t["pick_at"] = now()
        if q.get("argv") and not q.get("custom"):
            q.pop("argv")
    argv = agent_argv(None, args.argv) if args.argv else worker_argv(s, t, space, args.agent) if args.agent else \
        (q.get("argv") or worker_argv(s, t, space))
    if not args.argv and not q.get("custom"):
        require_task_cli(agent_key(argv))
    parent = args.parent or q.get("parent")
    plan = {"argv": argv, "space": space, "parent": parent, **({"custom": True} if args.argv else {})}
    at = scheduled_at(args)
    preflight(s, t, argv)   # said at once, in this start's answer, whether it begins now or later (begin reads it again)
    if not at and t["state"] == "scheduled" and not args.now:
        at = t.get("scheduled_for")
    # dmalis/shepherdr#745: a task it comes after that ended without merging held it: a start goes past that one
    anyway = [] if at or args.now or first else go_past(s, t)
    a = None
    if at:
        # start --at / --in: it starts by itself then, as this start would now.
        schedule(s, t, at, plan, args)
        v = view(s, t)
        reason = "scheduled"
    # A queued task started again goes now, past a busy machine, but still after its --after tasks (#54: added
    # --after, it is queued already, its first start is as a To do one's, and a start stays harmless); other
    # tasks wait their turn unless --now was given.
    else:
        reason = None if args.now else queue_reason(s, t, hold=first_start(t))
        launch_gate.intend(t, "after" if reason and t.get("after") else "now", args=args)
        if not reason:
            a = begin(s, t, argv, space, parent, by=by)
        else:
            t["queued_at"] = (t["state"] == "queued" and t.get("queued_at")) or now()
            t["state"], t["queue"] = "queued", plan
            t.pop("scheduled_for", None)
            s.dirty = True
        v = view(s, t)
    return v, reason, a, anyway, argv, space


def preflight(s, t, argv):
    """The Start gate's preflight: what its brief and settings need that isn't usable for its worker, kept on the task
    (`preflight`), said in the start's answer and its brief. Advice: it holds nothing (start_preflight.py)."""
    from . import start_preflight
    got = start_preflight.find(s, t, argv)
    if got:
        t["preflight"] = got
    else:
        t.pop("preflight", None)
    s.dirty = True
    return got


def told(args, s, t, v, reason, a, anyway, argv, space, said=""):
    """start's answer (and add --start's, said first)."""
    from .start_preflight import words as missing_words
    missing = missing_words(t.get("preflight"))
    if missing:
        v = {**v, "preflight": t["preflight"]}
    # The scheduler starts queued tasks and tells the Assistant its tasks' news.
    try:
        ensure_scheduler(quiet=True)
    except Exception:
        pass
    v = {**v, **({"ref": s.ref(t), "started": bool(a)} if said else {})}
    if reason == "scheduled":
        say(args, v, f"{said}{s.name(t)} is scheduled: {v['why']}. It starts by itself then." + (f"\n\n{missing}" if missing else ""))
        return
    past = f" It no longer waits for {', '.join(anyway)}, which ended without merging." if anyway else ""
    if reason:
        say(args, {**v, "queued": True, "reason": reason, **({"anyway": anyway} if anyway else {})},
            f"{said}{s.name(t)} is queued ({reason}). It starts by itself when it can.{past}" + (f"\n\n{missing}" if missing else ""))
        return
    out = {**v, "terminal": a["address"], "space": space, "parent": a.get("parent"), **({"anyway": anyway} if anyway else {})}
    text = f"{said}{s.name(t)} started: {a['address']} in {folder_desc(t, s)}" + (f".{past}" if past else "")
    if missing:
        text += "\n\n" + missing
    # Codex's sandbox can't start here (SHEP-227, #998): whoever started it hears why and the fix, once per start.
    from .launch import dont_ask_default, folder_for
    if dont_ask_default(argv, folder_for(s, t)):
        # #1110: the person's defaultMode, dontAsk, refuses a worker everything instead of asking
        out["mode"] = ("Claude Code's settings start new sessions in don't-ask mode, which refuses instead of asking: "
                       "this worker starts in the default mode, asking on its card.")
        text += "\n\n" + out["mode"]
    broken = sandbox.check() if sandbox.sandboxed(argv) else None
    if broken:
        out["sandbox"] = sandbox.notice(broken)
        text += "\n\n" + out["sandbox"]
    say(args, out, text)


def folder_desc(t, s):
    return f"{t['worktree']} ({t['branch']})" if t.get("worktree") else s.loc["folder"]


def move_task(args):
    """edit --move-to <folder> (3.2: Move to, only before it has started): the task leaves this folder's list and is
    added to that folder's on this machine, with a new id there (a task's id is its folder's). What it waits for,
    and what waits for it, follow it by its new ref. Returns the new store and task."""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] not in NOT_STARTED:
            raise Fail(f"{s.name(t)} has already started ({STATUSES.get(t['state'], t['state'])}); a task can move only before it starts.")
        loc = locate(args.move_to)
        if os.path.realpath(loc["folder"]) == os.path.realpath(s.loc["folder"]):
            raise Fail(f"{s.name(t)} is already in {s.loc['folder']}.")
        old_ref, old_prefix, old_id = s.ref(t), s.prefix, t["id"]
        held_by_stop(s, t)  # dmalis/shepherdr#754: its schedule stays here; a stop that holds it goes with it
        # dmalis/shepherdr#54: this list stays held while it moves, and it leaves only once its copy is saved there, so
        # what waits for it never finds it gone (a queued task would take that as removed and start), and nothing
        # here starts it meanwhile.
        new_ref, new_id = move_into(t, loc, old_ref, old_prefix)
        s.data["tasks"].remove(t)
        moved_to(s, old_id, new_ref, loc["folder"])
        s.dirty = True
        # what waited for it here waits for it there
        for o in s.data["tasks"]:
            if old_id in (o.get("after") or []):
                o["after"] = [i for i in o["after"] if i != old_id]
                o.setdefault("after_ext", []).append({"ref": new_ref, "machine": None, "prefix": new_ref.rsplit("-", 1)[0], "id": new_id,
                                                      "state": "todo", "checked": 0})
    # dmalis/shepherdr#54: and what waits for it in other folders (a queued one there would take it as removed)
    follow_move({"prefix": old_prefix, "id": old_id}, {"ref": new_ref, "prefix": new_ref.rsplit("-", 1)[0], "id": new_id},
                s.loc["folder"], loc["folder"])
    args.folder, args.id, args.move_to = loc["folder"], str(new_id), None
    return old_ref


def held_by_stop(s, t):
    """A run of a schedule whose provider's stop holds it, read now, about to leave its schedule's list: the stop goes
    with it (`stop_hold`, as provider_stop.carry keeps one), so it starts there only when the person starts it."""
    from . import provider_stop
    from .launch_gate import schedule_of
    from .tick import launch_held
    a = schedule_of(s, t)
    if a and not t.get("stop_hold") and launch_held(s, a, provider_stop.pressed_on(s, a, t)):
        t["stop_hold"] = {"words": provider_stop.words(a), "schedule": a.get("title"), "at": (provider_stop.of(a) or {}).get("at")}
        t["attention"], t["attention_at"] = f"{provider_stop.words(a)}, and it moved away from its schedule: it waits for you to start it.", now()
        s.dirty = True


def move_into(t, loc, old_ref, old_prefix):
    """move_task's copy of `t` in `loc`'s list: its new ref and id there."""
    with Store(loc) as d:
        n = d.new(t["title"], t.get("prompt") or "", "worktree" if d.loc["kind"] == "repo" and t.get("mode") == "worktree" and worktrees_on(d) else "here")
        for k, v in t.items():
            if k not in ("id", "mode", "after", "after_ext", "base", "base_set", "base_by", "branch", "branch_set", "pr", "agents", "created", "title", "prompt"):
                n[k] = v
        ext = [dict(x) for x in t.get("after_ext") or [] if not (not x.get("machine") and x.get("prefix") == d.prefix)]
        ext += [{"ref": f"{old_prefix}-{i}", "machine": None, "prefix": old_prefix, "id": i, "state": "todo", "checked": 0} for i in t.get("after") or []]
        back = [x["id"] for x in t.get("after_ext") or [] if not x.get("machine") and x.get("prefix") == d.prefix]
        if back:
            n["after"] = [i for i in back if any(o["id"] == i for o in d.data["tasks"])]
        if ext:
            n["after_ext"] = ext
        n["moved_from"] = old_ref
        from . import overrides   # 10b part 2: its Assistant's values checked again here, before this list is saved
        put_back = overrides.after_move(d, n)
        if put_back:
            n["moved_put_back"] = put_back
        if n.get("queue") and not n["queue"].get("custom"):
            n["queue"].pop("argv", None)  # its agent as that folder's settings say
        d.dirty = True
        return d.ref(n), n["id"]


def cmd_edit(args):
    from . import overrides   # dmalis/shepherdr#617: an agent's Review, Merge... change is asked of the person, whole
    auth = overrides.check_edit(args)
    heads = edit_brief_words(args)  # dmalis/shepherdr#306: a refused brief moves, restacks and saves nothing
    urgent.check_before_move(args)  # dmalis/shepherdr#119: a refused mark moves nothing
    moved = move_task(args) if getattr(args, "move_to", None) else None
    with open_store(args) as s:
        t = s.find(args.id)
        urgent.mark(s, t, getattr(args, "urgent", None))
        old = t["title"]
        if getattr(args, "space", None) is not None:
            # 3.2: Move to another space, only before it has started (its settings and its Assistant's news are that space's)
            if t["state"] not in NOT_STARTED:
                raise Fail(f"{s.name(t)} has already started ({STATUSES.get(t['state'], t['state'])}); a task can move to another space only before it starts.")
            if not bare(args.space):
                raise Fail("--space takes the space's id.")
            t["space"] = bare(args.space)
            if t.get("queue"):
                t["queue"]["space"] = t["space"]
                if not t["queue"].get("custom"):
                    t["queue"].pop("argv", None)
                t["queue"].pop("parent", None)
        if args.title is not None:
            t["title"] = args.title.strip() or t["title"]
        if args.prompt is not None:
            t["prompt"] = args.prompt
        if args.prompt_file:
            with open(args.prompt_file) as f:
                t["prompt"] = f.read()
        pick = [t.get(k) for k in ("agent", "model", "effort", "flags", "speed", "perm", "compact")]
        from . import answer_first  # dmalis/shepherdr#580: its worker is told, after the answer to its open wait
        review_was = answer_first.review_settings(s, t, getattr(args, "set", None))
        was = dict(t.get("set") or {})
        set_opts(t, args, s)
        overrides.after_set(was, t, args, auth, s)
        # 10b part 2: what its Assistant set, checked again at the project or folder it moved to
        put_back = (t.pop("moved_put_back", "") + overrides.after_move(s, t)
                    if moved or getattr(args, "space", None) is not None else "")
        if getattr(args, "space", None) is not None:
            from . import reconcile   # layer 10d: its open question goes with it to the new space's Assistant
            reconcile.at_move(s.ref(t), t)
        if args.prompt is not None or args.prompt_file:
            brief_rounds.apply(t, t.get("prompt"))  # dmalis/shepherdr#215: its new brief's rounds
        if [t.get(k) for k in ("agent", "model", "effort", "flags", "speed", "perm", "compact")] != pick:
            # The next agent started for it runs on the new choice (start_again), a queued one too.
            t["pick_at"] = now()
            q = t.get("queue") or {}
            if q.get("argv") and not q.get("custom"):
                q["argv"] = worker_argv(s, t, q.get("space"))
        restacked = set_base(s, t, args.base, args=args)
        set_notes(t, args)
        dropped = ""
        if args.after is not None:
            had = after_names(s, t)
            set_after(s, t, *parse_after(s, args.after))
            dropped = dropped_after(s, t, had)  # dmalis/shepherdr#1176: --after replaces the list; what went is said
        if after_texts(getattr(args, "add_after", None)):
            add_after(s, t, *parse_after(s, args.add_after))
        at = scheduled_at(args) if (args.at or "").strip() or args.in_ is not None else None
        if at:
            schedule(s, t, at)
        elif args.at is not None:
            unschedule(t)  # --at "": back to To do
        adopt = args.worktree and (getattr(args, "branch", None) or "").strip() and t["state"] not in NOT_STARTED
        if (args.here or args.worktree) and not adopt:  # #1443: --worktree --branch <its branch> adopts it (set_branch)
            if t["state"] not in ("todo", "scheduled", "queued"):
                raise Fail("Where a task works can only change before it starts.")
            if args.worktree and s.loc["kind"] != "repo":
                raise Fail("Worktrees need a git repo.")
            t["mode"] = "here" if args.here else "worktree"
        if t["mode"] != "worktree" and not t.get("worktree"):
            t.pop("branch", None)
        set_branch(s, t, getattr(args, "branch", None))
        take_pr(s, t, getattr(args, "pr", None))
        s.dirty = True
        told, tell = answer_first.settings_note(s, t, review_was)
        tabs = task_tabs(s, t) if t["title"] != old else []
        v = view(s, t)
    if tell:  # once its new settings are saved: through held_pass's guards, now if its agent rests
        from .news import held_pass
        held_pass({}, only={tell})
    left = name_tabs([(tab, tab_title(s, t)) for tab in tabs])
    if at:
        ensure_scheduler_quietly()
    say(args, {**v, "rename": left, **({"moved_from": moved} if moved else {}), **({"brief_heads_up": heads} if heads else {}),
               **({"worker_told": told.strip()} if told else {}), **({"after_dropped": dropped} if dropped else {})},
        (f"{s.name(t)} moved to {s.loc['folder']} (its key for commands is {s.ref(t)} now)" if moved else f"{s.name(t)} saved")
        + (f": {v['why']}." if v["status"] == "scheduled" else ".") + told + put_back + moved_words(s, t, restacked)
        + (f"\nSet by the Assistant: {own}." if (own := overrides.assistant_words(t, short=True)) and overrides.is_own(auth) else "")
        + (f"\nHeads-up: {dropped}" if dropped else "")
        + (f"\nHeads-up: {heads}" if heads else ""))


def last_agent(t):
    return t["agents"][-1] if t["agents"] else None


def start_again(s, t, space, key=None, argv_json=None, message=None, parent=None, nudge=None, hold_first=False, by=None):
    """Starts an agent for the task: the last agent's own session when it's the same kind of agent
    and the session is known; else a fresh one with a handoff. `message` goes after either; `nudge`
    is a resumed session's first message when no `message` is given (a handoff needs none). by: the person's own
    action (launch_gate.by_person): without it, a provider's stop of its last agent refuses the start (Refused),
    nothing changed, read here and again right before its process starts."""
    if not by:
        from .launch_gate import check_task
        check_task(s, t)  # dmalis/shepherdr#754: before its stopped marks go and its kept messages are taken
    unarchive(s, t)
    if clear_stopped(t):  # a restart: no longer stopped
        s.dirty = True
    # SHEP-324: messages that came while its agent was stopped (never typed into its shell) go with its first message
    from .news import put_back, take_kept
    from .held_marks import delivered
    taken = []
    kept = take_kept(s.key(t), [k["address"] for k in live_agents(s.key(t))], taken, t)
    if nudge:
        from .ask_closed import marked
        nudge = marked(nudge)  # dmalis/shepherdr#653: Herdr's own words, never someone writing to an open ask
    try:
        first = message or (nudge if kept else None)
        out = _start_again(s, t, space, key, argv_json, "\n\n".join(x for x in (first, kept) if x) or None, parent, nudge,
                           **({"hold_first": True} if hold_first else {}),  # only when set: callers and fakes of the 8-argument shape keep working
                           **({"by": by} if by else {}))
    except BaseException:
        put_back(s.key(t), taken)  # kept again, as they were, for the next start
        raise
    delivered([x for _, x in taken])  # dmalis/shepherdr#535: only once its agent started with them
    from .ask_closed import sent_to
    # dmalis/shepherdr#653: Herdr's own words it started with are for this agent; what was kept, only a notice that was
    # for the terminal it was held for (never a copy held there)
    new = ((out or (None,))[0] or {}).get("address")
    sent_to("\n\n".join(x for x in (first, kept, nudge) if x), new)
    for addr, x in taken:
        sent_to(x.get("text"), new, via=addr)
    return out


def restart_argv(s, t, space, key, argv_json):
    prev = last_agent(t)
    # The last agent's argv again, unless the task's agent, model, effort or flags changed since (edit).
    keep = prev and prev.get("argv") and (t.get("pick_at") or 0) <= (prev.get("at") or 0)
    argv = agent_argv(None, argv_json) if argv_json else worker_argv(s, t, space, key) if key else \
        (prev["argv"] if keep else worker_argv(s, t, space))
    if argv_json and agent_key(argv) not in AGENTS:
        # dmalis/shepherdr#560 (upstream 1610): a restart on `sleep` took over and ended at once, every time
        raise Fail(f"{agent_key(argv)} isn't an agent CLI, so it can't take over {s.name(t)}: a task restarts only on "
                   "Claude Code (claude) or Codex (codex). Pick one with --agent claude or --agent codex.")
    require_task_cli(agent_key(argv))
    # fork #219: a size it compacted at (one picked in its chat, too) goes along when it starts again on new settings,
    # unless the task has its own (start or edit --compact)
    if not argv_json and argv is not (prev or {}).get("argv") and compact_own(t.get("compact")) is None:
        was = argv_compact((prev or {}).get("argv"))
        if was and argv_compact(argv) != was:
            argv = argv_for({"argv": argv, "compact": was})
    reviewer_pick(s, t, space)
    return argv


def _start_again(s, t, space, key, argv_json, message, parent, nudge, hold_first=False, by=None):
    prev = last_agent(t)
    parent = parent_for(parent or (prev or {}).get("parent"), space)
    argv = restart_argv(s, t, space, key, argv_json)
    same = prev and agent_key(argv) == prev.get("agent")
    res = resume_argv(argv, prev["session"], folder_for(s, t)) if same and prev.get("session") else None
    # dmalis/shepherdr#544: a review round still running (its reviewer outlived the worker this one replaces) is its own
    from .review_records import still_running_words
    held = still_running_words(s, t)
    if res:
        first = "\n\n".join(x for x in (message or nudge, held) if x) or None
        if hold_first:
            return _first_held(s, t, launch(s, t, argv, space, None, parent=parent, resume=res, by=by), first), True
        return launch(s, t, argv, space, first, parent=parent, resume=res, by=by), True
    message = "\n\n".join(x for x in (message, held) if x) or None
    text = handoff(s, t, prev, parent, argv) + (("\n\n" + message) if message else "")
    t["review_gate"] = True
    if hold_first:
        return _first_held(s, t, launch(s, t, argv, space, None, parent=parent, by=by), text), False
    return launch(s, t, argv, space, text, parent=parent, by=by), False


def _first_held(s, t, a, text):
    """dmalis/shepherdr#756: a task the person paused starts its new agent with no first message (a turn would end the
    pause, agents.carried_on). Its handoff waits for the resume: held for the task (news.hold for_task, as long as a
    stopped task's kept messages), sent by held_pass once the person carries it on."""
    if text and (a or {}).get("address"):
        from .news import TASK_KEEP_MS, hold
        hold(a["address"], text, keep_ms=TASK_KEEP_MS, for_task=s.key(t))
    return a


# SHEP-189: what a resumed agent hears first. Its session comes back with no message, so without this
# it sat idle until someone wrote to it.
RESUME_NUDGE = ("Shepherdr resumed your session because your agent had stopped. Carry on where you left off: check "
                "what is already done with `shepherdr-task show`, then keep going with the task.")


def cmd_resume(args):
    with open_store(args) as s:
        t = s.find(args.id)
        live = [k for k in map(detail, live_agents(s.key(t))) if agent_running(k)] or [a for a in [just_started(t)] if a]
        # dmalis/shepherdr#1148: a Stopped task's agent (stopped by the person or a limit, or sitting at its menu) is no
        # reason to use switch: resume ends it and starts the task again. Only a task not stopped, with its agent at work,
        # says to use switch.
        if live and not t.get("stopped_by"):
            raise Fail(f"{s.name(t)} still has an agent ({live[0]['address']}). Use switch to replace it.")
        if t["state"] in ("todo", "scheduled", "queued"):
            raise Fail(f"{s.name(t)} hasn't started. Use start.")
        from . import launch_gate  # dmalis/shepherdr#754: an agent's resume never lifts a provider's stop
        by = launch_gate.release_by(s, t, "resume", args)  # the person's own, or their chat yes (--chat-yes)
        launch_gate.check_first(s, t, by)
        me = os.environ.get("HC_TERMINAL_ID")
        replaced = [k["address"] for k in live if k.get("address") and not (me and k["address"].split("/")[-1] == me)]
        if live and len(replaced) != len([k for k in live if k.get("address")]):
            raise Fail(f"{s.name(t)}'s agent is this terminal: it can't end itself. Use switch from another terminal.")
        space = bare(args.space) if args.space else (t.get("space") or default_space())
        if t["state"] == "done" and t.get("merged"):
            t["ended_at"] = now()  # dmalis/shepherdr#48: its change merged: it stays done, its agent left to run
        elif t["state"] == "done":
            t["state"] = "running"
        gone = [k["address"] for k in live_agents(s.key(t)) if k["address"] not in replaced]  # its agents' terminals, none running an agent
        back_to_work(s, t, "resumed")
        from .reviewers import carried_on
        carried_on(t)   # dmalis/shepherdr#741: their resume lifts a Stop's hold on a review wake
        from .ask_closed import marked  # dmalis/shepherdr#653: Herdr's own words, never someone writing to an open ask
        for address in replaced:   # as switch: the old agent ends before the new one may resume the same session
            end_agent(s, t, address)
        try:
            a, resumed = start_again(s, t, space, args.agent, args.argv, parent=args.parent, message=marked(RESUME_NUDGE), by=by)
        except Fail as e:
            if replaced:
                raise Fail(f"{e} The old agent {replaced[0]} already ended: its work is kept, run resume again.")
            raise
        # #1022: the old agent's terminal, its plain shell left (with the status it last reported when
        # it died mid-turn), kept counting as the task's agent: it goes, as switch ends the one it replaces.
        for address in gone:
            if address != a["address"]:
                stop_note("resume-retire", task=s.ref(t), terminal=address, by="resume")
                run(["hc", "kill", address])
        v = view(s, t)
    say(args, {**v, "terminal": a["address"], "space": space, "parent": a.get("parent"), "resumed": resumed},
        f"{s.name(t)} {'resumed its session' if resumed else 'started with a handoff'}: {a['address']}")


# SHEP-211: what a session resumed by switch hears first. Without it the new agent sat idle on the old one's
# interrupted turn ("Interrupted · What should Claude do instead?") and the task showed a false "needs you".
SWITCH_NUDGE = ("Shepherdr restarted your session on a new agent (the task's agent, model or settings changed), "
                "which stopped your last turn part-way. Nothing is wrong and nobody is waiting on you: carry on "
                "where you left off (check what is already done with `shepherdr-task show` and git), then keep going "
                "with the task.")


def end_agent(s, t, address):
    """Ends a task's agent (its terminal, shell and all); hc kill returns once it's gone."""
    stop_note("switch-kill", task=s.ref(t), terminal=address, by="switch")
    run(["hc", "kill", address])


def cmd_switch(args):
    with open_store(args) as s:
        t = s.find(args.id)
        live = [k for k in map(detail, live_agents(s.key(t))) if agent_running(k)]
        refresh_sessions(s, t, live)
        old = live[-1] if live else None
        when_idle = getattr(args, "when_idle", False)
        if when_idle and ((old or {}).get("status") or {}).get("state") in ("working", "blocked"):
            raise Fail("Wait for this turn to finish, then update.")
        from . import launch_gate  # dmalis/shepherdr#754: never another agent after a stop; refused before the old one ends
        by = launch_gate.release_by(s, t, "switch", args)  # the person's own, or their chat yes (--chat-yes)
        launch_gate.check_first(s, t, by)
        labels = (old or {}).get("labels") or {}
        # A given --space wins: the task moves there (#837); else the old agent's own space.
        space = ((bare(args.space) if args.space else None) or labels.get("shepherdr.task.space") or labels.get("shepherdr.space")
                 or t.get("space") or default_space())
        if t["state"] == "done" and t.get("merged"):
            t["ended_at"] = now()  # dmalis/shepherdr#48: its change merged: it stays done, its new agent left to run
        elif t["state"] in ("todo", "scheduled", "queued", "done"):
            if launch_gate.may_start(t):
                raise Fail(f"{s.name(t)} hasn't started: {launch_gate.may_start(t)}")
            t["state"] = "running"
            t.setdefault("started", now())
            t.pop("queue", None)
            t.pop("scheduled_for", None)
        ended = []
        # An agent switching itself can't end first: that would end this command too.
        me = os.environ.get("HC_TERMINAL_ID")
        own = bool(old and me and old["address"].split("/")[-1] == me)
        if old and not args.keep and not own:
            restart_argv(s, t, space, args.agent, args.argv)
            # The old agent ends before the new one starts (SHEP-211): the new one may resume the same session,
            # and killing the old one after that cut the session's turn short under the new agent, which then
            # sat on "Interrupted" with nothing to do. Its worktree and session stay for the new agent.
            end_agent(s, t, old["address"])
            ended.append(old["address"])
        note = getattr(args, "note", None) or None
        # dmalis/shepherdr#756: a task the person paused stays Paused on its new agent: no "carry on" nudge (its turn
        # would end the pause, agents.carried_on), its Stop kept; a note to it carries on, as any message does
        pause = None if note or t.get("stopped_by") != "you" else {k: t[k] for k in ("stopped_by", "stopped_why", "stopped_at") if k in t}
        try:
            a, resumed = start_again(s, t, space, args.agent, args.argv, parent=args.parent, message=note,
                                     nudge=None if when_idle or pause else SWITCH_NUDGE, hold_first=bool(pause), by=by)
            if pause:
                t.update(pause, stopped_turns={})
                s.dirty = True
        except Fail as e:
            if ended:
                raise Fail(f"{e} The old agent {ended[0]} already ended: its work is kept, `shepherdr-task resume "
                           f"{s.ref(t)}` starts it again.")
            raise
        v = view(s, t)
    if own and not args.keep:
        end_agent(s, t, old["address"])
        ended.append(old["address"])
    say(args, {**v, "terminal": a["address"], "space": space, "parent": a.get("parent"), "resumed": resumed, "ended": ended},
        f"{s.name(t)}: {a['agent']} {a['address']} {'resumed its session' if resumed else 'took over'}" + (f", {old['address']} ended" if ended else ""))


# ---- Recover stopped tasks (dmalis/shepherdr#1118) ----------------------------------------------------------------
# A task its infrastructure stopped (agent_state.infra_cause) starts again here, on its own session in its recorded
# worktree, once the same-environment health check passes: the one start_again, as the person's Resume, but never as
# the person (by=None), so the launch gate's provider stop and the recovery hold still refuse it. Its tries are
# agent_state's (at most TRIES per run of stops, with backoff); each is listed on the task. Off: Recover stopped tasks.
API_HOSTS = {"claude": "api.anthropic.com", "codex": "api.openai.com"}
RECOVER_NUDGE = ("Shepherdr started your session again: an infrastructure error stopped it ({why}), and that cause is "
                 "gone now. Carry on where you left off: check what is already done with `shepherdr-task show` and git, "
                 "then keep going with the task.")


def health(kind):
    """The same-environment health check for an agent of kind: (ok, said). Its provider's name is looked up here,
    herdr-core answers, and where this machine requires the execution boundary its own proof holds now (the canaries and
    a name lookup inside the wall, launch.proof_verdict), so a new wall gets what a stopped one lacked."""
    import socket
    from .base import hc_json
    host = API_HOSTS.get(kind) or "github.com"
    try:
        socket.getaddrinfo(host, 443)
    except (OSError, UnicodeError) as e:
        return False, f"{host} can't be looked up here yet ({e})"
    if hc_json("ls") is None:
        return False, "herdr-core doesn't answer yet"
    from .launch import boundary_runner, proof_verdict, wall_policy
    pol, again, required = wall_policy()
    if required and not again:
        try:
            got = proof_verdict(pol, boundary_runner(pol))
        except Fail as e:
            return False, str(e)
        if not got.get("ok"):
            from . import boundary
            return False, " ".join(boundary.words(got).split())[:300]
    return True, ""


def recover(s, t, cause, n, check=health):
    """One try at recovering stopped task t (agent_state.recover_next said try n): the health check first (nothing
    changes while it fails: its words are kept as what the recovery waits for); then its agents still at work end,
    and start_again resumes its session in its own worktree. -> the try's entry on the task, or None (not healthy)."""
    from . import agent_state
    from .provider_stop import task_agent
    ok, said = check(task_agent(t))
    rec = t.setdefault("recover", {})
    if not ok:
        if rec.get("waiting") != said:
            rec["waiting"] = said
            s.dirty = True
        return None
    rec.pop("waiting", None)
    why, at = t.get("stopped_why") or "", now()
    space = t.get("space") or default_space()
    entry = {"at": at, "cause": cause, "why": why, "try": n, "of": agent_state.TRIES}
    old = [k for k in map(detail, live_agents(s.key(t))) if (k.get("labels") or {}).get("shepherdr.role") != "reviewer"]
    stop = {k: t[k] for k in ("stopped_by", "stopped_why", "stopped_at") if k in t}
    try:
        for k in old:
            if agent_running(k):   # a stuck agent keeps its broken environment: it ends before its session starts again
                stop_note("recover-end", task=s.ref(t), terminal=k["address"], by="recover")
                run(["hc", "kill", k["address"]])
        from .ask_closed import marked
        a, resumed = start_again(s, t, space, message=marked(RECOVER_NUDGE.format(why=why)))
        entry.update(result="resumed its session" if resumed else "started again with a handoff", terminal=a["address"])
        for k in old:   # the shells its agents left, as Resume ends them (#1022)
            if not agent_running(k) and k["address"] != a["address"]:
                run(["hc", "kill", k["address"]])
        t["progress"] = {"text": fit(f"Recovered: try {n} of {agent_state.TRIES}"),
                         "at": at, "set": at, "by": "shepherdr"}
    except Exception as e:  # noqa: BLE001: the try is listed whatever stopped it
        entry["result"] = "didn't start: " + " ".join(str(e).split())[:200]
        t.update(stop)   # still Stopped by its infrastructure (start_again took the marks off first): its next try waits
    agent_state.recovered(t, entry)
    s.dirty = True
    return entry


def recover_pass(report, check=health):
    """Each stopped task here its infrastructure stopped, recovered when its switch is on, its backoff is over and the
    health check passes (one check per kind of agent per pass). Runs right after tick.stopped_pass."""
    from . import agent_state, logs
    from .store import read_list, store_files
    report.setdefault("recovered", [])
    seen = {}

    def once(kind):
        if kind not in seen:
            seen[kind] = check(kind)
        return seen[kind]
    for path in store_files():
        d = read_list(path)
        if not d or not os.path.isdir(d.get("folder") or ""):
            continue
        if not any(t.get("state") == "running" and agent_state.infra_cause(t.get("stopped_by"), t.get("stopped_why"))
                   for t in d.get("tasks") or []):
            continue
        with Store(locate(d["folder"])) as s:
            for t in s.data["tasks"]:
                next_ = agent_state.recover_next(t, now())
                if not next_ or "wait" in next_ or not agent_state.recover_on(s, t):
                    continue
                if "gave_up" in next_:
                    rec = t.setdefault("recover", {})
                    if rec.get("gave_up") != t.get("stopped_at"):   # listed once per run of stops
                        rec["gave_up"] = t.get("stopped_at")
                        cause = agent_state.infra_cause(t.get("stopped_by"), t.get("stopped_why"))
                        t["recoveries"] = ((t.get("recoveries") or []) + [{"at": now(), "cause": cause, "result": "gave_up",
                                                                          "try": next_["gave_up"]}])[-agent_state.KEEP:]
                        s.dirty = True
                    continue
                entry = recover(s, t, next_["cause"], next_["try"], once)
                if entry:
                    report["recovered"].append({"task": s.ref(t), **entry})
                    logs.info("task recovered", task=s.ref(t), cause=f"{entry['cause']}: {entry['result']}")


# ---- A plan limit's stop carries on by itself (dmalis/shepherdr#1148, docs/specs/limit-carry-on.md) ---------------------
# A task its agent's plan limit stopped (stopped_by "limit": the error line in its log, or Claude Code's usage-limit menu
# on its screen: tick.stopped_now) starts again here, while the switch After a plan limit: carry on by itself
# (tasks.limit_carry_on, on unless set off) says so, once the reset time its own stop states has passed. Only that: no
# turn is ever started to test an allowance (a probe was built and turned down: it is an account risk, and a turn proves
# nothing about the stopped task's allowance). The one start_again, released as "carry on" (launch_gate.CARRY_ON):
# Shepherdr's own release, bound to that exact stop (read again before the old agent ends, before its replacement starts
# and at its launch), allowed by the switch and recorded on the task, never as the person's. It never chooses the menu's
# "usage credits", never presses a key in the menu (its agent is ended, as switch ends one) and reads no usage or sign-in file.
CARRY_NUDGE = ("Shepherdr started your session again: your plan's limit stopped it ({why}), and that limit is over now. "
               "Carry on where you left off: check what is already done with `shepherdr-task show` and git, then keep "
               "going with the task.")


def carry_on(s, t, how="reset"):
    """Starts task t again after its plan's limit (provider_stop.carry_due said so): its old agent, the menu it sits in
    or its shell, ends as switch ends one, then start_again resumes its session in its own worktree, released as "carry on".
    Bound to the stop it was due for (its stopped_at): before each old agent ends and before the new one starts the task must
    still be at that same plan-limit stop, no agent of it at work again (it went on by itself) and no newer stop of another
    kind in its log (launch_gate.carry_hold, checked a third time at the launch itself); else nothing more is done and the
    newer state stays as it is. A start that fails leaves the stop as it was (a stop only the menu showed isn't lost) and says
    why on the task. -> the entry on the task, or None when it was not started (it stays as it is, tried at the next pass)."""
    from . import launch_gate, provider_stop
    from .agent_word import agent_state, WORKING
    from .ask_closed import marked
    from .provider_stop import task_agent
    why, at, stop_at = t.get("stopped_why") or "", now(), t.get("stopped_at")

    def at_stop(k=None):
        if t.get("stopped_by") != "limit" or t.get("stopped_at") != stop_at or launch_gate.carry_hold(s, t, was_limit=True):
            return False
        return k is None or agent_state(k).state is not WORKING   # a worker at work again went on by itself: leave it be

    def workers():
        return [k for k in map(detail, live_agents(s.key(t))) if (k.get("labels") or {}).get("shepherdr.role") != "reviewer"]
    old = workers()
    if not at_stop() or any(not at_stop(k) for k in old):
        return None
    reset = provider_stop.limit_reset(t)
    keep = {k: t[k] for k in ("stopped_by", "stopped_why", "stopped_at", "stopped_turns", "stopped_cut", "retry") if k in t}
    space = t.get("space") or default_space()
    try:
        for k in old:
            fresh = next((x for x in workers() if x.get("address") == k.get("address")), None)
            if fresh is None or not at_stop(fresh):
                return None
            if agent_running(fresh):
                end_agent(s, t, fresh["address"])
        if not at_stop():   # read again right before the replacement starts
            return None
        a, resumed = start_again(s, t, space, message=marked(CARRY_NUDGE.format(why=why)), by=launch_gate.CARRY_ON)
        for k in old:   # the shells its agents left, as Resume ends them (#1022)
            if not agent_running(k) and k["address"] != a["address"]:
                run(["hc", "kill", k["address"]])
    except Exception as e:  # noqa: BLE001: the next pass tries again; the stop stays, and its failure is on the task
        t.update(keep)   # start_again cleared it before it launched: a menu-only stop would be lost with it
        t["limit"] = {**(t.get("limit") or {}), "for": keep.get("stopped_at"), "reset": reset,
                      "failed": " ".join(str(e).split())[:200], "failed_at": at}
        s.dirty = True
        return None
    provider_stop.carried(t, at, how, why, reset)
    t["progress"] = {"text": fit("Carried on after its plan limit"), "at": at, "set": at, "by": "shepherdr"}
    aut = next((x for x in s.data.get("automations") or [] if t.get("automation") and x.get("id") == t["automation"]), None)
    if aut and provider_stop.of(aut) and provider_stop.is_limit(provider_stop.of(aut)):
        provider_stop.lift(s, aut, at, agent=task_agent(t))   # its schedule's stop for this run goes with it
    s.dirty = True
    return {"at": at, "how": how, "why": why, "terminal": a["address"], "resumed": resumed}


def carry_on_pass(report):
    """Each Working task here its agent's plan limit stopped, carried on when its switch is on and the reset time its own
    stop states has passed. Runs right after recover_pass. Nothing is spawned to ask: the clock and the stop's words decide."""
    from . import logs, provider_stop as P
    from .store import read_list, store_files
    report.setdefault("carried_on", [])
    for path in store_files():
        d = read_list(path)
        if not d or not os.path.isdir(d.get("folder") or ""):
            continue
        if not any(t.get("state") == "running" and t.get("stopped_by") == "limit" for t in d.get("tasks") or []):
            continue
        with Store(locate(d["folder"])) as s:
            for t in s.data["tasks"]:
                if not P.carry_due(t, now()) or not P.carry_on_on(s, t):
                    continue
                entry = carry_on(s, t)
                if entry:
                    report["carried_on"].append({"task": s.ref(t), **entry})
                    logs.info("task carried on", task=s.ref(t), how=entry["how"])
