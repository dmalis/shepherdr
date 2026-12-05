"""Tasks grouped by who's up: an Assistant says whose step a task's wait is (`shepherdr-task answer --waits-on`).

The developer's case: a worker wrote "Parked: waits on owner" as its status line for a token only the developer can
make, and its Assistant answered the wait; the record then said only "the Assistant's", so the task sat under Working
saying "Waiting on Shepherdr". Now the answer keeps whose step it is on the wait record (wait_record.waits_on), which
the Needs projection reads (web/shared/attention.ts). A real task list on disk, the real held list; only hc is faked
(test_answer_first's harness)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_answer_first  # noqa: E402

A = test_answer_first.AnAnswerReachesTheWorkerFirst
WID = "c" * 16


class WaitsOn(unittest.TestCase):
    setUp, edit, say, answer, held = A.setUp, A.edit, A.say, A.answer, A.held
    run_cmd, add, task, open_review_wait, inferred_wait = A.run_cmd, A.add, A.task, A.open_review_wait, A.inferred_wait

    def wait(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            return dict(s.find(self.ref)["wait"])

    def parked(self):
        """The developer's case: an inferred reply wait read from its worker's own words."""
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t.pop("ask", None)
            t["wait"] = {"id": WID, "gen": 1, "kind": "reply", "why": "Parked: waits on owner",
                         "mark": "words:parked: waits on owner", "first": 1, "deadline": 2}
            s.dirty = True

    def test_the_answer_keeps_whose_step_it_is_and_tells_its_worker(self):
        self.parked()
        said = self.answer("Make a new Cloudflare token with DNS edit", wait=WID, waits_on="developer")
        self.assertIn("sent to its agent", said)
        w = self.wait()
        self.assertEqual((w["on"]["whose"], w["on"]["what"]), ("developer", "Make a new Cloudflare token with DNS edit"))
        self.assertTrue(w["answer"]["at"])
        [message] = self.w.got
        self.assertIn("Make a new Cloudflare token", message)

    def test_each_of_the_four(self):
        for whose in ("developer", "task", "project", "shepherdr", "parked"):
            self.parked()
            self.answer(f"the {whose}'s step", wait=WID, waits_on=whose)
            self.assertEqual(self.wait()["on"]["whose"], whose)

    def test_an_answered_wait_may_still_say_whose_step_it_is_sending_nothing_again(self):
        """The live case: its Assistant had answered already; it records whose step it is without a second answer."""
        self.parked()
        self.answer("Parked: waits on owner", wait=WID)
        got = len(self.w.got)
        said = self.answer("the uninstall fix being installed", wait=WID, waits_on="shepherdr")
        self.assertIn("now waits on a Shepherdr fix", said)
        self.assertEqual(self.wait()["on"]["whose"], "shepherdr")
        self.assertEqual(len(self.w.got), got, "nothing sent again")
        # a plain second answer is still refused: one answer per wait
        with self.assertRaises(Exception):
            self.answer("again", wait=WID)

    def test_it_needs_words_and_goes_alone(self):
        from shepherdr_task.base import Fail
        self.parked()
        with self.assertRaises(Fail):
            self.answer("", wait=WID, waits_on="task", settled=True)
        with self.assertRaises(Fail):
            self.answer("Fix A lands first", wait=WID, waits_on="task", review_more=True)
        self.assertNotIn("on", self.wait())

    def test_the_cli_offers_the_four_and_nothing_else(self):
        from shepherdr_task.wait_record import WAITS_ON
        self.assertEqual(WAITS_ON, ("developer", "task", "project", "shepherdr", "parked"))
        with self.assertRaises(ValueError):
            from shepherdr_task import wait_record
            wait_record.waits_on({}, "owner", "x")


    def test_a_parked_wait_is_no_overdue_wait(self):
        """The audit's case: the person said "Park it for now": it stays out of the overdue list, whatever its age."""
        from shepherdr_task import overdue
        self.parked()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertEqual([r["kind"] for r in overdue.of_task(s, t, {})], ["waiting"])
        self.answer("resumes when you say go", wait=WID, waits_on="parked")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.assertEqual(overdue.of_task(s, s.find(self.ref), {}), [])

del A   # its own tests run in its own file, never twice


if __name__ == "__main__":
    unittest.main()
