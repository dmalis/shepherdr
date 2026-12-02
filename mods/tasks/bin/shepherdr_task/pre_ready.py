"""The repo's own pre-ready checks (dmalis/shepherdr#897): the checks its pull request must pass on GitHub anyway, run by
ready first, so a failure is told to the agent while its task is still Working, never after the hand-in.

A repo that has them keeps one executable, `tools/pre-ready`, which is the one list of those checks. Ready checks exactly what
GitHub's run will: it fetches the base branch and pins that commit (a failed fetch stops a branch that has the list, never
falling back to a local or stale copy; one without it has nothing to look for), then hands the list, as the branch has it or else as the base has it, to python on stdin in the task's worktree
(`--merged --base <that commit>`); the list makes the prospective merge in a clean copy and runs the merged tree's own copy
of itself there, with the title and head branch the pull request will carry (`--pr`: an open pull request's own, as GitHub has
them; else the task's). A non-zero exit refuses the hand-in with the end of what it printed. The repo's own workflow runs the
same executable (an `--only <check>` for the part it runs in each job), so each command is written once. A repo without it, or
without a remote, is as it was."""
import subprocess
import sys

FILE = "tools/pre-ready"


def refusal(s, t, wt):
    """The words that refuse ready, or None: no list, or it passed. The task list's lock is let go while it runs."""
    from .github import GH, git, pr_title, released, remote_of
    if wt and git(wt, "remote")[1]:
        pr, base = t.get("pr") or {}, t.get("base") or "main"
        with released(s):
            ok, _, err = git(wt, "fetch", "-q", remote_of(s.loc["folder"]), base)
            found, script, _ = git(wt, "show", f"HEAD:{FILE}")
            if not ok:   # with no list of its own and no base to look for one in, the repo has nothing to check here
                return None if not found else f"Couldn't fetch {base} from GitHub ({err}), which the code-size check compares with. Run ready again. Nothing was handed in."
            sha = git(wt, "rev-parse", "FETCH_HEAD")[1]
            found, script, _ = (found, script, _) if found else git(wt, "show", f"{sha}:{FILE}")
            if not found:
                return None
            look = ["--pr", str(pr["number"]), "--repo", pr["repo"], "--gh", GH] if pr.get("number") and not t.get("pr_title_new") else []
            r = subprocess.run([sys.executable, "-", "--merged", "--base", sha, "--branch", t.get("branch") or "", "--title", pr_title(s, t), *look],
                               input=script, cwd=wt, stdout=subprocess.PIPE, universal_newlines=True)
        return f"The repo's pre-ready checks ({FILE}), which GitHub runs too, failed:\n\n{r.stdout.strip()[-6000:]}\n\nFix what they say, commit, and run ready again. Nothing was handed in." if r.returncode else None
