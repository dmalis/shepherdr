"""The repo's own pre-ready checks (dmalis/shepherdr#897): the checks its pull request must pass on GitHub anyway, run by
ready first, so a failure is told to the agent while its task is still Working, never after the hand-in.

A repo that has them keeps one executable, `tools/pre-ready`, which is the one list of those checks: ready runs it in
the task's worktree with `--base <the base's newest>`, `--branch <the pull request's branch>` and `--title <its title>`; a
non-zero exit refuses the hand-in with the end of what it printed (each failed check's own words come last). `--merged`: the
checks run in a clean checkout of the branch merged with that base, by the merged tree's own list, as GitHub's run does; a check it skipped is said on this command's stderr. The repo's own workflow runs the same executable (an
`--only <check>` for the part it runs in each job), so each command is written once. A repo without it is as it was."""
import os
import subprocess

FILE = "tools/pre-ready"


def refusal(s, t, wt):
    """The words that refuse ready, from the task's own worktree, or None: the repo has no such file, or it passed. The task
    list's lock is let go while it runs."""
    if wt and os.access(os.path.join(wt, FILE), os.X_OK):
        from .github import base_tip_ref, gh, pr_title, released
        pr = t.get("pr") or {}
        with released(s):
            # an existing pull request as GitHub sees it: its branch, and its title as it stands there (this hand-in's own edit of it
            # is the task's); the base GitHub has, never a local one ahead of it
            ok, out, _ = gh("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", "title", "-q", ".title") \
                if pr.get("number") and not t.get("pr_title_new") else (True, pr_title(s, t), "")
            if not (ok and out):
                return f"Couldn't read pull request #{pr['number']}'s title from GitHub ({out}), which the code-size check needs. Run ready again. Nothing was handed in."
            argv = [FILE, "--merged", "--base", base_tip_ref(s, t, fetch=True, published=True) or "", "--branch", pr.get("branch") or t.get("branch") or "",
                    "--title", out]
            try:
                r = subprocess.run(argv, cwd=wt, stdout=subprocess.PIPE, universal_newlines=True)
            except OSError as e:
                return f"{FILE} couldn't run ({e.strerror}). Fix that, commit, and run ready again. Nothing was handed in."
        return f"The repo's pre-ready checks ({FILE}), which GitHub runs too, failed:\n\n{r.stdout.strip()[-6000:]}\n\nFix what they say, commit, and run ready again. Nothing was handed in." if r.returncode else None
