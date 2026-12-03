"""The repo's own pre-ready checks (dmalis/shepherdr#897): the checks its pull request must pass on GitHub anyway, run by
ready first, so a failure is told to the agent while its task is still Working, never after the hand-in.

A repo that has them keeps one executable, `tools/pre-ready`, which is the one list of those checks. Ready checks exactly what
GitHub's run will: it fetches the base branch and pins that commit (a failed fetch stops a branch that has the list, never
falling back to a local or stale copy; one without it has nothing to look for), then hands the list, as the branch has it or else as the base has it, to python on stdin in the task's worktree
(`--merged --base <that commit>`); the list makes the prospective merge in a clean copy and runs the merged tree's own copy
of itself there, with the title and head branch the pull request will carry (`--pr`: an open pull request's own, as GitHub has
them; else the task's). A non-zero exit refuses the hand-in with the end of what it printed. The repo's own workflow runs the
same executable (an `--only <check>` for the part it runs in each job), so each command is written once. A repo without it, or
without a remote, is as it was.

**At the merge too** (dmalis/shepherdr#934, layer 8): two pull requests that each passed against their own base can go
over together (main went red on the code-size ceiling). Each run is kept on the task (KEY: the commit it checked and the
base commit it was merged with), and the Merge gate's hold (hold()) lets a merge go only when the run is of the commit
being merged on the base commit GitHub shows now. Else the merge waits (AGAIN) and the scheduler runs the list again on
the base's newest commit, the task list's lock let go (run_owed()); a failure there goes to its worker as any failed
check, with what the list printed."""
import subprocess
import sys

FILE = "tools/pre-ready"
KEY = "pre_ready"          # the last run: {head, base, failed?: the end of what it printed}
OWED = "pre_ready_owed"    # a merge waits for a run on {head, base}: run_owed() runs it
AGAIN = "Waits: its pre-ready checks run again on its base's newest commit"


def _run(s, t, wt):
    """One run, the lock already let go: None (no list, no remote), else (base commit, the commit checked, the list's
    answer: a CompletedProcess, its stderr in its stdout), or (None, None, the fetch's refusal words)."""
    from .github import GH, git, pr_title, remote_of
    if not (wt and git(wt, "remote")[1]):
        return None
    pr, base = t.get("pr") or {}, t.get("base") or "main"
    ok, _, err = git(wt, "fetch", "-q", remote_of(s.loc["folder"]), base)
    found, script, _ = git(wt, "show", f"HEAD:{FILE}")
    if not ok:   # with no list of its own and no base to look for one in, the repo has nothing to check here
        return None if not found else (None, None, f"Couldn't fetch {base} from GitHub ({err}), which the code-size check compares with.")
    sha = git(wt, "rev-parse", "FETCH_HEAD")[1]
    found, script, _ = (found, script, _) if found else git(wt, "show", f"{sha}:{FILE}")
    if not found:
        return None
    look = ["--pr", str(pr["number"]), "--repo", pr["repo"], "--gh", GH] if pr.get("number") and not t.get("pr_title_new") else []
    head = git(wt, "rev-parse", "HEAD")[1]   # the commit checked, pinned before the run (layer 8 review)
    return sha, head, subprocess.run([sys.executable, "-", "--merged", "--base", sha, "--branch", t.get("branch") or "", "--title",
                                pr_title(s, t), *look], input=script, cwd=wt, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, universal_newlines=True)


def _keep(t, wt, got):
    """The run's record on the task: the commit checked (pinned before it ran: a commit made meanwhile is never given its
    answer), the base commit, and a failure's words (a failure with nothing printed still fails)."""
    from .github import git
    sha, head, r = got
    if sha and head and git(wt, "rev-parse", "HEAD")[1] == head:
        t[KEY] = {"head": head, "base": sha,
                  **({"failed": r.stdout.strip()[-6000:] or f"(it exited {r.returncode}, printing nothing)"} if r.returncode else {})}


def refusal(s, t, wt):
    """The words that refuse ready, or None: no list, or it passed. The task list's lock is let go while it runs."""
    from .github import released
    with released(s):
        got = _run(s, t, wt)
    if got is None:
        return None
    if isinstance(got[2], str):
        return f"{got[2]} Run ready again. Nothing was handed in."
    _keep(t, wt, got)
    r = got[2]
    return f"The repo's pre-ready checks ({FILE}), which GitHub runs too, failed:\n\n{r.stdout.strip()[-6000:]}\n\nFix what they say, commit, and run ready again. Nothing was handed in." if r.returncode else None


def hold(t, head, v):
    """The Merge gate's hold: None when the last run checked head on the base commit GitHub shows now (v's baseRefOid)
    and passed, or when there is nothing to compare (no run kept: a repo without the list; GitHub didn't say its base
    commit). AGAIN, a wait, while a run on them is owed (OWED, for run_owed()); its worker's words when it failed."""
    rec, on = t.get(KEY), (v or {}).get("baseRefOid")
    if not isinstance(rec, dict) or not head or not on:
        return None
    if rec.get("head") != head or rec.get("base") != on:
        if t.get(OWED) != {"head": head, "base": on}:
            t[OWED] = {"head": head, "base": on}
        return AGAIN
    t.pop(OWED, None)
    if rec.get("failed"):
        base = t.get("base") or "main"
        return (f"The repo's pre-ready checks ({FILE}) fail on this branch merged with {base}'s newest commit "
                f"({on[:7]}):\n\n{rec['failed']}\n\nRebase onto {base}, fix what they say, commit, and run ready again.")
    return None


def waits(err):
    """A merge that waits only for a run of the checks on its base's newest commit: tried again once it ran."""
    return str(err or "").startswith(AGAIN)


def run_owed(s, most=2):
    """The scheduler, before its turn (tick.tick_store): each run a merge waits for (OWED) whose task is still Ready to
    merge at that commit, at most `most` a pass, the lock let go (never inside a loop over the tasks: only the tasks
    gathered first). Its record is what the next merge's hold() reads."""
    from .github import git, released
    from .store import TaskState
    owed = []
    for t in s.data.get("tasks") or []:
        o, wt = t.get(OWED), t.get("worktree")
        if not o:
            continue
        if t.get("state") == TaskState.READY and t.get("pr") and wt and (t.get("auto_merge") or t.get("merge_asked")) \
                and git(wt, "rev-parse", "HEAD")[1] == o.get("head") and len(owed) < most:
            owed.append(t)
        elif t.get("state") != TaskState.READY or not t.get("pr"):
            t.pop(OWED)
            s.dirty = True
    if not owed:
        return
    with released(s):
        got = [(t, _run(s, t, t["worktree"])) for t in owed]
    for t, r in got:
        if r and not isinstance(r[2], str):
            _keep(t, t["worktree"], r)
            t.pop(OWED, None)
            s.dirty = True
