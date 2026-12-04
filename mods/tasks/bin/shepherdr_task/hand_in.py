"""The hand-in: ready, and the finalize it ends in (push, pull request, review and landing decisions)."""

import json
import os
import shlex
import sys

from . import after_merge, brief_rounds, ghbudget, issue_link, merge_guard, pr_body_file, pre_ready, proof_hold, stack, triage_fix, unproven
from .agent_state import back_to_work
from .agents import clear_stopped, fit, job_names, live_agents, own_jobs, ready_turns, summary_length, SUMMARY_MAX
from .base import Fail, git, now, own_core_check
from .delivery import tell
from .github import (
    again_words, already_merged, archived as repo_archived, CHECKS_RUNNING as PR_CHECKS_RUNNING, collision, collision_words,
    finish, gh, github, github_unreachable, merged_here, own_work, pr_open, PR_TITLE_MAX, Superseded, superseded,
    unpublished, Unpublished, unpublished_words, Unsaid, unsaid_says, update_main, watch_main,
)
from .launch import own_path
from .merge_gate import archived_pr, in_base, local_merge_msg, merge_now, merge_waits, note_merge_failed, restack, take_pr
from .output import say, view
from .proof import find_proof, keep_hand_in
from .review_ledger import carried_over, review_refusal, unchanged_folder
from .sessions import refresh_sessions
from .settings import merge_policy, review_limits, task_settings
from .store import open_store
from .waits import closed_words, closes_alone, left_files, waits_why
from . import landing, research_review, review_fallback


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
            # dmalis/shepherdr#897: the repo's own pre-ready checks (its code-size ceiling, its first screen's budget), the
            # ones GitHub runs on the pull request: told here, before any review round is spent on code that must change
            sized = None if collides or unmoved or holds or unlinked or merged_pr or not t.get("start") or in_base(s, t) \
                else pre_ready.refusal(s, t, wt)
            if unlinked:
                # A4 round 5: refused for naming no issue, it keeps the description it had (which may be what named it)
                for k in ("pr_title", "pr_title_new", "pr_body", "pr_body_new", "pr_draft"):
                    t.pop(k, None)
                t.update(words_before)
        else:
            collides = unmoved = holds = unlinked = sized = undo_issues = None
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
        # dmalis/shepherdr#678: its --proof, for its reviewer's packet, refused too; #882: and for its landing decision
        from .review_proof import remember
        remember(s, t, getattr(args, "proof", None))
        refused = unmoved or collides or holds or unlinked or sized or vision.ready_refusal(
            s, t, getattr(args, "vision", None), own_path(), shlex.quote(s.loc["folder"])) or (
            review_records.refusal(s, t, wt, review_refusal, carried_over) if review_records.on(t) else review_refusal(s, t, wt)
        ) or landing.merge_at_ready(s, t, carried_over)   # dmalis/shepherdr#882: Merge is Your Assistant decides
        # dmalis/shepherdr#775: its hand-in never tells its review other than as recorded
        from . import review_slots
        refused = refused or (review_slots.told_wrong(t, s.name(t), {"summary": said, "details": details, "PR body": t.get("pr_body")}) or "").replace(
            "Nothing was sent.", "Nothing was handed in: run ready again with its review as recorded.") or None
        # dmalis/shepherdr#388: its worktree gone with work of its own: kept as it is, as when refused (below: merged
        # already, else said that the worktree is gone), never its attention, fix asked for and progress cleared
        gone_tree = bool(wt) and not os.path.isdir(wt) and not (t.get("start") and in_base(s, t))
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
            from .overrides import with_assistant_note   # 10b part 2 (#920): what its Assistant set, listed
            if with_assistant_note(t, t.get("details")) != t.get("details"):
                t["details"] = with_assistant_note(t, t.get("details"))
            # dmalis/shepherdr#920: what Herdr did instead of waiting for the developer, said where they read it
            for line in (review_fallback.note(t), "No review: it hands in no commits, so there was nothing to review."
                         if not merged_pr and not t.get("reviews") and review_limits(s, t)[0]
                         and research_review.no_commit_of_its_own(s, t, wt) else None):
                if line and line not in (t.get("details") or ""):
                    t["details"] = f"{t['details'].rstrip()}\n- {line}" if t.get("details") else f"- {line}"
            banned = landing.with_ban_note(s, t, t.get("details"))
            if banned != t.get("details"):
                t["details"] = banned
            noted = landing.with_decision_note(s, t, t.get("details"))   # dmalis/shepherdr#882: and its checks then
            if noted != t.get("details"):
                t["details"] = noted
            if landing.merge_decides(s, t):   # dmalis/shepherdr#882: the Merge it was handed in under
                t[landing.HANDED] = "decides"
            else:
                t.pop(landing.HANDED, None)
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
            unproven.keep(s, t)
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
        from .settings import merge_value   # dmalis/shepherdr#882: nothing to merge is nothing for its Assistant to decide
        policy = "decides" if t.get("nothing_to_merge") and merge_value(s, t) == "decides" else merge_policy(s, t)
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
    keep_hand_in(s, t)  # dmalis/shepherdr#898: what it did, kept for its record once merged (proof.py)
    unproven.checks(t)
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
    from . import review_risk, vision_hold
    policy = landing.policy(s, t, merge)
    msg += landing.ban_words(s, t)   # dmalis/shepherdr#730: a ban-risk flag its Assistant decided, said in its hand-in
    # a hold the person hasn't seen on this commit: never merged on an earlier Accept's word (below)
    person_held = t.get("risk_held") or t.get("vision_held") or t.get("landing_held") or landing.on_hold_line(t)
    if person_held:
        t.pop("dequeued", None)
    # dmalis/shepherdr#882: an Accept covers only the commit and branch it was given on: one of an earlier commit (its
    # merge failed, SHEP-320; its push took it out of the queue, #1215) or another branch asks nothing for this one,
    # which its own Merge decides, its card saying what the Accept was for. Never carried over, on purpose. The Merge
    # button's ask (no record) still is. #923: the one check every merge path makes (landing.unbound).
    was = landing.unbound(t, t.get("head"), landing.shown(t))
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
        asked = landing.local_decision(s, t)   # dmalis/shepherdr#882: no pull request to wait for checks on
        if asked:
            return msg + " " + landing.local_asked_words(s, t, asked)
        risky = landing.card_words(t)   # older tasks: review_risk.card_words
        vision_why = vision_hold.card_words(t)
        held = landing.on_hold_line(t)   # dmalis/shepherdr#730: On hold, its next step the person's
        t["waits_why"] = risky or vision_why or (proof_hold.WHY if t.get("proof_held") else None) or \
            (landing.ended(held) if held else None) or (landing.unbound_words(was, t.get("head"), landing.shown(t)) if was
                                               else waits_why(s, t, policy))
        if risky:
            return msg + f" {risky}" + (landing.TOLD if landing.new(t) else review_risk.TOLD)
        if vision_why:
            return msg + f" {vision_why}" + vision_hold.TOLD
        if held:
            return msg + f" {landing.ended(held)} It keeps its branch and pull request; the person reads it and merges it from its " \
                         "card, or closes it."
    return msg + " The person marks it as done on its card, which merges it."
