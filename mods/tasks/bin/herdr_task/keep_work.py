"""Cleanup keeps work that exists nowhere else (dmalis/shepherdr#326).

Deleting a task (herdr-task rm, the app's Delete: "Its branch and files are left alone") removed a clean worktree and
then its branch with `git branch -D` (3.2.22), commits that were neither merged nor pushed going with it. Its branch
and worktree are now kept unless git shows every commit is somewhere else: on its base (its local branch, the commit
it started from, or the base as its remote has it now), or on its branch as the remote has it now. The remote is asked
with ls-remote, never a remote-tracking ref (one left from a branch since deleted there would be the only ref keeping
the commit). When that can't be told (the remote not answering), they are kept.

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
    from .github import remote_of
    remote = remote_of(folder)
    bases = []
    ok, sha, _ = git(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}")
    if ok and sha:
        bases.append(sha)
    else:
        ok, sha, _ = git(folder, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")  # a detached start: a commit
        if ok and sha:
            bases.append(sha)
    ok, out, _ = git(folder, "ls-remote", remote, f"refs/heads/{branch}", f"refs/heads/{base}")
    there = {}
    for line in (out.splitlines() if ok else []):
        parts = line.split()
        if len(parts) == 2:
            there[parts[1]] = parts[0]
    live_base = there.get(f"refs/heads/{base}")
    if _here(folder, live_base):
        bases.append(live_base)
    saved = [b for b in bases if git(folder, "merge-base", "--is-ancestor", tip, b)[0]]
    live = there.get(f"refs/heads/{branch}")
    if saved or (_here(folder, live) and git(folder, "merge-base", "--is-ancestor", tip, live)[0]):
        return 0
    ok, n, _ = git(folder, "rev-list", "--count", tip, "--not", *bases)
    return int(n) if ok and n.isdigit() and int(n) > 0 else 1


def kept_words(wt, branch, n):
    return (f"Its worktree {wt} and branch {branch} were kept: its branch has {n} commit{'s' if n != 1 else ''} not "
            f"pushed or merged.")
