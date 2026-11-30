"""A finished reviewer wakes its idle worker (dmalis/shepherdr#725): each tick, a recorded round whose reviewer is done
(its answer in its log, its turn ended without one, or at rest past review_records.LOST_MS with none) sends the task's
idle worker one line naming the command that collects it, once per round, through news.news_send (herdr-core's send,
only while the worker is idle and asks nothing), never keys and never held for later.

The same harness as test_review_records.ReviewedStartsAndRecords (a throwaway git repo, a made-up Codex log in the
throwaway HOME, a fake hc). Each tick is the scheduler's own tick.tick_turn, its other passes stubbed; the worker's hc
record and hc send are stand-ins under the real news_send."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import news, review_records, tick  # noqa: E402
import shepherdr_task.commands as commands  # noqa: E402
import test_review_records  # noqa: E402  (its harness, by module: a class imported here would run its tests again)


class AFinishedReviewerWakesItsIdleWorker(unittest.TestCase):
    # its setUp and helpers as class attributes, not a subclass (which would run its tests again)
    R = test_review_records.ReviewedStartsAndRecords
    git, commit, answer = R.git, R.commit, R.answer

    def setUp(self):
        self.R.setUp(self)
        self.worker = {"address": "t1", "state": "live", "turn": 3, "status": {"state": "idle"},
                       "foreground": {"name": "claude"}, "labels": {"shepherdr.role": "worker", "shepherdr.agent": "claude"}}
        self.sent, self.asks, self.typing = [], False, False

        def hc_send(argv, **kw):
            self.assertEqual(argv[:3], ["hc", "send", "t1"], "only herdr-core's send, to the worker")
            self.sent.append(argv[3])
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        for obj, name, value in (
                (commands, "workers", lambda s, t: [self.worker] if self.worker else []),
                (news, "hc_json", lambda *a: dict(self.worker) if a[:2] == ("get", "t1") else None),
                (news, "typing", lambda *a, **k: self.typing), (news, "asking", lambda *a, **k: self.asks),
                (news, "guard", lambda argv: None),
                (news, "subprocess", types.SimpleNamespace(run=hc_send, PIPE=-1)),
                # tick_turn's other passes, which ask GitHub and hc of their own
                (tick.after_merge, "unstick", lambda *a: None), (tick, "facts", lambda *a: None),
                (tick, "due_pass", lambda *a: None)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def reviewed(self, **more):
        self.assertTrue(review_records.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=False, folder=None, report=None,
                                                                       commit=None, proof=None, **more)))
        return self.said[-1]

    def tick(self):
        report = {}
        tick.tick_turn(self.store, report)
        self.assertNotIn("github_error", report)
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
        [text] = self.sent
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

    def test_a_worker_that_asks_or_is_written_to_is_never_sent_to_and_nothing_is_held(self):
        """Review round 1: a permission card or question it holds (asking) gets nothing pasted onto it, and nothing
        waits in the held queue to arrive later (after a Stop, or once it is at work again)."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        for asks, typing in ((True, False), (False, True)):
            self.asks, self.typing = asks, typing
            with mock.patch.object(news, "hold", lambda *a, **k: self.fail("held for later")):
                self.tick()
            self.assertEqual((self.sent, row.get("woke")), ([], None))
        self.asks = self.typing = False
        self.tick()
        self.assertEqual(len(self.sent), 1, "tried again once it can take it")

    def test_no_worker_or_a_stopped_task_gets_nothing(self):
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.task["stopped_by"] = "you"
        self.tick()
        self.assertEqual(self.sent, [], "the person stopped it: Herdr doesn't carry it on")
        del self.task["stopped_by"]
        worker, self.worker = self.worker, None
        self.tick()
        self.assertEqual((self.sent, row.get("woke")), ([], None))
        self.worker = worker
        self.worker["foreground"] = {"name": "bash"}   # its agent exited: a plain shell in front
        self.tick()
        self.assertEqual((self.sent, row.get("woke")), ([], None))

    def ready_tick(self):
        with mock.patch.object(tick, "back_pass", lambda *a: None), mock.patch.object(tick, "waits_now", lambda *a: None):
            return self.tick()

    def stop(self):
        """The person's Stop through the real cmd_stop: hc interrupt answers, the worker's hc get as it is now."""
        ok = types.SimpleNamespace(returncode=0, stdout='{"outcome": "interrupted"}', stderr="")
        with mock.patch.object(commands, "run", lambda argv, **kw: ok), \
                mock.patch.object(commands, "live_agents", lambda key: [dict(self.worker)]), \
                mock.patch.object(commands, "detail", lambda k: dict(self.worker)), \
                mock.patch.object(self.store, "save", lambda: None, create=True):
            commands.cmd_stop(argparse.Namespace(id="SHEP-1", json=False, folder=None))

    def test_a_ready_tasks_extra_round_wakes_it(self):
        """Review round 3: a Ready task's extra round (review-more), its worker idle and never stopped, is woken."""
        row = self.started()
        self.task["state"] = "ready"
        self.answer(row, "Verdict: nothing to fix")
        self.ready_tick()
        [text] = self.sent
        self.assertIn("finished review round 1", text)

    def reply(self):
        """The person's reply to the task through the real cmd_reply (its send stubbed: herdr-core's own)."""
        with mock.patch.object(commands, "tell", lambda *a, **k: ("t1", False)), \
                mock.patch.object(self.store, "save", lambda: None, create=True):
            commands.cmd_reply(argparse.Namespace(id="SHEP-1", text=["carry on"], json=False, folder=None))

    def stopped_until_they_carry_on(self, state):
        """Review rounds 2 to 4: the person's Stop holds the wake, on a Ready task too (Stop keeps no stopped_by there).
        The worker's later turns (Herdr's own news, a GitHub notice say) don't lift it; only their reply does."""
        row = self.started()
        self.task["state"] = state
        self.stop()
        self.assertTrue(row.get("stop_hold"))
        self.assertEqual(self.task.get("stopped_by"), "you" if state == "running" else None)
        self.answer(row, "Verdict: nothing to fix")
        self.ready_tick()
        self.task.pop("stopped_by", None)   # a Working task's: stopped_pass clears it once the agent took a turn
        self.worker.update(turn=4, status={"state": "idle"})   # Herdr's GitHub notice, handled and at rest again
        self.ready_tick()
        self.assertEqual((self.sent, row.get("woke")), ([], None), "stopped: Herdr doesn't carry it on")
        self.reply()
        self.assertNotIn("stop_hold", row)
        self.task.pop("stopped_by", None)
        self.ready_tick()
        self.assertEqual(len(self.sent), 1, "they carried it on: the wake goes")

    def test_stop_on_a_ready_task_holds_it_back_until_they_carry_on(self):
        self.stopped_until_they_carry_on("ready")

    def test_stop_on_a_working_task_holds_it_back_until_they_carry_on(self):
        self.stopped_until_they_carry_on("running")

    def test_resume_carries_a_stopped_round_on(self):
        from shepherdr_task import review_wake
        row = self.started()
        self.stop()
        self.assertTrue(row.get("stop_hold"))
        self.assertTrue(review_wake.carried_on(self.task))   # what cmd_resume calls after it starts the agent again
        self.assertFalse(review_wake.carried_on(self.task), "nothing left to lift")
        self.assertNotIn("stop_hold", row)

    def test_its_rest_is_timed_while_the_worker_works(self):
        """Review round 1: a reviewer that rested past the limit while its worker worked wakes it the tick it rests."""
        row = self.started()
        # its first turn ended with no finished answer in a log (none found): at rest, the limit reviewed uses
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})
        self.worker["status"] = {"state": "working"}
        self.tick()
        self.assertTrue(row.get("quiet_since"), "timed whatever the worker does, as collect() keeps it")
        row["quiet_since"] -= review_records.LOST_MS
        self.worker["status"] = {"state": "idle"}
        self.tick()
        [text] = self.sent
        self.assertIn("is at rest on review round 1", text)
        self.assertIn("(no finished answer in its log)", text)
        # what the worker then runs: reviewed marks it failed at once (no round used) and says to start it once more
        v, text = self.reviewed()
        self.assertIn("ended without its findings", text)
        self.assertEqual((row["state"], self.task.get("reviews")), ("failed", None))

    def test_a_cut_off_turn_wakes_it_at_once(self):
        """Review round 1: a Codex turn_aborted (both agents idle) is what reviewed resolves now: no two-minute wait."""
        row = self.started()
        self.answer(row, "half an answer", end="aborted")
        self.tick()
        [text] = self.sent
        self.assertIn("ended on review round 1", text)
        self.assertIn("(its turn was cut off)", text)
        v, text = self.reviewed()
        self.assertIn("ended without its findings: its turn was cut off", text)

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

    def test_the_seams_it_reads(self):
        """Pins what review_wake relies on from review_records and news, by name."""
        for name in ("running", "on", "at_rest", "answer_of", "hc_json", "LOST_MS", "WHY"):
            self.assertTrue(hasattr(review_records, name), f"review_records.{name}")
        self.assertTrue(hasattr(news, "news_send"))


if __name__ == "__main__":
    unittest.main()
