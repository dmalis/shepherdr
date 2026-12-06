"""The task records: where, list, show, state, archive and rm read and change the task list."""

import contextlib
import json
import os
import sys
import time

from . import owner
from .agent_state import back_to_work, workers
from .agents import busy_again, clear_stopped, detail, live_agents, status_word, task_agents
from .archive import unarchive
from .base import Fail, git, now, run, stop_note, VERSION
from .github import landed, merged_here
from .launch import default_branch, worktree_list
from .output import line, say, view
from .proof import evidence
from .queues import after_refs, queue_reason
from .sessions import refresh_sessions
from .settings import review_limits, settings_block, task_settings
from .start_after import show_moved
from .store import is_task_list, locate, open_store, OtherRepo, quoted, read_list, Store, store_files, TaskState
from .task_store import set_archived


def learned(s, t, name, **kw):
    """What a read learned about a task (a session, back at work: kw, when any), saved by the owner as a named change,
    where it can: as the "try" read, a busy list or an owner down leaves it for the next read, and the read goes on;
    it never waits on a busy list, and a save not confirmed is said."""
    from . import durable, task_changes, task_store
    if owner.client() and all(kw.values()):
        with contextlib.suppress(Fail, durable.NotSaved):
            task_store.change(s.ref(t), task_changes.Change(name, **kw), wait=0)


def cmd_where(args):
    loc = locate(args.folder)
    with Store(loc, write="try") as st:  # makes ~/.herdr/tasks and moves old lists in, where it can (#900)
        pass
    slug, path = st.slug, st.path
    say(args, {**loc, "slug": slug, "store": path, "prefix": st.prefix, "version": VERSION}, f"{loc['folder']}\n{path}")


def left_out(archived, every=False):
    """Layer 5 (#844, Feedback a85f87e2ee): what a list leaves out, said in words on every list it reads, its JSON too
    (24 archived queued tasks looked gone in `list --json`) -> {"not_shown": words}, or nothing."""
    if not archived:
        return {}
    one = archived == 1
    return {"not_shown": f"{archived} archived task{'' if one else 's'} not shown: list {'--all ' if every else ''}"
                         f"--archived shows {'it' if one else 'them'}"}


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
                s = held.enter_context(Store(locate(folder), write=not owner.client() and "try"))
            except OtherRepo as e:  # dmalis/shepherdr#599: that one left out, the rest still listed
                if not args.all:
                    raise
                print(e, file=sys.stderr)
                continue
            out = []
            # the archived ones: in the list, and set aside in its archive (store.py, "the archive")
            kept = s.archived_tasks()
            archived = len(kept)
            for t in kept if args.archived else s.data["tasks"]:
                if t.get("archived") and not args.archived:
                    continue
                # dmalis/shepherdr#560: its reviewers too (task_agents), as news reads it
                mine, helpers = task_agents(s.key(t)) if t["state"] in (TaskState.RUNNING, TaskState.READY) else ([], [])
                if mine:
                    learned(s, t, "sessions", seen=refresh_sessions(s, t, mine))
                v = assistant_wait.word(t, view(s, t, mine, helpers), on)
                if t["state"] == TaskState.QUEUED:
                    v["reason"] = queue_reason(s, t)
                out.append(v)
            if args.archived:
                out.sort(key=lambda v: -(v.get("archived") or 0))
            groups.append({"folder": s.loc["folder"], "name": s.loc["name"], "kind": s.loc["kind"], "tasks": out,
                           **({} if args.archived else {"archived": archived, **left_out(archived, args.all)})})
    if args.json:
        print(json.dumps(groups if args.all else groups[0]))
        return
    for g in groups:
        if args.all:
            print(f"{g['name']}  {g['folder']}")
        for v in g["tasks"]:
            if v["state"] != TaskState.DONE or args.all or args.archived:
                print(("  " if args.all else "") + line(v))
        hidden = sum(1 for v in g["tasks"] if v["state"] == TaskState.DONE) if not args.archived else 0
        more = [f"{hidden} done"] if hidden and not args.all else []
        if g.get("not_shown"):
            more.append(g["not_shown"])
        if more:
            print(f"({'; '.join(more)})")
        elif not g["tasks"] and not args.all:
            print("No archived tasks." if args.archived else "No tasks.")


def cmd_show(args):
    from .review_ledger import REVIEWED, rounds_used  # a later module's: imported when called
    show_moved(args)  # dmalis/shepherdr#54: by an old key, the task where it moved to
    # a read that saves what it learns where it can ("try"); with the task owner on (layer 5b), a plain read here, and
    # what it learned goes to the owner (learned)
    with open_store(args, write=not owner.client() and "try") as s:
        t = s.find(args.id)
        live = [detail(k) for k in live_agents(s.key(t))]
        learned(s, t, "sessions", seen=refresh_sessions(s, t, live))
        # Back at work since it said ready: saved at once, so the Accept card (which reads this)
        # says it's Working, not Ready.
        if busy_again(t, live):
            # #1489: its agent's own turn, as tick's back_pass() says it: Ready again once that turn changes nothing
            back_to_work(s, t, "its agent is at work again", auto=True)
            learned(s, t, "back_to_work", why="its agent is at work again", auto=True)
        from . import assistant_wait  # dmalis/shepherdr#799: a wait that is its Assistant's, worded so
        v = assistant_wait.word(t, view(s, t, live), assistant_wait.assistants())
        if t["state"] == TaskState.QUEUED:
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
        if v.get("worktree_moved"):   # #1061: what its start did with a worktree that wasn't its own
            m = v["worktree_moved"]
            text.append(f"worktree moved: from {m['from']} ({m['why']}) at {m['at']}" +
                        ("; changes nobody committed stay there" if m.get("left") else ""))
        elif v.get("worktree_confirmed"):
            text.append(f"worktree confirmed as its own: at {v['worktree_confirmed']['at']}, Shepherdr made it")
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
    from .agent_state import recover_lines  # dmalis/shepherdr#1118: each recovery Shepherdr made of it
    text += recover_lines(t)
    from .provider_stop import carried_lines  # dmalis/shepherdr#1148: each time it carried on by itself after a plan limit
    text += carried_lines(t)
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


def cmd_state(args, state):
    with open_store(args) as s:
        t = s.find(args.id)
        if state == TaskState.DONE:
            # dmalis/shepherdr#730: an On hold task's close is the person's own (its card's Close it)
            from .landing import close_refused
            no = close_refused(t, args)
            if no:
                raise Fail(f"{s.name(t)} isn't closed. {no}")
        if state == "reopen":
            state = "running" if t.get("started") and t["state"] not in (TaskState.QUEUED, TaskState.SCHEDULED) else "todo"
            # #844: reopened after its pull request merged: it stays open (the tick would find that
            # pull request merged and close it again at once) until its agent says ready.
            if t["state"] == TaskState.DONE and t.get("merged"):
                t["kept_open"] = True
                t["was_merged"] = True  # SHEP-423: its merge stays a fact (done again: merged, not "not merged")
            for k in ("reviews", "review", "auto_merge", "merged", "nothing_to_merge", "accepted_at", "merge_asked", "merge_by", "landing_accepted", "landing_shown", "landing_local", "merge_queued", "closed_unmerged", "kept_why",
                      "quiet", "told", "told_sent", "waits_why", "closed_alone", "left_files"):
                t.pop(k, None)
        from . import landing
        if state == TaskState.DONE and (t.get("was_merged") or (t.get("worktree") and (merged_here(s, t) or landed(s, t)
                                                                                or landing.agent_merged(s, t)))):
            # SD-576: agent_merged, its agent's own merge here after resolving a conflict on its rebase
            # SHEP-423: reopened after it merged (to tag a release, say), then done again: still merged. Squash-merged on
            # GitHub, merged_here can't tell, and it was filed "Done · not merged": a schedule listening for "merged" missed it.
            t["merged"] = True
            from .landing import landed as landing_landed
            landing_landed(s, t)   # dmalis/shepherdr#730: the commit its agent landed here, on its record
        elif state == TaskState.DONE and t.get("mode") == "worktree" and (t.get("worktree") or t.get("pr")) and not t.get("merged"):
            # 3.2: Mark as done from its menu closes it without merging ("Done · not merged"): its branch and
            # pull request are left as they are.
            t["closed_unmerged"] = True
        t["state"] = state
        t[{"done": "done_at", "running": "reopened_at", "todo": "reopened_at"}[state]] = now()
        if state != TaskState.DONE:
            unarchive(s, t)
        for k in ("merge_requested", "attention", "queue", "queued_at", "progress", "retry", "scheduled_for", "held", "auto_merge",
                  "merge_failed", "merge_failed_at", "start_intent") if state != TaskState.RUNNING else ("attention", "scheduled_for"):
            t.pop(k, None)
        if state != TaskState.RUNNING:
            clear_stopped(t)
        s.dirty = True
        v = view(s, t)
    say(args, v, (f"{s.name(t)} is done" + (", not merged: its branch" + (" and pull request are" if t.get("pr") else " is") + " left as is."
                                          if t.get("closed_unmerged") else ".")) if state == TaskState.DONE else f"{s.name(t)} is {state}.")


def cmd_archive(args):
    """The person's Archive on a task (3.2): out of its list, nothing deleted (`unarchive` brings it back, and so
    does writing to it). Done tasks still archive themselves after a while (Settings › Tasks › Archive Done after)."""
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] == TaskState.RUNNING and any(status_word(k) == "working" for k in workers(s, t)):
            raise Fail(f"{s.name(t)} is working: stop it first (shepherdr-task stop {s.ref(t)}), then archive it.")
        was = not set_archived(t, "you")
        v = view(s, t)
        # dmalis/shepherdr#706: a queued one waits until it's back, and so does every task after it: said, never silent
        holds = "" if was or t["state"] != TaskState.QUEUED else " It won't start until it's back" + (
            ", and neither will the tasks after it" if any(t["id"] in (x.get("after") or []) and x["state"] in NOT_STARTED
                                                           for x in s.data["tasks"]) else "") + "."
    say(args, v, f"{s.name(t)} is archived already." if was else
        f"{s.name(t)} is archived (shepherdr-task unarchive {s.ref(t)} brings it back).{holds}")


def cmd_unarchive(args):
    with open_store(args) as s:
        t = s.find(args.id)
        was = bool(t.get("archived"))
        unarchive(s, t, by="you")   # Auto-archive Done tasks: the pass keeps it back from now on
        v = view(s, t)
    say(args, v, f"{s.name(t)} is back in its list." if was else f"{s.name(t)} isn't archived.")


NOT_STARTED = (TaskState.TODO, TaskState.SCHEDULED, TaskState.QUEUED)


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
                if o.get("state") != TaskState.DONE):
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
        if t["state"] in (TaskState.RUNNING, TaskState.READY) or t.get("agents"):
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


def cmd_restore(args):
    """Every task list put back as a backup kept it; with no name, the backups kept, newest first (the task owner
    takes one a day). The store as it is now is kept as a backup first, so a restore can be undone."""
    from .backups import listing, person_only
    from .task_store import restore
    if not args.name:
        kept = listing()
        return say(args, {"backups": kept}, "\n".join(f"{b['name']}  {b['lists']} lists" for b in kept)
                   or "No backups yet: the task owner takes one a day while it runs.")
    no = person_only()
    if no:
        raise Fail(no)
    got = restore(args.name)
    say(args, got, f"Restored {len(got['restored'])} task lists from {args.name}. The lists as they were just before "
                   f"are kept as backup {got['kept']} (shepherdr-task restore {got['kept']} puts them back).")
