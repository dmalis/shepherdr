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
            # the pull request it took, as GitHub sees it: its own branch and title (a title edit of this hand-in is the task's)
            ok, out, _ = gh("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", "title", "-q", ".title") \
                if pr.get("taken") and not t.get("pr_title_new") else (False, "", "")
            argv = [FILE, "--merged", "--base", base_tip_ref(s, t, fetch=True) or "", "--branch", pr.get("branch") or t.get("branch") or "",
                    "--title", (ok and out) or pr_title(s, t)]
            try:
                r = subprocess.run(argv, cwd=wt, stdout=subprocess.PIPE, universal_newlines=True)
            except OSError as e:
                return f"{FILE} couldn't run ({e.strerror}). Fix that, commit, and run ready again. Nothing was handed in."
        end = "\n".join(r.stdout.strip().splitlines()[-100:])
        return f"The repo's pre-ready checks ({FILE}), which GitHub runs too, failed:\n\n{end}\n\nFix what they say, commit, and run ready again. Nothing was handed in." if r.returncode else None
