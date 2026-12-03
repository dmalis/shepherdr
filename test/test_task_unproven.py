"""VISION promise 7: a hand-in names what is unproven, worked out by Shepherdr, never left to its worker (unproven.py).
The real shepherdr-task through ready on a throwaway Shepherdr (test/harness.py: its fake GitHub and hc), and the
checks' part over the GitHub port's fake (memory_ports.MemoryForge)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import types
import unittest

import harness
from memory_ports import MemoryForge
from no_base_ci import setUpModule, tearDownModule  # noqa: F401

sys.path.insert(0, os.path.join(harness.ROOT, "mods", "tasks", "bin"))
from shepherdr_task import checkwait, unproven  # noqa: E402


class HandIn(unittest.TestCase):
    def world(self, **tasks):
        """A task started in a repo of its own (on the fake GitHub), one commit made; Merge: Ask the developer."""
        # its own reviewed --report records a round: no reviewer is started for it
        self.th = harness.Throwaway(name="un", settings={"tasks": {"merge": "ask", "review_records": False, **tasks}})
        self.addCleanup(self.th.close)
        self.repo = self.th.repo("unproven", github=True)
        self.ok("add", "Add neg", "--space", "sp1", "--prompt", "Add neg(a).")
        self.ok("start", "1")
        self.wt, self.worker = self.task()["worktree"], self.task()["agents"][-1]["address"]
        self.commit("neg.py")

    def ok(self, *args, cwd=None, terminal=None):
        r = self.th.ht(*args, cwd=cwd or self.repo, terminal=terminal)
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        return r["out"]

    def task(self):
        [t] = self.th.tasks()
        return t

    def commit(self, name):
        with open(os.path.join(self.wt, name), "a") as f:
            f.write("x = 1\n")
        for a in (["add", "-A"], ["commit", "-q", "-m", name]):
            subprocess.run(["git", *a], cwd=self.wt, env=self.th.env(), check=True, capture_output=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.wt, env=self.th.env(), check=True,
                              capture_output=True, text=True).stdout.strip()

    def ready(self, *more):
        self.ok("ready", "1", "--summary", "neg(a) works", *more, cwd=self.wt, terminal=self.worker)
        return self.task()["unproven"]

    def reviewed(self):
        self.ok("reviewed", "1", "--report", "no findings", cwd=self.wt, terminal=self.worker)

    def proof(self):
        """A proof page's record, as shepherdr-artifact keeps it."""
        from shepherdr_task.proof import ARTIFACTS
        os.makedirs(ARTIFACTS, exist_ok=True)
        with open(os.path.join(ARTIFACTS, "unproven-test.json"), "w") as f:
            json.dump({"artifacts": [{"id": "proofpage1", "title": "Add neg · Proof"}]}, f)
        self.addCleanup(os.remove, f.name)
        return ["--proof", "proofpage1"]

    def test_review_off_and_proof_off_are_named_beside_the_workers_own_words(self):
        self.world(review=False, proof=False)
        got = self.ready("--details", "- Not tested on a phone")
        self.assertIn("Not reviewed: review was off", got)
        self.assertIn("No proof: none was asked for", got)
        self.assertIn("Not tested on a phone", self.task()["details"])   # the worker's own line stays
        shown = json.loads(self.ok("show", "1", "--evidence", "--json"))
        self.assertEqual(shown["evidence"]["unproven"], got)             # what its card reads

    def test_the_done_news_of_its_assistant_names_them(self):
        self.world(review=False, proof=False)
        self.ready()
        from shepherdr_task.news import news_line
        t = dict(self.task(), state="done", merged=True)
        line = news_line(types.SimpleNamespace(ref=lambda t: "A-1", name=lambda t: "Add neg", data={"tasks": [t]},
                                               loc={"folder": self.repo, "kind": "repo"}), t, {"status": "done"}, "done")
        self.assertIn("Add neg is done: merged · Unproven: Not reviewed: review was off; No proof: none was asked for", line)

    def test_a_task_that_merges_at_once_still_names_them(self):
        self.world(review=False, proof=False, merge="auto")
        got = self.ready()
        self.assertEqual(self.task()["state"], "done")
        self.assertIn("Not reviewed: review was off", got)

    def test_a_fix_no_round_read_is_named(self):
        self.world(review=True, review_rounds=1, proof=True)
        self.reviewed()
        fix = self.commit("fix.py")
        got = self.ready()
        self.assertIn(f"Not reviewed: the last fix (commit {fix[:7]}) came after the last review round", got)
        self.assertIn("No proof: none attached", got)

    def test_a_reviewed_task_with_proof_lists_neither(self):
        self.world(review=True, review_rounds=1, proof=True)
        self.reviewed()
        got = self.ready(*self.proof())
        self.assertEqual([x for x in got if x.startswith(("Not reviewed", "No proof"))], [])


class Checks(unittest.TestCase):
    """Once done, the checks its pull request didn't run are named, from GitHub's own answer."""

    def lines(self, rows):
        forge = MemoryForge(prs=[{"repo": "o/r", "number": 7, "state": "MERGED", "statusCheckRollup": rows}])
        t = {"pr": {"repo": "o/r", "number": 7}, "unproven": ["No proof: none was asked for"]}
        checkwait.keep(types.SimpleNamespace(data={"tasks": [t]}, dirty=False), t, forge.pr_view("o/r", 7))
        unproven.checks(t, done=True)
        return t["unproven"][1:]

    def run_(self, name, status="COMPLETED", conclusion="SUCCESS"):
        return {"name": name, "status": status, "conclusion": conclusion}

    def test_a_skipped_and_an_unfinished_check_are_named(self):
        got = self.lines([self.run_("unit"), self.run_("e2e", conclusion="SKIPPED"), self.run_("mac", "IN_PROGRESS", "")])
        self.assertEqual(sorted(got), ["Check not run: e2e (skipped)", "Check not run: mac (not finished)"])

    def test_no_check_at_all_is_named(self):
        self.assertEqual(self.lines([]), ["Check not run: no GitHub check was seen to finish"])

    def test_all_checks_run_names_none(self):
        self.assertEqual(self.lines([self.run_("unit")]), [])


if __name__ == "__main__":
    unittest.main()
