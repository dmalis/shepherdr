"""Receipts (task "Delivered once the agent acts", VISION promise 2): what shepherdr-task typed into an agent turns
Delivered once that agent's own log shows it took it and acted after it, page or not (shepherdr_task/receipts.py).
Live, every task's brief ("Shepherdr to <task>") and every answer typed into a worker said "not yet confirmed" for
good. Played on the in-memory store with hand-written logs; the expected marks are written by hand here."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import outbox, receipts, settlement, task_conversation  # noqa: E402
from memory_ports import MemoryConversations  # noqa: E402

T = {"id": 1, "title": "Move the cart to the new prices table", "space": "sp1", "started": 1_796_000_000_000}
BRIEF = "You work on one task.\n\nYour task, \"Move the cart to the new prices table\":\nMove it."
WORKER = "worker:SHOP-1"


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def words(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def call():
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]}}


class Took(unittest.TestCase):
    """The rule alone: a message with its words, and anything the agent did after it."""

    def test_its_words_then_a_call_is_taken(self):
        self.assertTrue(receipts.took([user("Go"), user("Ship  the\nfix please"), call()], "Ship the fix"))

    def test_its_words_with_nothing_after_is_not(self):
        """Claude Code logs a message it then hands back to its box: no act after it, no receipt."""
        self.assertFalse(receipts.took([words("Earlier"), user("Ship the fix")], "Ship the fix"))

    def test_an_act_only_before_it_is_not(self):
        self.assertFalse(receipts.took([call(), user("Ship the fix")], "Ship the fix"))

    def test_other_words_are_not(self):
        self.assertFalse(receipts.took([user('<shepherdr-answer wait="aaaa">x</shepherdr-answer>'), call()], 'wait="bbbb"'))

    def test_one_taken_in_mid_turn_counts(self):
        """Claude Code's queued_command: a message typed while the agent worked, taken into that turn."""
        mid_turn = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "Ship the fix", "commandMode": "prompt"}}
        self.assertTrue(receipts.took([call(), mid_turn, call()], "Ship the fix"))

    def test_codex_counts_by_its_own_lines(self):
        said = {"type": "event_msg", "payload": {"type": "user_message", "message": "Ship the fix"}}
        ran = {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}}
        self.assertTrue(receipts.took([said, ran], "Ship the fix"))
        self.assertFalse(receipts.took([said, {"type": "event_msg", "payload": {"type": "token_count"}}], "Ship the fix"))

    def test_a_tool_result_holding_the_words_is_no_message(self):
        result = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "Ship the fix"}]}}
        self.assertFalse(receipts.took([result, call()], "Ship the fix"))


class Brief(unittest.TestCase):
    """A task's brief: typed when its agent launched with it, Delivered once its log shows it started on it."""

    def setUp(self):
        self.store = MemoryConversations()
        for p in (mock.patch.object(settlement, "on", return_value=True), mock.patch.object(outbox, "on", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.log = os.path.join(self.dir.name, "t9.jsonl")
        task_conversation.record("SHOP-1", T, "sp1", BRIEF, storage=self.store)
        task_conversation.typed("SHOP-1", "t9", "sp1", BRIEF, storage=self.store)

    def write(self, *rows):
        with open(self.log, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))

    def mark(self):
        return outbox.state("task:SHOP-1", self.store)["marks"][WORKER]

    def look(self, log_for=None):
        report = {}
        receipts.receipt_pass(report, storage=self.store, log_for=log_for or {"t9": self.log}.get)
        return report

    def test_typed_keeps_the_terminal_and_the_words_its_log_shows_it_by(self):
        ev = self.mark()["evidence"]
        self.assertEqual((self.mark()["state"], ev["to"]), ("typed", "t9"))
        self.assertEqual(ev["logged_as"], "You work on one task. Your task, \"Move the cart to the new prices table\": Move it.")

    def test_its_worker_starting_on_it_is_delivered(self):
        self.write(user(BRIEF), call(), words("Reading the code"))
        self.assertEqual(self.look(), {"delivered": ["task:SHOP-1"]})
        m = self.mark()
        self.assertEqual((m["state"], m["evidence"]["by"]), ("taken", "in-log"))

    def test_launched_but_not_yet_started_stays_not_yet_confirmed(self):
        self.write(user(BRIEF))
        self.assertEqual(self.look(), {})
        self.assertEqual(self.mark()["state"], "typed")
        # its log grew: read again, and now it started
        self.write(user(BRIEF), call())
        self.look()
        self.assertEqual(self.mark()["state"], "taken")

    def test_a_terminal_that_is_gone_or_has_no_log_confirms_nothing(self):
        self.write(user(BRIEF), call())
        self.look(log_for=lambda a: None)
        self.assertEqual(self.mark()["state"], "typed")

    def test_another_terminals_log_is_never_read_for_it(self):
        self.write(user(BRIEF), call())
        self.look(log_for={"t8": self.log}.get)
        self.assertEqual(self.mark()["state"], "typed")

    def test_a_mark_typed_more_than_a_day_ago_is_left(self):
        self.write(user(BRIEF), call())
        with mock.patch.object(receipts, "now", return_value=outbox.now() + receipts.KEEP_MS + 60_000):
            self.look()
        self.assertEqual(self.mark()["state"], "typed")

    def test_the_store_switched_off_reads_nothing(self):
        self.write(user(BRIEF), call())
        with mock.patch.object(outbox, "on", return_value=False):
            self.look()
        self.assertEqual(self.mark()["state"], "typed")


if __name__ == "__main__":
    unittest.main()
