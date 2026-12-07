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
    setUp, edit, say, answer, held, turn_ends = A.setUp, A.edit, A.say, A.answer, A.held, A.turn_ends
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

    def test_the_answer_keeps_whose_step_it_is_and_sends_its_worker_nothing(self):
        """dmalis/shepherdr#1174, item 1: the words went to the worker, which answered back, a new wait each time (four
        loops before --settled). Now a parked wait is settled and its worker rests: nothing is sent."""
        self.parked()
        said = self.answer("Make a new Cloudflare token with DNS edit", wait=WID, waits_on="developer")
        self.assertIn("nothing was sent to its agent", said)
        w = self.wait()
        self.assertEqual((w["on"]["whose"], w["on"]["what"]), ("developer", "Make a new Cloudflare token with DNS edit"))
        self.assertTrue(w["answer"]["at"])
        self.assertTrue(w["up"]["settled"], "quiet: no deadline makes it late")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "its worker is sent nothing")
        self.assertEqual(self.held(), [], "nor held for it")

    def test_settled_and_waits_on_in_one_call(self):
        """Item 2: `answer --settled --waits-on` was refused; it settles and records whose step it waits on."""
        self.parked()
        said = self.answer("the uninstall fix being installed", wait=WID, waits_on="shepherdr", settled=True)
        self.assertIn("now waits on a Shepherdr fix", said)
        w = self.wait()
        self.assertEqual((w["on"]["whose"], w["on"]["what"]), ("shepherdr", "the uninstall fix being installed"))
        self.assertTrue(w["up"]["settled"])
        self.turn_ends()
        self.assertEqual(self.w.got, [])

    def test_until_a_task_never_tells_its_worker_that_task_is_done(self):
        """Item 5: `--until task:<key>` with no words sent "task SHOP-9 done" as the answer, so the worker woke while
        that task was still working. Now nothing goes until Shepherdr's check finds it done (wait_until)."""
        self.parked()
        said = self.answer("", wait=WID, until="task:SHOP-9")
        self.assertIn("woken once task SHOP-9 done", said)
        w = self.wait()
        self.assertEqual((w["on"]["whose"], w["on"]["until"]["ref"]), ("task", "SHOP-9"))
        self.turn_ends()
        self.assertEqual(self.w.got, [])

    def test_an_answer_that_raced_a_new_wait_asking_the_same_goes_to_it(self):
        """Item 7: "wait is over or replaced: nothing sent". The task's newer wait asks the same question: the answer
        goes to that one, and says so. One that asks something else is still refused."""
        from shepherdr_task.base import Fail
        self.parked()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            old = t["wait"]
            t["wait"] = {"id": "d" * 16, "gen": 2, "kind": "reply", "why": "Parked:  waits on OWNER",
                         "mark": "reply:5", "first": 5, "deadline": 6, "prev": {"id": WID, "how": "replaced", "at": 5,
                                                                                  "why": old["why"]}}
            s.dirty = True
        said = self.answer("Go on with the docs part", wait=WID)
        self.assertIn("sent to its agent", said)
        self.assertIn(f"Wait {WID} was replaced by this one", said)
        self.assertTrue(self.wait()["answer"]["at"])
        [message] = self.w.got
        self.assertIn('wait="' + "d" * 16 + '"', message)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"] = {"id": "e" * 16, "gen": 3, "kind": "reply", "why": "Which base should I use?",
                         "mark": "words:which base should i use?", "first": 7, "deadline": 8,
                         "prev": {"id": "d" * 16, "how": "moved-on", "at": 7, "why": "Parked: waits on owner"}}
            s.dirty = True
        with self.assertRaises(Fail):
            self.answer("Use main", wait="d" * 16)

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

class HoldsStayQuiet(unittest.TestCase):
    """Items 3, 6 and 8 (dmalis/shepherdr#1174), through wait_record.track as the news pass calls it: a worker resting on
    a settled or parked hold that only rewords its status keeps the hold, so no new wait is told or goes late; a new
    question is a new wait. And a wait with only the stock words right after an answer is no news."""

    def setUp(self):
        from shepherdr_task import wait_record
        self.wr = wait_record

    def task(self, why="Parked: waits on owner", settled=True, on=None):
        w = {"id": WID, "gen": 1, "kind": "reply", "why": why, "mark": f"words:{why.lower()}", "first": 1, "deadline": 2}
        if settled:
            self.wr.settle_answered(w, "settled", 3)
        if on:
            self.wr.waits_on(w, on, "the token only the developer can make", 3)
        return {"id": 1, "state": "running", "space": "shop", "wait": w}

    def rest(self, t, why):
        v = {"status": "needs", "needs": "reply", "why": why}
        return self.wr.track(t, v, [], settings=lambda: {}, began=lambda: None, wrote=lambda at: None,
                             asked=lambda: True)

    def test_a_reworded_status_keeps_the_settled_hold_quietly(self):
        t = self.task(on="developer")
        changed, superseded = self.rest(t, "Still holding for the owner's token")
        self.assertTrue(changed)
        w = t["wait"]
        self.assertNotEqual(w["id"], WID, "a new mark is a new wait record")
        self.assertTrue(w["up"]["settled"], "but it keeps the hold: quiet")
        self.assertEqual(w["up"]["lead"], w["id"])
        self.assertEqual(w["on"]["whose"], "developer")
        self.assertTrue(self.wr.quiet_news(w), "no news to its Assistant")
        from shepherdr_task import assistant_wait
        self.assertFalse(assistant_wait.late(t, at=10 ** 15), "never late")
        self.assertIsNone(self.wr.answered(w), "and still answerable")
        # reworded again: the same hold, still
        self.rest(t, "Parked again")
        self.assertTrue(t["wait"]["up"]["settled"])
        self.assertEqual(t["wait"]["held"], WID)

    def test_a_new_question_is_a_new_wait_told(self):
        t = self.task()
        self.rest(t, "Should I take the other base instead?")
        w = t["wait"]
        self.assertNotIn("up", w)
        self.assertFalse(self.wr.quiet_news(w))

    def test_an_unsettled_wait_carries_nothing(self):
        t = self.task(settled=False)
        self.rest(t, "Still holding")
        self.assertNotIn("up", t["wait"])

    def test_a_condition_that_held_is_a_change(self):
        t = self.task()
        self.wr.waits_on(t["wait"], "task", "", 3, until=self.wr.parse_until("task:SHOP-9"))
        self.wr.clear_until(t["wait"], 4, "done", "tok")
        self.rest(t, "Still holding")
        self.assertNotIn("up", t["wait"])

    def test_stock_words_right_after_an_answer_are_no_news(self):
        """Item 8: after an ask was answered, "Waits for a reply" with no question came: nothing to answer."""
        w = {"id": "f" * 16, "kind": "reply", "why": "Waits for your reply", "prev": {"id": WID, "answer": {"at": 3}}}
        self.assertTrue(self.wr.quiet_news(w))
        self.assertFalse(self.wr.quiet_news(dict(w, why="Which base should I use?")), "its own words are news")
        self.assertFalse(self.wr.quiet_news(dict(w, prev={"id": WID})), "stock words with no answer before stay news")


del A   # its own tests run in its own file, never twice


if __name__ == "__main__":
    unittest.main()
