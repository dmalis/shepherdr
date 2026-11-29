"""Work after a merge (dmalis/shepherdr#48). A task whose change merged is done, and stays done: a message to it reaches
its agent, and what that agent commits on the branch afterwards never turns it back into Working (a second pull request
for a merged one is refused, GitHub's #1497). Those commits are offered instead: the task keeps them as after_merge
({n, commits, tip, on_main, follow_up}), its card says "1 change after the merge", and `herdr-task follow-up` adds and
starts a new task from its base with them cherry-picked on top, titled from them. Main already holding the same
change (git cherry's patch-ids, or merging them would change nothing) is "Already on main", and nothing is offered.

A task stuck before this (reopened after its merge, its ready refused for a second pull request: Working again for
good) is done again at the next tick (unstick())."""

import os
import shlex
import shutil
import tempfile

from .base import Fail, git, now
from .agents import fit

LOOK_EVERY = 20000          # a Done task's branch looked at again at most this often (only its tip and base read)
ASK_EVERY = 10 * 60000      # GitHub asked again for the commit that merged, at most this often
MOST = 20                   # commits kept on the task (the count is all of them)
TITLE_MAX = 60
# the refusal of a second pull request for a merged one (github.pr_push): the stuck task's attention
STUCK = "is already merged (GitHub deleted its branch)"


def _rev(folder, ref):
    ok, out, _ = git(folder, "rev-parse", "--verify", "--quiet", ref)
    return out if ok and out else None


def _in(folder, a, b):
    return git(folder, "merge-base", "--is-ancestor", a, b)[0]


def upstream(s, t):
    """Its base as the remote has it (what merged went there), else the local branch."""
    from .github import remote_of
    main, base = s.loc["folder"], t.get("base") or "main"
    theirs = f"refs/remotes/{remote_of(main)}/{base}"
    return theirs if _rev(main, theirs) else base


def note_merged(s, t):
    """At finish: the commit that merged (its branch's tip then), so what comes after it on the branch is known."""
    if t.get("merged") and not t.get("merged_head"):
        from .github import last_tip
        tip = last_tip(s, t)
        if tip:
            t["merged_head"] = tip


def merged_head(s, t, ask=False):
    """The commit its change merged at: GitHub's word for its pull request, else the tip kept when it finished."""
    pr = t.get("pr") or {}
    if t.get("merged_head") and (t.get("merged_head_by") == "github" or not pr.get("number")):
        return t["merged_head"]
    if ask and pr.get("number") and pr.get("repo") and now() - (t.get("merged_head_asked") or 0) >= ASK_EVERY:
        from .github import pr_view
        t["merged_head_asked"] = now()
        s.dirty = True
        v = pr_view(t)
        if v and v.get("state") == "MERGED" and v.get("headRefOid"):
            t["merged_head"], t["merged_head_by"] = v["headRefOid"], "github"
            t.pop("merged_head_asked", None)
    return t.get("merged_head")


def left_after(s, t, ask=False, most=MOST, tip=None):
    """The commits on its branch after its change merged: {n, commits: [{sha, s}], tip, on_main}, or None (none, no
    branch, or the merged commit unknown for a pull request: a squash merge leaves nothing else to tell by). tip: another
    commit's instead of its branch's (dmalis/shepherdr#401: ready's words on its checkout, its branch renamed)."""
    main, br = s.loc["folder"], t.get("branch")
    if t.get("mode") != "worktree" or not br:
        return None
    tip = tip or _rev(main, f"refs/heads/{br}")
    if not tip:
        return None
    up = upstream(s, t)
    head = merged_head(s, t, ask)
    # the last tip a follow-up really carried (cherry-picked cleanly): what came after it is new
    carried = t.get("after_merge_carried")
    if carried and tip == carried:
        return None
    if carried and _in(main, carried, tip):
        since = carried
    elif head:
        if tip == head or _in(main, tip, head):
            return None
        # its branch rebased since (onto its base, say): what isn't in the base is what came after
        since = head if _in(main, head, tip) else up
    elif (t.get("pr") or {}).get("number"):
        return None
    else:
        since = up  # merged here, its own commits in the base: whatever isn't came after
    if since != up and _in(main, tip, up):
        # its base took these very commits (fast-forwarded to them): already on main
        ok, out, _ = git(main, "log", "--format=%H %s", f"{since}..{tip}")
        rows = [["-"] + ln.split(" ", 1) for ln in out.splitlines()] if ok else []
        if not rows:
            return None
        shown = [{"sha": r[1], "s": r[2] if len(r) > 2 else ""} for r in rows]
        return {"n": len(shown), "commits": shown[:most] if most else shown, "tip": tip, "on_main": True}
    ok, out, _ = git(main, "cherry", "-v", up, tip, since)
    rows = [ln.split(" ", 2) for ln in out.splitlines() if ln[:2] in ("+ ", "- ")] if ok else []
    if not rows:
        return None
    new = [{"sha": r[1], "s": r[2] if len(r) > 2 else ""} for r in rows if r[0] == "+"]
    on_main = not new or _merges_to_nothing(main, up, tip)
    shown = new if not on_main else [{"sha": r[1], "s": r[2] if len(r) > 2 else ""} for r in rows]
    return {"n": len(shown), "commits": shown[:most] if most else shown, "tip": tip, "on_main": on_main}


def _merges_to_nothing(main, up, tip):
    """Merging its tip into the base would change nothing (its later commits squash-merged by another task)."""
    ok, tree, _ = git(main, "merge-tree", "--write-tree", up, tip)
    have = _rev(main, f"{up}^{{tree}}")
    return bool(ok and tree and have and tree.split()[0] == have)


def record(s, t, ask=False, force=False):
    """Keeps after_merge on a merged Done task up to date (cheap: only its tip and base are read while neither
    moved). Returns it, or None."""
    if not t.get("merged") or t.get("state") != "done":
        return None
    main = s.loc["folder"]
    br = t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br else None
    key = f"{tip}:{_rev(main, upstream(s, t)) if tip else ''}"
    had = t.get("after_merge")
    if not force and (t.get("after_merge_key") == key):
        return had
    follow = (had or {}).get("follow_up")
    if not tip and follow:
        # dmalis/shepherdr#401: its branch name gone (renamed, deleted): nothing to read it by, so the follow-up that
        # carries its commits stays said, never dropped (a second one would carry them again)
        t["after_merge_key"] = key
        s.dirty = True
        return had
    got = left_after(s, t, ask)
    if got is None and follow and follow.get("tip") == tip:
        got = {k: had[k] for k in ("n", "commits", "tip", "on_main") if k in had}  # carried by its follow-up: still said
    if got is not None and follow and follow.get("tip") == tip:
        got["follow_up"] = follow  # the follow-up has (or, not picked cleanly, carries by hand) exactly these
    if got != had:
        if got is None:
            t.pop("after_merge", None)
        else:
            t["after_merge"] = got
    t["after_merge_key"] = key
    s.dirty = True
    return got


def unsaved(s, t):
    """Commits after its merge that only its branch holds (none on its base, no follow-up has them): its worktree and
    branch are kept (github.tidy_done)."""
    got = left_after(s, t)
    # a merge commit's own edits keep it too, even when its ordinary commits are on main
    return bool(got and not got["on_main"]) or _merge_edits(s, t)


def _merge_edits(s, t):
    """Its branch has merge commits after its merge (git cherry leaves them out) and merging its tip into its base
    would still change something: kept, never offered (a merge's own edits are conflict resolutions, not new work)."""
    main, br = s.loc["folder"], t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br and t.get("mode") == "worktree" else None
    head = t.get("merged_head")
    if not tip or not head or tip == head or not _in(main, head, tip):
        return False
    merges = git(main, "rev-list", "--merges", f"{head}..{tip}")[1]
    return bool(merges.strip()) and not _merges_to_nothing(main, upstream(s, t), tip)


def watch(s, t, report):
    """The tick: a merged Done task whose worktree is still there, its branch looked at (its agent may commit there
    after a message)."""
    if t.get("state") != "done" or not t.get("merged") or t.get("archived") or t.get("mode") != "worktree":
        return
    wt = t.get("worktree")
    if not wt or not os.path.isdir(wt) or now() - (t.get("after_merge_looked") or 0) < LOOK_EVERY:
        return
    t["after_merge_looked"] = now()
    had = t.get("after_merge")
    got = record(s, t, ask=True)
    if got and got != had and not got.get("on_main") and not got.get("follow_up"):
        report.setdefault("after_merge", []).append({"task": s.ref(t), "commits": got["n"]})


def close(s, t):
    """Done again, merged (its pull request merged before): never Working again. Its worktree stays while its agent
    runs or its later commits are only there (tidy_done)."""
    t["merged"] = True
    t["state"], t["done_at"] = "done", now()
    for k in ("attention", "attention_at", "attention_head", "merge_requested", "queue", "queued_at", "merge_queued",
              "kept_open", "merge_failed", "merge_failed_at", "merge_asked", "auto_merge", "ready_turns", "back",
              "progress", "handed_at", "fix_requested", "review_out", "waits_why", "nothing_to_merge", "stopped_by",
              "stopped_why", "stopped_at", "stopped_turns", "after_merge_key"):
        t.pop(k, None)
    s.dirty = True
    return record(s, t, ask=True, force=True)


def merged_before(s, t):
    """At ready: its own pull request merged already and its branch has commits since (ready would push a second one,
    refused): done again, its later commits offered. Returns after_merge ({} when none is left), or None."""
    from .github import github, pr_merged, pr_view
    pr = t.get("pr") or {}
    if pr.get("number") and pr.get("repo"):
        v = pr_view(t)
    else:
        # one its agent opened itself (ready never took it): found by its branch, as the refusal finds it
        repo = github(s) if t.get("branch") else None
        found = pr_merged(t, repo) if repo else None
        if not found:
            return None
        v = {"state": "MERGED", "headRefOid": found.get("headRefOid")}
    head = (v or {}).get("headRefOid")
    if not v or v.get("state") != "MERGED" or not head:
        return None
    main, br = s.loc["folder"], t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br else None
    if not tip or tip == head or _in(main, tip, head):
        return None  # nothing since: merged at its tip (ready finishes it as any merged task)
    if not (pr.get("number") and pr.get("repo")):
        # found by its branch name: only this task's own work (a reused name's old pull request is someone else's)
        if not t.get("start") or not _in(main, t["start"], head) or not _in(main, head, tip):
            return None
        t["pr"] = {**pr, "number": found["number"], "url": found.get("url"), "repo": repo}
    t["merged_head"], t["merged_head_by"] = head, "github"
    return close(s, t) or {}


def unstick(s, t, report):
    """The tick: a task left Working again by a refused second pull request (before #48) is done again."""
    if t.get("state") not in ("running", "ready") or STUCK not in str(t.get("attention") or ""):
        return
    if now() - (t.get("unstick_looked") or 0) < ASK_EVERY:
        return
    t["unstick_looked"] = now()
    s.dirty = True
    if merged_before(s, t) is not None:
        t.pop("unstick_looked", None)
        report["done"].append(t["id"])


def counted(n):
    return f"{n} {'change' if n == 1 else 'changes'}"


def follow_up_command(s, t):
    from .launch import own_path
    return f"`{own_path()} follow-up {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}`"


def ready_words(s, t, got, number=None):
    """What ready says to an agent whose task merged already, its later commits now offered. number: ready's --pr, when
    it names another pull request (dmalis/shepherdr#401: handed in as a task of its own, pr_elsewhere.py)."""
    from . import pr_elsewhere
    pr = t.get("pr") or {}
    lead = (f"Pull request #{pr['number']} already merged, so {s.name(t)} is done and stays done"
            if pr.get("number") else f"{s.name(t)}'s change already merged: it is done and stays done")
    number = str(number or "").strip().lstrip("#")
    gone = pr_elsewhere.gone(s, t)
    if number and number != str(pr.get("number") or "") or gone:
        # #401: its checkout is what ready speaks for, so ready's own checks on it come first
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        held = pr_elsewhere.held_back(s, t, wt)
        if held:
            return held
        said = pr_elsewhere.words(s, t, number, wt, f"{lead}: ready never takes another pull request for it.") \
            if number and number != str(pr.get("number") or "") else None
        if said:
            return said
    base = t.get("base") or "main"
    # its branch renamed in its worktree: only these words read that checkout (its record, follow-up and tidy-up read
    # its branch, as before)
    tip = _rev(gone[0], "HEAD") if gone else None
    whose = f"this checkout ({gone[1]}; its branch {t.get('branch')} is gone here)" if tip else "its branch"
    Whose = whose[0].upper() + whose[1:]

    def by_pr(n):
        it = "it" if n == 1 else "them"
        return (f"put {it} on a new branch, push it, open its pull request, and run ready again with --pr <its number>: "
                "it gives the commands that hand it in as a task of its own.")

    follow = (got or {}).get("follow_up")
    if tip and not follow:
        got = left_after(s, t, tip=tip)
    edits = own_merges(s, t, tip)
    also = ""
    if edits:
        one = len(edits) == 1
        merges = (f"{'a merge commit' if one else 'merge commits'} after it with edits of {'its' if one else 'their'} "
                  f"own that {base} doesn't have ({_subjects(edits)})")
        hand = f"to hand {'it' if one else 'them'} in, {by_pr(len(edits))}"
        also = f" {Whose} also has {merges}, which a follow-up leaves out (it cherry-picks ordinary commits): {hand}"
    if not got:
        # a rebased checkout no longer has its merged head to count from: its commits read against its base instead
        loose = _rows(s.loc["folder"], tip, t.get("merged_head"), upstream(s, t)) if tip else []
        if loose:
            return (lead + f", never a second pull request. {Whose} has {counted(len(loose))} that {base} doesn't have "
                    f"({_subjects(loose)}): to hand {'it' if len(loose) == 1 else 'them'} in, {by_pr(len(loose))}"
                    + (f" It also has {merges}, which that pull request carries too." if edits else ""))
        if edits:
            return lead + f". {Whose} has {merges}: {hand}"
        return lead + (unsure(s, t, gone, Whose, by_pr) or f". Nothing on {whose} came after it. End your turn.")
    if follow:
        newer = _rows(s.loc["folder"], tip, follow.get("tip"), upstream(s, t)) if tip else []
        said = lead + f". Its follow-up task {fit(follow.get('title'), TITLE_MAX)} carries its later commits"
        if newer:
            said += (f" up to {str(follow.get('tip') or '')[:9]}. {Whose} has {counted(len(newer))} since then that it doesn't carry "
                     f"({_subjects(newer)}): to hand {'it' if len(newer) == 1 else 'them'} in, {by_pr(len(newer))}")
        else:
            said += "."
        return said + (also or (" End your turn." if not newer else ""))
    if got["on_main"]:
        return lead + (unsure(s, t, gone, Whose, by_pr) or
                       f". Its {counted(got['n'])} since {'is' if got['n'] == 1 else 'are'} already on {base}: nothing "
                       "to carry." + (also or " End your turn."))
    subjects = "; ".join(f"\"{c['s']}\"" for c in got["commits"][:3]) + (" and more" if got["n"] > 3 else "")
    them = "it" if got["n"] == 1 else "them"
    if tip:
        return (lead + f", never a second pull request. {Whose} has {counted(got['n'])} since that {base} doesn't have "
                f"({subjects}). A follow-up reads only its branch {t.get('branch')}, so either give this checkout that "
                f"name back (`git -C {shlex.quote(gone[0])} branch -m {shlex.quote(t.get('branch'))}`), then start a "
                f"follow-up task that carries {them} from {base}: {follow_up_command(s, t)}; or, for a pull request of "
                f"its own, {by_pr(got['n'])}{also}")
    return (lead + f", never a second pull request. {Whose} has {counted(got['n'])} since that "
            f"{base} doesn't have ({subjects}). Start a follow-up task that carries {them} "
            f"from {base}: {follow_up_command(s, t)}. Its card offers the same to the person.{also}")


def unsure(s, t, gone, Whose, by_pr, shown=3):
    """Before ready says there's nothing to land (dmalis/shepherdr#401): a checkout rewritten after its merge (a rebase:
    its merged head no longer under it) has no history left to count by, so its changes since it left its base are
    compared instead. Words naming the files that differ, the command to look and how to hand them in; None when
    nothing differs, or it wasn't rewritten."""
    main, head, up = s.loc["folder"], t.get("merged_head"), upstream(s, t)
    for full in ("refs/remotes/", "refs/heads/"):  # origin/main, as people write it
        up = up[len(full):] if up.startswith(full) else up
    where, ref = (gone[0], "HEAD") if gone else (main, f"refs/heads/{t.get('branch')}")
    tip = _rev(where, ref)
    if not tip or not head or not _rev(main, f"{head}^{{commit}}") or _in(main, head, tip):
        return None
    ok, out, _ = git(where, "diff", "--name-only", f"{up}...{ref}")
    files = [f for f in out.splitlines() if f.strip()] if ok else []
    if not ok:
        files = ["(git couldn't compare them)"]
    if not files:
        return None
    named = ", ".join(files[:shown]) + (f" and {len(files) - shown} more" if len(files) > shown else "")
    look = f"git -C {shlex.quote(where)} diff {shlex.quote(up)}...{shlex.quote('HEAD' if gone else t.get('branch'))}"
    return (f". {Whose} was rewritten after it merged ({head[:9]} isn't under it any more, a rebase, say), so its "
            f"history can't tell what's left to land, and it changes {len(files) if ok else 'some'} "
            f"{'file' if len(files) == 1 else 'files'} since it left {up} ({named}). Look with `{look}`; to hand in what "
            f"isn't on {up} yet, {by_pr(2)}")


def _subjects(rows):
    return "; ".join(f"\"{r[1]}\"" for r in rows[:3]) + (" and more" if len(rows) > 3 else "")


def _rows(folder, tip, before, up):
    """Ordinary commits on tip after before (when known here) whose change up doesn't have yet, by patch as git cherry
    tells (one cherry-picked onto it isn't), oldest first: [(sha, subject)]."""
    nots = [x for x in (before,) if x and _rev(folder, f"{x}^{{commit}}")]
    ok, out, _ = git(folder, "log", "--reverse", "--no-merges", "--right-only", "--cherry-pick", "--format=%H %s",
                     f"{up}...{tip}", *(f"^{x}" for x in nots))
    return [tuple((ln.split(" ", 1) + [""])[:2]) for ln in out.splitlines() if ln.strip()] if ok else []


def own_merges(s, t, tip=None):
    """Merge commits after its merge with edits of their own (a conflict resolved, a change made in the merge) that its
    base still lacks: [(sha, subject)] (dmalis/shepherdr#401: ready's words; a clean merge has none). tip: another
    commit's instead of its branch's."""
    from .pr_elsewhere import _own_edits
    main, br = s.loc["folder"], t.get("branch")
    tip = tip or (_rev(main, f"refs/heads/{br}") if br and t.get("mode") == "worktree" else None)
    head = t.get("merged_head")
    if not tip or tip == head:
        return []
    up = upstream(s, t)
    # read against its base (a rebased checkout no longer has its merged head), its merged head left out when there
    nots = [x for x in (up, head) if x and _rev(main, f"{x}^{{commit}}")]
    ok, out, _ = git(main, "log", "--merges", "--reverse", "--format=%H %s", tip, "--not", *nots)
    rows = [tuple((ln.split(" ", 1) + [""])[:2]) for ln in out.splitlines() if ln.strip()] if ok else []
    return [r for r in rows if _own_edits(main, r[0], onto=up)]


def reply_note(s, t):
    """Said to a merged Done task's agent under the person's message: the task stays done."""
    return (f"(Herdr: {s.name(t)} is done, its change merged, and it stays done. Commits you make on its branch now are "
            f"offered to the person as a follow-up task; to start it yourself once they're committed: {follow_up_command(s, t)}.)")


def follow_title(got):
    first = fit(got["commits"][0]["s"] or "Follow-up", TITLE_MAX)
    return first if got["n"] == 1 else fit(f"{first} and {got['n'] - 1} more", TITLE_MAX)


def follow_prompt(s, t, got, base, picked, conflict):
    lines = "\n".join(f"- {c['sha'][:9]} {c['s']}" for c in got["commits"])
    ref = s.ref(t)
    how = (f"This task's branch starts from {base}'s newest with {'it' if got['n'] == 1 else 'them'} cherry-picked on top."
           if picked else
           f"Herdr couldn't cherry-pick {'it' if got['n'] == 1 else 'them'} onto {base}'s newest"
           + (f" (conflicts in {', '.join(conflict[:8])})" if conflict else "") +
           f", so this branch starts from {base} alone: carry them over yourself with `git cherry-pick "
           f"{' '.join(c['sha'] for c in got['commits'])}`, resolving what collides.")
    return (f"A follow-up to {s.name(t)} ({ref}): its pull request merged, and its branch {t.get('branch')} got "
            f"{counted(got['n'])} after that, not on {base} yet:\n{lines}\n\n{how} Check that they still fit {base} as it "
            f"is now, run the tests for what they touch, and hand it in as usual.")


def carry(main, start, shas, branch):
    """Makes `branch` at `start` with `shas` cherry-picked on top, in a scratch worktree of its own (the task's own
    worktree is made at its start, as any task's, so its setup runs there). Returns (picked, conflicting files)."""
    tmp = tempfile.mkdtemp(prefix="herdr-follow-up-")
    path = os.path.join(tmp, "w")
    try:
        ok, _, err = git(main, "worktree", "add", "--quiet", "--no-track", "-b", branch, path, start)
        if not ok:
            raise Fail(f"Couldn't make the follow-up's branch {branch}: {err}")
        ok, _, _ = git(path, "cherry-pick", "--allow-empty", *shas)
        if ok:
            return True, []
        files = git(path, "diff", "--name-only", "--diff-filter=U")[1].split()
        git(path, "cherry-pick", "--abort")
        git(path, "reset", "--quiet", "--hard", start)
        return False, files
    finally:
        git(main, "worktree", "remove", "--force", path)
        shutil.rmtree(tmp, ignore_errors=True)
        git(main, "worktree", "prune")


def cmd_follow_up(args):
    """A merged task's commits after its merge, as a new task from its base (above): added and started (or queued, as
    start would)."""
    from .commands import begin
    from .launch import branch_for, default_space, fresh_start
    from .output import say, view
    from .queues import queue_reason
    from .settings import check_automatic_agent, worker_argv, worktrees_on
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] != "done" or not t.get("merged"):
            raise Fail(f"{s.name(t)} hasn't merged yet: what's on its branch goes in with its own ready.")
        main, base = s.loc["folder"], t.get("base") or "main"
        space = t.get("space") or default_space()
        if not worktrees_on(s, space):
            raise Fail(f"Worktrees are off here, and a follow-up needs a branch of its own (it carries {s.name(t)}'s commits "
                       f"on one): turn worktrees on in Settings, or cherry-pick them by hand.")
        # its base fetched first (as any start's), so what's on main is judged against main as it is now
        start = fresh_start(main, base)
        got = record(s, t, ask=True, force=True)
        if not got:
            raise Fail(f"Nothing on {s.name(t)}'s branch came after its merge.")
        if got.get("follow_up"):
            raise Fail(f"Its follow-up {got['follow_up'].get('title')} ({got['follow_up'].get('ref')}) has them already.")
        if got["on_main"]:
            raise Fail(f"Already on {t.get('base') or 'main'}: {s.name(t)}'s {counted(got['n'])} after its merge {'is' if got['n'] == 1 else 'are'} there. Nothing to carry.")
        title = follow_title(got)
        n = s.new(title, "", "worktree")
        if t.get("space"):
            n["space"] = t["space"]
        if t.get("base_set"):
            n["base"], n["base_set"], n["base_by"] = t["base"], True, t.get("base_by") or "task"
        else:
            n["base"] = base
        n["follows"] = s.ref(t)
        n["start"] = _rev(main, start)
        branch = branch_for(s, n)
        n["branch"] = branch
        every = left_after(s, t, most=None) or got
        picked, conflict = carry(main, n["start"], [c["sha"] for c in every["commits"]], branch)
        n["prompt"] = follow_prompt(s, t, every, base, picked, conflict)
        t["after_merge"]["follow_up"] = {"id": n["id"], "ref": s.ref(n), "title": title, "tip": every["tip"], "at": now(),
                                          **({} if picked else {"picked": False})}
        if picked:
            # carried: newer commits on its branch are offered again; not picked cleanly, its branch stays its own
            # until main has them (unsaved())
            t["after_merge_carried"] = every["tip"]  # the very tip whose commits were picked
        s.dirty = True
        argv = worker_argv(s, n, space)
        check_automatic_agent(argv)
        reason = queue_reason(s, n)
        if reason:
            n["state"], n["queued_at"] = "queued", now()
            n["queue"] = {"argv": argv, "space": space, "parent": None}
        else:
            begin(s, n, argv, space)
        v = view(s, n)
    words = (f"Follow-up {s.name(n)} added (its key, for commands only: {s.ref(n)}), from {base} with "
             f"{counted(got['n'])} of {s.name(t)}" + (" cherry-picked" if picked else ": they didn't cherry-pick cleanly, its agent carries them")
             + (f"; queued ({reason})." if reason else "; started."))
    say(args, {**v, "follows": s.ref(t), "picked": picked, **({"conflict": conflict} if conflict else {})}, words)
