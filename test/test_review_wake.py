"""A finished reviewer wakes its idle worker (dmalis/shepherdr#725): each tick, a recorded round whose reviewer has
given its answer (or rests past review_records.LOST_MS with none) sends the task's idle worker one line naming the
command that collects it, once per round, through news.send_or_hold (herdr-core's send), never keys.

The same harness as test_review_records.ReviewedStartsAndRecords (a throwaway git repo, a made-up Codex log in the
throwaway HOME, a fake hc); the worker's hc record and the send are stand-ins."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import news, review_records, review_wake  # noqa: E402
import shepherdr_task.commands as commands  # noqa: E402
import test_review_records  # noqa: E402  (its harness, by module: a class imported here would run its tests again)



class AFinishedReviewerWakesItsIdleWorker(unittest.TestCase):
    # its setUp and helpers as class attributes, not a subclass (which would run its tests again)
    R = test_review_records.ReviewedStartsAndRecords
    git, commit, answer = R.git, R.commit, R.answer

    def setUp(self):
        self.R.setUp(self)
        self.worker = {"address": "t1", "state": "live", "status": {"state": "idle"}, "labels": {"shepherdr.role": "worker"}}
        self.sent = []
        for obj, name, value in ((commands, "workers", lambda s, t: [self.worker]),
                                 (news, "send_or_hold", lambda address, text, how="send": self.sent.append((address, text, how)) or "sent")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def reviewed(self, **more):
        self.assertTrue(review_records.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=False, folder=None, report=None,
                                                                       commit=None, proof=None, **more)))
        return self.said[-1]

    def tick(self):
        report = {}
        review_wake.wake(self.store, self.task, report)
        return report

    def started(self):
        self.commit("fixed")
        self.reviewed()
        return self.task["review_launches"][-1]

    def test_one_line_once_when_its_answer_is_in_and_the_worker_rests(self):
        row = self.started()
        self.assertEqual((self.tick(), self.sent), ({}, []), "at work on its first turn: nothing yet")
        self.answer(row, "Nothing at or above major.\nVerdict: nothing to fix")
        report = self.tick()
        [(to, text, how)] = self.sent
        self.assertEqual((to, how), ("t1", "send"), "the way shepherdr-task reply sends (news.send_or_hold), to the worker")
        self.assertIn(f"your reviewer shep-1-review finished review round 1 (commit {row['sha'][:7]})", text)
        self.assertIn("reviewed SHEP-1 --folder", text, "it names the exact command that collects it")
        self.assertEqual(report["review_woke"], [{"task": "SHEP-1", "to": "t1", "reviewer": "shep-1-review", "why": "answer"}])
        self.assertTrue(row.get("woke"), "kept on the round's launch row")
        self.tick()
        self.assertEqual(len(self.sent), 1, "once per round: a second tick sends nothing")
        # the worker collects it: the round is recorded and nothing more wakes it
        v, text = self.reviewed()
        self.assertIn("review round 1 of 2 recorded", text)
        self.tick()
        self.assertEqual(len(self.sent), 1)

    def test_a_worker_still_at_work_gets_nothing(self):
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.worker["status"] = {"state": "working"}
        self.tick()
        self.assertEqual(self.sent, [])
        self.assertNotIn("woke", row)
        # it rests later: the next tick tells it
        self.worker["status"] = {"state": "done"}
        self.tick()
        self.assertEqual(len(self.sent), 1)

    def test_no_worker_or_a_stopped_task_gets_nothing(self):
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.task["stopped_by"] = "you"
        self.tick()
        self.assertEqual(self.sent, [], "the person stopped it: Herdr doesn't carry it on")
        del self.task["stopped_by"]
        with mock.patch.object(commands, "workers", lambda s, t: []):
            self.tick()
        self.assertEqual((self.sent, row.get("woke")), ([], None))

    def test_a_send_that_fails_is_tried_again(self):
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        with mock.patch.object(news, "send_or_hold", lambda *a, **k: None):
            self.tick()
        self.assertNotIn("woke", row)
        self.tick()
        self.assertEqual(len(self.sent), 1)

    def test_at_rest_with_no_answer_wakes_it_past_the_limit(self):
        row = self.started()
        # its first turn ended with no finished answer in a log (none found): at rest, the same limit reviewed uses
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})
        self.tick()
        self.assertEqual(self.sent, [])
        self.assertTrue(row.get("quiet_since"), "kept as collect() keeps it, so reviewed reads the same time")
        row["quiet_since"] -= review_records.LOST_MS
        self.tick()
        [(_, text, _)] = self.sent
        self.assertIn("is at rest on review round 1", text)
        self.assertIn("no finished answer in its log", text)
        # what the worker then runs: reviewed marks it failed (no round used) and says to start it once more
        v, text = self.reviewed()
        self.assertIn("ended without its findings", text)
        self.assertEqual((row["state"], self.task.get("reviews")), ("failed", None))

    def test_a_reviewer_at_work_again_clears_its_rest(self):
        row = self.started()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})
        self.tick()
        self.hc.terms[row["address"]]["status"] = {"state": "working"}
        self.tick()
        self.assertNotIn("quiet_since", row)
        self.assertEqual(self.sent, [])

    def test_an_error_is_left_to_the_reviewer_watchdog(self):
        row = self.started()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "error"})
        self.tick()
        self.assertEqual((self.sent, row["state"]), ([], "running"), "reviewers.reviewer_pass tells it; nothing changes here")

    def test_the_tick_runs_it(self):
        """Pins the one call site: tick_turn wakes for a running or Ready worktree task with a review launch."""
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "tick.py")) as f:
            src = f.read()
        self.assertIn("from .review_wake import wake", src)
        for name in ("running", "on", "at_rest", "answer_of", "hc_json", "LOST_MS"):
            self.assertTrue(hasattr(review_records, name), f"review_records.{name}, which review_wake reads")


if __name__ == "__main__":
    unittest.main()
