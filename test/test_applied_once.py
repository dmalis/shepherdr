"""--re and --op new on add and start (layer 9d, docs/specs/layers/9-safe-delivery-and-settlement.md, "Part 9d";
communication.md G3 and slice 5's edge case 7): what a message made happen is applied once per operation. The real add
and start on a real task list in a throwaway store and git repo (test_task_start_intent's setUp, reused as class
attributes), the operations in a scratch conversation store; only the agent's launch is stood in for."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import applied_once, outbox, start_gate, store  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
import test_task_start_intent as intent  # noqa: E402  (a module: its own tests are not run here)

CHAT = "chat:sp1:1"


class AppliedOnce(unittest.TestCase):
    run_cmd = intent.StartIntent.run_cmd
    add = intent.StartIntent.add
    task = intent.StartIntent.task

    def setUp(self):
        intent.StartIntent.setUp(self)
        for p in (mock.patch.object(outbox, "STORE", os.path.join(self.tmp, "conv")),
                  mock.patch.object(applied_once, "caller_address", lambda: "assistant:sp1")):
            p.start()
            self.addCleanup(p.stop)
        self.switch(True)

    def switch(self, on, **more):
        with open(os.path.join(self.tmp, "settings.json"), "w") as f:
            json.dump({"everywhere": {"plugins_on": ["start-intent", *(["safe-delivery"] if on else [])]}, **more}, f)

    def titles(self):
        with store.Store(store.locate(self.folder), write=False) as s:
            return [t["title"] for t in s.data["tasks"]]

    def test_two_adds_with_two_titles_and_one_re_make_two_and_again_none_more(self):
        wrapped = applied_once.wrap("add", lambda a: a.title, start_gate.cmd_add)
        go = lambda title, **kw: self.run_cmd(wrapped, title=title, here=True, re=CHAT, op=kw.get("op"))  # noqa: E731
        a, b = go("Fix login"), go("Fix cart")
        self.assertEqual(self.titles(), ["Fix login", "Fix cart"])
        # both again, in either order: none more, each its first result
        again = [go("Fix cart"), go("fix  LOGIN")]
        self.assertEqual(self.titles(), ["Fix login", "Fix cart"])
        self.assertEqual([x["again"] for x in again], [True, True])
        self.assertEqual([x["key"] for x in again], [b["ref"], a["ref"]])

    def test_one_title_twice_makes_two_only_with_op_new(self):
        wrapped = applied_once.wrap("add", lambda a: a.title, start_gate.cmd_add)
        go = lambda **kw: self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, **kw)  # noqa: E731
        go(op=None)
        go(op=None)
        self.assertEqual(self.titles(), ["Fix login"])
        go(op="new")
        self.assertEqual(self.titles(), ["Fix login", "Fix login"])

    def test_a_reworded_add_after_a_resend_is_refused_with_what_it_made(self):
        wrapped = applied_once.wrap("add", lambda a: a.title, start_gate.cmd_add)
        outbox.deliver(CHAT, "chat", ["assistant:sp1"], "Make a task to fix login.", sender="developer",
                       made="2026-12-03T09:00:00Z")
        outbox.typed(CHAT, "assistant:sp1")
        first = self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, op=None)
        outbox.typed(CHAT, "assistant:sp1")   # sent again: its second pass
        with self.assertRaises(Fail) as e:
            self.run_cmd(wrapped, title="Repair login", here=True, re=CHAT, op=None)
        self.assertIn("Fix login", str(e.exception))
        self.assertIn(first["ref"], str(e.exception))
        self.assertEqual(self.titles(), ["Fix login"])

    def test_start_twice_with_one_re_starts_it_once(self):
        self.add("Fix login")
        wrapped = applied_once.wrap("start", lambda a: a.id, start_gate.cmd_start)
        self.run_cmd(wrapped, id="1", re=CHAT, op=None)
        again = self.run_cmd(wrapped, id="1", re=CHAT, op=None)
        self.assertTrue(again["again"])
        self.assertEqual(len(self.started), 1)

    def test_a_refused_command_records_nothing_and_runs_again(self):
        wrapped = applied_once.wrap("start", lambda a: a.id, start_gate.cmd_start)
        self.add("Fix login")
        self.run_cmd(start_gate.cmd_edit, id="1", at="", prompt=None, title=None, here=False, worktree=False)
        with mock.patch.object(start_gate, "start_in", side_effect=Fail("not now")), self.assertRaises(Fail):
            self.run_cmd(wrapped, id="1", re=CHAT, op=None)
        self.assertEqual(outbox.operations_of(CHAT), [])
        self.run_cmd(wrapped, id="1", re=CHAT, op=None)
        self.assertEqual(len(self.started), 1)

    def test_a_failed_add_start_keeps_its_task_once(self):
        """add --start whose start fails: the task is saved and its record with it, so the same add again makes none."""
        wrapped = applied_once.wrap("add", lambda a: a.title, start_gate.cmd_add)
        with mock.patch.object(start_gate, "start_in", side_effect=Fail("not now")), self.assertRaises(Fail):
            self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, op=None, start=True)
        again = self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, op=None)
        self.assertTrue(again["again"])
        self.assertEqual(self.titles(), ["Fix login"])

    def test_a_record_not_saved_after_the_start_is_one_json_answer_with_the_task(self):
        """#1169 (docs/specs/cli-output.md): start --json --re whose record can't be saved once the task started prints
        one JSON object, never the task and then an error: its error, and the task as it was saved."""
        import contextlib
        import io
        from shepherdr_task import cli, durable
        self.add("Fix login")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(outbox, "applied", side_effect=durable.NotSaved("disk full")), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "start", "1", "--re", CHAT, "--json", "--folder", self.folder]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main()
        self.assertEqual(code, 1, err.getvalue())
        said = json.JSONDecoder(strict=True).decode(out.getvalue())
        self.assertIn("its record for --re couldn't be saved", said["error"])
        self.assertEqual((said["title"], said["state"]), ("Fix login", "running"), "the task as it was saved")
        self.assertEqual(len(self.started), 1)

    def test_switched_off_re_records_nothing(self):
        self.switch(False)
        wrapped = applied_once.wrap("add", lambda a: a.title, start_gate.cmd_add)
        self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, op=None)
        self.run_cmd(wrapped, title="Fix login", here=True, re=CHAT, op=None)
        self.assertEqual(self.titles(), ["Fix login", "Fix login"], "off: today's add")
        self.assertEqual(outbox.operations_of(CHAT), [])

    def test_the_cli_takes_re_and_op_on_add_and_start(self):
        import contextlib
        import io
        from shepherdr_task import cli
        for verb in ("add", "start"):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["shepherdr-task", verb, "--help"]), contextlib.redirect_stdout(out), \
                    self.assertRaises(SystemExit):
                cli.main()
            self.assertIn("--re RE", out.getvalue())
            self.assertIn("--op {new}", out.getvalue())


if __name__ == "__main__":
    unittest.main()
