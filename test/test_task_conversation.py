"""A task's own conversation, recorded at its start (layer 10, 10d part 3; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10d, part 3"): the `task` request its Assistant opened, under its natural key `task:<task>`, so what names it
(a heads-up's `re`, a hold, resume or amend) is checked by the contract instead of refused as unknown-conversation.
Behind `settlement` (off). Played on the in-memory store (test/memory_ports.py); the expected values are written by
hand here, never read from the code."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import hashlib
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import outbox, settlement, task_conversation  # noqa: E402
from memory_ports import MemoryConversations  # noqa: E402

T = {"id": 1, "title": "Move the cart to the new prices table", "space": "sp1", "started": 1_796_000_000_000}
BRIEF = "Your task, \"Move the cart to the new prices table\":\nMove it."


class Base(unittest.TestCase):
    def setUp(self):
        self.store = MemoryConversations()
        p = mock.patch.object(settlement, "on", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def record(self, t=T, brief=BRIEF):
        return task_conversation.record("SHOP-1", t, "sp1", brief, storage=self.store)


class Record(Base):
    def test_its_brief_is_one_task_request_from_its_assistant_to_its_worker(self):
        rec = self.record()
        env = rec["envelope"]
        self.assertEqual((env["id"], env["kind"], env["act"], env["from"], env["to"]),
                         ("task:SHOP-1", "task", "request", "assistant:sp1", ["worker:SHOP-1"]))
        self.assertEqual(env["payload"], {"title": "Move the cart to the new prices table", "brief": {
            "id": "brief:SHOP-1", "rev": hashlib.sha256(BRIEF.encode()).hexdigest()[:16],
            "title": "Move the cart to the new prices table: brief"}})
        self.assertEqual(env["made"], "2026-11-30T00:53:20.000Z", "its start's own time, so a retry is the same bytes")
        self.assertEqual(rec["marks"]["worker:SHOP-1"]["state"], "pending", "recorded before the brief is typed")

    def test_typed_once_its_agent_started_with_it(self):
        self.record()
        task_conversation.typed("SHOP-1", "t9", storage=self.store)
        mark = outbox.state("task:SHOP-1", self.store)["marks"]["worker:SHOP-1"]
        self.assertEqual((mark["state"], mark["evidence"]["to"]), ("typed", "t9"))

    def test_started_again_after_its_brief_went_the_first_record_stands(self):
        self.record()
        task_conversation.typed("SHOP-1", "t9", "sp1", BRIEF, storage=self.store)
        again = self.record(dict(T, started=T["started"] + 60_000), brief=BRIEF + "\nmore")
        self.assertEqual((again["id"], again["envelope"]["made"]), ("task:SHOP-1", "2026-11-30T00:53:20.000Z"))

    def test_started_again_with_the_same_brief_is_the_same_record(self):
        self.record()
        self.assertEqual(self.record()["id"], "task:SHOP-1")
        self.assertIsNone(outbox.state("task:SHOP-1.2", self.store))

    def test_a_refused_start_then_a_new_brief_takes_the_new_brief(self):
        """Part 3's review: never tried, then started with another brief by the same Assistant: that launch's record,
        superseding the first."""
        self.record()
        again = self.record(brief=BRIEF + "\nmore")
        self.assertEqual((again["id"], again["envelope"]["supersedes"]), ("task:SHOP-1.2", "task:SHOP-1"))
        self.assertEqual(again["envelope"]["payload"]["brief"]["rev"],
                         hashlib.sha256((BRIEF + "\nmore").encode()).hexdigest()[:16])
        self.assertEqual(task_conversation.current("SHOP-1", self.store), "task:SHOP-1.2")

    def test_a_refused_start_then_started_in_another_space_takes_the_new_sender(self):
        """Part 3's review: the gate refused its launch in sp1; it started in sp2. The record is sp2's Assistant's, and
        the first is withdrawn by its own (nothing of it reached anyone)."""
        self.record()
        again = task_conversation.record("SHOP-1", T, "sp2", BRIEF, storage=self.store)
        self.assertEqual((again["id"], again["envelope"]["from"]), ("task:SHOP-1.2", "assistant:sp2"))
        first = outbox.messages_of(None, only=["task:SHOP-1"], storage=self.store)["conversations"][0]
        self.assertEqual((first["state"], first["closed"]["by"]), ("withdrawn", "assistant:sp1"))
        task_conversation.typed("SHOP-1", "t9", "sp2", BRIEF, storage=self.store)
        self.assertEqual(outbox.state("task:SHOP-1.2", self.store)["marks"]["worker:SHOP-1"]["state"], "typed")
        self.assertEqual(outbox.state("task:SHOP-1", self.store)["marks"]["worker:SHOP-1"]["state"], "pending",
                         "the refused launch's record is never marked")

    def test_typed_only_for_its_own_launch_and_only_switched_on(self):
        self.record()
        task_conversation.typed("SHOP-1", "t9", "sp2", BRIEF, storage=self.store)   # another space's launch
        task_conversation.typed("SHOP-1", "t9", "sp1", BRIEF + "\nmore", storage=self.store)   # another brief
        with mock.patch.object(settlement, "on", return_value=False):
            task_conversation.typed("SHOP-1", "t9", "sp1", BRIEF, storage=self.store)
        self.assertEqual(outbox.state("task:SHOP-1", self.store)["marks"]["worker:SHOP-1"]["state"], "pending")

    def test_a_task_started_before_the_switch_is_recorded_when_first_named(self):
        """ensure(): what names a task's conversation records it first, from what the task holds (its prompt)."""
        t = dict(T, prompt="Move it.")
        rec = task_conversation.ensure("SHOP-1", t, "sp1", storage=self.store)
        self.assertEqual(rec["envelope"]["payload"]["brief"]["rev"], hashlib.sha256(b"Move it.").hexdigest()[:16])
        self.assertEqual(task_conversation.ensure("SHOP-1", t, "sp1", storage=self.store)["id"], "task:SHOP-1")

    def test_a_long_title_is_cut_to_the_contract_s_limit(self):
        rec = self.record(dict(T, title="x" * 400))
        p = rec["envelope"]["payload"]
        self.assertEqual((len(p["title"]), len(p["brief"]["title"])), (300, 300))

    def test_switched_off_records_nothing(self):
        with mock.patch.object(settlement, "on", return_value=False):
            self.assertIsNone(self.record())
            self.assertIsNone(task_conversation.ensure("SHOP-1", T, "sp1", storage=self.store))
        self.assertIsNone(outbox.state("task:SHOP-1", self.store))


class AfterItsQuestions(Base):
    """The review's first blocker: a task from before the switch has open questions naming `task:<task>` already; its
    conversation recorded after them (ensure) must leave each one open and answerable, as it was when recorded."""

    def test_a_question_recorded_before_its_task_stays_open_and_answerable(self):
        from shepherdr_task.ask_outbox import question_of
        outbox.deliver(**question_of("SHOP-1", {"id": "w1", "q": "Keep the old prices?", "at": 1_796_000_000_000}, "sp1"),
                       storage=self.store)
        task_conversation.ensure("SHOP-1", dict(T, prompt="Move it."), "sp1", storage=self.store)
        got = outbox.messages_of(None, only=["question:SHOP-1:w1"], storage=self.store)["conversations"]
        self.assertEqual(got[0]["state"], "open")
        done = outbox.settle("question:SHOP-1:w1", "answered", "Keep them", by="assistant:sp1", storage=self.store)
        self.assertEqual(done["state"], "closed")


class WhatNamesIt(Base):
    """With the task's conversation recorded, a direct to it (hold, resume, amend) and a heads-up naming it are the
    contract's to check: the right sender passes, the wrong one is refused."""

    def deliver(self, id, kind, payload, sender, to=("worker:SHOP-1",)):
        return outbox.deliver(id, kind, list(to), re="task:SHOP-1", sender=sender, payload=payload,
                              made="2026-12-03T10:00:00Z", storage=self.store)

    def test_a_hold_from_its_assistant_passes_and_another_space_cannot_resume_it(self):
        self.record()
        self.deliver("hold:SHOP-1:1", "hold", {"kind": "landing", "cause": "developer-asked",
                                                "reason": "The developer decides how this lands"}, "assistant:sp1")
        with self.assertRaises(outbox.Refused) as e:
            self.deliver("resume:SHOP-1:x", "resume", {"hold": "hold:SHOP-1:1"}, "assistant:sp2")
        self.assertEqual(e.exception.reason, outbox.Refusal.NOT_ALLOWED)
        self.deliver("resume:SHOP-1:1", "resume", {"hold": "hold:SHOP-1:1"}, "assistant:sp1")

    def test_an_amend_must_name_the_next_revision(self):
        self.record()
        ref = {"id": "brief:SHOP-1", "rev": "22bb22bb", "title": "brief, revision 2"}
        with self.assertRaises(outbox.Refused) as e:
            self.deliver("amend:SHOP-1:3", "amend", {"revision": 3, "brief": ref, "invalidates": []}, "assistant:sp1")
        self.assertEqual(e.exception.reason, outbox.Refusal.STALE)
        self.deliver("amend:SHOP-1:2", "amend", {"revision": 2, "brief": ref, "invalidates": []}, "assistant:sp1")

    def test_a_heads_up_naming_it_passes(self):
        self.record()
        rec = self.deliver("heads-up:SHOP-1:base-moved:aaa1111", "heads-up",
                           {"fact": "base-moved", "base": "aaa1111", "files": ["app.txt"]}, "shepherdr")
        self.assertEqual(rec["envelope"]["re"], "task:SHOP-1")


class Guard(unittest.TestCase):
    def test_only_this_module_records_a_task_s_conversation(self):
        folder = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task")
        self.assertTrue(os.path.isfile(os.path.join(folder, "task_conversation.py")))  # the guard: test_repo.FanOutGuard


import test_task_start_gate as start_tests  # noqa: E402  (its fixture borrowed, never its tests rerun)


class AtItsStart(unittest.TestCase):
    """begin(): the brief recorded as the task's conversation before its agent is launched with it, typed once the
    launch went; a launch the gate refused leaves it recorded and untried; switched off, nothing."""
    W = start_tests.NewWorktrees
    setUp_world, git, commit, task = W.setUp, W.git, W.commit, W.task

    def setUp(self):
        self.setUp_world()
        self.store_c = MemoryConversations()
        for mod, name, value in ((outbox, "DbFile", lambda folder=None: self.store_c),):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def begin(self, t, launched, on=True):
        from shepherdr_task import start_gate as gate
        seen = {}

        def launch(s, t, argv, space, message=None, **kw):
            seen["at launch"] = (outbox.state("task:SHEP-1", self.store_c) or {}).get("marks")
            return launched(message)
        with mock.patch.object(gate, "launch", launch), mock.patch.object(gate, "brief", lambda *a: BRIEF), \
                mock.patch.object(gate, "parent_for", lambda p, sp: None), \
                mock.patch.object(settlement, "on", return_value=on):
            gate.begin(self.store, t, ["claude"], "sp1")
        return seen

    def test_recorded_before_the_launch_and_typed_after(self):
        t = self.task(title="Move the cart")
        seen = self.begin(t, lambda message: {"address": "t9"})
        self.assertEqual(seen["at launch"], {"worker:SHEP-1": mock.ANY})
        self.assertEqual(seen["at launch"]["worker:SHEP-1"]["state"], "pending")
        rec = outbox.state("task:SHEP-1", self.store_c)
        self.assertEqual((rec["envelope"]["from"], rec["marks"]["worker:SHEP-1"]["state"]), ("assistant:sp1", "typed"))

    def test_a_launch_that_failed_leaves_it_untried(self):
        from shepherdr_task.base import Fail
        t = self.task(title="Move the cart")

        def fails(message):
            raise Fail("hc run failed")
        with self.assertRaises(Fail):
            self.begin(t, fails)
        self.assertEqual(outbox.state("task:SHEP-1", self.store_c)["marks"]["worker:SHEP-1"]["state"], "pending")

    def test_a_store_that_fails_never_stops_the_start(self):
        t = self.task(title="Move the cart")
        with mock.patch.object(outbox, "deliver", mock.Mock(side_effect=outbox.NotSaved("disk full"))):
            self.begin(t, lambda message: {"address": "t9"})
        self.assertEqual(t["state"], "running")

    def test_switched_off_records_nothing(self):
        t = self.task(title="Move the cart")
        self.begin(t, lambda message: {"address": "t9"}, on=False)
        self.assertIsNone(outbox.state("task:SHEP-1", self.store_c))


if __name__ == "__main__":
    unittest.main()
