"""Keyed reconciliation of the stored questions (layer 10, part 10d; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d"): a task that moved to another space takes its open question with it, so the new space's Assistant may
settle it (10c's follow-up: the old one named the old Assistant, and the contract refused the new); a question whose
wait the task no longer holds is closed as moved on. Done at the event (the move), and by the sweep as the safety net,
which counts each repair it had to make. On a real store and settings file (test_settlement's Base); the expected values
are written by hand."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))
from shepherdr_task import outbox, reconcile, settlement  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

import test_settlement as st  # noqa: E402  (its fixture borrowed, never its tests rerun)

CART = {"shepherdr.role": "coordinator", "shepherdr.space": "cart"}
OLD = "question:SHOP-7:w1"


class Moved(st.Base):
    def setUp(self):
        super().setUp()
        self.settings({"decides": "assistant"})
        self.t = st.task()
        settlement.record_wait("SHOP-7", self.t, "w1", "shop", self.store)
        self.repairs = os.path.join(self.dir, "repairs.json")
        p = mock.patch.object(reconcile, "REPAIRS", self.repairs)
        p.start()
        self.addCleanup(p.stop)

    def move(self, space):
        self.t["space"] = space

    def sweep(self, tasks=None):
        return reconcile.sweep(storage=self.store, tasks=tasks if tasks is not None else [("SHOP-7", self.t)])

    def test_the_new_spaces_assistant_settles_a_question_its_task_brought(self):
        self.move("cart")
        reconcile.task("SHOP-7", self.t, storage=self.store)   # at the move
        c = self.answer(self.t, labels=CART)
        self.assertEqual((c["state"], c["closed"]["by"]), ("closed", "assistant:cart"))
        self.assertEqual(c["messages"][-1]["to"], ["worker:SHOP-7"], "the answer still reaches its asker")
        self.assertEqual(self.conv(OLD)["state"], "superseded", "the old one is superseded, never answered twice")

    def test_the_same_answer_again_after_a_carry_is_its_first_result(self):
        self.move("cart")
        first = self.answer(self.t, labels=CART)
        again = self.answer(self.t, labels=CART)
        self.assertEqual((again["id"], again["closed"]), (first["id"], first["closed"]))
        with self.assertRaises(Fail) as e:
            self.answer(self.t, words="Rename it", labels=CART)
        self.assertIn("already settled by assistant:cart: Keep it", str(e.exception))

    def test_the_old_spaces_assistant_is_refused_after_the_move(self):
        self.move("cart")
        reconcile.task("SHOP-7", self.t, storage=self.store)
        with self.assertRaises(Fail) as e:
            self.answer(self.t)
        self.assertIn("never another space's", str(e.exception))

    def test_an_answer_carries_it_itself_when_the_move_was_missed(self):
        """The answer path reconciles its own key first: a missed carry never refuses the right Assistant."""
        self.move("cart")
        c = self.answer(self.t, labels=CART)
        self.assertEqual(c["closed"]["by"], "assistant:cart")

    def test_at_the_move_the_sweep_finds_nothing_to_repair(self):
        self.move("cart")
        self.assertEqual(reconcile.task("SHOP-7", self.t, storage=self.store), {"carried": 1, "cleared": 0})
        self.assertEqual(self.sweep(), {"carried": 0, "cleared": 0})
        self.assertEqual(reconcile.repairs(self.repairs), {})

    def test_a_carry_the_move_missed_is_made_by_the_sweep_and_counted(self):
        self.move("cart")
        self.assertEqual(self.sweep(), {"carried": 1, "cleared": 0})
        self.assertEqual(self.sweep(), {"carried": 0, "cleared": 0}, "once")
        self.assertEqual(reconcile.repairs(self.repairs)["questions"]["carried"], 1)

    def test_moved_back_and_forth_it_follows_each_time(self):
        for space, labels in (("cart", CART), ("shop", st.SHOP)):
            self.move(space)
            reconcile.task("SHOP-7", self.t, storage=self.store)
        c = self.answer(self.t, labels=st.SHOP)
        self.assertEqual(c["closed"]["by"], "assistant:shop")

    def test_wait_for_follows_a_carried_question_to_its_answer(self):
        """The review's first blocker: wait-for, its receipts and its answer's mark read the question by its natural
        key; a carry must never read as gone."""
        from shepherdr_task import ask_outbox
        self.move("cart")
        reconcile.task("SHOP-7", self.t, storage=self.store)
        with mock.patch.object(outbox, "DbFile", lambda folder=None: self.store):
            self.assertEqual(ask_outbox.conversation("SHOP-7", "w1")["state"], "open")
            self.assertIsNone(ask_outbox.stored("SHOP-7", "w1"), "still open: wait-for keeps waiting")
            self.answer(self.t, labels=CART)
            self.assertEqual(ask_outbox.stored("SHOP-7", "w1")["state"], "answered")
            self.assertEqual(ask_outbox.answer_id("SHOP-7", "w1"), "answer:question:SHOP-7:w1@cart")

    def test_a_wait_that_only_moved_on_keeps_its_question_answerable(self):
        """The review's second blocker: a wait that moved on may come back under the same id; the sweep leaves its
        question open, and once it is back the answer goes through."""
        self.t["wait"]["outcome"] = {"how": "moved-on", "at": 5}
        self.t["ask"]["outcome"] = {"how": "moved-on", "at": 5}
        self.assertEqual(self.sweep(), {"carried": 0, "cleared": 0})
        self.assertEqual(self.conv(OLD)["state"], "open")
        self.t["wait"].pop("outcome")
        self.t["ask"].pop("outcome")
        self.assertEqual(self.answer(self.t)["closed"]["by"], "assistant:shop")

    def test_a_wait_settled_for_good_closes_its_question_as_moved_on(self):
        from shepherdr_task import overrides
        overrides.settle_stale(self.t, "w1")   # Shepherdr settles a review wait whose hold is gone
        self.assertEqual(self.sweep(), {"carried": 0, "cleared": 1})
        c = self.conv(OLD)
        self.assertEqual((c["state"], c["closed"]["how"], c["closed"]["by"]), ("withdrawn", "moved-on", "worker:SHOP-7"))
        self.assertEqual(reconcile.repairs(self.repairs)["questions"]["cleared"], 1)

    def test_a_task_not_read_is_left_as_it_is(self):
        self.assertEqual(self.sweep(tasks=[]), {"carried": 0, "cleared": 0})
        self.assertEqual(self.conv(OLD)["state"], "open")

    def test_an_answered_question_is_never_touched(self):
        self.answer(self.t)
        self.move("cart")
        self.assertEqual(self.sweep(), {"carried": 0, "cleared": 0})
        self.assertEqual(self.conv(OLD)["state"], "closed")


class Switch(unittest.TestCase):
    def test_switched_off_neither_the_tick_nor_a_move_touches_the_store(self):
        with mock.patch.object(settlement, "on", return_value=False), \
             mock.patch.object(reconcile, "sweep", side_effect=AssertionError("swept")), \
             mock.patch.object(reconcile, "task", side_effect=AssertionError("reconciled")):
            self.assertIsNone(reconcile.sweep_pass({}))
            self.assertIsNone(reconcile.at_move("SHOP-7", st.task()))

    def test_the_sweep_runs_once_per_round_not_every_tick(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "repairs.json")
        ran = []
        with mock.patch.object(settlement, "on", return_value=True), mock.patch.object(reconcile, "REPAIRS", path), \
             mock.patch.object(reconcile, "sweep", lambda: ran.append(1) or dict(reconcile.NONE)):
            reconcile.sweep_pass({})
            reconcile.sweep_pass({})
            self.assertEqual(len(ran), 1)
            with mock.patch.object(reconcile, "now", return_value=reconcile.now() + reconcile.SWEEP_MS * 2):
                reconcile.sweep_pass({})
            self.assertEqual(len(ran), 2)


if __name__ == "__main__":
    unittest.main()
