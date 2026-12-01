"""A finished review always wakes its worker, or shows why it can't (dmalis/shepherdr#741, on #725's reviewers.task_wake).

#744's tests, built onto task_wake: a Ready task's extra round (review-more) wakes its worker; the person's Stop, Ready
or Working, holds the wake until their next message (a reply, or a message from the task's chat: the said label the
service writes) or its resume; a reviewer's rest is timed every tick on its own. And a wake only counts once it went:
one held for its worker (the person writes to it, or its agent exited between two reads) is kept, visible in the held
list, and recorded once delivered.

The same harness as test_review_records.ReviewedStartsAndRecords (a throwaway git repo, a made-up Codex log in the
throwaway HOME, a fake hc). Each tick is the scheduler's own tick.tick_turn, its other passes stubbed; the worker is a
terminal in the fake hc, and hc send a stand-in under the real news.send_or_hold."""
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

from shepherdr_task import held_marks, news, review_records, reviewers, store, tick  # noqa: E402
import shepherdr_task.commands as commands  # noqa: E402
import test_review_records  # noqa: E402  (its harness, by module: a class imported here would run its tests again)


class AFinishedReviewWakesItsWorker(unittest.TestCase):
    # its setUp and helpers as class attributes, not a subclass (which would run its tests again)
    R = test_review_records.ReviewedStartsAndRecords
    git, commit, answer = R.git, R.commit, R.answer

    def setUp(self):
        self.R.setUp(self)
        self.worker = {"address": "t1", "state": "live", "turn": 3, "status": {"state": "idle"},
                       "foreground": {"name": "claude"},
                       "labels": {"shepherdr.role": "worker", "shepherdr.agent": "claude", "shepherdr.task": "f#1"}}
        self.hc.terms["t1"] = self.worker
        self.sent, self.typing, self.asking, self.screen = [], False, False, ""
        real = self.hc.run

        def run(argv, **kw):
            if argv[:2] == ["hc", "send"]:
                self.assertEqual(argv[:3], ["hc", "send", "t1"], "only herdr-core's send, to the worker")
                self.sent.append(argv[3])
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            return real(argv, **kw)
        for obj, name, value in (
                (commands, "workers", lambda s, t: [self.worker] if self.worker["state"] == "live" else []),
                (reviewers, "hc_json", self.hc.get), (news, "hc_json", self.hc.get), (news, "run", run),
                (news, "typing", lambda *a, **k: self.typing),
                # the wake goes as news (news_send: herdr-core's send, its own subprocess call, once the agent asks nothing)
                (news, "subprocess", types.SimpleNamespace(run=lambda argv, **kw: run(argv), PIPE=None)),
                (news, "guard", lambda *a: None), (news, "asking", lambda *a, **k: self.asking),
                # its screen as hc attach --observe repaints it (only read)
                (news, "screen_raw", lambda *a, **k: self.screen),
                # the task list on disk, as the held pass reads it (asks.held_back): this harness's own, task f#1
                (store, "store_files", lambda: ["/tasks/f.json"]), (store, "read_list", lambda p: self.store.data),
                # tick_turn's other passes, which ask GitHub and hc of their own
                (tick.after_merge, "unstick", lambda *a: None), (tick, "facts", lambda *a: None),
                (tick, "due_pass", lambda *a: None), (tick, "back_pass", lambda *a: None),
                (tick, "waits_now", lambda *a: None)):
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
        self.assertNotIn("reviewers_error", report)
        return report

    def started(self):
        self.commit("fixed")
        self.reviewed()
        return self.task["review_launches"][-1]

    def test_a_working_tasks_finished_reviewer_wakes_it_once(self):
        row = self.started()
        self.tick()
        self.assertEqual(self.sent, [], "at work on its first turn: nothing yet")
        self.answer(row, "Nothing at or above major.\nVerdict: nothing to fix")
        self.tick()
        [text] = self.sent
        self.assertIn("your reviewer shep-1-review is done", text)
        self.assertEqual(self.task["review_woke"], row["id"])
        self.tick()
        self.assertEqual(len(self.sent), 1, "once per wait")

    def test_a_ready_tasks_extra_round_wakes_it(self):
        """#744, review round 3: a Ready task's extra round (review-more), its worker idle and never stopped, is woken."""
        row = self.started()
        self.task["state"] = "ready"
        self.answer(row, "Verdict: nothing to fix")
        self.tick()
        [text] = self.sent
        self.assertIn("your reviewer shep-1-review is done", text)

    def stop(self):
        """The person's Stop through the real cmd_stop: hc interrupt answers, the worker's hc get as it is now."""
        ok = types.SimpleNamespace(returncode=0, stdout='{"outcome": "interrupted"}', stderr="")
        with mock.patch.object(commands, "run", lambda argv, **kw: ok), \
                mock.patch.object(commands, "live_agents", lambda key: [dict(self.worker)]), \
                mock.patch.object(commands, "detail", lambda k: dict(self.worker)), \
                mock.patch.object(self.store, "save", lambda: None, create=True):
            commands.cmd_stop(argparse.Namespace(id="SHEP-1", json=False, folder=None))

    def reply(self):
        """The person's reply to the task through the real cmd_reply (its send stubbed: herdr-core's own)."""
        with mock.patch.object(commands, "tell", lambda *a, **k: ("t1", False)), \
                mock.patch.object(self.store, "save", lambda: None, create=True):
            commands.cmd_reply(argparse.Namespace(id="SHEP-1", text=["carry on"], json=False, folder=None))

    def stopped_until_they_carry_on(self, state, carry_on):
        """#744, review rounds 2 to 4: the person's Stop holds the wake, on a Ready task too (Stop keeps no stopped_by
        there). The worker's later turns (Herdr's own news, a GitHub notice say) don't lift it; only their word does."""
        row = self.started()
        self.task["state"] = state
        self.stop()
        self.assertTrue(self.task.get(reviewers.STOP_HOLD))
        self.assertEqual(self.task.get("stopped_by"), "you" if state == "running" else None)
        self.answer(row, "Verdict: nothing to fix")
        self.tick()
        self.task.pop("stopped_by", None)   # a Working task's: stopped_pass clears it once the agent took a turn
        self.worker.update(turn=4, status={"state": "idle"})   # Herdr's GitHub notice, handled and at rest again
        self.tick()
        self.assertEqual((self.sent, self.task.get("review_woke")), ([], None), "stopped: Herdr doesn't carry it on")
        carry_on()
        self.task.pop("stopped_by", None)
        self.tick()
        self.assertEqual(len(self.sent), 1, "they carried it on: the wake goes")
        self.assertNotIn(reviewers.STOP_HOLD, self.task)

    def test_stop_on_a_ready_task_holds_it_back_until_they_reply(self):
        self.stopped_until_they_carry_on("ready", self.reply)

    def test_stop_on_a_working_task_holds_it_back_until_they_reply(self):
        self.stopped_until_they_carry_on("running", self.reply)

    def test_a_message_from_the_live_task_chat_carries_it_on(self):
        """Item 5: the person writes to its live worker from the task's chat (the service's own send, not cmd_reply):
        the service labels the worker's terminal shepherdr.said=<ms> as it sends, and that lifts the Stop's hold."""
        def from_chat():
            self.worker["labels"][news.SAID] = str(review_records.now() + 1)
        self.stopped_until_they_carry_on("ready", from_chat)

    def test_a_message_from_before_the_stop_lifts_nothing(self):
        row = self.started()
        self.worker["labels"][news.SAID] = str(review_records.now() - 1000)
        self.task["state"] = "ready"
        self.stop()
        self.answer(row, "Verdict: nothing to fix")
        self.tick()
        self.assertEqual(self.sent, [])

    def test_resume_carries_a_stopped_round_on(self):
        self.started()
        self.stop()
        self.assertTrue(reviewers.carried_on(self.task))   # what cmd_resume calls after it starts the agent again
        self.assertFalse(reviewers.carried_on(self.task), "nothing left to lift")
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "commands.py")) as f:
            src = f.read()
        resume = src[src.index("def cmd_resume"):src.index("def cmd_resume") + 2000]
        self.assertIn("carried_on(t)", resume)

    def test_its_rest_is_timed_while_the_worker_works_or_the_task_is_stopped(self):
        """#744, review round 1: a reviewer that rested past the limit while its worker worked (or the task stood
        stopped) wakes it the tick it can take it; the moment is collect's own (quiet_since)."""
        row = self.started()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})   # its turn ended, no answer in a log
        self.task["stopped_by"] = "you"
        self.tick()
        self.assertTrue(row.get("quiet_since"), "timed whatever the task's state is, as collect() keeps it")
        self.task.pop("stopped_by")
        self.worker["status"] = {"state": "working"}
        row["quiet_since"] -= review_records.LOST_MS
        self.tick()
        self.assertEqual(self.sent, [])
        self.worker["status"] = {"state": "idle"}
        self.tick()
        self.assertEqual(len(self.sent), 1)
        # what the worker then runs: reviewed marks it failed at once (no round used)
        v, text = self.reviewed()
        self.assertIn("ended without its findings", text)
        self.assertEqual((row["state"], self.task.get("reviews")), ("failed", None))

    def test_a_reviewer_at_work_again_clears_its_rest(self):
        row = self.started()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})
        self.tick()
        self.assertTrue(row.get("quiet_since"))
        self.hc.terms[row["address"]]["status"] = {"state": "working"}
        self.tick()
        self.assertNotIn("quiet_since", row)
        self.assertEqual(self.sent, [])

    def test_a_wake_held_while_the_person_writes_counts_only_once_it_went(self):
        """Item 3: held for its worker (the person writes to it) is not delivered: the wait's key stays unused, the
        held list shows it, and it is recorded as woken only once the held pass sent it."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.typing = True
        report = self.tick()
        self.assertEqual(self.sent, [])
        self.assertNotIn("review_woke", self.task)
        held = self.task["review_wake_held"]
        self.assertEqual(held_marks.state([held["mark"]]), {held["mark"]: "held"}, "in the held list, with its mark")
        self.assertTrue(report["reviewers"][0]["held"])
        self.tick()
        self.assertEqual(self.sent, [], "held once: never a second copy")
        self.typing = False
        news.held_pass({})   # the person stopped writing: it goes
        self.assertEqual(len(self.sent), 1)
        self.tick()
        self.assertEqual(self.task.get("review_woke"), row["id"])
        self.assertNotIn("review_wake_held", self.task)
        self.tick()
        self.assertEqual(len(self.sent), 1)

    def test_a_worker_that_exits_between_two_reads_keeps_the_wake(self):
        """Item 3: its agent exited between send_or_hold's read and the send's (a plain shell in front): the wake is
        kept for the agent that restarts the task, never recorded as woken until it went; dropped, it is tried again."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        reads = {"n": 0}
        real = self.hc.get

        def get(*args):
            k = real(*args)
            if args[:2] == ("get", "t1"):
                reads["n"] += 1
                if reads["n"] >= 3:   # task_wake's, send_or_hold's, then plain_send's: a shell now
                    return dict(k, foreground={"name": "bash"})
            return k
        with mock.patch.object(news, "hc_json", get), mock.patch.object(reviewers, "hc_json", get):
            self.tick()
        self.assertEqual(self.sent, [])
        self.assertNotIn("review_woke", self.task, "kept is not delivered")
        held = self.task["review_wake_held"]
        with news.held_messages() as h:
            [item] = h["t1"]
        self.assertEqual((item.get("task"), item.get("mark")), ("f#1", held["mark"]), "for its task's next agent")
        # its next agent starts with it (take_kept): delivered
        held_marks.delivered([item])
        with news.held_messages() as h:
            h.pop("t1")
        self.tick()
        self.assertEqual(self.task.get("review_woke"), row["id"])
        self.assertEqual(self.sent, [])

    def test_a_dropped_wake_is_tried_again(self):
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.typing = True
        self.tick()
        with news.held_messages() as h:
            h.pop("t1")   # dropped (kept too long, say)
        self.typing = False
        self.tick()
        self.assertEqual(len(self.sent), 1, "lost: sent again")
        self.assertEqual(self.task.get("review_woke"), row["id"])

    def test_an_agent_asking_never_gets_the_wake(self):
        """Review round 1, blocker 1: the wake goes as news, so news_send's guards hold for it: never pasted onto a
        question or permission its chat hook holds (asking()), even with its status idle. It goes once that's gone."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.asking = True
        self.tick()
        self.assertEqual(self.sent, [])
        self.assertNotIn("review_woke", self.task)
        self.asking = False
        self.tick()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.task.get("review_woke"), row["id"])

    def held_wake(self):
        """A finished review's wake held for its worker (the person writes to it): in the held list, with its mark."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.typing = True
        self.tick()
        self.typing = False
        return row, self.task["review_wake_held"]["mark"]

    def test_stop_holds_a_wake_already_held_until_they_carry_on(self):
        """Review round 1, blocker 2: the person's Stop on a Ready task after its wake was held: the held pass keeps it
        (asks.held_back reads the Stop's hold), and their reply carries it on."""
        row, mark = self.held_wake()
        self.task["state"] = "ready"
        self.stop()
        news.held_pass({})
        self.tick()
        self.assertEqual(self.sent, [], "stopped: the held wake waits too")
        self.assertEqual(held_marks.state([mark]), {mark: "held"})
        self.reply()
        news.held_pass({})
        self.assertEqual(len(self.sent), 1)
        self.tick()
        self.assertEqual(self.task.get("review_woke"), row["id"])

    def test_a_message_from_the_chat_releases_a_held_wake_after_stop(self):
        """Blocker 2, the chat's way: their message from the task's chat (the said label) lifts the hold on the next
        tick, and the held pass then sends the wake it kept."""
        row, mark = self.held_wake()
        self.task["state"] = "ready"
        self.stop()
        news.held_pass({})
        self.assertEqual(self.sent, [])
        self.worker["labels"][news.SAID] = str(review_records.now() + 1)
        self.tick()
        self.assertNotIn(reviewers.STOP_HOLD, self.task)
        news.held_pass({})
        self.assertEqual(len(self.sent), 1)

    def test_the_held_pass_keeps_a_wake_whose_worker_exited_between_two_reads(self):
        """Review round 1, blocker 3: the held pass read its worker live, then the send's own read found a plain shell:
        nothing went, so the wake keeps its mark in the held list and is never recorded as woken."""
        row, mark = self.held_wake()
        reads = {"n": 0}
        real = self.hc.get

        def get(*args):
            k = real(*args)
            if args[:2] == ("get", "t1"):
                reads["n"] += 1
                if reads["n"] >= 2:   # the held pass's own read, then news_send's: a shell now
                    return dict(k, foreground={"name": "bash"})
            return k
        with mock.patch.object(news, "hc_json", get):
            news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertEqual(held_marks.state([mark]), {mark: "held"}, "still held, never counted as delivered")
        with news.held_messages() as h:
            [item] = h["t1"]
        self.assertEqual((item.get("mark"), item.get("task")), (mark, "f#1"), "kept for its task's next agent")
        self.tick()
        self.assertNotIn("review_woke", self.task)

    TRUST = "Do you trust the files in this folder?\r\n\r\n❯ 1. Yes, proceed\r\n  2. No, exit\r\n"
    PERMISSION = " Bash command\r\n  rm -rf build\r\n Do you want to proceed?\r\n ❯ 1. Yes\r\n   2. No\r\n Esc to cancel\r\n"

    def test_a_screen_that_asks_blocks_every_wake_whatever_its_status(self):
        """Targeted fix 1: its status idle, but a trust screen or a permission dialog on its screen: hc send's Enter would
        answer it. The first send waits (and is tried again), and so does a held one in the held pass."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        self.screen = self.TRUST
        self.tick()
        self.assertEqual(self.sent, [], "a trust screen: the first send waits")
        self.assertNotIn("review_woke", self.task)
        self.screen, self.typing = "", True
        self.tick()   # tried again: the person writes to it now, so it is held
        self.typing, self.screen = False, self.PERMISSION
        mark = self.task["review_wake_held"]["mark"]
        news.held_pass({})
        self.assertEqual(self.sent, [], "a permission dialog: the held one waits too")
        self.assertEqual(held_marks.state([mark]), {mark: "held"})
        self.screen = ""
        news.held_pass({})
        self.assertEqual(len(self.sent), 1)
        self.tick()
        self.assertEqual(self.task.get("review_woke"), row["id"])

    def test_a_wake_kept_when_its_worker_exited_waits_out_a_stop(self):
        """Targeted fix 2: kept when its agent exited between two reads (not_typed), it keeps what it is about
        (for_task) and its mark, so the person's Stop holds it too once an agent is back in that terminal."""
        row = self.started()
        self.answer(row, "Verdict: nothing to fix")
        reads = {"n": 0}
        real = self.hc.get

        def get(*args):
            k = real(*args)
            if args[:2] == ("get", "t1"):
                reads["n"] += 1
                if reads["n"] >= 3:   # task_wake's, send_or_hold's, then news_send's: a shell now
                    return dict(k, foreground={"name": "bash"})
            return k
        with mock.patch.object(news, "hc_json", get), mock.patch.object(reviewers, "hc_json", get):
            self.tick()
        with news.held_messages() as h:
            [item] = h["t1"]
        self.assertEqual(item.get("for_task"), "f#1")
        self.task["state"] = "ready"
        self.stop()
        news.held_pass({})   # its agent is back in front there
        self.assertEqual(self.sent, [], "stopped: the kept wake waits")
        self.reply()
        news.held_pass({})
        self.assertEqual(len(self.sent), 1)
        self.tick()
        self.assertEqual(self.task.get("review_woke"), row["id"])

    def test_a_vanished_terminal_keeps_the_wake_and_its_record(self):
        """Targeted fix 3: its terminal gone while the wake is held: the wake stays, kept for its task's next agent, and
        the task's record of it stays visible; never a second copy."""
        row, mark = self.held_wake()
        self.hc.terms.pop("t1")
        self.worker["state"] = "exited"
        news.held_pass({})
        self.assertEqual(held_marks.state([mark]), {mark: "held"})
        with news.held_messages() as h:
            [item] = h["t1"]
        self.assertEqual((item.get("task"), item.get("mark")), ("f#1", mark))
        self.tick()
        self.tick()
        self.assertEqual(self.task.get("review_wake_held", {}).get("mark"), mark, "its record stays visible")
        with news.held_messages() as h:
            self.assertEqual(len(h["t1"]), 1, "never a second copy")
        self.assertIn("is done", news.take_kept("f#1") or "")   # its next agent starts with it
        self.assertEqual(self.sent, [])

    def test_an_unconfirmed_start_never_wakes_or_starts_again(self):
        """Item 1 with the tick: a start hc never confirmed is the person's: no wake for it, nothing started."""
        import subprocess
        self.commit("fixed")
        real = self.hc.run

        def slow(argv, **kw):
            got = real(argv, **kw)
            if argv[:3] == ["hc", "run", "--bg"]:
                raise subprocess.TimeoutExpired(argv, 30)
            return got
        with mock.patch.object(review_records, "run", slow):
            self.reviewed()
        for _ in range(3):
            self.tick()
        self.assertEqual(self.sent, [])
        self.assertEqual(len([c for c in self.hc.calls if c[:3] == ["hc", "run", "--bg"]]), 1)

    def test_the_seams_it_reads(self):
        for name in ("running_all", "at_rest", "answer_of", "LOST_MS"):
            self.assertTrue(hasattr(review_records, name), f"review_records.{name}")
        for name in ("send_or_hold", "hold", "held_pass", "SAID", "NO_AGENT"):
            self.assertTrue(hasattr(news, name), f"news.{name}")
        self.assertTrue(hasattr(held_marks, "state"))


if __name__ == "__main__":
    unittest.main()
