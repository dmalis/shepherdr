"""The Review ledger: the rounds of review a task has, what each covers, and the commands that record them."""

import os
import shlex
import subprocess

from . import pr_body_file, review_rebase
from .agent_state import workers
from .agents import STATUSES
from .base import Fail, git, guard, now, own_core_check
from .delivery import tell
from .github import remote_of
from .launch import caller_labels, own_path, worktree_list
from .merge_gate import in_base
from .output import say, view
from .settings import review_limits, settings_for
from .store import open_store


REVIEWED = ("report", "pass", "changes")  # a recorded review round (report: the agent's own reviewed)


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


def cmd_review(args):
    """A reviewer's verdict: --pass (on to merging) or --changes (back to the worker). Only for
    reviewers shepherdr-task started before task agents ran their own review: kept so they finish."""
    from .hand_in import finalize  # a later module's: imported when called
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
