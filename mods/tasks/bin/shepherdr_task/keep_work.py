"""Cleanup keeps work that exists nowhere else (dmalis/shepherdr#326).

Deleting a task (shepherdr-task rm, the app's Delete: "Its branch and files are left alone") removed a clean worktree and
then its branch with `git branch -D` (3.2.22), commits that were neither merged nor pushed going with it. Its branch
and worktree are now kept unless git shows every commit is held by a ref that stays: another branch or a tag here, or
the branch or its base as the remote has them now. The remote is asked with ls-remote, never a remote-tracking ref (one
left from a branch since deleted there would be the only ref keeping the commit), and a base that is a commit (a task
started on a detached one) holds nothing. When that can't be told (the remote not answering), they are kept.

New files never committed are work too: `changed()` lists them whatever the repo's status.showUntrackedFiles says
(git worktree remove follows that setting and would delete them)."""

from .base import git


def changed(wt):
    """True when the worktree has changes or new files not ignored (or git can't tell)."""
    ok, out, _ = git(wt, "status", "--porcelain", "--untracked-files=normal")
    return not ok or bool(out.strip())


def _here(folder, sha):
    return bool(sha) and git(folder, "cat-file", "-e", f"{sha}^{{commit}}")[0]


def only_here(folder, branch, base):
    """How many of the branch's commits are on neither its base nor its remote branch as it is now; 0 when its tip is
    saved elsewhere, or there is no such branch."""
    ok, tip, _ = git(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if not ok or not tip:
        return 0
    # Final check (A4): a base that is a commit (a task started on a detached one) is no ref: once the branch goes,
    # nothing may hold that commit. Only refs that stay count: this repo's other branches and tags, and the remote's
    # branch and base as it has them now.
    ok, out, _ = git(folder, "for-each-ref", "--contains", tip, "--format=%(refname)", "refs/heads", "refs/tags")
    if not ok:
        return 1
    if any(r for r in out.splitlines() if r and r != f"refs/heads/{branch}"):
        return 0
    from .github import remote_of
    ok, out, _ = git(folder, "ls-remote", remote_of(folder), f"refs/heads/{branch}", f"refs/heads/{base}")
    there = [line.split()[0] for line in (out.splitlines() if ok else []) if len(line.split()) == 2]
    if any(_here(folder, sha) and git(folder, "merge-base", "--is-ancestor", tip, sha)[0] for sha in there):
        return 0
    others = [r for r in git(folder, "for-each-ref", "--format=%(objectname)", "refs/heads", "refs/tags")[1].splitlines()
              if r and r != tip] + [sha for sha in there if _here(folder, sha)]
    ok, n, _ = git(folder, "rev-list", "--count", tip, "--not", *others)
    return int(n) if ok and n.isdigit() and int(n) > 0 else 1


BUSY = (("rebase-merge", "a rebase"), ("rebase-apply", "a rebase"), ("MERGE_HEAD", "a merge"),
        ("CHERRY_PICK_HEAD", "a cherry-pick"), ("REVERT_HEAD", "a revert"), ("BISECT_LOG", "a bisect"))


def head_only_here(wt):
    """Why removing the worktree could lose a commit, else "" (final check): git is mid rebase, merge, cherry-pick,
    revert or bisect there, or its HEAD is a commit no branch or tag here holds (a rebase paused at `edit` commits on a
    detached HEAD, so its branch's tip says nothing of it). Kept when git can't tell."""
    import os
    for name, what in BUSY:
        ok, path, _ = git(wt, "rev-parse", "--git-path", name)
        if not ok:
            return "git couldn't say what is under way there"
        if os.path.exists(path if os.path.isabs(path) else os.path.join(wt, path)):
            return f"{what} is under way there"
    ok, head, _ = git(wt, "rev-parse", "--verify", "--quiet", "HEAD")
    if not ok or not head:
        return ""  # no commit yet: nothing to lose
    # Round 6: a remote-tracking ref can be stale (its branch since deleted there): only this repo's own branches and
    # tags count (its task branch's own removal is checked by only_here)
    ok, out, _ = git(wt, "for-each-ref", "--contains", head, "--format=%(refname)", "refs/heads", "refs/tags")
    return "" if ok and out.strip() else f"its HEAD ({head[:7]}) is a commit no branch or tag holds"


def kept_words(wt, branch, n):
    return (f"Its worktree {wt} and branch {branch} were kept: its branch has {n} commit{'s' if n != 1 else ''} not "
            f"pushed or merged.")
