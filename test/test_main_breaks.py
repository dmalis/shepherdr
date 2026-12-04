"""When main breaks (dmalis/shepherdr#730, slice 3a; shepherdr_task/main_breaks.py): merges wait while their base is red.

Run in test_task_delivery.TaskFlow's throwaway git repo and store (its setUp reused, never subclassed): the base's
commits are the repo's real ones, and a fake gh answers GitHub's reads of them (their checks, the base's rules, the merge
queue) from what each test says, logging every call. hc is never run, nor the real gh."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import agents, github, landing, main_breaks, merge_guard, settings as settings_mod  # noqa: E402
from cmdspace import commands  # noqa: E402
import test_task_delivery  # noqa: E402

import no_base_ci  # noqa: E402  (dmalis/shepherdr#889: the merge's author is not under test here; the base is)


def setUpModule():
    no_base_ci.fixed_author()
    no_base_ci.up_to_date()   # layer 8's Land only up to date: test_land_up_to_date.py's


def tearDownModule():
    no_base_ci.restore()


MIN = 60_000
RUN ="https://github.com/o/r/actions/runs/{}/job/1"


def run(name, conclusion, n=7, status="COMPLETED", at="2026-12-01T10:00:00Z", wf="check.yml", app="github-actions", app_id=None):
    """One check run as GitHub's GraphQL gives it on a commit: a GitHub Actions job of workflow file wf by default
    (wf None: an outside CI's, app its app)."""
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion if status == "COMPLETED" else None,
            "detailsUrl": RUN.format(n), "url": RUN.format(n), "startedAt": at, "completedAt": at if status == "COMPLETED" else None,
            "checkSuite": {"app": {"slug": app, **({"databaseId": app_id} if app_id else {})}, "workflowRun": {"workflow": {"resourcePath": f"/o/r/actions/workflows/{wf}"}}
                           if wf else None}}


class FakeGH:
    """GitHub as gh answers it. checks: {sha: [check nodes] or None (no rollup at all)}; required: the check names the
    base's rules require; queue: {pr number: {"in", "auto"}}; refuse: the mutations it refuses; down: every read fails.
    calls: what was asked."""

    def __init__(self, test):
        self.test, self.checks, self.required, self.queue, self.refuse, self.down, self.calls = test, {}, ["check"], {}, set(), False, []
        self.into = "main"   # the branch its pull request merges into, as the merge call reads it right before (#882)
        # layer 8: the repo's Actions switch (True on, False off) and its workflows on GitHub ({path: state});
        # None: GitHub doesn't answer that read
        self.actions, self.workflows = None, None

    def __call__(self, *a, cwd=None):
        self.calls.append(a)
        if self.down:
            return False, "", "HTTP 502"
        if a[:2] == ("pr", "merge"):
            return (False, "", self.merge_err) if getattr(self, "merge_err", None) else (True, "", "")
        if a[:2] == ("pr", "view"):
            return True, json.dumps({"baseRefName": self.into}), ""   # --json baseRefName
        if a[0] == "api" and a[1] == "repos/o/r/rules/branches/main":
            return True, json.dumps([{"type": "required_status_checks", "parameters": {"required_status_checks": [
                {"context": n} if isinstance(n, str) else {"context": n[0], "integration_id": n[1]}
                for n in self.required]}}]), ""
        if a[0] == "api" and a[1] == "repos/o/r/actions/permissions" and self.actions is not None:
            return True, json.dumps({"enabled": self.actions, "allowed_actions": "all"}), ""
        if a[:3] == ("api", "--paginate", "repos/o/r/actions/workflows?per_page=100") and self.workflows is not None:
            return True, "".join(f"{p}\t{st}\n" for p, st in self.workflows.items()), ""
        if a[0] == "api" and a[1] == "repos/o/r/branches/main":
            return True, json.dumps({"name": "main", "protected": False}), ""
        query = next((x for x in a if x.startswith("query=")), "")
        if "statusCheckRollup" in query and "history" in query:
            n = int(next(x for x in a if x.startswith("n="))[2:])
            shas = self.test.git(self.test.main, "rev-list", f"--max-count={n}", "main").split()
            nodes = [{"oid": sha, "message": self.test.git(self.test.main, "log", "-1", "--format=%B", sha),
                      "statusCheckRollup": None if self.checks.get(sha) is None else {"contexts": {"nodes": self.checks[sha]}}}
                     for sha in shas]
            # the deeper read: only whether each commit has any check (GitHub gives no rollup for a commit without)
            deep = self.test.git(self.test.main, "rev-list", f"--max-count={main_breaks.SEEN}", "main").split()
            seen = [{"statusCheckRollup": {"state": "SUCCESS"} if self.checks.get(sha) else None} for sha in deep]
            return True, json.dumps({"data": {"repository": {"ref": {"target": {
                "history": {"nodes": nodes}, "seen": {"nodes": seen}}}}}}), ""
        if "isInMergeQueue" in query:
            n = int(next(x for x in a if x.startswith("n="))[2:])
            q = self.queue[n]
            return True, json.dumps({"data": {"repository": {"pullRequest": {
                "id": f"PR_{n}", "state": "OPEN", "isInMergeQueue": q["in"],
                "autoMergeRequest": {"enabledAt": "x"} if q["auto"] else None}}}}), ""
        if "dequeuePullRequest" in query or "disablePullRequestAutoMerge" in query:
            n = int(next(x for x in a if x.startswith("id=PR_"))[6:])
            what = "dequeue" if "dequeuePullRequest" in query else "no-auto"
            if what in self.refuse:
                return False, "", "HTTP 502: Bad Gateway"
            self.queue[n]["in" if what == "dequeue" else "auto"] = False
            return True, "{}", ""
        return False, "", f"unexpected: {a}"

    def merges(self):
        return [c for c in self.calls if c[:2] == ("pr", "merge")]

    def taken_out(self):
        return [int(next(x for x in c if x.startswith("id=PR_"))[6:]) for c in self.calls
                if any("dequeuePullRequest" in x for x in c)]


class Base(unittest.TestCase):
    _f = test_task_delivery.TaskFlow
    setUp_flow, patch, git, commit, settings = _f.setUp, _f.patch, _f.git, _f.commit, _f.settings

    def setUp(self):
        self.setUp_flow()
        self.clock = [main_breaks.ms_of("2026-12-01T10:20:00Z")]  # the same day as the runs below
        self.gh = FakeGH(self)
        self.patch(github, "gh", self.gh)
        for kept in (github._WORKFLOW_STATES, github._ACTIONS_ON):   # one repo's GitHub reads, kept across tests
            kept.clear()
            self.addCleanup(kept.clear)
        self.patch(main_breaks, "now", lambda: self.clock[0])
        self.settings({})
        self.task.update(state="ready", pr={"number": 7, "repo": "o/r", "url": "u7"}, auto_merge="checks")
        self.task.setdefault("set", {})["proof"] = "off"  # SD-576: not about Proof (on, none yet: it holds every merge)
        self.head = self.commit(self.task["worktree"], "the task's work", "work.txt")
        self.task["head"] = self.head

    def main_commit(self, words, *checks):
        """A new newest commit on main, with these checks on GitHub (none given: no checks reported at all)."""
        sha = self.commit(self.main, words)
        self.gh.checks[sha] = list(checks) if checks else None
        return sha

    def next_pass(self):
        """The scheduler's next pass: a new task list opened, so no read of this one is kept."""
        if hasattr(self.store, "_main_breaks_seen"):
            delattr(self.store, "_main_breaks_seen")
        self.clock[0] += MIN

    def merge(self, t=None, base="main", accept=False):
        """The one merge guard, as every merge reaches it (the tick's, Merge's, Accept's)."""
        t = t or self.task
        v = {"headRefOid": t["head"], "statusCheckRollup": [], "baseRefName": base, "state": "OPEN"}
        self.gh.into = base
        return merge_guard.pr_merge(t, t["head"], "--squash", v, self.store, call=self.gh, accept=accept)


class TheHold(Base):
    def test_a_red_base_holds_a_ready_task_and_it_lands_on_green(self):
        self.main_commit("an earlier change", run("check", "SUCCESS", 5))
        self.main_commit("the change that broke it", run("check", "FAILURE", 7), run("lint", "SUCCESS", 7))
        ok, err, held = self.merge()
        self.assertTrue(held)
        self.assertFalse(ok)
        self.assertEqual(self.gh.merges(), [], "GitHub is never asked to merge")
        self.assertRegex(err, r"^Waits: main is red since \d\d:\d\d \(check\)$")
        self.assertTrue(commands.merge_waits(err), "a wait: never sent back to its agent as a failed merge")
        self.assertTrue(merge_guard.checks_wait(err))
        bw = self.task["base_wait"]
        self.assertEqual((bw["state"], bw["check"], bw["url"]), ("red", "check", RUN.format(7)), "its card links the failing run")
        self.assertEqual(main_breaks.wait_line(self.task), err, "its row says why")
        self.assertEqual(self.task["auto_merge"], "checks", "still merging by itself")
        # still red at the next pass: the same since, nothing merges
        self.next_pass()
        self.assertEqual(self.merge()[1], err)
        # a fix lands on main and its checks pass: it lands by itself, on the next merge decision
        self.next_pass()
        self.main_commit("the fix", run("check", "SUCCESS", 9))
        ok, err, held = self.merge()
        self.assertTrue(ok, err)
        self.assertFalse(held)
        self.assertEqual(len(self.gh.merges()), 1)
        self.assertNotIn("base_wait", self.task)
        self.assertNotIn("red_since", main_breaks.place(self.store, "main"))

    def test_main_s_newest_commit_decides_never_an_earlier_green(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.main_commit("still running", run("check", None, 6, status="IN_PROGRESS"))
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit is still being checked"))
        self.assertEqual(self.gh.merges(), [])

    def test_a_ci_base_with_no_runs_yet_holds_even_past_20_minutes(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.main_commit("pushed, nothing reported yet")   # no rollup at all
        for _ in range(3):
            ok, err, held = self.merge()
            self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))
            self.next_pass()
            self.clock[0] += 15 * MIN
        self.assertEqual(self.gh.merges(), [], "no time turns no answer into a yes")

    def test_an_empty_run_list_holds_too(self):
        """Nothing required by its rules, but CI runs there: an empty check list on its newest commit is no answer"""
        self.gh.required = []
        self.main_commit("green", run("check", "SUCCESS", 5))
        sha = self.main_commit("pushed")
        self.gh.checks[sha] = []
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))
        self.clock[0] += 25 * MIN
        self.next_pass()
        self.assertTrue(self.merge()[2])
        # a base once seen with CI stays one, even with no check on any commit GitHub shows now
        for i in range(main_breaks.DEPTH):
            self.gh.checks[self.main_commit(f"pushed {i}")] = []
        self.next_pass()
        self.assertTrue(self.merge()[2])
        self.assertEqual(self.gh.merges(), [])

    def test_a_required_check_not_reported_holds_whatever_else_passed(self):
        self.main_commit("only lint ran", run("lint", "SUCCESS", 5))
        self.assertTrue(self.merge()[2])

    def test_only_github_skipping_checks_lets_the_commit_before_decide(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.main_commit("docs only [skip ci]")
        ok, err, held = self.merge()
        self.assertTrue(ok, err)
        # a check GitHub ran and marked skipped passes too
        self.next_pass()
        self.main_commit("skipped by its paths filter", run("check", "SKIPPED", 8))
        self.assertTrue(self.merge()[0])

    def test_a_repo_without_ci_never_holds(self):
        self.gh.required = []
        ok, err, held = self.merge()
        self.assertTrue(ok, err)

    def test_github_not_answering_holds(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.gh.down = True
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's checks couldn't be read on GitHub"))

    def test_off_merges_as_before(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.settings({"everywhere": {"tasks": {"main_breaks": "off"}}})
        ok, err, held = self.merge()
        self.assertTrue(ok, err)
        self.assertNotIn("base_wait", self.task)
        self.assertEqual(settings_mod.DEFAULTS["tasks"][main_breaks.KEY], main_breaks.DEFAULT)
        self.assertEqual(main_breaks.DEFAULT, "hold")

    def test_each_green_decision_reads_again_and_sees_a_red_change_in_the_same_pass(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        reads = lambda: len([c for c in self.gh.calls if any("statusCheckRollup" in x for x in c)])  # noqa: E731
        other = dict(self.task, id=2, pr={"number": 8, "repo": "o/r"})
        self.store.data["tasks"].append(other)
        self.assertTrue(self.merge()[0])
        # within the same pass someone else's push breaks main: the next decision reads it, never the green one
        self.main_commit("broken by a push from elsewhere", run("check", "FAILURE", 7))
        ok, err, held = self.merge(other)
        self.assertEqual((ok, held), (False, True), err)
        self.assertEqual(reads(), 2, "a green answer is never reused")
        self.assertEqual(len(self.gh.merges()), 1)

    def test_a_hold_is_shared_within_a_pass_and_a_merge_into_main_reads_again(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        reads = lambda: len([c for c in self.gh.calls if any("statusCheckRollup" in x for x in c)])  # noqa: E731
        other = dict(self.task, id=2, pr={"number": 8, "repo": "o/r"})
        self.store.data["tasks"].append(other)
        self.merge()
        self.merge(other)
        self.assertEqual(reads(), 1, "a red read is shared in one pass: it only holds")
        main_breaks.forget(self.store, "main")   # Shepherdr merged into main (github.watch_main)
        self.merge(other)
        self.assertEqual(reads(), 2)
        self.next_pass()
        self.merge(other)
        self.assertEqual(reads(), 3, "never kept across passes")

    def test_a_skip_ci_commit_s_own_failure_still_holds(self):
        """[skip ci] skips GitHub's push runs, but a run started by hand on that commit can still fail there"""
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.main_commit("docs only [skip ci]", run("check", "FAILURE", 8))
        ok, err, held = self.merge()
        self.assertEqual((ok, held), (False, True), err)
        self.assertRegex(err, r"^Waits: main is red since \d\d:\d\d \(check\)$")
        self.assertEqual(self.task["base_wait"]["url"], RUN.format(8))
        self.next_pass()
        self.main_commit("more docs [skip ci]", run("check", None, 9, status="IN_PROGRESS"))
        self.assertTrue(self.merge()[2], "still being checked holds too")

    def test_a_green_status_never_hides_a_failed_check_run_of_the_same_name(self):
        status = {"__typename": "StatusContext", "context": "check", "state": "SUCCESS",
                  "targetUrl": "https://ci.example.org/1", "createdAt": "2026-12-01T10:05:00Z"}
        self.main_commit("broken", run("check", "FAILURE", 7, at="2026-12-01T10:00:00Z"), status)
        ok, err, held = self.merge()
        self.assertEqual((ok, held), (False, True), err)
        self.assertEqual(self.task["base_wait"]["url"], RUN.format(7))
        # nor another app's green check run of the same name
        self.next_pass()
        theirs = dict(run("check", "SUCCESS", 9, at="2026-12-01T10:10:00Z"), checkSuite={"app": {"slug": "other-ci"}})
        mine = dict(run("check", "FAILURE", 8), checkSuite={"app": {"slug": "github-actions"}})
        self.main_commit("broken again", mine, theirs)
        self.assertTrue(self.merge()[2])

    def test_a_cancelled_check_holds_as_red_named_so(self):
        """GitHub blocks a merge on a cancelled required check too: it holds as red, says it was cancelled and links
        it, never "no checks yet"; a re-run that passes lets it through"""
        self.main_commit("cancelled", run("check", "CANCELLED", 7))
        ok, err, held = self.merge()
        self.assertEqual((ok, held), (False, True), err)
        self.assertRegex(err, r"^Waits: main is red since \d\d:\d\d \(check cancelled\)$")
        self.assertEqual((self.task["base_wait"]["state"], self.task["base_wait"]["url"]), ("red", RUN.format(7)))
        self.next_pass()
        self.main_commit("re-run", run("check", "CANCELLED", 7, at="2026-12-01T10:00:00Z"),
                         run("check", "SUCCESS", 8, at="2026-12-01T10:10:00Z"))
        self.assertTrue(self.merge()[0])

    def test_a_check_required_from_one_app_is_met_only_by_that_app(self):
        """A rule that takes check only from one GitHub App (its integration_id): another app's green check of that
        name never stands in for it; that app's own does. A commit status still counts (GitHub's read doesn't say its
        source)."""
        self.gh.required = [("check", 15368)]
        self.main_commit("theirs", run("check", "SUCCESS", 7, app="other-ci", app_id=999, wf=None))
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))
        self.next_pass()
        self.main_commit("ours", run("check", "SUCCESS", 8, app_id=15368))
        self.assertTrue(self.merge()[0])
        from shepherdr_task import main_breaks as mb
        rows = mb.rows_of({"statusCheckRollup": {"contexts": {"nodes": [
            {"__typename": "StatusContext", "context": "check", "state": "SUCCESS", "createdAt": "2026-12-01T10:00:00Z"}]}}})
        self.assertTrue(mb.met("check", 15368, rows))
        self.assertFalse(mb.met("check", 15368, mb.rows_of({"statusCheckRollup": {"contexts": {"nodes": [
            run("check", "SUCCESS", app_id=999)]}}})))
        # branch protection says it as checks[].app_id (-1 or none: any source) and contexts
        answers = {"repos/o/r/rules/branches/main": [],
                   "repos/o/r/branches/main": {"protection": {"required_status_checks": {
                       "contexts": ["check", "lint", "ext"],
                       "checks": [{"context": "check", "app_id": 15368}, {"context": "lint", "app_id": -1},
                                  {"context": "ext", "app_id": None}]}}}}
        with mock.patch("shepherdr_task.github.gh", lambda *a, **k: (True, json.dumps(answers[a[1]]), "")):
            self.assertEqual(mb.required_checks("o/r", "main"), {("check", 15368), ("lint", None), ("ext", None)})

    def test_two_workflows_jobs_of_the_same_name_are_each_their_own(self):
        """Two GitHub Actions workflows, each with a job named check: a newer green one never hides the other's failure;
        only a re-run of the same workflow's job replaces it"""
        self.main_commit("broken", run("check", "FAILURE", 7, wf="a.yml", at="2026-12-01T10:00:00Z"),
                         run("check", "SUCCESS", 8, wf="b.yml", at="2026-12-01T10:10:00Z"))
        ok, err, held = self.merge()
        self.assertEqual((ok, held), (False, True), err)
        self.assertEqual(self.task["base_wait"]["url"], RUN.format(7))
        self.next_pass()
        self.main_commit("re-run", run("check", "FAILURE", 7, wf="a.yml", at="2026-12-01T10:00:00Z"),
                         run("check", "SUCCESS", 9, wf="a.yml", at="2026-12-01T10:10:00Z"))
        self.assertTrue(self.merge()[0], "the same job, run again green")

    def test_a_skip_ci_commit_still_needs_an_outside_ci_s_checks(self):
        """[skip ci] stops GitHub Actions only: a required check from another app must report on that commit too"""
        self.gh.required = ["check", "ext"]
        self.main_commit("green", run("check", "SUCCESS", 5), run("ext", "SUCCESS", 6, wf=None, app="other-ci"))
        notes = self.main_commit("notes [skip ci]")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))
        self.next_pass()
        self.gh.checks[notes] = [run("ext", "SUCCESS", 7, wf=None, app="other-ci")]
        self.assertTrue(self.merge()[0], "it reported there: Actions' check is the commit before's")

    def test_a_base_with_ci_further_back_than_the_newest_commits_still_holds(self):
        """Seven empty pushes after the last checked commit: the deeper read still finds its CI, on a fresh store"""
        self.gh.required = []
        self.main_commit("green", run("check", "SUCCESS", 5))
        for i in range(main_breaks.DEPTH + 1):
            self.main_commit(f"pushed {i}")
        self.assertNotIn("ci", main_breaks.place(self.store, "main"), "never seen here before")
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))

    def test_an_outside_ci_s_failure_links_its_run_on_github(self):
        outside = dict(run("check", "FAILURE", 7), detailsUrl="https://ci.example.org/build/7",
                       url="https://github.com/o/r/runs/77")
        self.main_commit("broken", outside)
        self.merge()
        self.assertEqual(self.task["base_wait"]["url"], "https://github.com/o/r/runs/77")


CHECK_YML = """name: Check

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]
    paths-ignore:
      - '**/*.md'
      - 'docs/**'
  workflow_dispatch:
"""


class DocsOnlyMerges(Base):
    """A docs-only merge leaves main's newest commit with no Check (check.yml's push paths-ignore): only when every file
    it changes is in a push trigger's paths-ignore, read from the workflow at that very commit, does the commit before
    decide, exactly as it says (red stays red, running waits, none holds), at most WALK commits back."""

    def code(self, words, *checks, yml=CHECK_YML):
        """A code commit on main that also writes check.yml as given."""
        os.makedirs(os.path.join(self.main, ".github", "workflows"), exist_ok=True)
        with open(os.path.join(self.main, ".github", "workflows", "check.yml"), "w") as f:
            f.write(yml)
        self.git(self.main, "add", ".github")
        return self._commit(words, "app.py", checks)

    def _commit(self, words, file, checks):
        if file:
            self.commit_file(file, words)
        sha = self.commit(self.main, words)
        self.gh.checks[sha] = list(checks) if checks else None
        return sha

    def commit_file(self, file, words):
        path = os.path.join(self.main, file)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write(words + "\n")
        self.git(self.main, "add", file)

    def docs(self, words="docs", *checks, file="docs/guide.md"):
        return self._commit(words, file, checks)

    def test_a_docs_only_merge_after_a_red_one_still_holds_red(self):
        self.code("broken", run("check", "FAILURE", 7))
        self.docs()
        self.docs("readme", file="README.md")
        ok, err, held = self.merge()
        self.assertTrue(held)
        self.assertRegex(err, r"^Waits: main is red since \d\d:\d\d \(check\)$")
        self.assertEqual(self.task["base_wait"]["url"], RUN.format(7), "the code commit's failing run")

    def test_a_docs_only_merge_after_a_green_one_never_stalls(self):
        self.code("green", run("check", "SUCCESS", 5))
        self.docs()
        ok, err, held = self.merge()
        self.assertTrue(ok, err)
        self.assertEqual(len(self.gh.merges()), 1)

    def test_the_commit_before_decides_exactly(self):
        self.code("checking", run("check", None, 5, status="IN_PROGRESS"))
        self.docs()
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit is still being checked", True))
        self.next_pass()
        self.code("pushed, nothing reported yet")
        self.docs("more docs")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))

    def test_another_workflow_s_green_on_the_docs_commit_never_decides_and_its_red_holds(self):
        self.code("broken", run("check", "FAILURE", 7))
        self.docs("docs", run("fork-check", "SUCCESS", 8))
        self.gh.required = []
        self.assertRegex(self.merge()[1], r"^Waits: main is red since .*\(check\)$")
        self.next_pass()
        self.code("fixed", run("check", "SUCCESS", 9))
        self.docs("docs again", run("fork-check", "FAILURE", 10))
        self.assertRegex(self.merge()[1], r"^Waits: main is red since .*\(fork-check\)$")

    def test_a_check_another_workflow_runs_on_every_push_must_report_on_the_docs_commit(self):
        """check.yml skips the docs push, fork-check.yml runs on every push: until fork-check reports on the docs
        commit itself, the code commit's green fork-check never stands in for it (required or not)"""
        for required in (["check", "fork-check"], []):
            with self.subTest(required=required):
                self.next_pass()
                self.gh.required = required
                self.code("green", run("check", "SUCCESS", 5), run("fork-check", "SUCCESS", 6, wf="fork-check.yml"))
                docs = self.docs()
                self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))
                self.next_pass()
                self.gh.checks[docs] = [run("fork-check", None, 8, wf="fork-check.yml", status="IN_PROGRESS")]
                self.assertEqual(self.merge()[1:], ("Waits: main's newest commit is still being checked", True))
                self.next_pass()
                self.gh.checks[docs] = [run("fork-check", "SUCCESS", 8, wf="fork-check.yml")]
                self.assertTrue(self.merge()[0], "reported green there: check is the code commit's")

    def test_left_out_only_required_checks_gate_when_the_rules_name_some(self):
        """As on GitHub's own merge button: with check required, fork-check (another workflow) failing, or not reported
        yet on a docs commit, doesn't hold"""
        self.gh.required = ["check"]
        self.code("fork rules broken", run("check", "SUCCESS", 5), run("fork-check", "FAILURE", 6, wf="fork-check.yml"))
        self.assertTrue(self.merge()[0])
        self.next_pass()
        self.docs()
        self.assertTrue(self.merge()[0])

    def test_a_known_red_stays_shown_while_another_check_waits(self):
        """check failed on the code commit, the docs commit after it skipped check.yml: while fork-check hasn't reported
        there yet, or still runs, the card keeps naming the failed check and linking its run"""
        for required in (["check", "fork-check"], []):
            with self.subTest(required=required):
                self.next_pass()
                self.gh.required = required
                self.code("broken", run("check", "FAILURE", 5), run("fork-check", "SUCCESS", 6, wf="fork-check.yml"))
                docs = self.docs()
                ok, err, held = self.merge()
                self.assertTrue(held)
                self.assertRegex(err, r"^Waits: main is red since \d\d:\d\d \(check\)$")
                self.assertEqual(self.task["base_wait"]["url"], RUN.format(5))
                self.next_pass()
                self.gh.checks[docs] = [run("fork-check", None, 8, wf="fork-check.yml", status="IN_PROGRESS")]
                self.assertRegex(self.merge()[1], r"^Waits: main is red since \d\d:\d\d \(check\)$")

    def test_an_empty_history_holds_while_a_workflow_runs_on_pushes_to_main(self):
        """No check on the last SEEN commits, nothing required, never seen here: a base without CI only when no
        workflow at its newest commit runs on pushes to it (the first push that adds one, before its first run)"""
        self.gh.required = []
        self.code("pull requests only", yml="name: Check\non:\n  pull_request:\n  workflow_dispatch:\n")
        self.assertTrue(self.merge()[0], "no workflow runs on pushes to main: no CI there")
        self.next_pass()
        self.code("adds CI")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))
        self.next_pass()
        self.code("broken", run("check", "FAILURE", 7))
        for i in range(main_breaks.SEEN):
            self.main_commit(f"pushed {i}")
        main_breaks.place(self.store, "main").pop("ci", None)   # a fresh store: only the workflow at main says CI
        self.assertTrue(self.merge()[2], "50 commits without checks on a CI branch still hold")

    def test_which_workflows_run_on_pushes_to_a_branch(self):
        from shepherdr_task.skipped_push import push_runs
        self.assertTrue(push_runs(CHECK_YML, "main"), "paths filters still make it CI")
        self.assertFalse(push_runs(CHECK_YML, "release"))
        for text, want in (("on: push\n", True), ("on: [pull_request, push]\n", True), ("on: pull_request\n", False),
                           ("on:\n  push:\n    branches-ignore: [main]\n", False),
                           ("on:\n  push:\n    tags: ['v*']\n", False),
                           ("on:\n  push:\n    branches: ['rel/**', main]\n", True),
                           ("on:\n  schedule:\n    - cron: '0 0 * * *'\n", False),
                           ("on: {push: {}}\n", None), ("on:\n  push:\n    branches: ['main?']\n", None),
                           ("on:\n  push:\n    branches: [ma+in]\n", None), ("on:\n  push:\n    branches: ['!x']\n", None), ("name: x\n", None)):
            self.assertEqual(push_runs(text, "main"), want, text)

    def test_every_way_to_write_the_triggers_is_read_or_unsure(self):
        """A list of triggers and quoted keys are read; a trigger's own settings are never a trigger; any other shape
        is unsure (CI), never "no push" """
        from shepherdr_task.skipped_push import push_runs
        for text, want in (("on:\n  - push\n  - pull_request\n", True), ("on:\n  - 'push'  # main\n", True),
                           ("on:\n  - pull_request\n", False), ("on:\n  'push':\n", True), ('on:\n  "push": null\n', True),
                           ('on:\n  "pull_request":\n', False),
                           ("on:\n  workflow_dispatch:\n    inputs:\n      push:\n        type: string\n", False),
                           ("on:\n  push\n", None), ("on:\n  - push\n  pull_request:\n", None),
                           ("on:\n  - push: {}\n", None), ("on:\n    pull_request:\n  push:\n", None), ("on:\n", None),
                           ("on: # the triggers\n  - push\n", True)):
            self.assertEqual(push_runs(text, "main"), want, text)

    def test_a_skipped_commit_s_own_green_clears_an_older_red_of_that_check(self):
        """fork-check failed on the code commit and passed on the docs commit after it: the docs commit's own answer
        decides fork-check; check.yml's check, skipped there, is still the code commit's (red stays red)"""
        self.gh.required = ["check", "fork-check"]
        self.code("fork rules broken", run("check", "SUCCESS", 5), run("fork-check", "FAILURE", 6, wf="fork-check.yml"))
        docs = self.docs()
        self.assertTrue(self.merge()[2], "nothing on the docs commit yet")
        self.next_pass()
        self.gh.checks[docs] = [run("fork-check", "SUCCESS", 8, wf="fork-check.yml")]
        self.assertTrue(self.merge()[0], "fork-check passed on the docs commit")
        self.next_pass()
        self.code("check broken", run("check", "FAILURE", 9), run("fork-check", "SUCCESS", 10, wf="fork-check.yml"))
        docs = self.docs()
        self.gh.checks[docs] = [run("fork-check", "SUCCESS", 11, wf="fork-check.yml")]
        ok, err, held = self.merge()
        self.assertEqual((ok, held), (False, True), err)
        self.assertEqual(self.task["base_wait"]["url"], RUN.format(9))

    def test_a_change_outside_paths_ignore_decides_itself(self):
        self.code("green", run("check", "SUCCESS", 5))
        self.commit_file("docs/guide.md", "words")
        self._commit("docs and code", "app.py", ())
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))

    def test_only_the_workflow_at_that_commit_counts(self):
        self.code("green", run("check", "SUCCESS", 5), yml=CHECK_YML.replace("    paths-ignore:\n      - '**/*.md'\n"
                                                                                "      - 'docs/**'\n", ""))
        self.docs()
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True),
                         "no paths-ignore at that commit: the Check it lacks is no answer")

    def test_an_empty_commit_is_never_docs_only(self):
        self.code("green", run("check", "SUCCESS", 5))
        self.main_commit("empty")
        self.assertTrue(self.merge()[2])

    def test_never_more_than_walk_commits_back(self):
        self.code("green", run("check", "SUCCESS", 5))
        for i in range(main_breaks.WALK):
            self.docs(f"docs {i}")
        self.assertTrue(self.merge()[0], "WALK docs-only commits: the green one is still reached")
        self.next_pass()
        self.docs("one more")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))

    def test_a_push_of_code_then_docs_is_decided_by_the_docs_commit_s_own_check(self):
        """GitHub checks only a push's newest commit: a docs-only one on top of code in the same push has the Check (run
        on its tree, the code included), its code commit none. That answer decides: red holds, green merges."""
        self.code("green", run("check", "SUCCESS", 5))
        self.code("code, pushed with the docs")
        self.docs("docs", run("check", "FAILURE", 6))
        self.assertTrue(self.merge()[2])
        self.next_pass()
        self.code("fixed, pushed with the docs")
        self.docs("docs", run("check", "SUCCESS", 7))
        self.assertTrue(self.merge()[0])

    def test_a_commit_not_here_even_after_a_fetch_is_never_passed_over(self):
        from shepherdr_task import skipped_push
        self.code("green", run("check", "SUCCESS", 5))
        docs = self.docs()
        self.assertTrue(skipped_push.skipped(self.main, "main", docs, []))
        fetched = []
        self.assertFalse(skipped_push.skipped(self.main, "main", "1" * 40, fetched))
        self.assertEqual(fetched, [True], "one fetch tried (this repo has no origin)")
        self.assertFalse(skipped_push.skipped(None, "main", docs, []))

    def test_the_push_trigger_is_read_strictly(self):
        from shepherdr_task import skipped_push
        p = skipped_push.push_paths_ignore
        self.assertEqual(p(CHECK_YML, "main"), ["**/*.md", "docs/**"])
        self.assertIsNone(p(CHECK_YML, "release"), "a push trigger for other branches")
        self.assertEqual(p(CHECK_YML.replace("    branches: [main]\n    paths", "    paths"), "dev"),
                         ["**/*.md", "docs/**"], "no branches filter: every branch")
        self.assertIsNone(p(CHECK_YML.replace("    branches: [main]\n    paths", "    branches-ignore: [x]\n    paths"),
                            "main"))
        self.assertIsNone(p(CHECK_YML.replace("paths-ignore", "paths"), "main"))
        self.assertIsNone(skipped_push.ignored("docs/a.md", p(CHECK_YML.replace("'docs/**'", "'!docs/keep.md'"), "main")),
                          "a negation is not read: never passed over")
        for pat in ("docs/a?.md", "docs/a+.md"):
            self.assertIsNone(skipped_push.ignored("docs/a.md", [pat]), "GitHub's ? and + aren't a shell's: not read")
        self.assertIsNone(p("on: [push]\n", "main"))
        self.assertIsNone(p("on:\n  pull_request:\n", "main"))



class OnlyTheAccept(Base):
    """Only the person's own Accept of the commit being merged passes the hold (GitHub's admin bypass), kept on the task
    for its card. Nothing else does: not their Merge, not an agent's or reviewer's Accept, not a task Shepherdr added."""

    def accept(self, head=None):
        """As commands.cmd_accept keeps the person's own Accept (vision_hold.by_person): who, and the commit accepted."""
        self.task.update(merge_by="person", landing_accepted={"head": head or self.task["head"], "base": landing.base_of(self.task)})

    def held(self, accept=False):
        ok, err, held = self.merge(accept=accept)
        self.assertTrue(held, err)
        self.assertRegex(err, r"^Waits: main is red since ")
        self.assertEqual(self.gh.merges(), [])
        self.assertNotIn("red_merge", self.task)
        return err

    def test_the_person_s_own_accept_merges_while_main_is_red_and_its_card_says_so(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.accept()
        ok, err, held = self.merge(accept=True)
        self.assertTrue(ok, err)
        self.assertFalse(held)
        self.assertEqual(len(self.gh.merges()), 1, "GitHub is asked to merge it")
        self.assertNotIn("base_wait", self.task)
        rec = self.task["red_merge"]
        self.assertEqual({k: rec.get(k) for k in ("by", "base", "state", "check", "url")},
                         {"by": "person", "base": "main", "state": "red", "check": "check", "url": RUN.format(7)})
        # a later merge while main is green says nothing of a red one
        self.next_pass()
        self.main_commit("the fix", run("check", "SUCCESS", 9))
        self.assertTrue(self.merge(accept=True)[0])
        self.assertNotIn("red_merge", self.task)

    def test_an_agent_s_or_a_reviewer_s_accept_waits(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.task["merge_by"] = "agent"   # cmd_accept from an agent's terminal: no landing_accepted
        self.held(accept=True)

    def test_the_person_s_merge_is_no_accept_and_waits(self):
        """Their Merge (cmd_merge keeps merge_by "person", never landing_accepted) waits like any merge, and nothing
        records it as an Accept"""
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.task["merge_by"] = "person"
        err = self.held()
        self.assertNotIn("Accept", err)

    def test_an_accept_of_another_commit_waits(self):
        """#882: it waits for the person's Accept of the commit it is at, before main's colour is even read (landing's
        approval record holds it for any task, older ones too): no merge, no red merge on their word"""
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.accept(head="0" * 40)   # accepted at an older commit: the one being merged isn't the person's
        ok, err, held = self.merge(accept=True)
        self.assertTrue(held, err)
        self.assertTrue(err.startswith("Waits for your Accept"), err)
        self.assertEqual(self.gh.merges(), [])
        self.assertNotIn("red_merge", self.task)

    def test_no_task_grants_it_itself(self):
        """The fix-forward mark of the earlier draft is gone: a task's own fields grant nothing, and add refuses the flag"""
        import contextlib
        import io
        from unittest import mock
        from shepherdr_task import cli, ghnews
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.task.update(fix_forward=True, merge_by="agent")
        self.held(accept=True)
        with mock.patch.object(cli, "cmd_add", lambda a: 0), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "add", "Fix main", "--fix-forward", "--prompt", "x"]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main()
        with open(ghnews.__file__) as f:
            text = f.read()
        self.assertNotIn("--fix-forward", text)
        self.assertIn("only on the person's own Accept", text, "the main-red news says how its fix lands")

    def test_a_queued_task_the_person_accepted_stays_in_the_queue_and_another_comes_out(self):
        self.task.pop("auto_merge")
        self.task["merge_queued"] = 1
        self.accept()
        self.gh.queue[7] = {"in": True, "auto": False}
        self.main_commit("broken", run("check", "FAILURE", 7))
        v = {"state": "OPEN", "baseRefName": "main", "headRefOid": self.task["head"]}
        self.assertFalse(main_breaks.out_of_queue(self.store, self.task, v, {}))
        self.assertEqual(self.gh.taken_out(), [])
        # their Merge put it in the queue, not an Accept: out it comes
        self.task.pop("landing_accepted")
        self.next_pass()
        self.assertTrue(main_breaks.out_of_queue(self.store, self.task, v, {}))
        self.assertEqual(self.gh.taken_out(), [7])


class LeftOut(Base):
    """What this slice leaves out, as the pull request and its proof list it: each pinned here as it behaves today, so
    a change to it is seen."""

    def test_github_s_queue_landing_a_pull_request_first_is_beyond_the_withdrawal(self):
        """GitHub's merge queue merged it before Shepherdr's next look: nothing to take out, and nothing undone"""
        self.task.pop("auto_merge")
        self.task["merge_queued"] = 1
        self.gh.queue[7] = {"in": False, "auto": False}
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.assertFalse(main_breaks.out_of_queue(self.store, self.task, {"state": "MERGED", "baseRefName": "main"}, {}))
        self.assertEqual(self.gh.taken_out(), [])
        self.assertEqual([c for c in self.gh.calls if c[:1] == ("api",)], [], "not even read: it already landed")

    def test_more_skip_ci_commits_than_the_newest_read_hold_until_a_checked_one_lands(self):
        """Only the newest DEPTH commits are read: a longer run of [skip ci] commits never reaches the green one before it"""
        self.main_commit("green", run("check", "SUCCESS", 5))
        for i in range(main_breaks.DEPTH):
            self.main_commit(f"notes {i} [skip ci]")
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))

    def test_a_long_run_of_commits_without_checks_on_a_fresh_store_looks_like_no_ci(self):
        """No required checks, none on the last SEEN commits, never seen here: the base reads as one without CI, so a
        red commit further back doesn't hold"""
        self.gh.required = []
        self.main_commit("broken", run("check", "FAILURE", 7))
        for i in range(main_breaks.SEEN):
            self.main_commit(f"pushed {i}")
        ok, err, held = self.merge()
        self.assertTrue(ok, err)


class CITurnedOff(Base):
    """Layer 8 (#832, the developer's "merges never wait on me"): a repo whose CI is turned off on GitHub (Actions
    disabled, no workflow listed, or every one switched off) never counts "no checks" as a broken main; a check its
    rules require, a failed one and an unreadable read still hold."""

    def setUp(self):
        super().setUp()
        self.gh.required = []
        self.main_commit("green, back when CI ran", run("check", "SUCCESS", 5))
        self.main_commit("pushed after CI was turned off")   # no rollup at all

    def test_ci_on_still_holds_a_newest_commit_with_no_checks(self):
        """The pinned old behaviour: Actions on and a workflow active that runs on pushes to main"""
        self.gh.actions, self.gh.workflows = True, {".github/workflows/check.yml": "active"}
        os.makedirs(os.path.join(self.main, ".github", "workflows"), exist_ok=True)
        self.commit(self.main,"on:\n  push:\n    branches: [main]\njobs: {}", ".github/workflows/check.yml")
        self.gh.checks[self.git(self.main, "rev-parse", "HEAD")] = None
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))

    def test_actions_disabled_for_the_repo_merges(self):
        self.gh.actions = False
        ok, err, held = self.merge()
        self.assertTrue(ok, err)
        self.assertFalse(held)
        self.assertNotIn("base_wait", self.task)

    def test_no_workflow_listed_or_every_one_switched_off_merges(self):
        for listed in ({}, {".github/workflows/check.yml": "disabled_manually",
                            ".github/workflows/nightly.yml": "disabled_inactivity"}):
            github._WORKFLOW_STATES.clear()
            self.next_pass()
            self.gh.actions, self.gh.workflows = True, listed
            ok, err, held = self.merge()
            self.assertTrue(ok, (listed, err))

    def test_an_active_workflow_whose_file_is_gone_from_main_merges(self):
        """GitHub keeps listing a deleted workflow as active for a while: no file at main's newest commit runs on it"""
        self.gh.actions, self.gh.workflows = True, {".github/workflows/check.yml": "active"}
        ok, err, held = self.merge()
        self.assertTrue(ok, err)

    def test_a_required_check_a_failed_one_and_an_unreadable_read_still_hold(self):
        self.gh.actions = False
        self.gh.required = ["check"]
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))
        self.gh.required = []
        self.next_pass()
        self.main_commit("an outside CI reports red", {"__typename": "StatusContext", "context": "ci/outside",
                                                       "state": "FAILURE", "targetUrl": "https://ci.example/1",
                                                       "createdAt": "2026-12-01T10:00:00Z"})
        self.assertRegex(self.merge()[1], r"^Waits: main is red since \d\d:\d\d \(ci/outside\)$")
        # Actions' switch and the workflows can't be read: as before, no answer is never "CI off"
        self.next_pass()
        self.gh.actions, self.gh.workflows = None, None
        github._WORKFLOW_STATES.clear()
        github._ACTIONS_ON.clear()
        self.main_commit("pushed, nothing reported")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))

    def test_an_outside_ci_still_holds_with_actions_off(self):
        """Review round 1: Actions off says nothing of another CI: one seen on the base's recent commits must report
        on the newest too"""
        self.gh.actions = False
        self.next_pass()
        self.main_commit("an outside CI reports red", {"__typename": "StatusContext", "context": "ci/outside",
                                                       "state": "FAILURE", "targetUrl": "https://ci.example/1",
                                                       "createdAt": "2026-12-01T10:00:00Z"})
        self.main_commit("pushed, the outside CI hasn't reported yet")
        self.assertEqual(self.merge()[1:], ("Waits: main's newest commit has no checks on GitHub yet", True))

    def test_its_own_pull_request_expects_no_checks_while_actions_is_off(self):
        """The pull request's side: workflow files that run on it count for nothing while Actions is off"""
        wt = self.task["worktree"]
        os.makedirs(os.path.join(wt, ".github", "workflows"), exist_ok=True)
        sha = self.commit(wt, "on: [pull_request]\njobs: {}", ".github/workflows/check.yml")
        self.gh.workflows = {".github/workflows/check.yml": "active"}
        self.gh.actions = True
        self.assertEqual(github.expected_checks(self.store, self.task, sha), "yes")
        self.task["pr"].pop("expects", None)
        github._ACTIONS_ON.clear()
        self.gh.actions = False
        self.assertIsNone(github.expected_checks(self.store, self.task, sha))


class APassingGitHubError(Base):
    """Layer 8 (#832; Feedback 55b8129382): GitHub's own passing failure at the merge (a 5xx, no server, a dropped
    link) is a wait the merge retries, never a fix-it sent to its worker; GitHub's no (a 4xx, a conflict) still is."""

    def test_a_5xx_at_the_merge_waits_and_is_retried(self):
        self.gh.required = []
        self.main_commit("green", run("check", "SUCCESS", 5))
        for said in ("HTTP 503: No server is currently available to service your request.",
                     "HTTP 502: Bad Gateway (https://api.github.com/graphql)",
                     "Post \"https://api.github.com/graphql\": read tcp: connection reset by peer",
                     "error connecting to api.github.com"):
            with self.subTest(said):
                self.gh.merge_err = said
                self.next_pass()
                ok, err, held = self.merge()
                self.assertFalse(ok)
                self.assertTrue(commands.merge_waits(err), err)
        for said in ("HTTP 422: Pull Request is not mergeable", "HTTP 405: Required status check \"check\" is failing"):
            self.assertFalse(commands.merge_waits(said), said)


class StopWithdrawsAMerge(Base):
    """Layer 8 (#832): the person's Stop on a Ready task whose merge is on its way withdraws that merge, here and from
    GitHub's merge queue, and says whether GitHub confirmed it; with no agent at work too."""

    def stop(self):
        import argparse
        p = mock.patch.object(self.store, "save", lambda: None, create=True)
        p.start()
        self.addCleanup(p.stop)
        commands.cmd_stop(argparse.Namespace(id="SHEP-1", json=False, folder=None))
        return self.said[-1]

    def test_a_queued_merge_is_taken_out_and_github_confirms(self):
        self.task.update(merge_queued=1, merge_asked=1)
        self.gh.queue[7] = {"in": True, "auto": False}
        said = self.stop()
        self.assertEqual(self.gh.taken_out(), [7])
        for k in ("auto_merge", "merge_queued", "merge_asked"):
            self.assertNotIn(k, self.task)
        self.assertIn("Its merge is withdrawn: GitHub confirmed it left the merge queue and auto-merge.", said)
        self.assertTrue(self.task["merge_withdrawn"]["confirmed"])
        self.assertEqual(self.task["state"], "ready", "a pause, nothing more")

    def test_queued_and_set_to_auto_merge_both_go_before_it_is_confirmed(self):
        """Review round 1: GitHub keeps auto-merge on a pull request it takes out of its queue: confirmed only once
        both are off"""
        self.task.update(merge_queued=1)
        self.gh.queue[7] = {"in": True, "auto": True}
        said = self.stop()
        self.assertEqual(self.gh.queue[7], {"in": False, "auto": False})
        self.assertIn("GitHub confirmed it left the merge queue and auto-merge.", said)

    def test_a_refusal_says_github_didn_t_confirm(self):
        self.task.update(merge_queued=1)
        self.gh.queue[7] = {"in": True, "auto": False}
        self.gh.refuse = {"dequeue"}
        said = self.stop()
        self.assertIn("Shepherdr won't merge it, but GitHub didn't confirm it left the merge queue and auto-merge (HTTP 502:"
                      " Bad Gateway): it may still merge there", said)
        self.assertNotIn("auto_merge", self.task)
        self.assertEqual(self.task["merge_withdrawn"]["confirmed"], False)
        self.assertEqual(list(self.task["dequeue_owed"]), ["o/r#7"], "owed: the scheduler and the merge guard settle it")

    def test_merging_by_itself_with_nothing_on_github_is_withdrawn_here(self):
        self.gh.queue[7] = {"in": False, "auto": False}
        said = self.stop()
        self.assertEqual(self.gh.taken_out(), [])
        self.assertIn("Its merge is withdrawn: Shepherdr won't merge it, and GitHub confirmed it isn't queued there.", said)
        self.assertNotIn("auto_merge", self.task)

    def test_nothing_on_its_way_and_no_agent_still_has_nothing_to_stop(self):
        self.task.pop("auto_merge")
        with self.assertRaisesRegex(commands.Fail, "has no agent at work; there is nothing to stop"):
            self.stop()
        self.assertEqual([c for c in self.gh.calls if c[:1] == ("api",)], [], "GitHub isn't asked")


class TheQueue(Base):
    def setUp(self):
        super().setUp()
        self.second = dict(self.task, id=2, title="Second", pr={"number": 8, "repo": "o/r", "url": "u8"})
        self.store.data["tasks"].append(self.second)
        for t in (self.task, self.second):
            t.pop("auto_merge")
            t["merge_queued"] = 1
            self.gh.queue[t["pr"]["number"]] = {"in": True, "auto": False}
        self.v = {"state": "OPEN", "baseRefName": "main"}

    def pass_(self):
        report = {}
        took = [main_breaks.out_of_queue(self.store, t, self.v, report) for t in (self.task, self.second)]
        return took, report

    def test_two_queued_prs_across_a_green_to_red_change_are_both_taken_out(self):
        self.main_commit("green", run("check", "SUCCESS", 5))
        self.assertEqual(self.pass_()[0], [False, False])
        self.assertEqual(self.gh.taken_out(), [], "green: both stay queued")
        self.next_pass()
        self.main_commit("broken", run("check", "FAILURE", 7))
        took, report = self.pass_()
        self.assertEqual(took, [True, True])
        self.assertEqual(self.gh.taken_out(), [7, 8])
        self.assertEqual(report["unqueued"], ["SHEP-1", "SHEP-2"])
        for t in (self.task, self.second):
            self.assertNotIn("merge_queued", t)
            self.assertEqual(t["auto_merge"], "checks", "still merging by itself once main is green")
            self.assertTrue(main_breaks.wait_line(t).startswith("Waits: main is red since "))

    def test_a_refused_withdrawal_shows_on_the_row_until_github_takes_it_out(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.gh.refuse = {"dequeue"}
        took, report = self.pass_()
        self.assertEqual(took, [False, False])
        self.assertIn("couldn't take it out of the merge queue", report["github_error"][0])
        line = agents.ready_wait(self.task, [])
        self.assertRegex(line, r"^Couldn’t leave the merge queue\. "
                               r"Waits: main is red since \d\d:\d\d \(check\)$", "the refusal first: a row cuts its line short")
        self.assertTrue(self.task["merge_queued"])
        # GitHub takes it out at the next pass: the row says only the hold
        self.gh.refuse = set()
        self.next_pass()
        self.assertEqual(self.pass_()[0], [True, True])
        self.assertNotIn("unqueue_failed", self.task)
        self.assertNotEqual(agents.ready_wait(self.task, []), line)

    def test_out_of_the_queue_from_elsewhere_counts_as_out(self):
        self.main_commit("broken", run("check", "FAILURE", 7))
        self.gh.queue[7] = {"in": False, "auto": False}
        self.gh.refuse = {"dequeue"}
        self.assertTrue(main_breaks.out_of_queue(self.store, self.task, self.v, {}))
        self.assertNotIn("merge_queued", self.task)


if __name__ == "__main__":
    unittest.main()
