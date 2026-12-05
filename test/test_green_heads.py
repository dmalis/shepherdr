"""Green heads land after red. A Ready task's checks failed on a red base; main went green, and GitHub's Update branch
merged main into its pull request: a new head, all its checks green, mergeable. The task still said "Checks failing"
for an hour, its wait late, until its Assistant merged it by hand: its merge was pinned to the commit Herdr pushed, so
every tick waited for a "ready again" that never came, and the red verdict of the old commit stayed on it.

Now the Merge gate reconciles the head GitHub shows before it shows or acts on a hold (merge_wait.carry): a head that is
the pushed commit with its base merged in, cleanly and nothing else, is the same change on a newer base; its merge is
pinned there, the old head's red verdict is dropped, and the task goes back in line to land at the place it had. A head
with anything else on it is not carried, but its old red verdict still goes, so its merge says why it can't land.

The gate's tests go through merge_gate.decide and GitHub's port in memory (MemoryForge), as test_land_up_to_date's do;
the tick's through its own read of the pull request (tick.facts) against a fake gh."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import no_base_ci  # noqa: E402
from task_kit import PrLooks  # noqa: E402
from test_land_up_to_date import GREEN, Line  # noqa: E402
from shepherdr_task import effective_settings as E, land_line, merge_wait, systemic  # noqa: E402

RED = "Checks failing: check."


def setUpModule():
    no_base_ci.base_without_ci()


def tearDownModule():
    no_base_ci.restore()


class GateReconciles(unittest.TestCase):
    """Line's three tasks: Fix login (a1), Add search (b1), Tidy menus (c1), on main's t0. Fix login went red at a1
    while main was red; main is fixed at t1, and GitHub's Update branch merged t1 into it: a2."""
    setUp_line, settings, land, landed, order = Line.setUp, Line.settings, Line.land, Line.landed, Line.order

    def setUp(self):
        self.setUp_line()
        self.a["pushed"] = {"sha": "a1", "at": 0}
        self.a.update(attention=RED, attention_at=1, attention_head="a1", merge_failed=RED, merge_failed_at=1)
        self.forge.parents["t1"], self.forge.tips[("o/r", "main")] = ["t0"], "t1"
        self.merged_here = {("a1", "t1"): "tree-of-a2"}   # git's clean merge of the two, here
        p = mock.patch.object(merge_wait, "merged_tree", lambda s, t, a, b: self.merged_here.get((a, b)))
        p.start()
        self.addCleanup(p.stop)

    def update_branch(self, parents, head="a2"):
        """GitHub's head of Fix login's pull request is now `head`, its parents these."""
        self.forge.parents[head] = parents
        self.forge.pull[("o/r", 1)]["headRefOid"] = head

    def view(self, head="a2"):
        return {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": GREEN,
                "mergeable": "MERGEABLE"}

    def test_red_on_the_old_head_green_on_the_new_one_lands(self):
        self.update_branch(["a1", "t1"])
        self.assertTrue(merge_wait.carry(self.s, self.a, self.view(), self.forge))
        self.assertIsNone(merge_wait.head_waits(self.a, self.view()), "its merge is pinned to the new head")
        self.assertNotIn("attention", self.a, "no Checks failing for a head that is green")
        self.assertNotIn("merge_failed", self.a)
        self.assertIsNone(self.land(self.a))
        self.assertEqual(self.landed(), [(1, "a2")])

    def test_its_landing_decision_and_accept_carry_to_the_new_head(self):
        self.update_branch(["a1", "t1"])
        self.a.update(landing_checked="a1", landing_accepted={"head": "a1", "base": "main", "seen": True})
        merge_wait.carry(self.s, self.a, self.view(), self.forge)
        from shepherdr_task.review_ledger import moved_reviewed
        self.assertIn("a2", moved_reviewed(self.a, {"a1"}))
        self.assertEqual(self.a["landing_accepted"], {"head": "a2", "base": "main"})

    def test_a_commit_added_on_top_is_not_carried_but_its_old_verdict_goes(self):
        """Someone's new work on its branch is not what was handed in: never merged on its own. Its old red verdict
        still goes, so its merge asks again and says why ("Run ready again")."""
        self.update_branch(["a1"])
        self.assertFalse(merge_wait.carry(self.s, self.a, self.view(), self.forge))
        self.assertEqual(self.a["pushed"]["sha"], "a1")
        self.assertIn("Run ready again", merge_wait.head_waits(self.a, self.view()))
        self.assertTrue(merge_wait.stale_verdict(self.a, "a2"))
        self.assertNotIn("attention", self.a)

    def test_a_merge_that_changed_anything_else_is_not_carried(self):
        """A merge whose tree isn't git's clean merge of the two (a conflict resolved by hand, an edit on the way)."""
        self.update_branch(["a1", "t1"])
        self.forge.trees["a2"] = "another-tree"
        self.assertFalse(merge_wait.carry(self.s, self.a, self.view(), self.forge))
        self.assertEqual(self.a["pushed"]["sha"], "a1")

    def test_a_merge_of_something_not_on_its_base_is_not_carried(self):
        self.forge.parents["x1"] = ["t0"]   # another branch's commit
        self.merged_here[("a1", "x1")] = "tree-of-a2"
        self.update_branch(["a1", "x1"])
        self.assertFalse(merge_wait.carry(self.s, self.a, self.view(), self.forge))

    def test_github_asked_once_per_head(self):
        self.update_branch(["a1"])
        asked = []
        real = self.forge.commit
        self.forge.commit = lambda repo, sha: asked.append(sha) or real(repo, sha)
        for _ in range(3):
            merge_wait.carry(self.s, self.a, self.view(), self.forge)
        self.assertEqual(asked, ["a2"])

    def test_a_verdict_of_this_same_head_stays(self):
        self.assertFalse(merge_wait.stale_verdict(self.a, "a1"))
        self.assertEqual(self.a["attention"], RED)

    def test_it_comes_back_at_the_place_it_had_in_line(self):
        """In line before Add search; its red verdict took it out (line(), read by Add search). Once that verdict proves
        an older head's, it is back at its own place, ahead of Add search, not at the end."""
        self.a[land_line.KEY], self.b[land_line.KEY] = {"since": 1}, {"since": 2}
        self.assertEqual(self.order(), ["Add search"], "a task with a failure on it holds no place")
        self.update_branch(["a1", "t1"])
        merge_wait.carry(self.s, self.a, self.view(), self.forge)
        with mock.patch.object(E, "read", self.settings):
            self.assertIsNone(land_line.hold(self.s, self.a, "a2", self.view(), self.forge))
        self.assertEqual(self.order(), ["Fix login", "Add search"])

    def test_a_task_back_from_its_own_failure_joins_at_the_end(self):
        self.a[land_line.KEY], self.b[land_line.KEY] = {"since": 1}, {"since": 2}
        self.order()
        self.a.pop("attention")   # its worker fixed it and handed in again
        with mock.patch.object(E, "read", self.settings):
            land_line.hold(self.s, self.a, "a1", self.view("a1"), self.forge)
        self.assertEqual(self.order(), ["Add search", "Fix login"])


class TickReconciles(PrLooks):
    """The scheduler's own read of a Ready task's pull request (tick.facts), GitHub's answers from a fake gh."""
    P, X, H = "a" * 40, "b" * 40, "c" * 40

    def gh_script(self):
        return ("#!/usr/bin/env python3\nimport json, sys\n"
                f"open({self.gh_log!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                f"answers = json.load(open({os.path.join(self.dir, 'answers.json')!r}))\n"
                "if sys.argv[1:3] == ['pr', 'view']:\n"
                f"    print(open({os.path.join(self.dir, 'view.json')!r}).read())\n"
                "elif sys.argv[1] == 'api' and sys.argv[2] in answers:\n    print(answers[sys.argv[2]])\n"
                "elif sys.argv[1] == 'api':\n    print('[]')\n")

    def setUp(self):
        super().setUp()
        self.answers({})
        p = mock.patch.object(merge_wait, "merged_tree", lambda s, t, a, b: "T" if (a, b) == (self.P, self.X) else None)
        p.start()
        self.addCleanup(p.stop)

    def answers(self, got):
        with open(os.path.join(self.dir, "answers.json"), "w") as f:
            json.dump(got, f)

    def red_then_updated(self, parents):
        """Ready at P, red there ("Checks failing") an hour ago; GitHub now shows H, green and mergeable."""
        t = self.said_ready()
        t.update(state="ready", auto_merge="checks", pushed={"sha": self.P, "at": self.clock[0] - 3600_000},
                 attention=RED, attention_at=1, attention_head=self.P, merge_failed=RED, merge_failed_at=1)
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": self.H, "baseRefName": "main",
                       "statusCheckRollup": [ChecksPassed]}, f)
        self.answers({"repos/o/r/commits/" + self.H: json.dumps({"parents": parents, "tree": "T"}),
                      "repos/o/r/git/ref/heads/main": self.X,
                      f"repos/o/r/compare/{self.X}...{self.X}": "identical"})
        return t

    def look_once(self, t):
        report = {"attention": [], "done": []}
        self.tick.facts(self.store, t, report)
        return report

    def views(self):
        if not os.path.exists(self.gh_log):
            return 0
        with open(self.gh_log) as f:
            return sum(1 for a in map(json.loads, f) if a[:2] == ["pr", "view"])

    def test_a_green_head_github_updated_is_no_checks_failing_and_merges(self):
        t = self.red_then_updated([self.P, self.X])
        t["pr"]["checked"] = 0
        report = self.look_once(t)
        self.assertEqual(t["pushed"]["sha"], self.H)
        self.assertNotIn("attention", t)
        self.assertTrue(t.get("_pr_fresh"), "its merge is asked on this same pass")
        self.assertEqual(report.get("carried"), ["SHEP-9"])

    def test_a_head_it_cannot_carry_drops_the_old_verdict_so_its_merge_says_why(self):
        t = self.red_then_updated([self.P])
        t["pr"]["checked"] = 0
        self.look_once(t)
        self.assertEqual(t["pushed"]["sha"], self.P)
        self.assertNotIn("attention", t, "the old head's red verdict is not this head's")
        self.assertTrue(t.get("_pr_fresh"), "its merge is asked, and says Run ready again")

    def test_systemic_over_rechecks_it_once(self):
        """Its base's red hold ends (main green again): its pull request is read on the next pass, once."""
        t = self.red_then_updated([self.P, self.X])
        t["pr"]["checked"] = self.clock[0]   # just read: not due
        t["base_hold"] = {"since": 1}
        ep = {"repo": "o/r", "since": 1, "head": "old", "checks": ["check"], "tasks": [t["id"]], "told": []}
        with mock.patch.object(systemic, "news_send", lambda *a: True):
            systemic.let_go(self.store, "main", ep, [t], True, {})
        before = self.views()
        self.look_once(t)
        self.look_once(t)
        self.assertEqual(self.views() - before, 1)
        self.assertEqual(t["pushed"]["sha"], self.H)
        self.assertNotIn("attention", t)


class CleanMergeHere(unittest.TestCase):
    """merge_wait.merged_tree on real git (a throwaway repo): the tree of a clean merge of the pushed commit and its
    base's is exactly the tree `git merge` makes; a merge that conflicts has none."""

    def git(self, *args):
        import subprocess
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def test_the_tree_of_a_clean_merge_and_none_for_a_conflict(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.repo = os.path.join(root, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git("config", k, v)

        def commit(name, text):
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(text)
            self.git("add", name)
            self.git("commit", "-q", "-m", name)
            return self.git("rev-parse", "HEAD")
        commit("base.txt", "base\n")
        self.git("checkout", "-q", "-b", "task/1")
        pushed = commit("login.txt", "login\n")
        self.git("checkout", "-q", "main")
        fixed = commit("ci.txt", "fixed\n")
        clash = commit("login.txt", "someone else's\n")
        self.git("checkout", "-q", "task/1")
        self.git("merge", "-q", "--no-edit", fixed)
        made = self.git("rev-parse", "HEAD^{tree}")
        s = type("S", (), {"loc": {"folder": self.repo}})()
        t = {"base": "main"}
        self.assertEqual(merge_wait.merged_tree(s, t, pushed, fixed), made)
        self.assertIsNone(merge_wait.merged_tree(s, t, pushed, clash))


ChecksPassed = {"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}


if __name__ == "__main__":
    unittest.main()
