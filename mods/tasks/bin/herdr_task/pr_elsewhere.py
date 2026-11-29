"""Work on another branch (dmalis/shepherdr#401). ready pushes and opens only a task's own branch, and a merged task
stays done (after_merge.py). Work its agent put on another branch with a pull request of its own (its branch renamed
after the merge, a part 2) goes in as a task of its own that takes that pull request: `ready --pr <n>` checks it as
that task's `add --pr` would (take_pr) and says the two commands, add and start, that its agent can run itself, with
or without an Assistant. The new task starts at the pull request's head on GitHub, so commits only the checkout has are
named, to push first. ready itself changes nothing here: no checkout, ref or pull request moves, and the task keeps
its own pull request and history.

Without --pr, the words say the same path with the number to fill in. A detached HEAD stays on_branch()'s, and a
branch name gone after a rename is never one to switch to."""

import os
import shlex

from .base import git

SHOWN = 3   # commit subjects named


def _rev(folder, ref):
    ok, out, _ = git(folder, "rev-parse", "--verify", "--quiet", ref)
    return out if ok and out else None


def here(wt):
    """The branch checked out in wt, or None (detached, or no worktree)."""
    if not wt or not os.path.isdir(wt):
        return None
    ok, out, _ = git(wt, "symbolic-ref", "--quiet", "--short", "HEAD")
    return out if ok and out else None


def counted(n):
    return f"{n} {'commit' if n == 1 else 'commits'}"


def subjects(rows):
    return "; ".join(f"\"{r[1]}\"" for r in rows[:SHOWN]) + (" and more" if len(rows) > SHOWN else "")


def only_here(wt, head, branch, number):
    """Commits in wt's checkout that pull request #number's head (on GitHub) doesn't have: named, with the push that
    takes them there first. "" when none, or no checkout."""
    if not wt or not os.path.isdir(wt):
        return ""
    sha = _rev(wt, "HEAD")
    if not sha or sha == head:
        return ""
    from .github import remote_of
    push = f"`git push {remote_of(wt)} HEAD:{branch}` in {shlex.quote(wt)}"
    if not head or not _rev(wt, f"{head}^{{commit}}"):
        return (f" This checkout is at {sha[:9]}, which isn't #{number}'s head on GitHub: push what only it has first "
                f"({push}), or the new task starts without it.")
    ok, out, _ = git(wt, "log", "--format=%h %s", f"{head}..HEAD")
    rows = [ln.split(" ", 1) + [""] for ln in out.splitlines() if ln.strip()] if ok else []
    if not rows:
        return ""
    them = "it" if len(rows) == 1 else "them"
    return (f" This checkout has {counted(len(rows))} #{number} doesn't ({subjects(rows)}): push {them} first ({push}), "
            f"or the new task starts without {them}.")


def commands(s, t, title, number, prompt):
    """add and start, as its agent runs them: the folder and this task's space named (start then needs no Assistant or
    pane to tell it which), the key from add's own answer."""
    from .launch import own_path
    folder = shlex.quote(s.loc["folder"])
    space = f" --space {shlex.quote(t['space'])}" if t.get("space") else ""
    add = (f"`{own_path()} add {shlex.quote(title)} --pr {number} --folder {folder}{space} "
           f"--prompt {shlex.quote(prompt)}`")
    start = f"`{own_path()} start <its key> --folder {folder}`"
    return add, start


def words(s, t, number, wt, lead):
    """ready --pr <number> for a pull request that isn't this task's own: checked as a new task's add --pr would check
    it (its refusals as they are), then how to hand it in as that task. lead: why this task doesn't take it."""
    from .commands import take_pr
    v = take_pr(s, t, number, check=True)
    if not v:
        return None  # its own after all
    n, branch, head = v["number"], v.get("headRefName") or "", v.get("headRefOid") or ""
    base = v.get("baseRefName") or t.get("base") or "main"
    title = " ".join(str(v.get("title") or "").split()) or f"Pull request #{n}"
    prompt = (f"Pull request #{n} ({branch}) carries work that came after {s.name(t)}. Check it against {base} as it "
              f"is now, run the tests for what it touches, and hand it in as usual: ready pushes to {branch}, no other "
              "pull request.")
    add, start = commands(s, t, title, n, prompt)
    return (f"{lead} Pull request #{n} ({branch}) goes in as a task of its own that takes it, no Assistant needed: "
            f"{add}, then {start}, with the key add prints. Its worktree starts at #{n}'s head on GitHub "
            f"({head[:9] or 'its newest commit'}), and its ready hands in #{n} itself.{only_here(wt, head, branch, n)} "
            f"{s.name(t)} keeps its own pull request and history. End your turn.")


def off_branch(s, t, wt, number):
    """At ready, before on_branch(): HEAD on another branch than the task's. With --pr <n> (not the task's own), how to
    hand that pull request in as a task of its own; without, the same with the number to fill in, and the task's
    branch named only when it is still there. Raises nothing itself: returns the words, or None (on its branch,
    detached: on_branch() judges)."""
    br, on = t.get("branch"), here(wt)
    if not br or not on or on == br:
        return None
    pr = t.get("pr") or {}
    lead = (f"HEAD is on {on}, not on this task's branch {br}" + (f" (its pull request is #{pr['number']})" if pr.get("number")
            else "") + f": ready pushes and opens only {br}.")
    number = str(number or "").strip().lstrip("#")
    if number and number != str(pr.get("number") or ""):
        said = words(s, t, number, wt, lead)
        if said:
            return said
    from .launch import own_path
    folder = shlex.quote(s.loc["folder"])
    back = (f"Put the work on {br} (git switch {br}, then merge or cherry-pick it), or, for a pull request of its own: "
            if _rev(s.loc["folder"], f"refs/heads/{br}") else
            f"{br} is gone here, so there is nothing to switch back to. For a pull request of its own: ")
    return (f"{lead} {back}push {on}, open its pull request, and run `{own_path()} ready {s.ref(t)} --folder {folder} "
            "--pr <its number>`: it checks that pull request and gives the add and start commands that hand it in as a "
            "task of its own, no Assistant needed.")


def gone_words(s, t, lead):
    """A merged Done task whose branch name is gone here (renamed after its merge), its checkout on another branch:
    what that checkout holds after the merge, and how to hand it in. None when its branch is there or no checkout is."""
    from .after_merge import counted as changes, follow_up_command, left_after
    main, br = s.loc["folder"], t.get("branch")
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    on = here(wt)
    sha = _rev(wt, "HEAD") if wt and os.path.isdir(wt) else None
    if not br or not sha or _rev(main, f"refs/heads/{br}"):
        return None
    got = left_after(s, t, tip=sha)
    where = f"this checkout is on {on}" if on else f"this checkout is at {sha[:9]}"
    base = t.get("base") or "main"
    if not got:
        return f"{lead}. Its branch {br} is gone here, and {where}, with nothing {base} doesn't have. End your turn."
    if got["on_main"]:
        return f"{lead}. Its branch {br} is gone here; {where}, and its {changes(got['n'])} after the merge are already on {base}. End your turn."
    rows = [[c["sha"], c["s"]] for c in got["commits"]]
    name_back = f"git branch -m {on} {br}" if on else f"git branch {br}"
    return (f"{lead}, never a second pull request. Its branch {br} is gone here; {where}, with {changes(got['n'])} after "
            f"the merge that {base} doesn't have ({subjects(rows)}). Already on a pull request? Run ready again with --pr "
            f"<its number>: it gives the commands that hand it in as a task of its own. Else name the branch back "
            f"(`{name_back}` in {shlex.quote(wt)}) and start a follow-up task that carries them from {base}: "
            f"{follow_up_command(s, t)}.")
