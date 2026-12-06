"""The GitHub port (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6.2): what the engine asks of GitHub about a task's pull
request (its view, its checks, its merge) and about its base, as one small interface with two adapters: GhCli, the real
one (gh), and MemoryForge (test/memory_ports.py). A module rebuilt from layer 5 on takes `forge` as an argument; the
program's edge passes GhCli(). GhCli is a facade over the code that reads GitHub today (github.pr_view, check_rows,
main_breaks.read): one reading of each answer, not a second one, and every call still goes through github.gh, the one
door, so its request-limit budget, its "gh isn't installed here" and its no-network answer hold. The merge is still one
door (#411): merge_guard.pr_merge asks GhCli.merge, and test_repo's guard allows no other caller."""

import json

from . import ghbudget, github

QUEUE = "query($owner: String!, $name: String!, $branch: String!) { repository(owner: $owner, name: $name) { mergeQueue(branch: $branch) { id } } }"
MERGED_CHUNK = 50   # pull requests per query in merged()
MERGED_PR = "p_%(n)d: pullRequest(number: %(n)d) { state mergedAt headRefOid mergeCommit { oid } }"
MERGED_QUERY = "query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { %s } }"
MOVED = "Its pull request on GitHub merges into another branch now: "   # GhCli.merge's refusal, the branch after it


def moved(err):
    """The branch a merge's refusal (GhCli.merge, base) says its pull request merges into now, else None."""
    return err[len(MOVED):] if isinstance(err, str) and err.startswith(MOVED) else None


def _name(out):
    """A `gh pr view --json baseRefName` answer's branch, exactly (#923), or "" when it isn't one."""
    try:
        return name if isinstance(name := json.loads(out or "null").get("baseRefName"), str) else ""
    except (ValueError, AttributeError):
        return ""


class GhCli:
    """GitHub as it is, through gh. `call`: the caller's gh (github.gh when None, looked up at each call)."""

    def __init__(self, call=None):
        self.call = call

    def pr_view(self, repo, number):
        """The pull request as GitHub has it (github.pr_view: gh pr view's fields, checks as statusCheckRollup, or
        checks_unknown set when they can't be read), or None when GitHub couldn't be asked."""
        return github.pr_view({"pr": {"repo": repo, "number": number}})

    def pr_for_push(self, repo, head, number=None, base=None):
        """The pull request a push of branch `head` runs GitHub's checks for: pull request `number` while it is open, else
        this repo's own open one from `head` into `base` (any base when None): its {title, headRefName, baseRefName}; {}
        when there is none (ready opens one); None when GitHub couldn't be asked."""
        call, fields = self.call or github.gh, "title,headRefName,baseRefName"
        try:
            if number:
                ok, out, _ = call("pr", "view", str(number), "--repo", repo, "--json", f"state,{fields}")
                got = json.loads(out) if ok else None
                if got is None or got["state"] == "OPEN":
                    return got and {k: got[k] for k in fields.split(",")}
            ok, out, _ = call("pr", "list", "--repo", repo, "--head", head, "--state", "open", "--json", f"isCrossRepository,{fields}")
            found = [p for p in json.loads(out) if not p.get("isCrossRepository") and (not base or p["baseRefName"] == base)] if ok else None
            return found if found is None else {k: found[0][k] for k in fields.split(",")} if found else {}
        except (ValueError, TypeError, KeyError):
            return None

    def checks(self, repo, sha):
        """A commit's checks: {rows (statusCheckRollup's), whole (both reads worked: a partial one leaves some out),
        limited (GitHub's request limit is out: rows then say nothing)}. No rows and not whole: unavailable."""
        rows, whole = github.check_rows(repo, sha)
        return {"rows": rows, "whole": whole, "limited": bool(ghbudget.held(("api",)))}

    def merge(self, repo, number, head, author_email, method="--squash", base=None):
        """Merges the pull request exactly at `head` (--match-head-commit), never deleting its branch, the merge commit's
        author `author_email` always named (a no-reply address: given none, GitHub names the account's personal one, #889):
        (ok, err). err says GitHub's refusal, or its request limit (ghbudget.limited(err)).
        base (dmalis/shepherdr#882): the branch it was decided to merge into, read on GitHub right before the call; one
        it merges into another branch now is never merged: err is moved()'s. GitHub's merge pins only the head (`sha`):
        nothing pins the base, so a retarget between this read and GitHub's merge can't be refused here."""
        call = self.call or github.gh
        # #923: as JSON, its name exactly as GitHub has it (gh's output is stripped, and so would a name's own spaces be)
        ok, out, err = call("pr", "view", str(number), "--repo", repo, "--json", "baseRefName") if base else (True, "", "")
        if (into := _name(out) if ok and base else "") != (base or ""):
            return False, f"{MOVED}{into}" if into else err if ghbudget.limited(err) else (
                f"Couldn't reach pull request #{number} on GitHub to read the branch it merges into.")
        ok, _, err = call("pr", "merge", str(number), "--repo", repo, method, "--match-head-commit", head or "",
                          "--author-email", author_email)
        return ok, err

    def tip(self, repo, branch):
        """The branch's newest commit, read from the branch itself (the refs API), or None when GitHub didn't answer.
        Never a pull request's baseRefOid: GitHub refreshes that only when it next works out the pull request's
        mergeability, and #1005 merged on one three merges old (layer 8, land_line)."""
        ok, out, _ = (self.call or github.gh)("api", f"repos/{repo}/git/ref/heads/{branch}", "--jq", ".object.sha")
        return out.strip() or None if ok else None

    def contains(self, repo, head, sha):
        """Whether commit head has commit sha in its history (the compare API: sha...head is ahead or identical), or
        None when GitHub didn't answer."""
        ok, out, _ = (self.call or github.gh)("api", f"repos/{repo}/compare/{sha}...{head}", "--jq", ".status")
        return out.strip() in ("ahead", "identical") if ok and out.strip() else None

    def commit(self, repo, sha):
        """A commit as GitHub has it: {parents: their shas in order, tree: its tree's sha}, or None when GitHub didn't
        answer (merge_wait.carry reads a head Herdr never pushed)."""
        ok, out, _ = (self.call or github.gh)("api", f"repos/{repo}/commits/{sha}", "--jq",
                                              "{parents: [.parents[].sha], tree: .commit.tree.sha}")
        try:
            got = json.loads(out) if ok else None
            return {"parents": [str(p) for p in got["parents"]], "tree": str(got["tree"])} if got else None
        except (ValueError, TypeError, KeyError):
            return None

    def has_queue(self, repo, branch):
        """Whether the branch lands through GitHub's merge queue (which checks each entry on the base's newest commit
        itself), or None when GitHub didn't answer."""
        owner, _, name = repo.partition("/")
        ok, out, _ = (self.call or github.gh)("api", "graphql", "-f", f"query={QUEUE}", "-F", f"owner={owner}",
                                              "-F", f"name={name}", "-F", f"branch={branch}", "--jq", ".data.repository.mergeQueue.id")
        return bool(out.strip()) and out.strip() != "null" if ok else None

    def merged(self, repo, numbers):
        """Which of these pull requests GitHub merged (dmalis/shepherdr#1120, merged_sweep.py): {number: {mergedAt,
        headRefOid, mergeCommit}} for each merged one, one GraphQL query per MERGED_CHUNK of them; None when GitHub
        didn't answer (nothing is known then, never "none merged")."""
        owner, _, name = (repo or "").partition("/")
        numbers = sorted({int(n) for n in numbers})
        if not (owner and name):
            return None
        found = {}
        for i in range(0, len(numbers), MERGED_CHUNK):
            part = numbers[i:i + MERGED_CHUNK]
            q = MERGED_QUERY % " ".join(MERGED_PR % {"n": n} for n in part)
            ok, out, _ = (self.call or github.gh)("api", "graphql", "-f", f"query={q}", "-F", f"owner={owner}",
                                                  "-F", f"name={name}")
            try:
                node = json.loads(out)["data"]["repository"] if ok else None
            except (ValueError, TypeError, KeyError):
                node = None
            if not isinstance(node, dict):
                return None
            for n in part:
                p = node.get(f"p_{n}")
                if isinstance(p, dict) and p.get("state") == "MERGED":
                    found[n] = {k: p.get(k) for k in ("mergedAt", "headRefOid", "mergeCommit")}
        return found

    def base(self, repo, branch):
        """The base's newest commits and what judges them (main_breaks.read): {commits, required (the required checks'
        names), seen_ci (any of its last seen commits has a check)}, or None when GitHub didn't answer or its rules can't
        be read (never green)."""
        from . import main_breaks
        got = main_breaks.read(repo, branch)
        return None if got is None else dict(zip(("commits", "required", "seen_ci"), got))
