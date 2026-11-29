"""Cleanup keeps work that exists nowhere else (dmalis/shepherdr#326).

Deleting a task (herdr-task rm, the app's Delete: "Its branch and files are left alone") removed a clean worktree and
then its branch with `git branch -D` (3.2.22), commits that were neither merged nor pushed going with it. Its branch
and worktree are now kept unless git shows every commit is somewhere else: on its base (here or on its remote), or on
its branch as the remote has it now (asked with ls-remote, never a remote-tracking ref that may be stale). When that
can't be told (the remote not answering), they are kept.
"""

from .base import git


def only_here(folder, branch, base):
    """How many of the branch's commits are on neither its base nor its remote branch as it is now; 0 when its tip is
    saved elsewhere, or there is no such branch."""
    ok, tip, _ = git(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if not ok or not tip:
        return 0
    from .github import remote_of
    remote = remote_of(folder)
    bases = [r for r in (f"refs/heads/{base}", f"refs/remotes/{remote}/{base}")
             if git(folder, "rev-parse", "--verify", "--quiet", r)[0]]
    if any(git(folder, "merge-base", "--is-ancestor", tip, r)[0] for r in bases):
        return 0
    ok, out, _ = git(folder, "ls-remote", remote, f"refs/heads/{branch}")
    there = out.split()[0] if ok and out.split() else None
    if there and git(folder, "cat-file", "-e", f"{there}^{{commit}}")[0] and \
            git(folder, "merge-base", "--is-ancestor", tip, there)[0]:
        return 0
    ok, n, _ = git(folder, "rev-list", "--count", tip, "--not", *bases)
    return int(n) if ok and n.isdigit() and int(n) > 0 else 1


def kept_words(wt, branch, n):
    return (f"Its worktree {wt} and branch {branch} were kept: its branch has {n} commit{'s' if n != 1 else ''} not "
            f"pushed or merged.")
