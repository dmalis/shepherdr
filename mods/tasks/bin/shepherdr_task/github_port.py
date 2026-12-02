"""The GitHub port (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6.2): what the engine asks of GitHub about a task's pull
request (its view, its checks, its merge) and about its base, as one small interface with two adapters: GhCli, the real
one (gh), and MemoryForge (test/memory_ports.py). A module rebuilt from layer 5 on takes `forge` as an argument; the
program's edge passes GhCli(). Every call goes through github.gh, the one door: its request-limit budget, its "gh isn't
installed here" and its no-network answer hold for each. The merge is still one door (#411): GhCli.merge is what
merge_guard.pr_merge calls."""

import json

from .github import gh

CHECK_FAILED = ("failure", "timed_out", "cancelled", "action_required", "startup_failure", "error")


def _json(ok, out):
    try:
        return json.loads(out) if ok and out else None
    except ValueError:
        return None


class GhCli:
    """GitHub as it is, through gh. `cwd`: where gh runs (its repo's folder), None for shepherdr-task's own."""

    def __init__(self, cwd=None):
        self.cwd = cwd

    def pr_view(self, repo, ref, fields):
        """A pull request (a number, or a branch) as {field: value}, or None."""
        ok, out, _ = gh("pr", "view", str(ref), "--repo", repo, "--json", fields, cwd=self.cwd)
        d = _json(ok, out)
        return d if isinstance(d, dict) else None

    def prs(self, repo, head=None, state="open", fields="number,url,state,headRefName,headRefOid,baseRefName"):
        """The pull requests in a state (of a head branch, when named), or None where GitHub didn't answer."""
        ok, out, _ = gh("pr", "list", "--repo", repo, "--state", state, "--limit", "100", "--json", fields,
                        *(["--head", head] if head else []), cwd=self.cwd)
        d = _json(ok, out)
        return d if isinstance(d, list) else None

    def checks(self, repo, sha):
        """A commit's checks, each {name, status, conclusion}, or None where GitHub didn't answer."""
        ok, out, _ = gh("api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100", cwd=self.cwd)
        runs = _json(ok, out)
        ok, out, _ = gh("api", f"repos/{repo}/commits/{sha}/status", cwd=self.cwd)
        old = _json(ok, out)
        if not isinstance(runs, dict) or not isinstance(old, dict):
            return None
        return ([{"name": r.get("name"), "status": r.get("status"), "conclusion": r.get("conclusion")}
                 for r in runs.get("check_runs") or []]
                + [{"name": c.get("context"), "status": "in_progress" if c.get("state") == "pending" else "completed",
                    "conclusion": None if c.get("state") == "pending" else c.get("state")} for c in old.get("statuses") or []])

    def merge(self, repo, number, head, method="--squash"):
        """Merges the pull request exactly at `head` (never another commit), and never deletes its branch:
        (True, "") or (False, why)."""
        ok, _, err = gh("pr", "merge", str(number), "--repo", repo, "--match-head-commit", head, method, cwd=self.cwd)
        return ok, "" if ok else err

    def base(self, repo, branch):
        """The base's newest commit and what its checks say: {sha, state} with state one of red, pending, green or none,
        or None where GitHub didn't answer."""
        ok, out, _ = gh("api", f"repos/{repo}/branches/{branch}", cwd=self.cwd)
        d = _json(ok, out)
        sha = ((d or {}).get("commit") or {}).get("sha") if isinstance(d, dict) else None
        found = self.checks(repo, sha) if sha else None
        return None if found is None else {"sha": sha, "state": check_state(found)}


def check_state(found):
    """Red when any check failed, else pending while one still runs, else green; none when there are no checks."""
    if any(c.get("conclusion") in CHECK_FAILED for c in found):
        return "red"
    if any(c.get("status") != "completed" for c in found):
        return "pending"
    return "green" if found else "none"
