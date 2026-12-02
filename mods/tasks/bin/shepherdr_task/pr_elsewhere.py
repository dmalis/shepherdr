"""Work on another branch (dmalis/shepherdr#401). ready pushes and opens only a task's own branch, and a merged task
stays done (after_merge.py). Work its agent put on another branch with a pull request of its own (its branch renamed
after the merge, a part 2) goes in as a task of its own that takes that pull request: `ready --pr <n>` checks it as
that task's own `add --pr` will (take_pr, on a task made as add makes it) and says the two commands, add and start,
that its agent can run itself, with or without an Assistant. The new task starts at the pull request's head on GitHub,
so commits only the checkout has are named: a push when it only moves that pull request's own branch forward, else
the cherry-pick that carries them in the new task. ready itself changes nothing here: no checkout, ref or pull request
moves, and the task keeps its own pull request and history. What the checkout has is read against the branch that pull
request merges into, and add --pr is said only where add's own base lookup finds that branch, after the one command
that tracks it when this clone doesn't (dmalis/shepherdr#630).

Without --pr, the words say the same path with the number to fill in. ready's checks on the checkout hold first
(held_back(): uncommitted changes, a detached HEAD away from its branch's own tip), and a branch name gone after a
rename is never one to switch to."""

import os
import shlex

from .base import git

SHOWN = 3   # commit subjects named
MANY = 200  # commits held only by history, at most, each checked by its change (#630); more: said, never guessed


def _rev(folder, ref):
    ok, out, _ = git(folder, "rev-parse", "--verify", "--quiet", ref)
    return out if ok and out else None


def here(wt):
    """The branch checked out in wt, or None (detached, or no worktree)."""
    if not wt or not os.path.isdir(wt):
        return None
    ok, out, _ = git(wt, "symbolic-ref", "--quiet", "--short", "HEAD")
    return out if ok and out else None


def _q(x):
    return shlex.quote(str(x))


def counted(n):
    return f"{n} {'commit' if n == 1 else 'commits'}"


def subjects(rows):
    return "; ".join(f"\"{r[1]}\"" for r in rows[:SHOWN]) + (" and more" if len(rows) > SHOWN else "")


def held_back(s, t, wt):
    """ready's own checks on a checkout, before any words on handing its work in elsewhere: uncommitted changes, and a
    detached HEAD anywhere but its branch's own tip (a check run), never told to switch to a branch that's gone.
    Words, or None."""
    if not wt or not os.path.isdir(wt):
        return None
    if git(wt, "status", "--porcelain", "--untracked-files=no")[1]:
        return f"{wt} has uncommitted changes. Commit them, then run ready again."
    if here(wt):
        return None
    br = t.get("branch")
    tip = _rev(s.loc["folder"], f"refs/heads/{br}") if br else None
    sha = _rev(wt, "HEAD") or ""
    if not br or (tip and sha == tip):
        return None
    first = (f"put the work on {br} (git switch {_q(br)}, then merge or cherry-pick it)" if tip else
             f"{br} is gone here, so put HEAD on a branch of its own (git switch -c <a name>)")
    return (f"HEAD is on a detached commit ({sha[:9]}), not on this task's branch {br}: ready pushes and opens only {br}. "
            f"First {first}, then run ready again (with --pr <its number> for a pull request of its own).")


def carried(s, t, wt, v):
    """Commits wt's checkout has that pull request v's head on GitHub doesn't (nor its base, nor what merged for this
    task): named, with how they get there. A push only when the checkout is on that pull request's own branch and only
    moves it forward; else the cherry-pick that carries them in the new task once it starts. "" when none."""
    if not wt or not os.path.isdir(wt):
        return ""
    sha, head, branch, n = _rev(wt, "HEAD"), v.get("headRefOid") or "", v.get("headRefName") or "", v["number"]
    if not sha or sha == head:
        return ""
    if not head or not _rev(wt, f"{head}^{{commit}}"):
        return (f" This checkout is at {sha[:9]}, and #{n}'s head on GitHub isn't known here: any commit only this "
                f"checkout has goes over in the new task (git cherry-pick <it>, in its worktree once it starts).")
    from .after_merge import has
    main = s.loc["folder"]
    # what its own pull request already has (merged or not) is never work to carry
    own = (t.get("merged_head"), (t.get("pushed") or {}).get("sha"))
    # dmalis/shepherdr#630: read against #n's head and the branch it merges into, never its task's old base
    into = target(main, v.get("baseRefName") or "main")
    own = [x for x in own if x and _rev(main, f"{x}^{{commit}}")]
    ok, out, _ = git(wt, "log", "--reverse", "--format=%H %P%x09%s", "HEAD", "--not", head, *([into] if into else []), *own)
    look = f"`git -C {_q(wt)} log --oneline HEAD --not {head}`"
    if not ok:
        return (f" Herdr can't tell which commits only this checkout has (git couldn't compare it with #{n}'s head): "
                f"look with {look} before the new task starts.")

    def there(c):
        """Its change is on #n's head or on the branch #n merges into exactly, now (cherry-picked or merged there, never
        reverted since): no work to carry."""
        return has(wt, head, c) is True or bool(into and has(wt, into, c) is True)
    # a commit #n's head or its target holds by history whose change isn't there now (merged or fast-forwarded there,
    # then reverted): this checkout's own, or one it took from there (a rebase): history can't tell which, so it is
    # named, never carried and never dropped unsaid. Read since its merge, else since it met #n's head.
    since = next((x for x in own if git(wt, "merge-base", "--is-ancestor", x, "HEAD")[0]), None) or \
        git(wt, "merge-base", "HEAD", head)[1]
    listed = {ln.split()[0] for ln in out.splitlines() if ln.strip()}
    doubt, many = [], 0
    if since:
        ok2, more, _ = git(wt, "log", "--reverse", "--no-merges", "--format=%H%x09%s", "HEAD", f"^{since}",
                           *(f"^{x}" for x in own))
        extra = [ln.partition("\t") for ln in (more.splitlines() if ok2 else []) if ln and ln.split("\t")[0] not in listed]
        if not ok2 or len(extra) > MANY:
            many = len(extra) or 1
        else:
            doubt = [(one, subject) for one, _, subject in extra if not there(one)]
    every, merges = [], []
    for ln in (out.splitlines() if ok else []):
        shas, _, subject = ln.partition("\t")
        one, *parents = shas.split() or [""]
        if not one or (len(parents) < 2 and there(one)):
            continue
        if len(parents) > 1:
            if not _own_edits(wt, one):
                continue  # a clean merge has nothing of its own to carry
            merges.append((one, subject))
        every.append((one, subject))
    rows = [r for r in every if r not in merges]
    unsure, to = "", v.get("baseRefName") or "main"
    if doubt or many:
        one = len(doubt) == 1
        what = (f"whether {counted(len(doubt))} ({subjects(doubt)}) {'is' if one else 'are'} this checkout's own or "
                f"taken from #{n} or {to}: {'it is' if one else 'they are'} in their history, yet "
                f"{'its' if one else 'their'} change isn't on either now (reverted there, say)" if doubt else
                f"which of its {many} commits since {since[:9]} #{n} or {to} hold only by history")
        unsure = (f" Herdr can't tell {what}. Look with `git -C {_q(wt)} log --oneline HEAD --not {since}`, and carry "
                  f"over in the new task what is this checkout's own.")
    if not every:
        return unsure
    them = "it" if len(every) == 1 else "them"
    named = f" This checkout has {counted(len(every))} #{n} doesn't ({subjects(every)})"
    if here(wt) == branch and git(wt, "merge-base", "--is-ancestor", head, "HEAD")[0]:
        from .github import remote_of
        return (f"{named}: push {them} first (`git push {_q(remote_of(wt))} HEAD:{_q(branch)}` in {_q(wt)}), or the new "
                f"task starts without {them}." + unsure)
    said = f"{named}, and #{n}'s branch {branch} isn't this checkout's to push to: carry {them} over in the new task, in its worktree once it starts"
    if rows:
        said += f" (`git cherry-pick {' '.join(r[0] for r in rows)}`)"
    if merges:
        # a cherry-pick leaves a merge's own edits (a conflict resolved, say) behind: named, never dropped
        said += ((", and " if rows else ": ") + f"{'its merge commit' if len(merges) == 1 else 'its merge commits'} "
                 f"{subjects(merges)} {'has' if len(merges) == 1 else 'have'} edits of {'its' if len(merges) == 1 else 'their'} "
                 f"own that a cherry-pick leaves out: redo {'that merge' if len(merges) == 1 else 'each merge'} there and "
                 f"bring those edits over ({'; '.join(f'`git show --remerge-diff {m[0]}`' for m in merges)} shows them)")
    return said + "." + unsure


def target(main, branch):
    """A pull request's target branch as this clone has it: the remote's (what it merges into), else the local one;
    None when it has neither (dmalis/shepherdr#630)."""
    from .github import remote_of
    for ref in (f"refs/remotes/{remote_of(main)}/{branch}", f"refs/heads/{branch}"):
        if _rev(main, ref):
            return ref
    return None


def remerged(wt, sha):
    """What merging a merge commit's two parents again gives: a tree, or None. None too for an octopus merge, which git
    makes only when nothing conflicts, so it has no resolution of its own to carry."""
    ok, parents, _ = git(wt, "rev-list", "--parents", "-n", "1", sha)
    ps = parents.split()[1:] if ok else []
    if len(ps) != 2:
        return None
    ok, tree, _ = git(wt, "merge-tree", "--write-tree", ps[0], ps[1])
    return (tree.split() or [""])[0] or None if tree else None


def _own_edits(wt, sha, onto=None):
    """A two-parent merge commit whose tree isn't what merging its parents gives (a conflict resolved, an edit made in
    it). onto: a base; then only when those edits aren't on it already (applied onto it, they'd change it). An
    octopus merge has none. A git that can't remerge says it has some (named, never dropped)."""
    ok, parents, _ = git(wt, "rev-list", "--parents", "-n", "1", sha)
    if not ok or len(parents.split()) != 3:
        return False
    again = remerged(wt, sha)
    if again and again == _rev(wt, f"{sha}^{{tree}}"):
        return False
    if not again or not onto:
        return True
    ok, tree, _ = git(wt, "merge-tree", "--write-tree", f"--merge-base={again}", onto, sha)
    return not (ok and tree and tree.split()[0] == _rev(wt, f"{onto}^{{tree}}"))


def base_there(main, base):
    """Whether add's own base lookup (launch.base_ref) would find base: (None, None) when it would; (None, a command)
    when the remote has it but add's fetch wouldn't track it (a single-branch clone's refspecs), that one command
    making it tracked; (words, None) when there is no such branch here or there. Read only: nothing is fetched or
    made."""
    from .github import remote_of
    if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{base}")[0]:
        return None, None
    remote = remote_of(main)
    if remote not in git(main, "remote")[1].split():
        return f"There is no branch {base} here.", None
    track = f"refs/remotes/{remote}/{base}"
    # dmalis/shepherdr#630: a ref fetched there by hand isn't enough: git --track takes it only when a refspec maps it
    if git(main, "show-ref", "--verify", "--quiet", track)[0] and mapped(main, remote, base):
        return None, None
    # only refs/heads/<base> itself (ls-remote matches a pattern's tail, team/<base> too)
    ok, out, _ = git(main, "ls-remote", "--heads", remote, f"refs/heads/{base}")
    if not (ok and any(ln.split("\t")[-1] == f"refs/heads/{base}" for ln in out.splitlines())):
        return f"There is no branch {base} here or on {remote}.", None
    # add fetches it, then needs refs/remotes/<remote>/<base>: there only when the remote's fetch refspecs map it
    if mapped(main, remote, base):
        return None, None
    # its fetch tracks it once a refspec maps it (a fetch into refs/remotes alone isn't one git --track takes)
    return None, f"git -C {_q(main)} config --add remote.{_q(remote)}.fetch {_q(f'+refs/heads/{base}:{track}')}"


def mapped(main, remote, base):
    """Whether fetching <base> from remote updates refs/remotes/<remote>/<base> (its fetch refspecs)."""
    src, want = f"refs/heads/{base}", f"refs/remotes/{remote}/{base}"
    for spec in git(main, "config", "--get-all", f"remote.{remote}.fetch")[1].splitlines():
        left, _, right = spec.strip().lstrip("+").partition(":")
        if "*" in left and "*" in right:
            pre, post = left.split("*", 1)
            if src.startswith(pre) and src.endswith(post) and len(src) >= len(pre) + len(post):
                if right.replace("*", src[len(pre):len(src) - len(post)], 1) == want:
                    return True
        elif left == src and right == want:
            return True
    return False


def as_added(s, t):
    """A task as `add --space <its space>` makes it, never kept: (the task, the command to run before add or None). Its
    mode and base are what its add --pr is checked with; add's own base lookup must find that base (set_base(new=True)),
    else add's refusal, or the one command that makes the base tracked here."""
    from .settings import space_base, worktrees_on
    from .launch import current_base
    from .base import Fail
    space = t.get("space")
    probe = {"mode": "worktree" if worktrees_on(s, space) else "here", "agents": []}
    own = space_base(s, space)
    first = None
    if own and probe["mode"] == "worktree" and own != current_base(s.loc["folder"]):
        missing, first = base_there(s.loc["folder"], own)
        if missing:
            raise Fail(f"This repo's base branch is {own} (Shepherdr settings > Tasks > Base branch), but: {missing} A "
                       "new task taking this pull request would be refused for it too, so there's no command for one "
                       "yet: the setting needs a branch that's there (the person changes it), then run ready again.")
        probe.update(base=own, base_set=True, base_by="space")  # set_base(new=True)'s, its branch not made here
    return probe, first


def commands(s, t, title, number, prompt):
    """add and start, as its agent runs them: the folder and this task's space named (start then needs no Assistant or
    pane to tell it which), the key from add's own answer."""
    from .launch import own_path
    me, folder = _q(own_path()), _q(s.loc["folder"])
    space = f" --space {_q(t['space'])}" if t.get("space") else ""
    add = f"`{me} add --pr {number} --folder {folder}{space} --prompt {_q(prompt)} -- {_q(title)}`"
    start = f"`{me} start <its key> --folder {folder}`"
    return add, start


def words(s, t, number, wt, lead):
    """ready --pr <number> for a pull request that isn't this task's own: its checkout's checks first, then the pull
    request checked as the new task's add --pr will check it (its refusals as they are), then how to hand it in as
    that task. lead: why this task doesn't take it. None when it is this task's own after all."""
    from .merge_gate import take_pr
    held = held_back(s, t, wt)
    if held:
        return held
    probe, first = as_added(s, t)
    v = take_pr(s, probe, number, check=True)
    if not v:
        return None
    n, branch, head = v["number"], v.get("headRefName") or "", v.get("headRefOid") or ""
    if n == (t.get("pr") or {}).get("number"):
        return None
    base = v.get("baseRefName") or "main"
    title = " ".join(str(v.get("title") or "").split()) or f"Pull request #{n}"
    prompt = (f"Pull request #{n} ({branch}) carries work that came after {s.name(t)}. Check it against {base} as it "
              f"is now, run the tests for what it touches, and hand it in as usual: ready pushes to {branch}, no other "
              "pull request.")
    add, start = commands(s, t, title, n, prompt)
    # add's own base lookup fetches the base and needs it tracked: what this clone's fetch doesn't track comes first
    firsts = [(first, f"this repo's base branch {probe['base']} isn't tracked here")] if first else []
    if base != probe.get("base"):
        # dmalis/shepherdr#630: add --pr takes #n's own target as its base too (take_pr's set_base)
        missing, track = base_there(s.loc["folder"], base)
        if missing:
            return (f"{lead} Pull request #{n} merges into {base}, but: {missing} A new task taking it would be refused "
                    f"for it too, so there's no command for one yet: retarget #{n} onto a branch that's there, then run "
                    "ready again.")
        if track:
            firsts.append((track, f"#{n} merges into {base}, which isn't tracked here"))
    for cmd, why in reversed(firsts):
        add = f"`{cmd}` ({why}, and add needs it: that makes it tracked), then {add}"
    return (f"{lead} Pull request #{n} ({branch}) goes in as a task of its own that takes it, no Assistant needed: "
            f"{add}, then {start}, with the key add prints. Its worktree starts at #{n}'s head on GitHub "
            f"({head[:9] or 'its newest commit'}), and its ready hands in #{n} itself.{carried(s, t, wt, v)} "
            f"{s.name(t)} keeps its own pull request and history. End your turn.")


def off_branch(s, t, wt, number):
    """At ready, before on_branch(): HEAD on another branch than the task's, or detached away from its tip. With --pr
    <n> (not the task's own), how to hand that pull request in as a task of its own; without, the same with the number
    to fill in, and the task's branch named only when it is still there. Returns the words (ready refuses with them),
    or None (on its branch, or detached at its tip)."""
    br, on = t.get("branch"), here(wt)
    if not br or on == br:
        return None
    if not on:
        return held_back(s, t, wt)
    pr = t.get("pr") or {}
    lead = (f"HEAD is on {on}, not on this task's branch {br}" + (f" (its pull request is #{pr['number']})" if pr.get("number")
            else "") + f": ready pushes and opens only {br}.")
    number = str(number or "").strip().lstrip("#")
    if number and number != str(pr.get("number") or ""):
        said = words(s, t, number, wt, lead)
        if said:
            return said
    from .launch import own_path
    back = (f"Put the work on {br} (git switch {_q(br)}, then merge or cherry-pick it), or, for a pull request of its "
            "own: " if _rev(s.loc["folder"], f"refs/heads/{br}") else
            f"{br} is gone here, so there is nothing to switch back to. For a pull request of its own: ")
    return (f"{lead} {back}push {on}, open its pull request, and run `{_q(own_path())} ready {s.ref(t)} --folder "
            f"{_q(s.loc['folder'])} --pr <its number>`: it checks that pull request and gives the add and start commands "
            "that hand it in as a task of its own, no Assistant needed.")


def gone(s, t):
    """A task's branch name gone here (renamed in its worktree after the merge) while its worktree is there: (worktree,
    the branch checked out there or None). Only ready's words read that checkout then (after_merge.ready_words); its
    record, follow-up and tidy-up read its branch as before. None otherwise."""
    br = t.get("branch")
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not br or not wt or not os.path.isdir(wt) or _rev(s.loc["folder"], f"refs/heads/{br}") or not _rev(wt, "HEAD"):
        return None
    return wt, here(wt)
