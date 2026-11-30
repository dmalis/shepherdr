"""dmalis/shepherdr#379: a main-red notice names a merged task only when the failing run tested it. The run that
decides red is the newest finished one, and it can be days older than the merges (none has run on them yet): naming
them would start the fix from the wrong change."""

from .base import git
from .github import gh

SHOWN = 10  # the newest merges a notice speaks of


def includes(folder, repo, merge, sha):
    """Whether commit `sha` holds merge commit `merge`: True or False, or None when neither git here nor GitHub can
    say. Git here when it has both commits, else GitHub's compare. A shallow clone's "no" is no answer: the history
    between the two may just be missing."""
    if not merge or not sha:
        return None
    if folder and all(git(folder, "cat-file", "-e", f"{c}^{{commit}}")[0] for c in (merge, sha)):
        if git(folder, "merge-base", "--is-ancestor", merge, sha)[0]:
            return True
        ok, shallow, _ = git(folder, "rev-parse", "--is-shallow-repository")
        if ok and shallow == "false":
            return False
    ok, out, _ = gh("api", f"repos/{repo}/compare/{merge}...{sha}", "--jq", ".status")
    if not ok:
        return None
    return {"ahead": True, "identical": True, "behind": False, "diverged": False}.get(out.strip())


def commit_day(folder, repo, sha):
    """The day a commit was made (2026-11-11), from git here or GitHub, or None."""
    ok, out, _ = git(folder, "log", "-1", "--format=%cs", sha) if folder else (False, "", "")
    if ok and out:
        return out
    ok, out, _ = gh("api", f"repos/{repo}/commits/{sha}", "--jq", ".commit.committer.date")
    return out.strip()[:10] if ok and out.strip() else None


def lines(folder, repo, merged, sha):
    """The notice's lines on the tasks merged while the branch was watched, for the failing commit `sha`: only those
    it includes are named; when it includes none, that the run is older than the merges, with its commit and day."""
    if not merged:
        return []
    # Every watched merge is checked, then the newest SHOWN tested ones named: an older one may be the only one tested
    said = [(m, includes(folder, repo, m.get("sha"), sha)) for m in merged]
    tested = [m for m, yes in said if yes][-SHOWN:]
    later = sum(1 for _, yes in said if yes is False)
    unknown = sum(1 for _, yes in said if yes is None)
    out = []
    if tested:
        out.append("Tasks merged while it was watched that the failing commit includes: "
                   + "; ".join(f"\"{m['title']}\" (#{m['pr']}, key {m['ref']})" for m in tested) + ".")
        if later:
            out.append(f"{later} more merged after that commit: this run didn't test {'it' if later == 1 else 'them'}.")
    elif later and not unknown:
        day = commit_day(folder, repo, sha)
        out.append(f"The failing run is older than the recent merges: it tested commit {sha[:7]}"
                   + (f" of {day}" if day else "") + ", which includes none of the tasks merged while it was watched,"
                   " and no newer commit has a finished run yet.")
    if unknown:
        out.append(f"Git here and GitHub couldn't say whether commit {sha[:7]} includes {unknown} of the tasks merged"
                   f" while it was watched, so {'it is' if unknown == 1 else 'they are'} not named.")
    return out
