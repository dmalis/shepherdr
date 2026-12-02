"""The e2e run's GitHub repo: a private `<owner>/shepherdr-e2e-scratch` with a tiny project (test/e2e/project/).

Made once and reused: each run resets its main to the project's first commit, closes the pull requests an earlier run
left open and deletes their branches. Nothing from Shepherdr or the person's other projects goes in it, and it stays
private: a repo that turned public is refused. It is never deleted here (the Assistant does that at the end of E2E)."""
import json
import os
import re
import shutil
import subprocess
import tempfile

NAME = "shepherdr-e2e-scratch"
PROJECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project")
CHECK = "check"   # the one check main requires (project/.github/workflows/check.yml's job)
AUTHOR = ["-c", "user.name=Shepherdr e2e", "-c", "user.email=e2e@users.noreply.github.com"]


class RepoError(RuntimeError):
    pass


def run(cmd, cwd=None, check=True, timeout=120, env=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if check and r.returncode != 0:
        raise RepoError(f"{' '.join(cmd[:4])}: {(r.stderr or r.stdout).strip()[-400:]}")
    return r


def owner_of(slug):
    """'dmalis/shepherdr' -> 'dmalis' (the account this repo's remote is under)."""
    if not slug or "/" not in slug:
        raise RepoError(f"no owner in {slug!r}")
    return slug.split("/", 1)[0]


def owner():
    return owner_of(run(["gh", "repo", "set-default", "--view"]).stdout.strip())


class Scratch:
    def __init__(self, slug=None):
        self.slug = slug or f"{owner()}/{NAME}"
        self.url = f"https://github.com/{self.slug}.git"

    def gh(self, *args, check=True):
        return run(["gh", *args], check=check)

    def view(self):
        r = self.gh("repo", "view", self.slug, "--json", "visibility,defaultBranchRef", check=False)
        return json.loads(r.stdout) if r.returncode == 0 else None

    def create_if_missing(self):
        """The repo, only when GitHub says it does not exist: made private, with main at the project's first commit.
        An existing repo is never touched (no reset, no closed pull request, no deleted branch), and a lookup that fails
        for any other reason raises instead of being taken for "missing". -> True when it was made."""
        r = self.gh("repo", "view", self.slug, "--json", "visibility", check=False)
        if r.returncode == 0:
            if json.loads(r.stdout).get("visibility") != "PRIVATE":
                raise RepoError(f"{self.slug} isn't private: the e2e run never uses a public repo")
            return False
        if not re.search(r"could not resolve to a repository|not found", (r.stderr or "") + (r.stdout or ""), re.I):
            raise RepoError(f"gh repo view {self.slug}: {(r.stderr or r.stdout).strip()[-300:]}")
        self.gh("repo", "create", self.slug, "--private", "--description", "Scratch repo for Shepherdr's end-to-end run")
        self.reset_main()
        return True

    def ensure(self):
        """The repo, private, with main at the project's first commit. -> what was done, in words."""
        v = self.view()
        made = v is None
        if made:
            self.gh("repo", "create", self.slug, "--private", "--description", "Scratch repo for Shepherdr's end-to-end run")
            v = self.view()
        if not v or v.get("visibility") != "PRIVATE":
            raise RepoError(f"{self.slug} isn't private: the e2e run never uses a public repo")
        closed = self.close_open_prs()
        self.reset_main()
        self.delete_branches()
        return ("made" if made else "reused") + (f", closed {closed} open pull request(s)" if closed else "")

    def close_open_prs(self):
        r = self.gh("pr", "list", "-R", self.slug, "--state", "open", "--json", "number", check=False)
        prs = json.loads(r.stdout or "[]") if r.returncode == 0 else []
        for p in prs:
            self.gh("pr", "close", str(p["number"]), "-R", self.slug, "--comment", "Closed by the next e2e run.", check=False)
        return len(prs)

    def reset_main(self):
        d = tempfile.mkdtemp(prefix="e2e-main-")
        try:
            shutil.copytree(PROJECT, d, dirs_exist_ok=True)
            run(["git", "init", "-q", "-b", "main"], cwd=d)
            run(["git", "add", "-A"], cwd=d)
            run(["git", *AUTHOR, "commit", "-q", "-m", "A tiny project for Shepherdr's end-to-end run"], cwd=d)
            run(["git", "push", "-q", "--force", self.url, "main"], cwd=d, timeout=180)
        finally:
            shutil.rmtree(d, True)

    def delete_branches(self):
        r = self.gh("api", f"repos/{self.slug}/branches", "--paginate", "--jq", ".[].name", check=False)
        for b in (r.stdout or "").split():
            if b != "main":
                self.gh("api", "-X", "DELETE", f"repos/{self.slug}/git/refs/heads/{b}", check=False)

    def require_check(self):
        """Main requires the project's one check. -> None when set, else why not (a private repo on GitHub's free
        plan can't protect a branch: the run then goes on with no required check, and says so)."""
        body = json.dumps({"required_status_checks": {"strict": False, "contexts": [CHECK]}, "enforce_admins": False,
                           "required_pull_request_reviews": None, "restrictions": None})
        r = subprocess.run(["gh", "api", "-X", "PUT", f"repos/{self.slug}/branches/main/protection", "--input", "-"],
                           input=body, capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return None
        try:
            return json.loads(r.stdout).get("message") or r.stderr.strip()
        except ValueError:
            return (r.stderr or r.stdout).strip()[-300:]

    def push_main_change(self, message, files):
        """A commit straight on main (setup 6 makes main red, then green again): files {path: text}. -> its sha."""
        d = tempfile.mkdtemp(prefix="e2e-main-")
        try:
            run(["git", "clone", "-q", "--depth", "5", self.url, d], timeout=180)
            for path, text in files.items():
                if text is None:   # None removes the file
                    os.remove(os.path.join(d, path))
                    continue
                with open(os.path.join(d, path), "w") as f:
                    f.write(text)
            run(["git", "add", "-A"], cwd=d)
            run(["git", *AUTHOR, "commit", "-q", "-m", message], cwd=d)
            run(["git", "push", "-q", self.url, "HEAD:main"], cwd=d, timeout=180)
            return run(["git", "rev-parse", "HEAD"], cwd=d).stdout.strip()
        finally:
            shutil.rmtree(d, True)

    def file_on_main(self, path):
        r = self.gh("api", f"repos/{self.slug}/contents/{path}", "-H", "Accept: application/vnd.github.raw", check=False)
        return r.stdout if r.returncode == 0 else None

    def main_checks(self):
        """The newest main commit's check runs: [{name, status, conclusion}]."""
        r = self.gh("api", f"repos/{self.slug}/commits/main/check-runs", "--jq",
                    "[.check_runs[] | {name, status, conclusion}]", check=False)
        try:
            return json.loads(r.stdout or "[]")
        except ValueError:
            return []

    def checks_at(self, sha):
        """The conclusion of the check runs on one commit: "failure" if any failed, "success" if all passed,
        "pending" while one runs, None when there are none yet."""
        r = self.gh("api", f"repos/{self.slug}/commits/{sha}/check-runs", "--jq",
                    "[.check_runs[] | {name, status, conclusion}]", check=False)
        try:
            runs = json.loads(r.stdout or "[]")
        except ValueError:
            return None
        if not runs:
            return None
        if any(x.get("conclusion") in ("failure", "timed_out", "cancelled") for x in runs):
            return "failure"
        if any(x.get("status") != "completed" for x in runs):
            return "pending"
        return "success"

    def pr(self, number):
        """GitHub's own record of a pull request: its state, head commit, merge commit and checks."""
        r = self.gh("pr", "view", str(number), "-R", self.slug, "--json",
                    "number,state,mergedAt,headRefName,headRefOid,mergeCommit,statusCheckRollup,title,url",
                    check=False)
        return json.loads(r.stdout) if r.returncode == 0 else None

    def landed(self, number, head_sha=None):
        """A task's pull request as GitHub has it, for the judges: {number, state, merged_at, head_sha, merge_sha,
        checks, head_matches}; None when gh can't read it."""
        p = self.pr(number)
        if not p:
            return None
        rollup = p.get("statusCheckRollup") or []
        concl = [x.get("conclusion") or x.get("state") for x in rollup]
        checks = ("failure" if any(c in ("FAILURE", "TIMED_OUT", "CANCELLED", "ERROR") for c in concl)
                  else "success" if concl and all(c in ("SUCCESS", "NEUTRAL", "SKIPPED") for c in concl)
                  else "pending" if concl else None)
        return {"number": p.get("number"), "state": p.get("state"), "merged_at": p.get("mergedAt"),
                "head_sha": p.get("headRefOid"), "merge_sha": (p.get("mergeCommit") or {}).get("oid"),
                "checks": checks, "head_matches": None if not head_sha else p.get("headRefOid") == head_sha,
                "url": p.get("url")}

    def prs(self):
        r = self.gh("pr", "list", "-R", self.slug, "--state", "all", "--limit", "50", "--json",
                    "number,state,mergedAt,headRefName,title,createdAt", check=False)
        return json.loads(r.stdout or "[]") if r.returncode == 0 else []
