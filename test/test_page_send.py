"""The developer's own chat messages in Delivery's record (layer 12c; docs/specs/layers/12-the-page.md, "12c"): what
page_send.record and page_send.move leave in the conversation store, the marks the page draws from. Played on the
in-memory store and through the command the service runs; the expected values are written by hand here."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import outbox, page_send  # noqa: E402
from memory_ports import MemoryConversations  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "test"))
import test_answer_first  # noqa: E402  (its class reused below, never imported by name: it would run here too)

TO = "assistant:sp1"


class Record(unittest.TestCase):
    def setUp(self):
        self.store = MemoryConversations()

    def mark(self, cid="c1", to=TO):
        return outbox.state(f"chat:{cid}", self.store)["marks"][to]

    def test_recorded_before_its_first_try_as_the_developers_chat(self):
        rec = page_send.record("c1", TO, "Fix the login page", storage=self.store)
        self.assertEqual((rec["envelope"]["kind"], rec["envelope"]["to"], rec["envelope"]["body"]),
                         ("chat", [TO], "Fix the login page"))
        self.assertEqual(self.mark()["state"], "pending", "Sending: recorded, not tried yet")

    def test_to_a_worker_too(self):
        page_send.record("c2", "worker:SHOP-1", "Use the old API", storage=self.store)
        self.assertEqual(self.mark("c2", "worker:SHOP-1")["state"], "pending")

    def test_the_same_id_again_is_the_same_message_and_other_words_are_refused(self):
        page_send.record("c1", TO, "Fix the login page", storage=self.store)
        page_send.move("c1", TO, "typed", storage=self.store)
        page_send.record("c1", TO, "Fix the login page", storage=self.store)
        self.assertEqual(self.mark()["state"], "typed", "a reload or a second tab asking again changes nothing")
        with self.assertRaises(outbox.Refused):
            page_send.record("c1", TO, "Other words", storage=self.store)

    def test_a_long_message_is_kept_whole(self):
        words = "a long paste " * 2000
        rec = page_send.record("c3", TO, words, storage=self.store)
        self.assertEqual(rec["envelope"]["body"], words)


class Moves(unittest.TestCase):
    def setUp(self):
        self.store = MemoryConversations()
        page_send.record("c1", TO, "Fix the login page", storage=self.store)

    def mark(self):
        return outbox.state("chat:c1", self.store)["marks"][TO]

    def test_held_with_its_cause_then_typed_then_taken_on_the_logs_receipt(self):
        page_send.move("c1", TO, "held", cause="working", storage=self.store)
        self.assertEqual((self.mark()["state"], self.mark()["cause"]), ("held", "working"))
        page_send.move("c1", TO, "typed", storage=self.store)
        self.assertEqual(self.mark()["state"], "typed", "a try is not a delivery")
        page_send.move("c1", TO, "taken", storage=self.store)
        self.assertEqual(self.mark()["state"], "taken")

    def test_taken_from_herdr_cores_started_answer_too(self):
        page_send.move("c1", TO, "typed", started=True, storage=self.store)
        page_send.move("c1", TO, "taken", storage=self.store)
        self.assertEqual(self.mark()["state"], "taken")

    def test_failed_then_send_again_is_pending_again(self):
        page_send.move("c1", TO, "failed", why="That agent isn't running.", storage=self.store)
        self.assertEqual(self.mark()["state"], "failed")
        page_send.record("c1", TO, "Fix the login page", storage=self.store)
        self.assertEqual(self.mark()["state"], "pending", "Send again tries the same message afresh")

    def test_unknown_when_the_service_stopped_while_typing_it_and_taken_still_on_the_logs_receipt(self):
        # 12d (#921): it may have gone in; nobody knows, so neither delivered nor not delivered
        page_send.move("c1", TO, "held", cause="working", storage=self.store)
        page_send.move("c1", TO, "unknown", why="It may have gone in.", storage=self.store)
        self.assertEqual(outbox.seen_of(self.mark()["state"]), "not-yet-confirmed")
        self.assertEqual(self.mark()["evidence"]["why"], "It may have gone in.")
        page_send.move("c1", TO, "taken", storage=self.store)
        self.assertEqual(self.mark()["state"], "taken", "its agent's log had it after all")

    def test_a_late_word_never_moves_a_mark_back(self):
        page_send.move("c1", TO, "typed", storage=self.store)
        page_send.move("c1", TO, "taken", storage=self.store)
        page_send.move("c1", TO, "held", cause="working", storage=self.store)
        page_send.move("c1", TO, "failed", why="late", storage=self.store)
        self.assertEqual(self.mark()["state"], "taken")


class LeftOut(unittest.TestCase):
    """12d: the page's read says how many it left out in each space, so a chat counts only its own (#634)."""

    def test_counted_by_the_space_each_belongs_to(self):
        store = MemoryConversations()
        for i in range(3):
            page_send.record(f"s{i}", "assistant:shop", f"shop {i}", storage=store)
            page_send.move(f"s{i}", None, "taken", storage=store)
        page_send.record("g0", "assistant:garden", "garden 0", storage=store)
        page_send.move("g0", None, "taken", storage=store)
        got = outbox.page_read(0, limit=1, storage=store)
        self.assertEqual(got["left_out"], 3)
        kept = got["conversations"][0]["space"]
        self.assertEqual(sum(got["left_out_by_space"].values()), 3)
        self.assertEqual(got["left_out_by_space"].get(kept, 0), 3 - 1 if kept == "shop" else 0)

    def test_none_left_out_says_nothing_more(self):
        store = MemoryConversations()
        page_send.record("s0", "assistant:shop", "shop", storage=store)
        self.assertNotIn("left_out_by_space", outbox.page_read(0, storage=store))


class Command(unittest.TestCase):
    """`shepherdr-task chat-mark`, as the service runs it, on a real store file."""

    def run_cmd(self, *args, stdin=""):
        env = {**os.environ, "SHEPHERDR_TASK_STORE": self.dir}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), "chat-mark",
                            *args], input=stdin, text=True, capture_output=True, env=env)
        return r.returncode, json.loads(r.stdout or "{}")

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_record_then_moves_print_the_marks(self):
        code, out = self.run_cmd("record", "c9", "--to", TO, stdin="Ship it")
        self.assertEqual((code, out["marks"][TO]["state"]), (0, "pending"))
        code, out = self.run_cmd("held", "c9", "--to", TO, "--cause", "starting")
        self.assertEqual((code, out["marks"][TO]["state"], out["marks"][TO]["cause"]), (0, "held", "starting"))
        code, out = self.run_cmd("typed", "c9", "--started")
        self.assertEqual((code, out["marks"][TO]["state"]), (0, "typed"), "a move needs no recipient: its one")

    def test_unknown_as_the_service_says_it_after_a_restart(self):
        self.run_cmd("record", "c9", "--to", TO, stdin="Ship it")
        code, out = self.run_cmd("unknown", "c9", "--why", "It may have gone in.")
        self.assertEqual((code, out["marks"][TO]["state"]), (0, "unknown"))

    def test_a_move_of_a_message_never_recorded_changes_nothing(self):
        code, out = self.run_cmd("typed", "never")
        self.assertEqual((code, out["refused"]), (1, "wrong-target"))

    def test_an_agents_terminal_never_records_a_message_as_the_developers(self):
        """A chat yes is the developer's Accept (chat_yes.py): no agent may forge one through the service's command."""
        env = {**os.environ, "SHEPHERDR_TASK_STORE": self.dir, "HC_TERMINAL_ID": "t-agent"}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), "chat-mark",
                            "record", "c9", "--to", TO], input="yes, merge it", text=True, capture_output=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing recorded from an agent's terminal", r.stderr)
        self.assertIsNone(outbox.state("chat:c9", outbox.DbFile(self.dir)), "nothing in the store")

    def test_a_refusal_says_why_and_exits_1(self):
        self.run_cmd("record", "c9", "--to", TO, stdin="Ship it")
        code, out = self.run_cmd("record", "c9", "--to", TO, stdin="Other words")
        self.assertEqual((code, out["refused"]), (1, "same-id-other-print"))
        self.assertIn("Not sent", out["error"])



class AReplyThatWentIn(unittest.TestCase):
    """12e's final check: a task's reply that reached its agent before its task list couldn't be saved says it went, so
    the service marks it unknown, never Not delivered with Send again (that would send it twice). On
    test_answer_first's harness (a real task list on disk, a fake worker), its setUp reused, never subclassed."""
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, task, edit, open_review_wait = _a.run_cmd, _a.add, _a.task, _a.edit, _a.open_review_wait

    def setUp(self, _setup=_a.setUp):
        _setup(self)
    del _a

    def reply(self):
        """`reply`, its task list's save failing at its first step; -> the save's error"""
        import errno
        from unittest import mock
        from shepherdr_task import durable
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            path = s.path

        def step(name, p):
            if name == "temp-write" and p.startswith(path):
                raise OSError(errno.EIO, os.strerror(errno.EIO), p)
        with mock.patch.object(self.news, "person_send", self.w.plain), mock.patch.object(durable, "step", step):
            with self.assertRaises(durable.SaveError) as e:
                self.run_cmd(self.commands.cmd_reply, id=self.ref, text="Carry on with the tests")
        return e.exception

    def test_a_reply_that_reached_its_agent_before_the_save_failed_says_it_went(self):
        e = self.reply()
        self.assertEqual(len(self.w.got), 1)
        self.assertIn("Carry on with the tests", self.w.got[0])
        # what the command's JSON refusal carries beside its error (cli._refused)
        self.assertEqual(e.details().get("went"), True)


if __name__ == "__main__":
    unittest.main()
