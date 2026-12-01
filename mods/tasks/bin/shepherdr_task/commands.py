"""The task commands: add, start, status, ready, accept, merge and the rest."""

import argparse
import contextlib
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time

from . import after_merge, brief_rounds, cutoff, ghbudget, issue_link, main_breaks, merge_guard, pr_body_file, proof_hold, review_rebase, sandbox, stack, triage_fix, urgent
from .base import Fail, git, guard, now, own_core_check, run, STORE, stop_note, VERSION
from .settings import (
    agent_argv, agent_key, bare, check_automatic_agent, merge_policy, review_limits, set_opts, set_task, settings_block, settings_for, space_base,
    require_task_cli, reviewer_pick, task_settings, worker_argv, worktrees_on, setting_sources, SET_BY,
    argv_compact, argv_for, compact_own, AGENTS,
)
from .agents import (
    agent_log, agent_running, background_jobs, busy_again, BY_YOU, NOT_TRUSTED, clear_stopped, job_names, own_jobs, detail, fit, LINE_MAX, live_agents, ready_turns, task_agents,
    status_word, STATUSES, SUMMARY_MAX, summary_length, WORKING_AGAIN,
)
from .sessions import refresh_sessions
from .github import (Superseded, Unpublished, Unsaid, superseded, again_words, unsaid_says, archived as repo_archived, unpublished, unpublished_words, already_merged, checks_missing, collision, collision_reason, collision_words, github_unreachable, pr_for_branch, checks_since, drop_branch, expected_checks, finish, gh, github, landed, merged_here, needs_approval, note_checks, own_work, pr_adopt, pr_open,
                     merge_checks, merge_method, mid_turn, none_coming_merges, pr_pending, pr_problem, pr_view, queue_refusal, remote_of, update_main, watch_main)
from .github import CHECKS_RUNNING as PR_CHECKS_RUNNING, PR_TITLE_MAX
from .launch import (
    base_ref, brief, caller_labels, DETACHED, caller_space, current_base, default_branch, default_space, folder_for, handoff, launch,
    name_tabs, worktree_list,
    own_path, parent_for, resume_argv, set_branch, setup_for, space_for_folder, tab_title, task_tabs,
)
from .store import bare_by_mistake, Busy, is_task_list, locate, open_store, OtherRepo, queue_progress, quoted, read_list, Store, store_files
from .queues import after_refs, after_texts, parse_after, queue_reason, set_after
from .queue_stall import go_past  # dmalis/shepherdr#745
from .start_after import first_start, follow_move, moved_to, queue_at_add, show_moved, wake
from .archive import unarchive
from .output import line, minutes, say, view
from .scheduler import ensure_scheduler
from .proof import evidence, find_proof
from .waits import closed_words, closes_alone, left_files, waits_why
from .merge_wait import after_refusal, blocked_waits, head_waits, mergeable_waits, pinned, WAITING as GITHUB_CATCHING_UP
from .when import when_from


# ---- commands -------------------------------------------------------------------------------

def cmd_where(args):
    loc = locate(args.folder)
    with Store(loc, write="try") as st:  # makes ~/.herdr/tasks and moves old lists in, where it can (#900)
        pass
    slug, path = st.slug, st.path
    say(args, {**loc, "slug": slug, "store": path, "prefix": st.prefix, "version": VERSION}, f"{loc['folder']}\n{path}")


def cmd_list(args):
    if args.all:
        folders = [d["folder"] for d in map(read_list, store_files()) if is_task_list(d)]
        if any(not os.path.isdir(folder) for folder in folders):
            here = locate(args.folder)["folder"]
            if here not in folders and any(os.path.isfile(path) for path in store_files(here)):
                folders.append(here)
        folders = list(dict.fromkeys(folders))
    else:
        folders = [locate(args.folder)["folder"]]
    groups = []
    from . import assistant_wait  # dmalis/shepherdr#799: a wait that is its Assistant's, worded so
    on = assistant_wait.assistants()
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        with contextlib.ExitStack() as held:
            try:
                s = held.enter_context(Store(locate(folder), write="try"))
            except OtherRepo as e:  # dmalis/shepherdr#599: that one left out, the rest still listed
                if not args.all:
                    raise
                print(e, file=sys.stderr)
                continue
            out = []
            archived = sum(1 for t in s.data["tasks"] if t.get("archived"))
            for t in s.data["tasks"]:
                if bool(t.get("archived")) != args.archived:
                    continue
                # dmalis/shepherdr#560: its reviewers too (task_agents), as news reads it
                mine, helpers = task_agents(s.key(t)) if t["state"] in ("running", "ready") else ([], [])
                if mine:
                    refresh_sessions(s, t, mine)
                v = assistant_wait.word(t, view(s, t, mine, helpers), on)
                if t["state"] == "queued":
                    v["reason"] = queue_reason(s, t)
                out.append(v)
            if args.archived:
                out.sort(key=lambda v: -(v.get("archived") or 0))
            groups.append({"folder": s.loc["folder"], "name": s.loc["name"], "kind": s.loc["kind"], "tasks": out,
                           **({} if args.archived else {"archived": archived})})
    if args.json:
        print(json.dumps(groups if args.all else groups[0]))
        return
    for g in groups:
        if args.all:
            print(f"{g['name']}  {g['folder']}")
        for v in g["tasks"]:
            if v["state"] != "done" or args.all or args.archived:
                print(("  " if args.all else "") + line(v))
        hidden = sum(1 for v in g["tasks"] if v["state"] == "done") if not args.archived else 0
        more = [f"{hidden} done"] if hidden and not args.all else []
        if g.get("archived") and not args.all:
            more.append(f"{g['archived']} archived: --archived lists them")
        if more:
            print(f"({'; '.join(more)})")
        elif not g["tasks"] and not args.all:
            print("No archived tasks." if args.archived else "No tasks.")


def cmd_add(args):
    prompt = args.prompt or ""
    if args.prompt_file:
        with open(args.prompt_file) as f:
            prompt = f.read()
    at = scheduled_at(args)  # refused before anything is added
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
        t = s.new(args.title.strip(), prompt, mode)
        if triage_fix.adding():
            # dmalis/shepherdr#235: a fix Triage adds, linked in this same write (before its brief is read for settings)
            t["triage_fix"] = dict(triage_fix.adding())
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
            schedule(s, t, at, {"space": space or default_space()})
        elif after:
            # dmalis/shepherdr#54: --after starts it by itself afterwards (start_after.py)
            queue_at_add(s, t, space or default_space())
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
    if at or t["state"] == "queued":
        ensure_scheduler_quietly()
    if t["state"] == "queued" and not waits:
        wake()  # nothing left to wait for: the scheduler's next round starts it now
    said = "; ".join(f"{x['label']} {x['text'].split(':')[0]} ({SET_BY[x['by']]})" for x in got)
    say(args, v, f"{s.name(t)} added (its key, for commands only: {s.ref(t)})" + (f": {v['why']}" if at else "")
        + (f"\nIt is queued ({waits}) and starts by itself when it can: no start needed." if waits else
           "\nIt is queued and starts by itself in a moment: no start needed." if t["state"] == "queued" else "")
        + (f"\nIts settings: {said}." if said else "")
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


# ---- scheduled (SHEP-38) -----------------------------------------------------------------------
# A task that starts by itself at a time (--at "fri 9:00", --in 6h): state "scheduled" with
# scheduled_for (ms) and what start would use (queue: argv, space, parent). The scheduler's tick
# (tick.py's due_pass) queues it once that time comes, also a time passed while the machine was
# off, and the queue starts it as any queued task (after its --after tasks).

def scheduled_at(args):
    """--at / --in as a moment (ms), or None when neither was given."""
    at, within = getattr(args, "at", None), getattr(args, "in_", None)
    if at is None and within is None:
        return None
    return when_from(at, within)


def schedule(s, t, at, plan=None):
    if t["state"] not in ("todo", "scheduled", "queued"):
        raise Fail(f"{s.name(t)} has already started ({STATUSES.get(t['state'], t['state'])}); only a task not started yet can be scheduled.")
    q = plan or t.get("queue") or {}
    check_automatic_agent(q.get("argv") or worker_argv(s, t, q.get("space") or t.get("space")))
    t["state"], t["scheduled_for"] = "scheduled", at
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
    for k in ("scheduled_for", "queue", "queued_at", "held"):
        t.pop(k, None)


def ensure_scheduler_quietly():
    try:
        ensure_scheduler(quiet=True)
    except Exception:
        pass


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


def set_notes(t, args):
    """--start-notes / --finish-notes: this task's own, replacing its folder's ("" goes back to the folder's)."""
    for which in ("start", "finish"):
        v = getattr(args, f"{which}_notes", None)
        if v is not None and v.strip():
            t[f"{which}_notes"] = v.strip()
        elif v is not None:
            t.pop(f"{which}_notes", None)


def cmd_show(args):
    show_moved(args)  # dmalis/shepherdr#54: by an old key, the task where it moved to
    with open_store(args, write="try") as s:
        t = s.find(args.id)
        live = [detail(k) for k in live_agents(s.key(t))]
        refresh_sessions(s, t, live)
        # Back at work since it said ready: saved at once, so the Accept card (which reads this)
        # says it's Working, not Ready.
        if busy_again(t, live):
            # #1489: its agent's own turn, as tick's back_pass() says it: Ready again once that turn changes nothing
            back_to_work(s, t, "its agent is at work again", auto=True)
        from . import assistant_wait  # dmalis/shepherdr#799: a wait that is its Assistant's, worded so
        v = assistant_wait.word(t, view(s, t, live), assistant_wait.assistants())
        if t["state"] == "queued":
            v["reason"] = queue_reason(s, t)
        from .queue_stall import root_of, stuck  # dmalis/shepherdr#706: what can't start, for a task elsewhere after it
        v["stuck"] = stuck(s.data["tasks"], t)
        if v["stuck"]:
            v["stuck_root"] = root_of(s.data["tasks"], t)
        v["settings"] = task_settings(s, t)
        on, rounds = review_limits(s, t)
        if on:
            v["review_rounds"] = {"used": rounds_used(t), "of": rounds, "added": int(t.get("review_rounds_added") or 0)}
            # #1116: what the last round found, so the Assistant grants or declines another round on evidence
            last = next((x for x in reversed(t.get("reviews") or []) if x.get("result") in REVIEWED), None)
            if last:
                v["review_rounds"]["last"] = {"head": last.get("head"), "text": last.get("text") or ""}
        v["after_refs"] = after_refs(s, t)
        # SHEP-322: what it comes after, by title (its keys stay in after_refs, for commands)
        known = {o["id"]: o for o in s.data["tasks"]}
        after_names = [s.name(known[i]) for i in t.get("after") or [] if i in known] + [
            quoted(x["title"]) if x.get("title") else x["ref"] for x in t.get("after_ext") or []]
        block = settings_block(s, t, sources=True)
        if getattr(args, "evidence", False):
            # What the Accept card shows: commits, files, checks and the proof (proof.py).
            v["evidence"] = evidence(s, t)
    text = [line(v), f"folder: {v['folder']}"] + (["Urgent: yes"] if v.get("urgent") else [])  # dmalis/shepherdr#119
    if v.get("worktree"):
        text.append(f"worktree: {v['worktree']} (branch {v['branch']}, base {v.get('base')})")
    elif v.get("branch") and v.get("mode") == "worktree":
        text.append(f"branch: {v['branch']} (set for this task)")
    if v.get("base_set"):
        text.append(f"merges into: {v['base']} (" + ("its repo's base branch" if v.get("base_by") == "space" else "set for this task") + ")")
    if v.get("after_refs"):
        text.append("comes after: " + ", ".join(after_names))
    if v.get("review_rounds"):
        r = v["review_rounds"]
        from .overrides import rounds_words  # dmalis/shepherdr#617: who added each
        text.append(f"review rounds: {r['used']} of {r['of']} used" + (rounds_words(t) if r["added"] else "")
                    + (" (ready refused: out of rounds)" if v.get("review_out") else ""))
        last = r.get("last")
        if last and v.get("review_out"):
            text.append(f"last round ({(last.get('head') or '')[:7] or 'no commit'}): {last.get('text') or 'no words recorded'}")
        from .review_records import show_lines  # dmalis/shepherdr#4, #255: its reviewer's launch and own record
        text += show_lines(t)
        from . import review_slots  # dmalis/shepherdr#775: each reviewer as recorded, the line to quote
        told = review_slots.recorded(t)
        if told:
            v["review_recorded"] = told
            text.append(f"review as recorded: {told}")
    from .overrides import show_lines as override_lines  # dmalis/shepherdr#617: who set its own settings
    text += override_lines(t)
    if v.get("agents_md"):
        text.append(f"for AGENTS.md: {v['agents_md']}")
    if v.get("pr"):
        text.append(f"pull request: #{v['pr']['number']} {v['pr']['url']}")
    if v.get("why") and v["status"] == "needs":
        text.append(assistant_wait.why_line(v))
    if v.get("proof"):
        text.append(f"proof: {v['proof']['title']} ({v['proof']['id']})")
    if v.get("after_accept"):
        from .after_accept import describe
        text.append(f"when accepted: {describe(v['after_accept'])}")
    if v.get("archived"):
        text.append(f"archived: {time.strftime('%Y-%m-%d %H:%M', time.localtime(v['archived'] / 1000))} (still kept; writing to it brings it back)")
    for k in v["live"]:
        text.append(f"agent: {k['address']} {k['status'] or ''}")
    if v.get("prompt"):
        text.append("\n" + v["prompt"].strip())
    text.append("\n" + block)
    say(args, v, "\n".join(text))


class Held(Fail):
    """begin()'s `hold` said no right before its agent's launch: the task waits in the queue again, as it was."""


def begin(s, t, argv, space, parent=None, hold=None, by=None, pressed=None):
    """Starts the task's first agent. Returns its record. hold: for an automatic start, read right before the agent is
    launched, after its folder and worktree are made (dmalis/shepherdr#754: a provider's stop logged meanwhile): words
    put the task back in the queue, its plan kept, and raise Held with them. by, pressed: the person's own action that
    releases a provider's stop for this launch (launch_gate); the gate reads the stop again after the brief too, and a
    refusal there puts the task back the same way."""
    from .triage import start_refusal
    no = start_refusal(s, t)  # a queued run of Triage's schedule: its Pause and plugin hold when it starts (#235)
    if no:
        raise Fail(no)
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
    if t.get("mode") != "worktree" and s.loc["kind"] == "repo":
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
        return launch(s, t, argv, space, brief(s, t, parent, space, argv), parent=parent, setup=setup, by=by, pressed=pressed)
    except Refused as e:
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
        live = [k for k in map(detail, live_agents(s.key(t))) if agent_running(k)] or [a for a in [just_started(t)] if a]
        if live:
            raise Fail(f"{s.name(t)} is already running ({live[0]['address']}). Use switch or resume.")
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
        if not at and t["state"] == "scheduled" and not args.now:
            at = t.get("scheduled_for")
        # dmalis/shepherdr#745: a task it comes after that ended without merging held it: a start goes past that one
        anyway = [] if at or args.now else go_past(s, t)
        if at:
            # start --at / --in: it starts by itself then, as this start would now.
            schedule(s, t, at, plan)
            v = view(s, t)
            reason = "scheduled"
        # A queued task started again goes now, past a busy machine, but still after its --after tasks (#54: added
        # --after, it is queued already, its first start is as a To do one's, and a start stays harmless); other
        # tasks wait their turn unless --now was given.
        elif (reason := None if args.now else queue_reason(s, t, hold=first_start(t))):
            t["queued_at"] = (t["state"] == "queued" and t.get("queued_at")) or now()
            t["state"] = "queued"
            t.pop("scheduled_for", None)
            t["queue"] = plan
            s.dirty = True
            v = view(s, t)
        else:
            a = begin(s, t, argv, space, parent, by=by)
            v = view(s, t)
    # The scheduler starts queued tasks and tells the Assistant its tasks' news.
    try:
        ensure_scheduler(quiet=True)
    except Exception:
        pass
    if reason == "scheduled":
        say(args, v, f"{s.name(t)} is scheduled: {v['why']}. It starts by itself then.")
        return
    past = f" It no longer waits for {', '.join(anyway)}, which ended without merging." if anyway else ""
    if reason:
        say(args, {**v, "queued": True, "reason": reason, **({"anyway": anyway} if anyway else {})},
            f"{s.name(t)} is queued ({reason}). It starts by itself when it can.{past}")
        return
    out = {**v, "terminal": a["address"], "space": space, "parent": a.get("parent"), **({"anyway": anyway} if anyway else {})}
    text = f"{s.name(t)} started: {a['address']} in {folder_desc(t, s)}" + (f".{past}" if past else "")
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


def ready_words(args):
    """The ready summary in one line, refused past SUMMARY_MAX (as Shepherdr's) before anything
    changes; --details, any length, as written."""
    said = " ".join(str(args.summary or "").split())
    n = summary_length(said)
    if n > SUMMARY_MAX:
        raise Fail(f"That summary is {n} characters: write a shorter one, {SUMMARY_MAX} at most, in plain words on "
                   f"what the person now sees or can do (no file names, flags or jargon; a link doesn't count). Put the "
                   f"detail in --details \"…\" (a few short bullets in plain words, folded on its review card) or in your "
                   f"proof, then run ready again.")
    # #261, #443: GitHub refuses a pull request's title past PR_TITLE_MAX; the agent's own is refused here, before anything
    # changes, rather than by GitHub after the push
    title = " ".join(str(getattr(args, "pr_title", None) or "").split())
    if len(title) > PR_TITLE_MAX:
        raise Fail(f"That --pr-title is {len(title)} characters: GitHub takes {PR_TITLE_MAX} at most. Write a shorter one "
                   "(or --pr-title \"\" for the task's own title), then run ready again.")
    return said, str(args.details or "").strip()


def on_branch(t, wt):
    """#1194: ready works on the task's branch. HEAD on another branch (a part 2 made in the same worktree) would be
    neither pushed nor opened: the task's pull request is its branch's, so refused, saying which and how."""
    br = t.get("branch")
    ok, here, _ = git(wt, "symbolic-ref", "--quiet", "--short", "HEAD")
    if not br or (ok and here == br):
        return
    if not ok:
        # detached: fine at the branch's own tip (a check run), else work the branch doesn't hold
        if git(wt, "rev-parse", "HEAD")[1] == git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")[1]:
            return
        here = f"a detached commit ({git(wt, 'rev-parse', '--short', 'HEAD')[1]})"
    pr = t.get("pr") or {}
    has = f" (its pull request is #{pr['number']})" if pr.get("number") else ""
    raise Fail(f"HEAD is on {here}, not on this task's branch {br}{has}: ready pushes and opens only {br}. Put the work "
               f"on {br} (git switch {br}, then merge or cherry-pick it), or, for a second pull request, open it yourself "
               "and ask your Assistant for a task to track it (add --pr <its number>).")


def pr_words(t, args):
    """--pr-title / --pr-body / --draft (#1087, #1155): kept on the task; the pull request opens with them, and a later
    ready that gives them again changes the open one (github.pr_open). "" goes back to Shepherdr's own."""
    for k in ("pr_title", "pr_body"):
        v = getattr(args, k, None)
        if v is None:
            continue
        v = v.strip() if k == "pr_body" else " ".join(v.split())
        if v:
            t[k] = v
            t[f"{k}_new"] = True
        else:
            t.pop(k, None)
    if getattr(args, "draft", False):
        t["pr_draft"] = True


TOLD_MAX = 4000


def quiet_ready(args):
    """ready --nothing / --told "<text>" (3.2, steps 42 and 45): a schedule's run that changed nothing ends without
    review. --nothing: there was nothing to do; Done at once, no alert, no message (quiet: "nothing"). --told: it only
    had something to say; the same text goes to its space's chat and it is Done (quiet: "told", the text kept as told).
    A run that changed things is refused here: it goes through review and merging like any task."""
    told = " ".join(str(args.told).split()) if getattr(args, "told", None) is not None else None
    if getattr(args, "nothing", False) and told is not None:
        raise Fail("Say --nothing or --told, not both.")
    if told is not None and not told:
        raise Fail("--told takes what you have to say: ready --told \"<the text, as the person should read it>\".")
    if told and len(told) > TOLD_MAX:
        raise Fail(f"That is {len(told)} characters: say it in {TOLD_MAX} at most (the rest belongs in an artifact).")
    with open_store(args) as s:
        t = s.find(args.id)
        ref = s.ref(t)
        if t["state"] == "done":
            raise Fail(f"{s.name(t)} is already done.")
        if not t.get("automation"):
            # dmalis/shepherdr#215: the whole command, as its brief would give it, never only the flag's name
            raise Fail(f"{s.name(t)} wasn't started by a schedule: --nothing and --told are for a schedule's run. Hand it in "
                       f"like any task: `{own_path()} ready {ref} --folder {shlex.quote(s.loc['folder'])} --summary \"<what the "
                       "person now sees or can do>\"`, with --details \"<the rest, one - bullet per line>\" if there is more "
                       "to say (and --proof <its id> when your Settings block asks for proof).")
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        changed = None
        if wt and os.path.isdir(wt):
            if git(wt, "status", "--porcelain", "--untracked-files=no")[1]:
                changed = f"{wt} has uncommitted changes"
            elif t.get("start") and not in_base(s, t):
                changed = f"its branch {t.get('branch')} has commits of its own"
        elif not wt and t.get("folder_start") and not unchanged_folder(s, t):
            changed = f"{s.loc['folder']} changed since it started"
        if changed:
            # dmalis/shepherdr#380: the whole command, and where the words it meant to tell go
            raise Fail(f"{s.name(t)} changed things ({changed}): a run that changed things is reviewed like any task. Hand it in "
                       f"with `{own_path()} ready {ref} --folder {shlex.quote(s.loc['folder'])} --summary \"<what the person now "
                       "sees or can do>\"`, and what you would have told in --details \"<one - bullet per line>\" (and --proof "
                       "<its id> when your Settings block asks for proof). Or undo the changes first.")
        t["quiet"] = "told" if told else "nothing"
        if told:
            t["told"] = told
            t["summary"] = fit(told, SUMMARY_MAX)
        else:
            t.pop("told", None)
            t["summary"] = "Nothing to do"
        for k in ("attention", "attention_at", "handed_at", "fix_requested", "progress", "review_out", "back", "merge_failed"):
            t.pop(k, None)
        clear_stopped(t)
        t["nothing_to_merge"] = True
        finish(s, t, even_if_busy=True, quiet=True)
        v = view(s, t)
    say(args, v, f"{s.name(t)} is done: " + ("told the person in its space's chat." if told else "nothing to do.") + " End your turn.")


def cmd_ready(args):
    own_core_check()
    pr_body_file.take(args)   # dmalis/shepherdr#692: --pr-body-file read; a path given as --pr-body refused
    if getattr(args, "nothing", False) or getattr(args, "told", None) is not None:
        return quiet_ready(args)
    said, details = ready_words(args)
    with open_store(args) as s:
        t = s.find(args.id)
        before = json.loads(json.dumps(t))   # dmalis/shepherdr#581: as saved, should GitHub refuse its description
        me = os.environ.get("HC_TERMINAL_ID")
        if me and any(a["address"] == me for a in t["agents"]):
            refresh_sessions(s, t, [k for k in live_agents(s.key(t)) if k["address"] == me])
        if t["state"] == "done":
            # dmalis/shepherdr#48: merged, its agent committed more after a message: offered as a follow-up
            if not t.get("merged"):
                raise Fail(f"{s.name(t)} is already done.")
            got = after_merge.record(s, t, ask=True)
            s.save()
            raise Fail(after_merge.ready_words(s, t, got, getattr(args, "pr", None)))
        from .sync_run import refusal  # dmalis/shepherdr#738: a sync run opens no pull request of its own
        sync_says = refusal(s, t)
        if sync_says:
            raise Fail(sync_says)
        # dmalis/shepherdr#398: before the collision's words, which say what a rebase does to the rounds left
        brief_rounds.apply(t, t.get("prompt"))  # dmalis/shepherdr#215: a task added before, its brief's rounds too
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        pr = t.get("pr") or {}
        if pr.get("from_base") or (pr.get("branch") and (not pr.get("taken") or pr["branch"] == t.get("base"))):
            t.pop("pr")  # Older versions took another branch's PR without being asked.
            for k in ("pr_note", "merge_queued"):
                t.pop(k, None)
        merged_pr = None
        if wt and os.path.isdir(wt):
            if git(wt, "status", "--porcelain", "--untracked-files=no")[1]:
                raise Fail(f"{wt} has uncommitted changes. Commit them, then run ready again.")
            from .pr_elsewhere import off_branch  # dmalis/shepherdr#401: work on another branch, handed in as its own task
            elsewhere = off_branch(s, t, wt, getattr(args, "pr", None))
            if elsewhere:
                raise Fail(elsewhere)
            on_branch(t, wt)
            ok, t["head"], err = git(wt, "rev-parse", "HEAD")
            if not ok or not t["head"]:
                # dmalis/shepherdr#388: an unreadable HEAD was kept as "" and refused as "this task's work isn't reviewed"
                raise Fail(f"Ready couldn't read the newest commit in {wt} (git rev-parse HEAD: {err or 'no answer'}). "
                           "Fix that, then run ready again.")
            # dmalis/shepherdr#730, asked once: a review round still due is said up front, before the fetch and GitHub
            from .landing import ready_first
            first = None if stack.stacked(t) else ready_first(s, t, wt, t["head"])
            if first:
                from .review_proof import remember   # its --proof, for its reviewer's packet, as a later refusal keeps it
                remember(s, t, getattr(args, "proof", None))
                early = Fail(first)
                early.save_store = True   # kept as a refusal below keeps it: its HEAD, its proof
                raise early
            # and a landing decision ahead is said now too, before the slow checks; the checks still gate the hand-in
            from .landing import next_words
            ahead = None if stack.stacked(t) else next_words(s, t, t["head"], at_ready=True)
            if ahead:
                print(f"{s.name(t)}: {ahead}", file=sys.stderr, flush=True)
            # #1403: its base, another task's branch, merged (squash too, its branch maybe deleted): it moves onto that
            # branch's base first, only its own commits rebased there, rather than a pull request into a branch that's gone
            gone = stack.merged_base(s, t) if stack.stacked(t) and not (t.get("pr") or {}).get("number") else None
            moved = restack(s, t, gone["into"], gone["tip"], gone["how"], args) if gone else {}
            if moved.get("rebased"):
                t["head"] = moved["rebased"]
            unmoved = (stack.lead(s, t, moved, gone["how"]).capitalize()[:1] + stack.lead(s, t, moved, gone["how"])[1:] + ", but its branch couldn't be rebased there by "
                       f"Herdr (" + (f"conflicts in {', '.join(moved['conflict'][:8])}" if moved.get("conflict") else moved["todo"]) +
                       f"). In {wt}: `git fetch`, then `{moved['command']}` (it replays only your own commits), resolve any "
                       "conflicts, run the checks, commit, and run ready again.") \
                if moved.get("conflict") or moved.get("todo") else None
            number = getattr(args, "pr", None)
            if number is not None:
                merged_pr = take_pr(s, t, number, ready=True)
            words_before = {k: t[k] for k in ("pr_title", "pr_title_new", "pr_body", "pr_body_new", "pr_draft") if k in t}
            pr_words(t, args)
            undo_issues = issue_link.take(t, getattr(args, "issue", None))  # dmalis/shepherdr#298: the issues its pull request names
            own_work(s, t)
            # SHEP-320: other tasks run in parallel and may have merged meanwhile: a branch that conflicts with its
            # base's newest is refused here, with what collided, rather than at its merge. Behind but clean passes.
            c = collision(s, t, fetch=True) if t.get("start") and not unmoved and not merged_pr else None
            collides = (f"{s.name(t)}'s branch conflicts with {c['ref']}, which moved on since it started"
                        + (f" ({', '.join(c['by'][:3])} merged)" if c["by"] else "") + f". {collision_words(c, s, t)} "
                        "Then commit and run ready again.") if c else None
            # dmalis/shepherdr#260: commits of its base that aren't on GitHub would go out with its pull request: refused
            # here, its task still Working, nothing pushed (pr_push() refuses them too)
            held = None if collides or unmoved or merged_pr or not t.get("start") or in_base(s, t) or not github(s) \
                else unpublished(s, t)
            holds = unpublished_words(s, t, held) if held else None
            # feedback a76d11cd87: a repo that requires it refuses a pull request naming no issue, before anything is pushed
            unlinked = None if collides or unmoved or holds or merged_pr or (t.get("start") and in_base(s, t)) else \
                issue_link.refusal(s, t, github(s), shlex.quote(s.loc["folder"]), gh)
            if unlinked:
                # A4 round 5: refused for naming no issue, it keeps the description it had (which may be what named it)
                for k in ("pr_title", "pr_title_new", "pr_body", "pr_body_new", "pr_draft"):
                    t.pop(k, None)
                t.update(words_before)
        else:
            collides = unmoved = holds = unlinked = undo_issues = None
            if getattr(args, "pr", None):
                if not wt:
                    raise Fail("--pr is for tasks in a worktree; this one works in the folder itself.")
                merged_pr = take_pr(s, t, args.pr, ready=True)
                if not merged_pr:
                    raise Fail("The worktree is gone. Restore it before saying ready with an open pull request.")
        # dmalis/shepherdr#48: its own pull request merged before, its branch has commits since (reopened, or worked on
        # after it): done again, never a second pull request (Working again for good), nor a rebase onto what merged it;
        # what came after is offered as a follow-up
        after = after_merge.merged_before(s, t) if wt and os.path.isdir(wt) and t.get("start") and not merged_pr else None
        if after is not None:
            if undo_issues:
                undo_issues()
            s.save()
            raise Fail(after_merge.ready_words(s, t, after))
        from . import review_records  # dmalis/shepherdr#4: its reviewer's own verdict on the final commit
        from . import vision  # dmalis/shepherdr#581: while its start's vision is used, its answers are required
        # a ready again with no --vision (a hand-back's command as it is): the last hand-in's answers, said below
        last = vision.last_answers(t, getattr(args, "vision", None))
        reused = None
        if last:
            also = ", summary and details" if not (said or details) else "" if said else " and summary"
            reused = f"{s.name(t)}: reused the vision answers{also} of its last hand-in; give --vision to change them."
        refused = unmoved or collides or holds or unlinked or vision.ready_refusal(
            s, t, getattr(args, "vision", None), own_path(), shlex.quote(s.loc["folder"])) or (
            review_records.refusal(s, t, wt, review_refusal, carried_over) if review_records.on(t) else review_refusal(s, t, wt))
        # dmalis/shepherdr#775: its hand-in never tells its review other than as recorded
        from . import review_slots
        refused = refused or (review_slots.told_wrong(t, s.name(t), [said, details]) or "").replace(
            "Nothing was sent.", "Nothing was handed in: run ready again with its review as recorded.") or None
        # dmalis/shepherdr#388: its worktree gone with work of its own: kept as it is, as when refused (below: merged
        # already, else said that the worktree is gone), never its attention, fix asked for and progress cleared
        gone_tree = bool(wt) and not os.path.isdir(wt) and not (t.get("start") and in_base(s, t))
        from .review_proof import remember   # dmalis/shepherdr#678: its --proof, for its reviewer's packet, refused too
        remember(s, t, getattr(args, "proof", None))
        if refused or gone_tree:
            # Kept (the task's line says why it waits); refused after the store is saved.
            if undo_issues:
                undo_issues()  # A4 round 2: a refused ready's --issue is not kept
            s.dirty = True
        else:
            if last:
                # the last hand-in that went through: never the words of one cut off after its save (review round 1)
                t["vision_answers"] = last
                # its details with the vision lines it added to them (vision_note), so they are swapped, never doubled
                for k in () if said else ("summary",) if details else ("summary", "details", "vision_note"):
                    had = vision.confirmed(t, k)
                    if had is vision.NONE:
                        t.pop(k, None)
                    else:
                        t[k] = had
            if said:
                t["summary"] = said
                # A new summary brings its own details (or none): an older one's would be stale.
                if details:
                    t["details"] = details
                else:
                    t.pop("details", None)
            elif details:
                t["details"] = details
            from .review_without import with_note
            if with_note(t.get("details"), t) != t.get("details"):
                t["details"] = with_note(t.get("details"), t)   # dmalis/shepherdr#548: the card says no review ran
            from . import review_decide   # dmalis/shepherdr#558: and names a must-fix moved to a follow-up
            if review_decide.with_note(t.get("details"), t) != t.get("details"):
                t["details"] = review_decide.with_note(t.get("details"), t)
            from . import landing   # dmalis/shepherdr#730: a ban flag its Assistant decided, on the card and in news
            banned = landing.with_ban_note(s, t, t.get("details"))
            if banned != t.get("details"):
                t["details"] = banned
            if banned and landing.ban_said(s, t):
                t["ban_landed"] = landing.ban_said(s, t)
            else:
                t.pop("ban_landed", None)
            vision.keep_answers(t, getattr(args, "vision", None))  # dmalis/shepherdr#581: its answers, who checked them
            seen = vision.with_note(s, t, t.get("details"))   # once: it swaps an earlier hand-in's lines for these
            if seen != (t.get("details") or ""):
                t["details"] = seen
            # Its proof artifact (--proof <id>, else its newest one titled "... · Proof"), linked from
            # the person's Accept card.
            proof = find_proof(s, t, getattr(args, "proof", None))
            if proof:
                t["proof"] = proof
            else:
                t.pop("proof", None)
            asked = next((x["value"] for x in task_settings(s, t) if x["label"] == "Proof"), False)
            note = " ".join(str(args.agents_md or "").split())
            if note:
                # "For AGENTS.md": what the next agent would need about setting up or testing this
                # repo; the Assistant decides whether it goes into the repo's AGENTS.md.
                t["agents_md"] = note[:300]
            for k in ("attention", "attention_at", "handed_at", "fix_requested", "progress", "retry", "review_out", "back", "merge_failed",
                      "merge_failed_at"):
                t.pop(k, None)
            clear_stopped(t)
            # Its agents' turns now: a later turn of theirs takes it back to work (busy_again()).
            t["ready_turns"] = ready_turns(live_agents(s.key(t)))
            # dmalis/shepherdr#635: this hand-in's own mark, so a refused one never rolls back a newer one saved meanwhile
            t["ready_try"] = os.urandom(6).hex()
            s.dirty = True
        # dmalis/shepherdr#581, #635: as saved before, and what this hand-in wrote; saved with what the last hand-in that
        # went through said (its ready_base), for a refusal to put back
        handed = vision.handed_in(before, t, mark=not (refused or gone_tree))
    if refused:
        raise Fail(refused)
    def tell(v, words):   # review round 1: said only once this hand-in went through
        if reused:
            print(reused, file=sys.stderr, flush=True)
        say(args, v, words)
    saved = AfterSave(open_store(args))   # dmalis/shepherdr#370: its Feedback ties only once this hand-in is saved
    with saved as s:
        t = s.find(args.id)
        superseded(t, handed["wrote"].get("ready_try"))   # dmalis/shepherdr#635: a newer ready saved meanwhile
        # Its review is the agent's own, as its brief's Settings block says (shepherdr-task starts no
        # reviewers). A worktree branch with nothing beyond its base (none of its own, or only its
        # base caught up with: a research or artifact-only task) still waits in Ready for the
        # person's Accept, its summary, details and artifacts on the card (SHEP-96); no pull request,
        # and Accept just marks it done and cleans up its worktree.
        if wt and t.get("start") and not merged_pr and in_base(s, t) and not merged_here(s, t):
            t["nothing_to_merge"] = True
        else:
            t.pop("nothing_to_merge", None)
        # Its work already in its base (SHEP-59: its pull request squash-merged, or nothing left to
        # merge): done at once, never a second pull request.
        gone = merged_pr
        if gone is None and wt and t.get("start") and not t.get("nothing_to_merge"):
            gone = already_merged(s, t)
        if gone is not None:
            t.pop("ready_base", None)   # dmalis/shepherdr#635: merged, nothing to roll back to
            t["merged"] = True
            if gone:
                watch_main(s, t, (gone.get("mergeCommit") or {}).get("oid"))
                update_main(s, t)
            finish(s, t, even_if_busy=True)
            # merged: only a pull request confirmed merged here (gone); "its work is already in main" keeps the task's issues
            pr_merged = bool(gone) and (t.get("pr") or {}).get("number") == gone.get("number")
            saved.then.append(lambda: feedback_tie_at_ready(s, t, merged=pr_merged))
            v = view(s, t)
            how = f"pull request #{gone['number']} is merged" if gone else f"its work is already in {t.get('base') or 'main'}"
            tell(v, f"{s.name(t)}: {how}; done.")
            return
        if wt and not os.path.isdir(wt) and not t.get("nothing_to_merge"):
            # #1426: its worktree removed (after a merge, say) and its work not in its base: said, never a pull request
            # or a merge from a folder that isn't there.
            main, br, base = s.loc["folder"], t.get("branch"), t.get("base") or "main"
            q = shlex.quote
            has = br and git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")[0]
            raise Fail(f"{s.name(t)}'s worktree {wt} is gone, and its work isn't in {base}. "
                       + (f"Bring it back (git -C {q(main)} worktree add {q(wt)} {br}), then run ready again." if has else
                          f"Its branch {br} is gone too: nothing is left here to merge. Tell the person."))
        policy = merge_policy(s, t)
        left = left_files(wt) if t.get("nothing_to_merge") else []
        if left:
            t["left_files"] = left[:20]
        else:
            t.pop("left_files", None)
        if closes_alone(t, policy):
            t.pop("ready_base", None)
            # Nothing to merge, and Merge says no one needs to look (waits.py): done now, no card and no alert; its
            # Assistant hears what it found (news.py's done line).
            t["ready_at"], t["closed_alone"] = now(), policy
            for k in ("review", "auto_merge", "waits_why"):
                t.pop(k, None)
            finish(s, t, even_if_busy=True, quiet=True)
            saved.then.append(lambda: feedback_tie_at_ready(s, t))
            v = view(s, t)
            tell(v, closed_words(s, t, policy))
            return
        try:
            msg = finalize(s, t)
        except (Unsaid, issue_link.Unlinked) as e:
            raise vision.unsaved(s, t, handed, e) or e   # dmalis/shepherdr#581, #635: nothing of this hand-in kept
        t.pop("ready_base", None)   # dmalis/shepherdr#635: this hand-in went through: the one a later refusal goes back to
        if not msg.startswith(f"{s.name(t)} {READY_BUT}"):
            saved.then.append(lambda: feedback_tie_at_ready(s, t))
        # Its own background work still running (SHEP-148): the task shows Working until it ends.
        # #1093: named, and Codex's only while something of its own really runs (ended ones never listed)
        mine = next((k for k in live_agents(s.key(t)) if k.get("address") == me), None) if me else None
        jobs, log = own_jobs(t, mine) if mine else ({}, None)
        if jobs and t["state"] == "ready":
            names = job_names(log, sorted(jobs, key=jobs.get))
            msg += (f" {len(jobs)} background job{'s' if len(jobs) > 1 else ''} of yours still run{'' if len(jobs) > 1 else 's'} "
                    f"({', '.join(names[:6])}{', …' if len(names) > 6 else ''}): the task shows Working until they end, then Ready. "
                    "Stop any you don't need (a server, a watcher).")
        if proof:
            msg += f" Proof: {proof['title']}."
        elif t.get("proof_held"):
            msg += " No proof artifact found, and your Settings block asks for one." + proof_hold.TOLD
        elif asked:
            msg += (" No proof artifact found, and your Settings block asks for one: publish it (shepherdr-artifact), "
                    "then run ready again with --proof <its id>.")
        v = view(s, t)
    tell(v, msg)
    if msg.startswith(f"{s.name(t)} {READY_BUT}"):
        sys.exit(1)  # its push or pull request failed: not ready the way it meant (#795)


REVIEWED = ("report", "pass", "changes")  # a recorded review round (report: the agent's own reviewed)


class AfterSave:
    """dmalis/shepherdr#370: a task list whose `then` steps run only once its save went through (never on a refusal,
    an error or a save that failed: what the list didn't keep, nothing else records)."""

    def __init__(self, store):
        self.store, self.then = store, []

    def __enter__(self):
        return self.store.__enter__()

    def __exit__(self, kind, *rest):
        out = self.store.__exit__(kind, *rest)   # a failed save raises here: no step runs
        if kind is None:
            for step in self.then:
                step()
        return out


def feedback_tie_at_ready(s, t, merged=False):
    """dmalis/shepherdr#370: a hand-in that went through and was saved (a pull request, already merged, or nothing to
    merge) ties the Feedback rows its brief names to it and its one issue (merged: as its pull request's description on
    GitHub says); never in ready's way (the Assistant can still tie them)."""
    try:
        from .feedback_tie import at_ready
        at_ready(s, t, github(s), gh, merged=merged)
    except Exception:
        pass


def rounds_used(t):
    # dmalis/shepherdr#423: a round on an artifact (a task with no commit of its own, research_review.py) is no round of
    # its code: it neither spends its rounds nor clears ready for commits made after it
    # dmalis/shepherdr#5: the final check (review_records.py) is one more record, never one of its rounds
    return sum(1 for r in t.get("reviews") or [] if r.get("result") in REVIEWED and not r.get("no_commit") and not r.get("final"))


def artifact_rounds(t):
    return sum(1 for r in t.get("reviews") or [] if r.get("result") in REVIEWED and r.get("no_commit"))


def review_refusal(s, t, wt):
    """Why ready is refused for review (as Shepherdr's: `ready` waits for a review of the final
    commit), or None. Only tasks whose brief taught `reviewed` (review_gate) and whose Settings
    block says Review: on. A worktree task's final commit must be one a round was recorded on; a
    task in the folder itself needs a round recorded since it started. #1557: once all its rounds are used, ready takes
    the final commit unreviewed (the fix of the last findings): the number of rounds is what the person asked for, and
    its agent says on the card that the last fix wasn't reviewed again. Only the person adds a round (review-more)."""
    on, rounds = review_limits(s, t)
    if not on or not t.get("review_gate"):
        return None
    if wt and t.get("start") and in_base(s, t):
        return None  # no commits of its own: nothing to review (nothing to merge)
    if not wt and t.get("folder_start") and unchanged_folder(s, t):
        return None  # in the folder itself, and it changed nothing (#744: a run that only reads)
    if rounds_used(t) >= rounds:
        return None  # #1557: all rounds used: ready takes it, the last fix unreviewed (its agent says so on the card)
    if wt and not os.path.isdir(wt):
        return None  # dmalis/shepherdr#388: its worktree is gone: ready says that (cmd_ready), never "isn't reviewed"
    revs = rounds_this_run(t)
    head = t.get("head") if wt else None
    if (any(r.get("head") == head for r in revs) if wt else bool(revs)):
        return None
    heads = {r.get("head") for r in revs if r.get("head")}
    if wt and head and head in moved_reviewed(t, heads):
        return None  # dmalis/shepherdr#388: Herdr's own rebase of a reviewed commit onto a new base (stack.move)
    if wt and head and carried_over(s, t, wt, heads, head):
        return None
    ref, ht, folder = s.ref(t), own_path(), shlex.quote(s.loc["folder"])
    what = f"your final commit {head[:7]}" if head else "this task's work"
    seen = sorted({r["head"][:7] for r in revs if r.get("head")}) if wt else []
    if seen:
        what += f" (rounds are recorded on {', '.join(seen)})"
    # #1116: a round after an earlier one reviews what changed since the newest reviewed commit still on this branch,
    # never the whole task again (its reviewer found fresh nits in code it had passed)
    last = next((r["head"] for r in reversed(revs) if wt and r.get("head")
                 and git(wt, "merge-base", "--is-ancestor", r["head"], head or "HEAD")[0]), None)
    # dmalis/shepherdr#398: the newest round's commit rebased away (onto the base, as Herdr asked): its range-diff
    delta = review_rebase.since_words(s, t, wt, revs, head) or ((
        f" Since round on {last[:7]}, have only what changed reviewed (git diff {last[:7]}..HEAD, and any merge's "
        "conflict resolutions), with that round's findings.") if last else "")
    # dmalis/shepherdr#388: the round is recorded right after the review, on the commit the reviewer read, never after
    # a fix (a plain `reviewed` then would stamp the unseen fix as reviewed)
    return (f"Review is on and {what} isn't reviewed.{checked_words(wt, head, revs)} Have your HEAD reviewed as your brief "
            f"says and record the round right after the review, before you commit any fix: `{ht} reviewed {ref} --folder "
            f"{folder} --report \"<findings, a line>\"` (it records your HEAD, the commit the reviewer read; committed since? "
            f"add `--commit <the commit the reviewer read>`). Then fix what must be fixed and run ready again.{delta} "
            f"{rounds - rounds_used(t)} of {rounds} rounds left.")


def moved_reviewed(t, heads):
    """dmalis/shepherdr#388: the commits Herdr's own rebases (stack.move: its base task merged) made from a reviewed
    commit, along a chain of moves: the same reviewed work on a new base, its review kept."""
    got, moves = set(heads), [m for m in t.get("moved_heads") or [] if isinstance(m, dict)]
    for m in moves:
        if m.get("from") in got and m.get("to"):
            got.add(m["to"])
    return got - set(heads)


def checked_words(wt, head, revs):
    """dmalis/shepherdr#388: what ready checked and what it found, for its refusal: the commit it expected a round on
    (HEAD, and where), and the commit the newest round is on (how far behind HEAD, or off its branch)."""
    if not wt:
        return ""
    if not head:
        return f" Ready couldn't tell which commit is your HEAD in {wt}, so no round counts."
    on = f" Ready checked your HEAD, {head[:7]} in {wt}"
    last = next((r for r in reversed(revs) if r.get("head")), None)
    if not last:
        return on + ": no round is recorded yet."
    ok, n, _ = git(wt, "rev-list", "--count", f"{last['head']}..{head}")
    behind = git(wt, "merge-base", "--is-ancestor", last["head"], head)[0]
    how = (f", {n} commit{'' if n == '1' else 's'} before it" if behind and ok and n.isdigit()
           else ", not on this branch any more (rebased or reset since)" if not behind else "")
    return on + f": the newest round (round {last.get('round', len(revs))}) is on {last['head'][:7]}{how}."


def work_tree(s, t, folder=None):
    """#1443: where a task's work is, and the ref of its newest commit there: (path, ref). A worktree task's own
    worktree; else the worktree its branch is checked out in (or the branch itself, checked out nowhere); else, for a
    task in the folder itself, the worktree of this repo the caller works in (its --folder or current folder: a worker
    that made its own worktree and branch), else the folder. (None, None) outside a git repo."""
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if wt and os.path.isdir(wt):
        return wt, "HEAD"
    if s.loc["kind"] != "repo":
        return None, None
    main = s.loc["folder"]
    trees = worktree_list(main)
    br = t.get("branch") if t.get("mode") == "worktree" else None
    if br:
        tree = next((w for w in trees if w["branch"] == br), None)
        if tree:
            return tree["path"], "HEAD"
        if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{br}")[0]:
            return main, f"refs/heads/{br}"
    if not br:
        others = [os.path.realpath(w["path"]) for w in trees if os.path.realpath(w["path"]) != os.path.realpath(main)]
        for p in (folder, os.getcwd()):
            if not p:
                continue
            p = os.path.realpath(os.path.expanduser(p))
            inside = [w for w in others if p == w or p.startswith(w.rstrip(os.sep) + os.sep)]
            if inside:
                return max(inside, key=len), "HEAD"
    return main, "HEAD"


def work_words(s, where, ref):
    """The branch (or commit) a work_tree is on, and where, for what reviewed says."""
    if ref != "HEAD":
        return f"{ref[len('refs/heads/'):] if ref.startswith('refs/heads/') else ref}, not checked out"
    ok, br, _ = git(where, "symbolic-ref", "--quiet", "--short", "HEAD")
    on = br if ok else f"a detached commit ({git(where, 'rev-parse', '--short', 'HEAD')[1]})"
    return on if where == s.loc["folder"] else f"{on} in {where}"


def unchanged_folder(s, t):
    """A task in the folder itself left it as it started: on the same commit, nothing tracked changed. #1443: never
    when its work is in another worktree (a worker that made its own): the folder is unchanged, its work isn't."""
    folder = s.loc["folder"]
    if work_tree(s, t)[0] != folder:
        return False
    ok, head, _ = git(folder, "rev-parse", "HEAD")
    clean, changed, _ = git(folder, "status", "--porcelain", "--untracked-files=no")
    if not (ok and clean and not changed):
        return False
    if head == t["folder_start"]:
        return True
    # dmalis/shepherdr (Needs you only when it's yours): other tasks' merges fast-forward the folder meanwhile
    # (update_main()): unchanged when it only moved forward, on its branch, to commits its branch's upstream already has
    # (merged there by others). A move back, another branch, or a commit only it has (pushed elsewhere or not) is a change.
    ok_b, start_branch, _ = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    ok_u, upstream, _ = git(folder, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if not (ok_b and ok_u and upstream and start_branch != "HEAD"):
        return False
    if t.get("folder_branch") and t["folder_branch"] != start_branch:
        return False
    if not git(folder, "merge-base", "--is-ancestor", t["folder_start"], "HEAD")[0]:
        return False
    mine_ok, mine, _ = git(folder, "rev-list", f"{t['folder_start']}..HEAD", "--not", upstream)
    return mine_ok and not mine.strip()


def rounds_this_run(t):
    return [r for r in t.get("reviews") or [] if r.get("result") in REVIEWED and (r.get("at") or 0) >= (t.get("started") or 0)
            and not r.get("no_commit")]  # dmalis/shepherdr#423: an artifact's round never clears its code


def carried_over(s, t, wt, reviewed, head):
    """A reviewed commit's review still holds for head: only clean merges of the base since (#741), or the same
    changes of its own against the base as a reviewed commit (#1178: a merge or rebase on a newer base that left the
    task's own diff as it was reviewed, whatever git's merge machinery made of it)."""
    return base_merges_only(s, t, wt, reviewed, head) or same_own_changes(s, t, wt, reviewed, head)


def own_diff(wt, base, commit):
    """The commit's own changes against base (from where they part): each file's header and the lines it adds and
    takes away, without line numbers or the unchanged lines around them (a newer base moves those); None when
    unknown."""
    ok, fork, _ = git(wt, "merge-base", base, commit)
    if not ok or not fork:
        return None
    ok, out, _ = git(wt, "diff", "--no-color", "--no-ext-diff", "--no-renames", "--binary", "--full-index", fork, commit)
    if not ok:
        return None
    return "\n".join(ln for ln in out.split("\n") if not ln.startswith(("index ", "@@ ", " ")) and ln != "")


def same_own_changes(s, t, wt, reviewed, head):
    """#1178: head adds and takes away exactly the lines a reviewed commit did, each against the base (here or on its
    remote): the review covers it, also after a merge whose conflicts were resolved keeping both sides. A resolution
    that changed the task's own lines or dropped the base's, or anything of its own since, differs."""
    main, base = s.loc["folder"], t.get("base") or "main"
    for b in (f"refs/remotes/{remote_of(main)}/{base}", base):
        if not git(wt, "rev-parse", "--verify", "--quiet", f"{b}^{{commit}}")[0]:
            continue
        mine = own_diff(wt, b, head)
        if not mine:
            continue   # unknown, or nothing of its own to compare (empty commits say nothing)
        for r in list(reviewed)[-10:]:
            if own_diff(wt, b, r) == mine:
                return True
    return False


def base_merges_only(s, t, wt, reviewed, head):
    """#741: everything after a reviewed commit (along the branch's first parents) is clean merges
    from its base branch (here or on its remote): each merge's other parent is in the base, and its
    tree is exactly what git's own merge of its two parents gives. Nothing of its own to review; a
    merge with conflicts, or with anything changed beyond the plain merge, still needs a round."""
    main, base = s.loc["folder"], t.get("base") or "main"
    bases = [base, f"refs/remotes/{remote_of(main)}/{base}"]
    c = head
    for _ in range(100):
        if c in reviewed:
            return c != head
        ok, line, _ = git(wt, "rev-list", "--parents", "-n", "1", c)
        parts = line.split() if ok else []
        if len(parts) != 3:
            return False  # a commit of its own (or an octopus): reviewed as usual
        _, first, other = parts
        if not any(git(wt, "merge-base", "--is-ancestor", other, b)[0] for b in bases):
            return False
        ok, tree, _ = git(wt, "merge-tree", "--write-tree", first, other)
        if not ok or not tree or tree.split()[0] != git(wt, "rev-parse", f"{c}^{{tree}}")[1]:
            return False
        c = first
    return False


def cmd_reviewed(args):
    """A task's agent records one review round of its current commit (its own review: a helper agent
    it started as its hc child, as its brief says). Uses one of its Review rounds; `ready` then accepts that
    commit. Out of rounds it is refused: ready then takes the fix unreviewed (#1557); only the person adds a round."""
    own_core_check()
    pr_body_file.take(args)   # dmalis/shepherdr#692: --pr-body-file read; a path given as --pr-body refused
    from .review_records import cmd_reviewed as from_reviewer
    if from_reviewer(args):
        return  # dmalis/shepherdr#4: Herdr starts the reviewer and records its own answer (review_records.py)
    for flag, name in (("without", "--without"), ("pr_body", "--pr-body"), ("answer", "--answer"),
                       ("go_ahead", "--go-ahead")):
        if getattr(args, flag, None) is not None:
            raise Fail(f"{name} is only for a task whose brief says Herdr starts its reviewer; this one records its "
                       "rounds as its brief says.")
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}).")
        on, rounds = review_limits(s, t)
        if not on:
            raise Fail(f"Review is off for {s.name(t)}: there is no round to record.")
        used = rounds_used(t)
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        head = None
        # #1443: the task's own branch wherever it is checked out, never just the folder's HEAD
        where, ref = work_tree(s, t, getattr(args, "folder", None))
        # dmalis/shepherdr#423, #464: no commit of its own (a research task): its artifact's round, never the folder's HEAD
        from .research_review import round_on, words as round_words
        art = round_on(s, t, wt, args, where)
        named = getattr(args, "commit", None)
        if art is not None:
            used = artifact_rounds(t)  # its own count: they never spend, nor clear, the rounds of a commit
        elif named:
            # The commit the round reviewed (#797), fixes perhaps committed since: one on this branch.
            ok, head, _ = git(where, "rev-parse", "--verify", "--quiet", f"{named}^{{commit}}") if where else (False, "", "")
            if not ok or not head:
                raise Fail(f"--commit {named} isn't a commit here.")
            if not git(where, "merge-base", "--is-ancestor", head, ref)[0]:
                raise Fail(f"--commit {named} isn't on this task's branch ({work_words(s, where, ref)}: its newest commit "
                           f"or before it). If its work is on another branch, point the task at it first: shepherdr-task edit "
                           f"{s.ref(t)} --branch <that branch>.")
        elif where and ref == "HEAD" and where != s.loc["folder"]:
            head = git(where, "rev-parse", "HEAD")[1]
            if git(where, "status", "--porcelain", "--untracked-files=no")[1]:
                # dmalis/shepherdr#271: still refused (fixes made while the reviewer ran: a commit made then would be
                # stamped as reviewed), but with the one command that records the commit the reviewer read
                raise Fail(f"{where} has uncommitted changes, so Herdr can't tell which commit the reviewer read. If it "
                           f"read your HEAD, {head[:7]}, record it with `{own_path()} reviewed {s.ref(t)} --folder "
                           f"{shlex.quote(s.loc['folder'])} --commit {head[:7]} --report {shlex.quote(args.report or '')}` "
                           "(your uncommitted changes aren't in it); if you committed since the review started, name the "
                           "commit it read instead.")
        elif where:
            head = git(where, "rev-parse", ref)[1] or None
        heads = {r.get("head") for r in rounds_this_run(t) if r.get("head")}
        if wt and head and head not in heads and os.path.isdir(wt) and carried_over(s, t, wt, heads, head):
            # #1178: a clean merge of the base (or the same changes on a newer base) after a reviewed commit: the review
            # holds, and no round is spent on it (agents out of rounds waited for review-more on every merge of main)
            say(args, {**view(s, t), "round": used, "rounds": rounds, "carried": True},
                f"{s.name(t)}: commit {head[:7]} only adds the base branch to a reviewed commit: its review holds, no round "
                "used. Say ready.")
            return
        if used >= rounds:
            raise Fail(f"All {rounds} review rounds of {s.name(t)} are used: that is the number the person asked for, so no "
                       "more review. Fix what the last round found at or above Must fix, commit, and say ready, writing on "
                       "the card (its details) that the last fix wasn't reviewed again.")
        from .vision import SEEN, seen_by_worker  # dmalis/shepherdr#623: the vision answers this round checked
        seen = seen_by_worker(t, getattr(args, "vision", None))
        from .review_log import report_kept  # dmalis/shepherdr#739: its lines kept, so its verdict reads as written
        text = report_kept(args.report)
        t.setdefault("reviews", []).append({"round": used + 1, "result": "report", "text": text, "at": now(), "head": head,
                                            "by": os.environ.get("HC_TERMINAL_ID"), **(art or {}),
                                            **({SEEN: seen} if seen else {})})
        t.pop("review_out", None)
        s.dirty = True
        v = view(s, t)
    on_what = round_words(art) if art is not None else f" for commit {head[:7]} ({work_words(s, where, ref)})" if head else ""
    say(args, {**v, "round": used + 1, "rounds": rounds},
        f"{s.name(t)}: review round {used + 1} of {rounds} recorded{on_what}." + newer_words(where, ref, head, rounds - used - 1))


def newer_words(where, ref, head, left):
    """dmalis/shepherdr#388: a round recorded (--commit) on a commit older than the branch's newest: what ready will then
    do with the newest, said at once rather than at ready."""
    ok, tip, _ = git(where, "rev-parse", ref) if where and head else (False, "", "")
    if not ok or not tip or tip == head:
        return ""
    then = (f"ready takes it only once a round is recorded on it ({left} left)" if left > 0 else
            "all rounds are now used, so ready takes it as it is: say in --details that the last fix wasn't reviewed again")
    return f" Your branch has a commit newer than it: {tip[:7]} (HEAD). {then}."


def add_round(s, t, labels, wait=None, why=None):
    """Adds one review round to task t once all are used, never from the task's own agent or a reviewer. -> (its rounds
    now, the notice for its worker). dmalis/shepherdr#580: answer --review-more adds it the same way (wait: the wait it
    answers). dmalis/shepherdr#617: the Assistant's own rounds only as its settings allow (overrides.plan)."""
    if labels.get("shepherdr.task") == s.key(t) or labels.get("shepherdr.role") == "reviewer":
        raise Fail("A task's own agent can't add review rounds: say why in your chat and end your turn; your Assistant decides.")
    on, rounds = review_limits(s, t)
    if not on:
        raise Fail(f"Review is off for {s.name(t)}.")
    if t["state"] == "done":
        raise Fail(f"{s.name(t)} is already done; it needs no more review.")
    used = rounds_used(t)
    if used < rounds:
        raise Fail(f"{s.name(t)} has used {used} of {rounds} review rounds; add one only when they are all used.")
    from . import overrides
    overrides.keep_grant(t, overrides.plan(s, t, labels, wait, why))
    t["review_rounds_added"] = int(t.get("review_rounds_added") or 0) + 1
    t.pop("review_out", None)
    s.dirty = True
    ht, folder = own_path(), shlex.quote(s.loc["folder"])
    note = (f"Your Assistant added one review round to {s.name(t)}: {rounds + 1} in all. Have your final commit reviewed "
            "(what changed since the last reviewed commit: does it fix that round's findings?), "
            f"record it with `{ht} reviewed {s.ref(t)} --folder {folder} --report \"<findings, a line>\"`, then run ready again.")
    from . import review_records  # dmalis/shepherdr#4: Herdr starts its reviewer
    if review_records.on(t):
        note = review_records.more_words(s, t, rounds)
    return rounds + 1, note


def cmd_review_more(args):
    """The Assistant gives a task exactly one more review round (as Shepherdr's `task review-more`), when the person
    asks for it (#1557), or on its own only as its settings allow (dmalis/shepherdr#617, overrides.plan): only once all
    its rounds are used. The limit stops an agent reviewing for ever, so the task's own agent can never raise it. Its
    agent is told."""
    labels = caller_labels()
    with open_store(args) as s:
        t = s.find(args.id)
        used = rounds_used(t)
        more, note = add_round(s, t, labels, why=getattr(args, "why", None))
        rounds = more - 1
        live = workers(s, t)
        told, held, kept, behind = None, False, False, None
        if live:
            from .news import hold, NO_AGENT, send_or_hold
            from . import answer_first  # dmalis/shepherdr#580: never ahead of the answer to the task's open wait
            behind = answer_first.hold_behind(s, t, live[-1]["address"], note)
            r = "held" if behind else send_or_hold(live[-1]["address"], note)
            if r == NO_AGENT:
                # SHEP-324: its agent exited just now: kept for the agent that restarts the task
                hold(live[-1]["address"], note, "send", task=s.key(t))
                kept = True
            told = live[-1]["address"] if r and not kept else None
            held = r == "held"
        v = view(s, t)
    # #1494: read back from the list as saved, so a round that didn't stick is said, never a silent "may now use"
    with open_store(args, write=False) as s:
        now_rounds = review_limits(s, s.find(args.id))[1]
    if now_rounds != rounds + 1:
        raise Fail(f"{s.name(t)} still has {now_rounds} review rounds after adding one (it had {rounds}): the task list "
                   f"of {s.loc['folder']} didn't keep it. Run review-more again; if it says this again, it's a Shepherdr bug.")
    # #1207: "told" only once it went; held (someone writes to that agent) is said, as when it couldn't go
    if behind == "answer":
        end = (f"; the message to {told} waits behind your answer, which its agent hasn't got yet: it goes right after "
               "it, once its turn ends.")
    elif behind:
        end = (f"; the message to {told} waits for your answer to its wait {behind}, and goes right after it: "
               f"`shepherdr-task answer {s.ref(t)} --wait {behind} \"<what to fix>\"` (or --settled to send it as it is).")
    elif kept:
        end = (f"; its agent had stopped, so nothing was typed to it: the message is kept and goes to it once "
               f"{s.name(t)} is restarted.")
    elif told and held:
        end = (f"; the message to {told} is held while its input holds unsent words: it goes once they're sent or "
               "cleared.")
    elif told:
        end = f"; told {told}."
    elif live:
        end = f"; couldn't send it to {live[-1]['address']}: tell it yourself."
    else:
        end = "; no agent is running to tell."
    say(args, {**v, "rounds": rounds + 1, "was": rounds, "used": used, "told": None if held else told, "held": told if held else None,
               **({"kept": True} if kept else {}), **({"behind": behind} if behind else {})},
        f"{s.name(t)} may now use {rounds + 1} review rounds (was {rounds}, {used} used)" + end)


def parse_left(text):
    """Time left as an agent writes it: 5m, 90s, 1h, 1h30m, 2 (minutes); in ms."""
    t = str(text).strip().lower().replace(" ", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return int(float(t) * 60000)
    parts = re.findall(r"(\d+(?:\.\d+)?)(h|hr|hrs|hours?|m|min|mins|minutes?|s|sec|secs|seconds?)", t)
    if not parts or "".join(a + b for a, b in parts) != t:
        raise Fail(f"--left takes a time like 5m, 90s or 1h30m, not \"{text}\".")
    return int(sum(float(n) * {"h": 3600000, "m": 60000, "s": 1000}[u[0]] for n, u in parts))


STATUS_WAIT = 5


def cmd_status(args):
    """A task agent says what it's doing, how far along it is and the time left, at the start, at
    each natural step and at least every 5 minutes (as Shepherdr's `shepherdr status`). Herdr guesses nothing: it shows
    what the agent said and counts the minutes down while it works."""
    own_core_check()
    text = " ".join(str(args.text or "").split())
    if not text:
        raise Fail("Say what you're doing: shepherdr-task status <id> \"Fixing the two failing tests\" --done 40 --left 5m")
    if args.done is not None and not 0 <= args.done <= 100:
        raise Fail("--done is a percent of the whole task, 0 to 100, never a count of steps.")
    left = parse_left(args.left) if args.left else None
    shown = fit(text)
    # set: when it was said ("at" moves on while it waits, for the minutes left).
    said = now()
    progress = {"text": shown, "at": said, "set": said, **({"done": args.done} if args.done is not None else {}),
                **({"left": left} if left is not None else {})}

    def put(s):
        t = s.find(args.id)
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}); nothing to report.")
        t["progress"] = dict(progress)
        s.dirty = True
        return t, view(s, t, [detail(k) for k in live_agents(s.key(t))])

    queued = False
    try:
        # #1130: a status line never waits minutes behind a busy list
        with open_store(args, wait=STATUS_WAIT) as s:
            t, v = put(s)
    except Busy:
        # #1490: nor is it dropped: kept aside, the list's next holder puts it on its task (Store.take_progress())
        with open_store(args, write=False) as s:
            t, v = put(s)
            queue_progress(s.path, t["id"], progress)
        queued = True
    note = f" Cut to {LINE_MAX} characters: \"{shown}\". Keep it shorter next time." if shown != text else ""
    if queued:
        # dmalis/shepherdr#474: said as kept, never as busy, so it is never run again by hand
        note += " Kept: it shows on the task once the task list is free, within a minute. Nothing to rerun."
    # Every status gives the time left, a rough guess beats none (SHEP-13): one without it asks for it.
    if left is None:
        note += " Add --left with your best guess of the time left (like 20m) to every status."
    # dmalis/shepherdr#730, asked once: the next step said up front when it is a review round or a landing decision,
    # read after the list is let go (git only, nothing written)
    from .landing import next_words
    nxt = next_words(s, t) if t.get("state") == "running" else None
    if nxt:
        note += f" {nxt}"
    say(args, {**v, "cut": shown != text, **({"queued": True} if queued else {}), **({"next": nxt} if nxt else {})},
        f"{s.name(t)}: {shown}"
        + (f" · {args.done}%" if args.done is not None else "")
        + (f" · ~{minutes(round(left / 60000))} left" if left is not None else "") + "." + note)


ALERT = "shepherdr.alert"


def cmd_alert(args):
    """An agent tells the person something that can't wait (as Shepherdr's `shepherdr alert`): a
    toast and a sound in every Herdr window. Never asks permission. A task's agent (or an alert
    --task names) always reaches the person; any other stays in the bell (dmalis/shepherdr "Needs
    you 6b"). It sets the core label shepherdr.alert on the caller's own terminal, which every Herdr
    client sees at once, here or on another machine; Herdr shows each new one once (inbox.js).
    --task hands the task's open wait up to the person (hand_up.py): written on its wait record,
    so its card, its count and its one alert last as long as the wait does."""
    if getattr(args, "ask", None) is not None:
        from .person_ask import cmd_ask_person  # dmalis/shepherdr#756: the Assistant's own question card
        return cmd_ask_person(args)
    refs = [str(r).strip() for r in (args.task or []) if str(r or "").strip()]
    choices = getattr(args, "choice", None) or []
    from . import machine_alert   # dmalis/shepherdr#783: from no agent's terminal (a timer), the machine's own alert
    machine = machine_alert.wanted(args, refs, choices)
    if machine and getattr(args, "settled", False) and " ".join(str(args.title or "").split()):
        return machine_alert.settle(args, " ".join(str(args.title or "").split()))
    if (getattr(args, "wait", None) or choices or getattr(args, "settled", False)) and not refs:
        raise Fail("Name the task it's about: shepherdr-task alert \"<the ask>\" --task <task> [--choice \"<an answer>\"]")
    if getattr(args, "settled", False):
        return hand_up_settle(args, refs)
    title, body = " ".join(str(args.title or "").split()), " ".join(str(args.body or "").split())
    if not title:
        raise Fail("Say what can't wait: shepherdr-task alert \"Deploy is down\" --body \"Checks fail on main since 12:40\"")
    from .alert_words import refusal, label_body   # dmalis/shepherdr#598: refused before anything is sent, never cut
    no = refusal(title, body, choices, refs)
    if no:
        raise Fail(no)
    if machine:
        return machine_alert.raise_alert(args, title, body)
    me = os.environ.get("HC_TERMINAL_ID")
    if not me:
        raise Fail("Run it from an agent's own terminal (there's no HC_TERMINAL_ID here).")
    labels = caller_labels()
    ref = None
    alert_id = secrets.token_hex(4)
    handed, fresh, named, kept = [], [], [], []
    if refs:
        handed, fresh, named, kept = hand_up_mark(args, refs, alert_id, title, body, choices)
        ref = named[0]
        if handed and not fresh:
            # asked again (a retry): its card has the new words, and nothing new reaches the person or the bell
            say(args, {"sent": False, "again": True, "handed_up": handed}, f"Already handed up: {', '.join(named)}. Its card says it in these words now.")
            return
        if not handed:
            # late: the wait it answers is over (the task moved on, or asks something new): nothing to hand up
            say(args, {"sent": False, "late": True, "task": ref},
                f"Not sent: that wait on {ref} is over (it moved on or asks something new). Look at it again: "
                f"shepherdr-task show {ref}.")
            return
    elif labels.get("shepherdr.task"):
        # Its own task: "<slug>#<n>" -> HERD-44, from that list's prefix.
        slug, _, n = labels["shepherdr.task"].rpartition("#")
        try:
            with open(os.path.join(STORE, f"{slug}.json")) as f:
                pre = json.load(f).get("prefix")
        except (OSError, ValueError):
            pre = None
        ref = f"{pre}-{n}" if pre else None
    # The label holds what a toast shows (inbox.js cuts it again to fit).
    # dmalis/shepherdr#598: a shortened label names a task whose card keeps all of it (one whose wait was handed up)
    alert = {"id": alert_id, "at": now(), "title": title, "body": label_body(body, kept[0] if kept else None),
             **({"task": ref} if ref else {}), **({"about": True} if refs else {}),
             # a hand-up: its waits say it (their one action and alert), so the service lets this label go quiet
             **({"tasks": named} if len(named) > 1 else {}), **({"waits": handed} if handed else {})}
    r = run(["hc", "label", me, f"{ALERT}={json.dumps(alert, ensure_ascii=False, separators=(',', ':'))}"])
    if r.returncode != 0 and not handed:
        raise Fail((r.stderr or r.stdout).strip() or "hc label failed")
    if handed:
        say(args, {**alert, "handed_up": handed},
            f"Handed up: {', '.join(named)} needs the person now (one card, one alert). Its other news stays quiet.")
    else:
        say(args, alert, "Alert sent." if refs or ref or labels.get("shepherdr.role") != "coordinator" else
            "Kept in the bell (an alert about no task never buzzes: name its task with --task to hand it up).")


def hand_up_mark(args, refs, alert_id, title, body, choices):
    """--task: each named task's open wait handed up as one question (hand_up.py). Every task is found and its wait
    read first, so a name that fits nothing fails before anything is written, and the question's lead is the same
    whatever order its tasks were named in. Then each is written inside its list's lock (read again there: a wait over
    by then is left out). Returns (the waits handed up, the waits not handed up before, the tasks' refs, the refs of
    the tasks whose wait it holds now)."""
    from . import hand_up
    wait = getattr(args, "wait", None)
    seen, named = [], []
    for one in refs:
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=one), write=False, wait=STATUS_WAIT) as s:
                t = s.find(one)
                named.append(s.ref(t))
                from . import review_slots  # dmalis/shepherdr#775: a card tells its review as recorded, or isn't sent
                wrong = review_slots.told_wrong(t, s.ref(t), [title, body], choices)
                if wrong:
                    raise Fail(wrong)
                w = hand_up.handable(t, wait)
                if w:
                    seen.append(w)
        except Busy:
            raise Fail("Not saved: busy, try again. The task list is busy right now, so nothing was changed. Try again in a moment.")
    if not seen:
        return [], [], named, []
    lead = hand_up.lead_of(seen)
    handed, fresh, missed, kept = [], [], [], []
    for one, ref in zip(refs, named):
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=one), wait=STATUS_WAIT) as s:
                got, new = hand_up.mark([s.find(one)], alert_id, title, body, choices, wait=wait, lead=lead)
                if got:
                    handed += got
                    fresh += new
                    kept.append(ref)
                    s.dirty = True
        except Busy:
            missed.append(ref)
    if missed and handed:
        print(f"{', '.join(missed)}: its task list was busy, so this question doesn't hold it. Hand it up again for it.", file=sys.stderr)
    elif missed:
        raise Fail("Not saved: busy, try again. The task list is busy right now, so nothing was changed. Try again in a moment.")
    return handed, fresh, named, kept


def hand_up_settle(args, refs):
    """--task … --settled [--wait <id>]: the hand-up taken back; the wait is Shepherdr's again (hand_up.py). With
    --wait only that wait: a newer question on the task stays handed up."""
    from . import hand_up
    done, named = [], []
    for one in refs:
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=one), wait=STATUS_WAIT) as s:
                t = s.find(one)
                named.append(s.ref(t))
                if hand_up.settle([t], wait=getattr(args, "wait", None)):
                    done.append(s.ref(t))
                    s.dirty = True
        except Busy:
            # dmalis/shepherdr#599: only this task's change is refused; the ones before it are saved
            raise Fail(f"Not saved: busy, try again. {one}'s task list is busy right now, so {one} wasn't taken back"
                       + (f"; {', '.join(done)} {'was' if len(done) == 1 else 'were'} taken back already" if done else "")
                       + ". Try again in a moment.")
    say(args, {"settled": done}, f"Taken back: {', '.join(done)}." if done else f"Nothing handed up on {', '.join(named)}.")


def back_to_work(s, t, why, said=WORKING_AGAIN, auto=False):
    """A Ready task taken back to work (shepherdr-task fix or resume, or its agent at work again):
    Working, its status line saying so until its agent reports, and no Accept until its next
    ready. why: what took it back, for its Assistant's news ("SHEP-7 is working again: why").
    auto: only its agent's own turn took it back (a message, a background job's notice), not a
    fix asked for: Ready again when that turn changed nothing (tick's settle_back())."""
    if t["state"] != "ready":
        return False
    t["state"] = "running"
    for k in ("ready_turns", "merge_requested", "waits_why"):
        t.pop(k, None)
    t["back"] = {"at": now(), "why": why, **({"auto": True, "progress": t.get("progress")} if auto else {})}
    # by: Herdr's words, not its agent's (on_it() counts only an agent's own line).
    t["progress"] = {"text": fit(said), "at": now(), "set": now(), "by": "shepherdr"}
    s.dirty = True
    return True


READY_BUT = "is ready, but:"  # finalize() couldn't push or open its pull request


def link_failed(s, t):
    """dmalis/shepherdr#298: ready couldn't make GitHub show its Part of #n lines (issue_link.Unlinked): never Ready, and
    nothing of Herdr's merges or queues it (an Accept's or a push's queue entry isn't carried on); its agent runs ready
    again. Its push, pull request and issues are kept (Unlinked saves the list), so the merge guard knows them."""
    back_to_work(s, t, "its pull request doesn't name its issue on GitHub yet", "Fixing: its issue link")
    for k in ("auto_merge", "merge_queued", "dequeued"):
        t.pop(k, None)


def finalize(s, t):
    """Ready: on GitHub its pull request opens; then the merge policy in Settings decides who
    merges: auto (now), checks (once its checks pass) or ask (the person). Returns what to say."""
    wt = t.get("worktree")
    local = t.get("mode") != "worktree" or not wt or t.get("nothing_to_merge")
    held = not local and (t.get("pr") or {}).get("number") and unsaid_says(t)
    kept = s.data.get("github") if held else None
    if held and isinstance(kept, dict) and not kept.get("repo") and not kept.get("archived"):
        # #548's final check: a hand-in with a pull request that a sign-out kept from Ready asks GitHub again on this
        # ready (one gh repo view), never the hour's kept "no GitHub" answer
        s.data.pop("github")
        s.dirty = True
    repo = github(s) if not local and os.path.isdir(wt) else None
    failed = None
    if repo:
        # Pushed and opened before it shows Ready: the push lets the task list go while its hooks run
        # (#1007), and a Ready task without its pull request yet could be accepted (merged here) meanwhile.
        try:
            pr = pr_open(s, t, repo, t.get("summary"))
        except (Unpublished, Superseded):
            raise  # dmalis/shepherdr#260: nothing pushed, and never Ready for it (cmd_ready refuses it first, as a rule);
            # dmalis/shepherdr#635: a newer hand-in saved meanwhile: nothing of this one written over it
        except (Unsaid, issue_link.Unlinked) as e:
            if getattr(e, "refused_edit", False):
                raise  # dmalis/shepherdr#635: an edit GitHub refused: cmd_ready keeps nothing of it, its merge held
            if isinstance(e, issue_link.Unlinked):
                link_failed(s, t)
                raise
            # #548: a pull request handed in without review that doesn't say so yet is never Ready (nor Accepted) either;
            # dmalis/shepherdr#576: its issue lines missing or unconfirmed too, it goes the way a failed link goes
            from . import github as live  # the module's gh as it is now, as pr_open's own reads use it
            raised, unlinked = issue_link.after_unsaid(t, repo, live.gh, e)
            if unlinked:
                link_failed(s, t)
            raise raised
        except Fail as e:
            failed = str(e)
            if ghbudget.limited(failed) and (t.get("pr") or {}).get("number") and issue_link.issues_of(t, repo):
                # dmalis/shepherdr#298: never Ready on the limit's word while its issue lines aren't known to be on GitHub
                link_failed(s, t)
                raise issue_link.unlinked(t, repo, failed)
            if ghbudget.limited(failed) and (t.get("pr") or {}).get("number") and not unsaid_says(t):
                # dmalis/shepherdr#201: pushed, its pull request already open, only GitHub's request limit kept Herdr from
                # looking: Ready as usual, and the tick reads it and merges it once the limit resets
                pr, failed = t["pr"], None
            elif ghbudget.limited(failed) and not unsaid_says(t):
                failed = (f"{ghbudget.LIMIT}: its pull request couldn't be opened; run ready again after "
                          f"{ghbudget.clock(ghbudget.reset_at())}." if ghbudget.reset_at() else
                          f"{ghbudget.LIMIT}: its pull request couldn't be opened; run ready again in a few minutes.")
    elif not local and os.path.isdir(wt) and github_unreachable(s):
        # #988: a GitHub repo gh couldn't reach just now: never on as if it had no GitHub (Accept would
        # merge it here while a pull request, its agent's, stays open there).
        failed = f"Couldn't reach GitHub to open its pull request: {github_unreachable(s)}"
    # dmalis/shepherdr#385: GitHub keeps its repo archived (read-only): nothing can be pushed, opened or merged there, so it
    # merges here as a repo without GitHub does; a pull request it already has there can't, said
    frozen = repo_archived(s) if not local and not repo and not failed and os.path.isdir(wt) else None
    if frozen:
        try:
            archived_pr(s, t)  # one open there (recorded, or its agent's): never merged here behind it
        except Fail as e:
            failed, frozen = str(e).replace("; nothing merged", ""), None
    saved = (t.get("pr") or {}).get("number")
    if saved and not (failed or local or repo or frozen) and unsaid_says(t):
        # #548's final check: gh not signed in (or no access) reads as a repo without GitHub, yet a pull request it opened
        # before stays there, its description not known to say so
        failed = (f"Couldn't ask GitHub about its pull request #{saved}: gh can't read its repo (not signed in, or no "
                  "access).")
    says = unsaid_says(t) if failed else None
    if says:
        # dmalis/shepherdr#548: any step before its description's failing (a push, GitHub's limit, its repo unreachable)
        # leaves a hand-in without review, or a must-fix moved to a follow-up, out of Ready (so out of Accept) until its
        # pull request says so
        raise Unsaid(f"{failed.rstrip()}\nIt isn't Ready until its pull request says {says}: {again_words(failed)}")
    t["state"], t["ready_at"] = "ready", now()
    from .wait_record import leave_working
    leave_working(t, t["ready_at"])  # feedback 5e26511521: a hidden ask ends with Ready, never back after it
    for k in ("attention", "merge_requested", "review", "waits_why", "closed_alone"):
        t.pop(k, None)
    (t.get("pr") or {}).pop("wait", None)
    s.dirty = True
    msg = f"{s.name(t)} is ready." + (f" Its GitHub repo {frozen} is archived (read-only), so nothing was pushed and no pull "
                                      "request opened: it merges here, in this folder." if frozen else "")
    if local:
        # Nothing to merge (in the folder itself, or no commits beyond its base): it waits in Ready
        # for the person's Accept, whatever the merge setting; no pull request.
        t.pop("auto_merge", None)
        t["waits_why"] = waits_why(s, t, merge_policy(s, t))
        return msg + (" Nothing to merge (no commits beyond its base)." if t.get("nothing_to_merge") else "") + \
            " The person marks it as done on its card."
    if failed:
        t["attention"] = failed
        return f"{s.name(t)} {READY_BUT} {failed}" + ("" if ghbudget.limited(failed) else " Tell the person.")
    if repo:
        pr["checked"] = 0
        # Working until its checks are done and GitHub knows it can merge (the tick: pr_wait()).
        pr["wait"] = PR_CHECKS_RUNNING
        from .checkwait import fresh  # dmalis/shepherdr#42: the checks of the commit before aren't this hand-in's
        fresh(pr)
        msg = (f"{s.name(t)} is ready: pull request #{pr['number']}, {pr['url']}. It shows Working until its checks "
               "pass and GitHub says it can merge; a failing check or a conflict comes back to you to fix.")
    # dmalis/shepherdr#215: Proof on and none found: a merge on its own waits for the person, never before its proof
    merge = merge_policy(s, t)
    # dmalis/shepherdr#730: the one landing policy (landing.py): the holds that are the person's (Ask me first, a
    # refused or skipped reviewer, the vision file #616, its proof #215), On hold, and Merge; older tasks: their risk
    # line (#266) in place of Ask me first
    from . import landing, review_risk, vision_hold
    policy = landing.policy(s, t, merge)
    msg += landing.ban_words(s, t)   # dmalis/shepherdr#730: a ban-risk flag its Assistant decided, said in its hand-in
    # a hold the person hasn't seen on this commit: never merged on an earlier Accept's word (below)
    person_held = t.get("risk_held") or t.get("vision_held") or t.get("landing_held") or landing.on_hold_line(t)
    if person_held:
        t.pop("dequeued", None)
    if t.pop("dequeued", None) and t.get("pr") and policy not in ("auto", "checks"):
        # #1215: its push took it out of GitHub's merge queue, where an Accept had put it: back in once
        # its checks pass and GitHub says it can merge (never while it conflicts: merge_now()).
        t["auto_merge"] = "checks"
        t.pop("proof_held", None)  # the person's own Accept put it there: theirs to merge, proof or not
        return msg + (" It was in GitHub's merge queue: Herdr took it out to push, and it goes back in once its "
                      "checks pass.")
    if policy not in ("auto", "checks") and t.get("merge_asked") and t.get("pr") and not person_held \
            and not (landing.new(t) and t.get("merge_by") == "agent"):   # #730: an agent's ask is no Accept of theirs
        # SHEP-320: the person already asked to merge it (Mark as done, merge) and the try failed (a conflict, a
        # check): its agent's fix merges once its checks pass, never asked for again.
        t["auto_merge"] = "checks"
        t.pop("proof_held", None)  # the person's own ask: theirs to merge, proof or not
        return msg + " The person already asked to merge it: it merges by itself once its checks pass."
    if policy in ("auto", "checks"):
        t["auto_merge"] = policy
        if t.get("pr"):
            if policy == "auto":
                err = merge_now(s, t)
                if err and not merge_waits(err):
                    from .triage_fix import merge_failed as triage_blocked
                    note_merge_failed(t, err)
                    if triage_blocked(s, t, err):
                        # dmalis/shepherdr#235: a Triage fix's failed merge is blocked: the person's, never retried
                        return f"{s.name(t)} is ready, but merging it failed: {err} Triage blocked it for the person; stop here."
                    # step 37: a merge that fails is its agent's to fix; it is the one saying ready now
                    back_to_work(s, t, f"its merge failed: {err}", f"Fixing: {err}")
                    return (f"{s.name(t)} {READY_BUT} merging it failed: {err} Fix it (a conflict: rebase onto "
                            f"{t.get('base') or 'main'}; failing checks: find out why), commit, then run ready again.")
                return msg + (f" Merging it waits: {err}" if err else " Merged; done.")
            return msg + " It merges by itself once its checks pass."
        # dmalis/shepherdr#411: the one guard for a merge here (a Triage fix: #235; SD-576: the person's holds, read now)
        held = merge_guard.local(t, s)
        if held:
            t.pop("auto_merge", None)
            if triage_fix.linked(t):
                t["attention"], t["attention_at"] = held, now()
            else:
                t["waits_why"] = held   # the person's to merge from its card: a wait, never a problem
            return msg + " " + held
        landing.local_record(s, t)  # dmalis/shepherdr#730: its landing record, before the merge here
        landing.rebasing(s, t)
        try:
            sent, started = tell(s, t, local_merge_msg(s, t), None)
            t["merge_requested"] = now()
            return msg + " Settings say merge it right away: the next message says how."
        except Fail as e:
            t["attention"] = f"Couldn't ask for the merge: {e}"
    else:
        t.pop("auto_merge", None)
        risky = landing.card_words(t)   # older tasks: review_risk.card_words
        vision_why = vision_hold.card_words(t)
        held = landing.on_hold_line(t)   # dmalis/shepherdr#730: On hold, its next step the person's
        t["waits_why"] = risky or vision_why or (proof_hold.WHY if t.get("proof_held") else None) or \
            (held + "." if held else None) or waits_why(s, t, policy)
        if risky:
            return msg + f" {risky}" + (landing.TOLD if landing.new(t) else review_risk.TOLD)
        if vision_why:
            return msg + f" {vision_why}" + vision_hold.TOLD
        if held:
            return msg + f" {held}. It keeps its branch and pull request; the person reads it and merges it from its " \
                         "card, or closes it."
    return msg + " The person marks it as done on its card, which merges it."


def cmd_review(args):
    """A reviewer's verdict: --pass (on to merging) or --changes (back to the worker). Only for
    reviewers shepherdr-task started before task agents ran their own review: kept so they finish."""
    if bool(args.passed) == bool(args.changes or args.changes_file):
        raise Fail("Say --pass, or --changes with what must be fixed.")
    text = args.changes or ""
    if args.changes_file:
        with open(args.changes_file) as f:
            text = f.read()
    with open_store(args) as s:
        t = s.find(args.id)
        from . import review_records
        if review_records.on(t) and not t.get("review"):
            # dmalis/shepherdr#4: no review of the old kind pending; its rounds are its reviewer's own records
            raise Fail(f"{s.name(t)} has no review of this kind waiting: its rounds are recorded from its reviewer's own "
                       f"log. Its agent runs `reviewed`.")
        rv = t.pop("review", None) or {}
        cfg = settings_for(s, t.get("space"))["tasks"]
        of = rv.get("of") or int(cfg.get("review_rounds") or 1)
        n = rv.get("round") or len(t.get("reviews") or []) + 1
        rec = {"round": n, "result": "pass" if args.passed else "changes", "text": (text or args.notes or "").strip(),
               "at": now(), "head": t.get("head"), "by": os.environ.get("HC_TERMINAL_ID")}
        t.setdefault("reviews", []).append(rec)
        s.dirty = True
        if args.passed:
            msg = f"{s.name(t)}: review round {n} passed. " + finalize(s, t)
        else:
            last = n >= of
            if t["state"] == "ready":
                t["state"] = "running"
            sent, _ = tell(s, t, (f"Review round {n} of {of} for {s.name(t)} found what must be fixed before it can merge:\n{text.strip()}\n\n"
                                     f"Fix these, commit, then run `shepherdr-task ready {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}` again"
                                     + (" (that was the last review round)." if last else " for the next round.")), None)
            msg = f"{s.name(t)}: findings sent to {sent}."
        v = view(s, t)
    # This reviewer is finished: it ends a moment after this command returns.
    me = os.environ.get("HC_TERMINAL_ID")
    if me and rv.get("reviewer") == me:
        guard(["hc"])
        subprocess.Popen(["sh", "-c", 'sleep 4; hc kill "$1" >/dev/null 2>&1; sleep 2; hc rm "$1" >/dev/null 2>&1', "x", me],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    say(args, v, msg)


def cmd_state(args, state):
    with open_store(args) as s:
        t = s.find(args.id)
        if state == "done":
            # dmalis/shepherdr#730: an On hold task's close is the person's own (its card's Close it)
            from .landing import close_refused
            no = close_refused(t, args)
            if no:
                raise Fail(f"{s.name(t)} isn't closed. {no}")
        if state == "reopen":
            state = "running" if t.get("started") and t["state"] not in ("queued", "scheduled") else "todo"
            # #844: reopened after its pull request merged: it stays open (the tick would find that
            # pull request merged and close it again at once) until its agent says ready.
            if t["state"] == "done" and t.get("merged"):
                t["kept_open"] = True
                t["was_merged"] = True  # SHEP-423: its merge stays a fact (done again: merged, not "not merged")
            for k in ("reviews", "review", "auto_merge", "merged", "nothing_to_merge", "accepted_at", "merge_asked", "merge_by", "landing_accepted", "landing_local", "merge_queued", "closed_unmerged", "kept_why",
                      "quiet", "told", "told_sent", "waits_why", "closed_alone", "left_files"):
                t.pop(k, None)
        from . import landing
        if state == "done" and (t.get("was_merged") or (t.get("worktree") and (merged_here(s, t) or landed(s, t)
                                                                                or landing.agent_merged(s, t)))):
            # SD-576: agent_merged, its agent's own merge here after resolving a conflict on its rebase
            # SHEP-423: reopened after it merged (to tag a release, say), then done again: still merged. Squash-merged on
            # GitHub, merged_here can't tell, and it was filed "Done · not merged": a schedule listening for "merged" missed it.
            t["merged"] = True
            from .landing import landed as landing_landed
            landing_landed(s, t)   # dmalis/shepherdr#730: the commit its agent landed here, on its record
        elif state == "done" and t.get("mode") == "worktree" and (t.get("worktree") or t.get("pr")) and not t.get("merged"):
            # 3.2: Mark as done from its menu closes it without merging ("Done · not merged"): its branch and
            # pull request are left as they are.
            t["closed_unmerged"] = True
        t["state"] = state
        t[{"done": "done_at", "running": "reopened_at", "todo": "reopened_at"}[state]] = now()
        if state != "done":
            unarchive(s, t)
        for k in ("merge_requested", "attention", "queue", "queued_at", "progress", "retry", "scheduled_for", "held", "auto_merge",
                  "merge_failed", "merge_failed_at") if state != "running" else ("attention", "scheduled_for"):
            t.pop(k, None)
        if state != "running":
            clear_stopped(t)
        s.dirty = True
        v = view(s, t)
    say(args, v, (f"{s.name(t)} is done" + (", not merged: its branch" + (" and pull request are" if t.get("pr") else " is") + " left as is."
                                          if t.get("closed_unmerged") else ".")) if state == "done" else f"{s.name(t)} is {state}.")


def cmd_archive(args):
    """The person's Archive on a task (3.2): out of its list, nothing deleted (`unarchive` brings it back, and so
    does writing to it). Done tasks still archive themselves after a while (Settings › Tasks › Archive Done after)."""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] == "running" and any(status_word(k) == "working" for k in workers(s, t)):
            raise Fail(f"{s.name(t)} is working: stop it first (shepherdr-task stop {s.ref(t)}), then archive it.")
        was = bool(t.get("archived"))
        if not was:
            t["archived"], t["archived_by"] = now(), "you"
            t.pop("unarchived", None)
            s.dirty = True
        v = view(s, t)
        # dmalis/shepherdr#706: a queued one waits until it's back, and so does every task after it: said, never silent
        holds = "" if was or t["state"] != "queued" else " It won't start until it's back" + (
            ", and neither will the tasks after it" if any(t["id"] in (x.get("after") or []) and x["state"] in NOT_STARTED
                                                           for x in s.data["tasks"]) else "") + "."
    say(args, v, f"{s.name(t)} is archived already." if was else
        f"{s.name(t)} is archived (shepherdr-task unarchive {s.ref(t)} brings it back).{holds}")


def cmd_unarchive(args):
    with open_store(args) as s:
        t = s.find(args.id)
        was = bool(t.get("archived"))
        unarchive(s, t)
        v = view(s, t)
    say(args, v, f"{s.name(t)} is back in its list." if was else f"{s.name(t)} isn't archived.")


NOT_STARTED = ("todo", "scheduled", "queued")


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
        if args.after is not None:
            set_after(s, t, *parse_after(s, args.after))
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
               **({"worker_told": told.strip()} if told else {})},
        (f"{s.name(t)} moved to {s.loc['folder']} (its key for commands is {s.ref(t)} now)" if moved else f"{s.name(t)} saved")
        + (f": {v['why']}." if v["status"] == "scheduled" else ".") + told + moved_words(s, t, restacked)
        + (f"\nHeads-up: {heads}" if heads else ""))


def cmd_config(args):
    with open_store(args) as s:
        out = {"folder": s.loc["folder"], "settings": settings_for(s), "from": setting_sources(s), "worktrees": worktrees_on(s)}
    where = "a worktree each" if out["worktrees"] else "in the folder itself"
    # SHEP-322: tasks are named by their titles; a task's key is shepherdr-task's own, so --prefix (an older Assistant's
    # habit) changes nothing.
    if getattr(args, "prefix", None) is not None:
        out["prefix_ignored"] = True
    # SHEP-335: what this repo's tasks get, and where each comes from (Everywhere, this repo, or Herdr's default)
    shown = [f"  {k}: {json.dumps(out['settings'][k.split('.')[0]].get(k.split('.')[1]) if '.' in k else out['settings'][k])} ({v})"
             for k, v in out["from"].items() if k.split(".")[0] in ("tasks", "worker", "reviewer")]
    say(args, out, "\n".join([f"{out['folder']}: tasks work {where}." + (" Tasks are named by their titles now: --prefix changes nothing."
                                                                         if out.get("prefix_ignored") else ""),
                               "Settings for its tasks (a task's own --set wins):", *shown]))


def remove_deleted_worktree(s, t):
    """Use git's clean-worktree check, then delete the branch only if it belongs to this task."""
    wt, branch, folder = t.get("worktree"), t.get("branch"), s.loc["folder"]
    if t.get("mode") != "worktree" or not wt:
        return None
    trees = worktree_list(folder)
    tree = next((w for w in trees if os.path.realpath(w["path"]) == os.path.realpath(wt)), None)
    if not branch or not tree or tree["branch"] != branch or os.path.realpath(wt) == os.path.realpath(folder) or \
            branch in {t.get("base") or "main", default_branch(folder)} or any(
                o is not t and branch in (o.get("branch"), o.get("base")) for o in s.data["tasks"]
                if o.get("state") != "done"):
        return f"Its worktree {wt} and branch were kept."
    from .keep_work import changed, head_only_here, kept_words, only_here  # dmalis/shepherdr#326: never work that exists only here
    unsaved = only_here(folder, branch, t.get("base") or "main")
    if unsaved:
        return kept_words(wt, branch, unsaved)
    if changed(wt) or head_only_here(wt) or not git(folder, "worktree", "remove", wt)[0]:
        return f"Its worktree {wt} and branch were kept. Check for local changes or files there."
    if not git(folder, "branch", "-D", "--", branch)[0]:
        return f"Its branch {branch} was kept."
    return None


def cmd_rm(args):
    with open_store(args) as s:
        t = s.find(args.id)
        # Stop the task before asking git to remove its worktree.
        ended, busy = [], False
        if t["state"] in ("running", "ready") or t.get("agents"):
            for k in live_agents(s.key(t)):
                stop_note("rm-kill", task=s.ref(t), terminal=k["address"], by="rm")
                if run(["hc", "kill", k["address"]]).returncode == 0:
                    ended.append(k["address"])
                else:
                    busy = True
            from .agents import orphans
            for k in orphans(s.key(t)) if t.get("review_launches") else []:   # #544: a reviewer Herdr started outlives its worker
                stop_note("rm-kill", task=s.ref(t), terminal=k["address"], by="rm")
                if run(["hc", "kill", k["address"]]).returncode == 0:
                    ended.append(k["address"])
        kept = "Its worktree was kept because its agent is still running." if busy and t.get("worktree") else None
        if not busy:
            kept = remove_deleted_worktree(s, t)
            from .task_tmp import remove as remove_tmp
            remove_tmp(s, t)  # dmalis/shepherdr#216: its temp folder goes with it
        s.data["tasks"].remove(t)
        for o in s.data["tasks"]:
            if t["id"] in (o.get("after") or []):
                o["after"] = [i for i in o["after"] if i != t["id"]]
        s.dirty = True
    note = f" {kept}" if kept else ""
    say(args, {"id": t["id"], "removed": True, "ended": ended}, f"{s.name(t)} removed.{note}")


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
        if live:
            raise Fail(f"{s.name(t)} still has an agent ({live[0]['address']}). Use switch to replace it.")
        if t["state"] in ("todo", "scheduled", "queued"):
            raise Fail(f"{s.name(t)} hasn't started. Use start.")
        from . import launch_gate  # dmalis/shepherdr#754: an agent's resume never lifts a provider's stop
        by = launch_gate.by_person("resume", args)
        launch_gate.check_first(s, t, by)
        space = bare(args.space) if args.space else (t.get("space") or default_space())
        if t["state"] == "done" and t.get("merged"):
            t["ended_at"] = now()  # dmalis/shepherdr#48: its change merged: it stays done, its agent left to run
        elif t["state"] == "done":
            t["state"] = "running"
        gone = [k["address"] for k in live_agents(s.key(t))]  # its agents' terminals, none running an agent
        back_to_work(s, t, "resumed")
        from .reviewers import carried_on
        carried_on(t)   # dmalis/shepherdr#741: their resume lifts a Stop's hold on a review wake
        from .ask_closed import marked  # dmalis/shepherdr#653: Herdr's own words, never someone writing to an open ask
        a, resumed = start_again(s, t, space, args.agent, args.argv, parent=args.parent, message=marked(RESUME_NUDGE), by=by)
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
        by = launch_gate.by_person("switch", args)
        launch_gate.check_first(s, t, by)
        labels = (old or {}).get("labels") or {}
        # A given --space wins: the task moves there (#837); else the old agent's own space.
        space = ((bare(args.space) if args.space else None) or labels.get("shepherdr.task.space") or labels.get("shepherdr.space")
                 or t.get("space") or default_space())
        if t["state"] == "done" and t.get("merged"):
            t["ended_at"] = now()  # dmalis/shepherdr#48: its change merged: it stays done, its new agent left to run
        elif t["state"] in ("todo", "scheduled", "queued", "done"):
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


def workers(s, t):
    """The task's agents at work, reviewers left out (hc get's records, oldest first)."""
    return [k for k in map(detail, live_agents(s.key(t)))
            if agent_running(k) and (k.get("labels") or {}).get("shepherdr.role") != "reviewer"]


def held_at_start(t, k):
    """dmalis/shepherdr#560: what the agent k waits on before it began (its task's saved startup wait names it and it
    has reported no status yet: its shell or CLI holds it on a prompt), else None. A message typed in there would
    answer that prompt, not reach the agent."""
    if k.get("status") or not t.get("trust_ask") or t["trust_ask"] != k.get("address"):
        return None
    return t.get("waits") or "a prompt on its screen"


def tell(s, t, msg, args, person=False):
    """Sends the task's worker a message, or starts one with it when none is left. person: the person's own words
    (shepherdr-task reply), in at once even while it works (news.person_send). Returns (terminal, started)."""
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
    say(args, {**v, "stopped": out}, f"{s.name(t)} stopped: its agent waits. The next message to it carries on.")


def cmd_reply(args):
    """The person's message to a task (3.2: its reply box). To its agent when one runs. A stopped task carries on.
    With no agent left (it ended, crashed, or the task is Done) its agent starts again on its own session with the
    message: the same thread, and a Done task is Working again."""
    text = args.text if args.text is not None else sys.stdin.read()
    if not str(text).strip():
        raise Fail("Say what to tell it: shepherdr-task reply <id> \"<the message>\" (or pipe it in).")
    with open_store(args) as s:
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
            for k in ("reviews", "review", "auto_merge", "merged", "nothing_to_merge", "accepted_at", "merge_asked", "merge_by", "landing_accepted", "landing_local", "merge_queued", "closed_unmerged", "kept_why",
                      "quiet", "told", "told_sent", "waits_why", "closed_alone", "left_files", "attention"):
                t.pop(k, None)
            t["state"], t["reopened_at"] = "running", now()
            s.dirty = True
        sent, started = tell(s, t, str(text), args, person=True)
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


# ---- a merge that fails goes back to its agent (3.2, step 37) -------------------------------------
# In every mode (the person's Mark as done, after checks, right away): the task is Working again with the
# reason kept as merge_failed (one plain line, shown in red on its card), its agent is told why and asked to
# fix it and hand in again. The next ready clears it, and so does the merge going through.

def merge_waits(err):
    """A merge that only waits (checks running, an approval, GitHub's queue) or couldn't be asked just now: no failure."""
    from .triage_fix import ASKS, PAUSED, RISK  # RISK: dmalis/shepherdr#721, its issue held for a ban risk
    from .review_risk import HELD  # dmalis/shepherdr#266: parked for the person's Accept, never its agent's to fix
    from .vision_hold import HELD as VISION_HELD  # dmalis/shepherdr#616: the same, for a change to the vision file
    from . import landing   # dmalis/shepherdr#730: the person's holds, and its landing record not yet written
    return err in (IN_QUEUE, CHECKS_RUNNING, WAITS_APPROVAL, GITHUB_CATCHING_UP, PAUSED, RISK, ASKS, HELD, VISION_HELD,
                   landing.HELD) \
        or str(err).startswith("Couldn't reach") or str(err).startswith(landing.RECORD_WAITS) \
        or ghbudget.limited(err) \
        or issue_link.waits(err) \
        or main_breaks.waits(err)  # dmalis/shepherdr#201: GitHub's request limit; #298: its issue lines (it merges once
    # there); #730: its base red or unchecked (it merges once that is green)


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
           f"{shlex.quote(main)}` to hand it in again" + (": the merge already asked for then goes through by itself." if t.get("merge_asked") else "."))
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
        return f"Couldn't reach pull request #{n} on GitHub."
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
        vpin = vision_hold.pin(t, v, accept)
        said = None if vpin else head_waits(t, v)  # dmalis/shepherdr#74: nothing read, nor merged, at another commit than the one pushed
        if said:
            if said != GITHUB_CATCHING_UP and not accept:
                # dmalis/shepherdr#266: a commit its risk line wasn't read for parks for the person, never its worker
                # dmalis/shepherdr#616: a commit pushed after ready that changes the vision file parks for the person
                # too; #730: landing.py's, which an older task's risk line goes through as before
                from . import landing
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
    if v.get("headRefOid"):
        # dmalis/shepherdr#48: the commit GitHub merged (--match-head-commit), so a later local commit is kept
        t["merged_head"], t["merged_head_by"] = v["headRefOid"], "github"
    finish(s, t, even_if_busy=True)
    return None


def archived_pr(s, t):
    """dmalis/shepherdr#385: a task in an archived GitHub repo merges here only when GitHub (still readable) says no pull
    request of its is open there: one is refused, with why (merging here would leave it open), and so is no answer."""
    frozen = repo_archived(s)
    if not frozen:
        return
    number = (t.get("pr") or t.get("pr_seen") or {}).get("number") or (pr_for_branch(t, frozen, strict=True) or {}).get("number")
    if number:
        raise Fail(f"{s.name(t)} has pull request #{number} on {frozen}, which is archived (read-only): it can't take a "
                   "push or merge there, and merging here would leave it open; nothing merged. The person unarchives the "
                   "repo on GitHub, or closes that pull request, then try again.")


def own_open_pr(s, t):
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
    found = pr_for_branch(t, repo, strict=True)
    if not found:
        return None
    if found.get("headRefOid") != branch_tip(s, t):
        raise Fail(f"{s.name(t)} has pull request #{found['number']} open on GitHub, but not at its branch's newest commit "
                   f"here; nothing merged. Its agent pushes it (shepherdr-task ready), then try again.")
    t["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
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
        if not git(main, "merge-base", "--is-ancestor", base, br)[0]:
            raise Fail(f"{s.name(t)} isn't merged: {br} doesn't hold {base} yet. Rebase it onto {base} first (step 1).")
        ok, cur, _ = git(main, "symbolic-ref", "--short", "HEAD")
        done, _, err = git(main, "merge", "--ff-only", br) if ok and cur == base else git(main, "fetch", ".", f"{br}:{base}")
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
            elif error and ghbudget.limited(error) and t["state"] == "ready":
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


def ff_merge(s, t):
    """Lands a task's branch in its base branch here when that is a fast-forward (the base is
    checked out in the main folder and the branch already holds it: exactly the tested work, no
    new combination). Returns whether it did; git refuses to touch uncommitted files.
    dmalis/shepherdr#730: with a landing record, exactly the commit it names (the branch's tip when it was written)."""
    main, br, base = s.loc["folder"], t.get("branch"), t.get("base") or "main"
    ok, cur, _ = git(main, "symbolic-ref", "--short", "HEAD")
    what = t.get("landing_local") or br
    if not (br and git(main, "merge-base", "--is-ancestor", base, what)[0]):
        return False
    if t.get("landing_local") and branch_tip(s, t) != what:
        return False   # its branch moved since its record: its agent merges it, the record says which commit
    if ok and cur == base:
        return git(main, "merge", "--ff-only", what)[0]
    # A base not checked out here (a task's own --base): its branch moves forward to the task's
    # (git refuses unless it's a fast-forward, or when another worktree has it checked out).
    return git(main, "fetch", ".", f"{what}:{base}")[0]


def cmd_accept(args):
    """The person's Accept on a Ready task (the one thing they do in the Tasks panel): Done at
    once when there is nothing to merge, else merged first, as the merge settings say how: a pull
    request is squash-merged on GitHub (or merges once its checks pass); a local branch is
    fast-forwarded when it can be, else its agent merges it (rebase, checks) and marks it done."""
    error, how, sent, started, back, held = None, "done", None, False, False, ""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] != "ready":
            raise Fail(f"{s.name(t)} isn't ready ({t['state']}); only a Ready task can be accepted.")
        from . import vision_hold  # dmalis/shepherdr#616: a vision hold is the person's own Accept, for the pair its card shows
        from . import landing  # dmalis/shepherdr#730 (#274): a merge that waits for the person is theirs alone to accept
        no = vision_hold.refused(s, t, args) or landing.refused(s, t, args)
        if no:
            raise Fail(f"{s.name(t)} isn't accepted. {no}")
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
        t.pop("attention", None)
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        t["accepted_at"] = now()
        s.dirty = True
        # dmalis/shepherdr#730: who accepted (its landing record says), and the commit the person accepted: kept, so a
        # merge that first waits on its checks still merges it (landing.merge_hold), never another commit
        t["merge_by"] = "person" if vision_hold.by_person(args) else "agent"
        if t["merge_by"] == "person" and (getattr(args, "head", None) or t.get("head")):
            t["landing_accepted"] = {"head": getattr(args, "head", None) or t.get("head"), "base": landing.base_of(t)}
        if not wt:
            # Worked in the folder itself: nothing to merge.
            finish(s, t)
        elif t.get("pr") or own_open_pr(s, t):
            how = "github"
            t["merge_asked"] = now()  # SHEP-320: as cmd_merge
            vision_hold.offer(t, getattr(args, "head", None), getattr(args, "base", None))
            # SD-576: the person's Accept passes their own holds; an agent's meets them all, read now at the merge
            error = merge_now(s, t, accept=t["merge_by"] == "person")
            if error == IN_QUEUE:
                how, error = "queue", None
            elif error in (CHECKS_RUNNING, WAITS_APPROVAL, GITHUB_CATCHING_UP):
                # Accepted: it merges by itself once they pass, or once it's approved (Merging).
                t["auto_merge"], how, error = "checks", "approval" if error == WAITS_APPROVAL else "checks", None
            elif issue_link.waits(error):
                # dmalis/shepherdr#298: accepted; it merges once GitHub shows its issue lines (its agent's ready adds them);
                # #576: or once a failed ready's old queue entry is out
                t["auto_merge"], how, held, error = "checks", "link", error, None
            elif main_breaks.waits(error):
                # dmalis/shepherdr#730: accepted while its base is red or unchecked: it merges by itself once that is green
                t["auto_merge"], how, held, error = "checks", "base", error, None
            elif error == triage_fix.PAUSED:
                # dmalis/shepherdr#235: accepted while Triage is paused: it merges on Resume if its checks still pass
                t["auto_merge"], how, error = "checks", "paused", None
            elif error == triage_fix.RISK:
                # dmalis/shepherdr#721: accepted while its issue is held for a ban risk: it merges once the hold is lifted
                t["auto_merge"], how, error = "checks", "risk", None
            elif error and ghbudget.limited(error):
                # dmalis/shepherdr#201: accepted, it merges by itself once GitHub's request limit resets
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
        elif merged_here(s, t) or in_base(s, t):
            # Its own work already in the base branch, or none of its own: nothing to merge.
            t["merged"] = merged_here(s, t)
            if not t["merged"]:
                t["nothing_to_merge"] = True
            finish(s, t, even_if_busy=True)
        elif landing.local_record(s, t, accept=t["merge_by"] == "person", exact=True) or ff_merge(s, t):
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
            "base": f"{s.name(t)} accepted. {held}; it merges by itself once that is green.",
            "queue": f"{s.name(t)} accepted: pull request #{(t.get('pr') or {}).get('number')} is in GitHub's merge queue; done once GitHub merges it.",
            "agent": f"{s.name(t)} accepted: merge asked of {sent}" + (" (a new agent)" if started else "")}[how]
    say(args, {**v, "accepted": how, "terminal": sent, "new_agent": started}, text)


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
