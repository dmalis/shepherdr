"""The outbox (layer 7, docs/specs/layers/7-alerts-then-the-outbox.md, part 2): Delivery's first slice. deliver, state,
mark and changes, the same table over both adapters (the SQLite file on a scratch store, and test/memory_ports.py's
MemoryConversations); what only the file can show (a crash before the commit, two machines minting at once, a migration
cut half way, the down step, a backup); and the one real flow, a worker's typed ask, behind the `outbox` switch."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import multiprocessing
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import ask_outbox, ask_wait, outbox  # noqa: E402
from shepherdr_task.protocol_gen import HeldCause, Mark, Refusal  # noqa: E402
from memory_ports import MemoryConversations, MemoryLists  # noqa: E402

WORKER, ASSISTANT = "worker:SHOP-7", "assistant:shop"


def tasks(space="shop"):
    return MemoryLists([{"folder": "/w/shop", "prefix": "SHOP", "tasks": [{"id": 7, "title": "Fix login", "space": space}]}])


def ask(mid="question:SHOP-7:1", body="Keep the session library, or move?", **more):
    kw = dict(sender=WORKER, payload={"need": "decision", "title": "Which session library?"},
              made="2026-12-01T09:12:00Z", tasks=tasks())
    kw.update(more)
    return mid, "question", [ASSISTANT], body, kw


class Table:
    """The interface's behaviour, the same for each adapter: setUp makes `self.storage`, empty."""

    def deliver(self, mid="question:SHOP-7:1", body="Keep the session library, or move?", **more):
        mid, kind, to, body, kw = ask(mid, body, **more)
        return outbox.deliver(mid, kind, to, body, re="task:SHOP-7", storage=self.storage, **kw)

    def test_a_row_before_the_first_try(self):
        rec = self.deliver()
        got = outbox.state("question:SHOP-7:1", self.storage)
        self.assertEqual(got, rec)
        self.assertEqual(got["envelope"]["from"], WORKER)
        self.assertEqual(got["envelope"]["act"], "ask")
        self.assertEqual(got["envelope"]["body"], "Keep the session library, or move?")
        self.assertEqual({to: m["state"] for to, m in got["marks"].items()}, {ASSISTANT: "pending"})
        self.assertTrue(got["marks"][ASSISTANT]["since"])

    def test_the_sender_is_the_callers_never_the_messages(self):
        mid, kind, to, body, kw = ask()
        rec = outbox.deliver(mid, kind, to, body, storage=self.storage, payload=dict(kw["payload"], **{}),
                             sender=WORKER, made=kw["made"], tasks=kw["tasks"])
        self.assertEqual(rec["envelope"]["from"], WORKER)
        with self.assertRaises(TypeError):
            outbox.deliver(mid, kind, to, body, storage=self.storage)   # no caller: no message

    def test_the_same_id_is_the_same_message(self):
        a = self.deliver()
        b = self.deliver()
        self.assertEqual(a, b)
        rows = outbox.changes(0, self.storage)["rows"]
        self.assertEqual(len(rows), 1, "the second deliver wrote nothing")

    def test_the_same_id_reworded_is_refused(self):
        self.deliver()
        with self.assertRaises(outbox.Refused) as e:
            self.deliver(body="Keep it?")
        self.assertEqual(e.exception.reason, Refusal.SAME_ID_OTHER_PRINT)
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["envelope"]["body"],
                         "Keep the session library, or move?", "the pending row is never overwritten")

    def test_a_message_the_contract_refuses_writes_nothing(self):
        cases = [
            (dict(kind="questionn"), Refusal.UNKNOWN_KIND),
            (dict(payload={"need": "decision"}), Refusal.INVALID),                      # title missing
            (dict(to=["developer"]), Refusal.WRONG_RECIPIENT),                          # staff never asks the developer
            (dict(sender="developer"), Refusal.WRONG_SENDER),                           # the developer asks no question
        ]
        for change, reason in cases:
            mid, kind, to, body, kw = ask()
            kind = change.pop("kind", kind)
            to = change.pop("to", to)
            kw.update(change)
            with self.subTest(reason=reason), self.assertRaises(outbox.Refused) as e:
                outbox.deliver(mid, kind, to, body, storage=self.storage, **kw)
            self.assertEqual(e.exception.reason, reason)
        self.assertIsNone(outbox.state("question:SHOP-7:1", self.storage))
        self.assertEqual(outbox.changes(0, self.storage)["rows"], [])

    def test_minted_ids_name_their_machine(self):
        with mock.patch.object(outbox, "machine", lambda: "mac-mini"):
            a = self.deliver(mid=None)
            b = self.deliver(mid=None, body="Another")
        self.assertNotEqual(a["id"], b["id"])
        for r in (a, b):
            self.assertTrue(r["id"].startswith("mac-mini."), r["id"])
            self.assertRegex(r["id"], outbox.MINTED)
        again = self.deliver(mid=a["id"])   # a retry passes the minted id back: the same message
        self.assertEqual(again, a)

    def test_a_task_address_gets_its_space(self):
        rec = self.deliver(tasks=tasks(space="vm-demo/shop"))
        self.assertEqual(rec["envelope"]["space"], "vm-demo/shop")
        # a project's address is its own space
        note = outbox.deliver("note:shop:1", "note", [WORKER], "The staging database is back.", sender=ASSISTANT,
                              made="2026-12-01T09:14:00Z", storage=self.storage, tasks=tasks(space="vm-demo/shop"))
        self.assertEqual(note["envelope"]["space"], "vm-demo/shop")
        q = outbox.deliver("question:SHOP-7:2", "question", [ASSISTANT], "x", sender=WORKER, made="2026-12-01T09:14:00Z",
                           payload={"need": "decision", "title": "x"}, storage=self.storage, tasks=MemoryLists())
        self.assertEqual(q["envelope"]["space"], "shop", "no task found: the recipient's own project")

    def test_a_retry_after_its_task_moved_is_the_same_message(self):
        a = self.deliver(tasks=tasks(space="shop"))
        b = self.deliver(tasks=tasks(space="elsewhere"))
        self.assertEqual(a, b)

    def test_marks_move_forward_only(self):
        self.deliver()
        mid = "question:SHOP-7:1"
        got = outbox.mark(mid, ASSISTANT, Mark.HELD, cause=HeldCause.NO_AGENT, storage=self.storage)
        self.assertEqual((got["marks"][ASSISTANT]["state"], got["marks"][ASSISTANT]["cause"]), ("held", "no-agent"))
        held_since = got["marks"][ASSISTANT]["since"]
        again = outbox.mark(mid, ASSISTANT, Mark.HELD, cause=HeldCause.NO_AGENT, storage=self.storage)
        self.assertEqual(again["marks"][ASSISTANT]["since"], held_since, "held again keeps since when")
        got = outbox.typed(mid, ASSISTANT, to="t3", storage=self.storage)
        self.assertEqual(got["marks"][ASSISTANT]["state"], "typed")
        self.assertEqual(got["marks"][ASSISTANT]["evidence"]["to"], "t3")
        self.assertNotIn("cause", got["marks"][ASSISTANT])
        for back in (Mark.PENDING, Mark.HELD):
            with self.subTest(back=back), self.assertRaises(outbox.Refused):
                outbox.mark(mid, ASSISTANT, back, cause=HeldCause.WORKING, storage=self.storage)
        outbox.confirm(mid, ASSISTANT, {"log": None, "rested": False, "cited": True}, storage=self.storage)
        with self.assertRaises(outbox.Refused):
            outbox.mark(mid, ASSISTANT, Mark.FAILED, storage=self.storage)
        self.assertEqual(outbox.state(mid, self.storage)["marks"][ASSISTANT]["state"], "taken")
        with self.assertRaises(outbox.Refused):
            outbox.typed(mid, "assistant:other", storage=self.storage)   # not a recipient
        with self.assertRaises(outbox.Refused):
            outbox.typed("question:none", ASSISTANT, storage=self.storage)

    # ---- layer 9d: the marks through judge -----------------------------------------------------------------------
    def test_typed_and_taken_are_never_set_by_hand(self):
        """A try is recorded by typed(), and taken only by confirm() on evidence.judge's verdict (9a's follow-up)."""
        self.deliver()
        for state in (Mark.TYPED, Mark.TAKEN):
            with self.subTest(state=state), self.assertRaises(outbox.Refused) as e:
                outbox.mark("question:SHOP-7:1", ASSISTANT, state, storage=self.storage)
            self.assertEqual(e.exception.reason, Refusal.INVALID)
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["marks"][ASSISTANT]["state"], "pending")

    def test_each_try_keeps_its_place(self):
        self.deliver()
        log = {"session": "s1", "file": "f1", "size": 100}
        outbox.typed("question:SHOP-7:1", ASSISTANT, log=log, storage=self.storage)
        got = outbox.typed("question:SHOP-7:1", ASSISTANT, log=dict(log, size=180), started=True, storage=self.storage)
        tries = got["marks"][ASSISTANT]["evidence"]["tries"]
        self.assertEqual([(t["log"]["size"], t["started"]) for t in tries], [(100, False), (180, True)])

    def test_a_later_turn_is_no_evidence(self):
        """The mark stays Not yet confirmed, with judge's cause, on a turn alone: nothing turns it green on a guess."""
        self.deliver()
        outbox.typed("question:SHOP-7:1", ASSISTANT, log={"session": "s1", "file": "f1", "size": 100}, storage=self.storage)
        now = {"log": {"session": "s1", "file": "f1", "size": 400, "from": 0, "whole": False, "holds": False},
               "rested": True, "cited": False}
        rec, verdict = outbox.confirm("question:SHOP-7:1", ASSISTANT, now, storage=self.storage)
        self.assertEqual((verdict["taken"], verdict["retype"], verdict["why"]), (False, False, "part-read"))
        m = rec["marks"][ASSISTANT]
        self.assertEqual((m["state"], m["evidence"]["why"]), ("typed", "part-read"))
        self.assertEqual(outbox.seen_of(m["state"]), "not-yet-confirmed")

    def test_evidence_turns_it_taken_once(self):
        for by, now, tries in (
                ("turn-started", {"log": None, "rested": False, "cited": False}, [True]),
                ("in-log", {"log": {"session": "s1", "file": "f1", "size": 300, "from": 0, "whole": True, "holds": True},
                            "rested": False, "cited": False}, [False]),
                ("cited", {"log": None, "rested": False, "cited": True}, [False])):
            with self.subTest(by=by):
                mid = f"question:SHOP-7:{by}"
                self.deliver(mid=mid)
                for started in tries:
                    outbox.typed(mid, ASSISTANT, log={"session": "s1", "file": "f1", "size": 10}, started=started,
                                 storage=self.storage)
                rec, verdict = outbox.confirm(mid, ASSISTANT, now, storage=self.storage)
                self.assertEqual((verdict["taken"], verdict["by"]), (True, by))
                m = rec["marks"][ASSISTANT]
                self.assertEqual((m["state"], m["evidence"]["by"]), ("taken", by))
                # asked again: the same, and nothing more is written
                n = len(outbox.changes(0, self.storage)["rows"])
                rec2, v2 = outbox.confirm(mid, ASSISTANT, {"log": None, "rested": False, "cited": False}, storage=self.storage)
                self.assertEqual((v2["taken"], rec2["marks"][ASSISTANT]["state"]), (True, "taken"))
                self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), n)

    def test_a_retype_only_when_the_log_covers_every_try(self):
        self.deliver()
        outbox.typed("question:SHOP-7:1", ASSISTANT, log={"session": "s1", "file": "f1", "size": 100}, storage=self.storage)
        whole = {"session": "s1", "file": "f1", "size": 300, "from": 100, "whole": True, "holds": False}
        _, v = outbox.confirm("question:SHOP-7:1", ASSISTANT, {"log": whole, "rested": True, "cited": False}, storage=self.storage)
        self.assertEqual((v["taken"], v["retype"]), (False, True))
        _, v = outbox.confirm("question:SHOP-7:1", ASSISTANT, {"log": dict(whole, session="s2"), "rested": True,
                                                               "cited": False}, storage=self.storage)
        self.assertEqual((v["retype"], v["why"]), (False, "log-replaced"))

    def test_a_bare_chat_is_never_typed_again_on_its_own(self):
        """Edge case 1 through the store: the developer's chat carries no id, so a whole log without it proves nothing."""
        rec = outbox.deliver("chat:shop:1", "chat", [ASSISTANT], "Rename the flag.", sender="developer",
                             made="2026-12-01T09:12:00Z", storage=self.storage, tasks=tasks())
        outbox.typed(rec["id"], ASSISTANT, log={"session": "s1", "file": "f1", "size": 100}, storage=self.storage)
        whole = {"session": "s1", "file": "f1", "size": 300, "from": 0, "whole": True, "holds": False}
        _, v = outbox.confirm(rec["id"], ASSISTANT, {"log": whole, "rested": True, "cited": False}, storage=self.storage)
        self.assertEqual((v["retype"], v["why"]), (False, "bare-text"))

    # ---- layer 9d: --re and --op new (communication.md G3, edge case 7) ---------------------------------------------
    def op(self, command, target, re="chat:shop:1", caller=ASSISTANT, new=False):
        return outbox.operation(re, command, target, caller=caller, new=new, storage=self.storage)

    def test_two_adds_with_two_titles_make_two_and_again_none_more(self):
        a = self.op("add", "Fix login")
        outbox.applied(a["op"], {"key": "SHOP-7"}, storage=self.storage)
        b = self.op("add", "Fix cart")
        outbox.applied(b["op"], {"key": "SHOP-8"}, storage=self.storage)
        self.assertEqual((a["op"], b["op"]), ("chat:shop:1:add:1", "chat:shop:1:add:2"))
        self.assertFalse(a["again"] or b["again"])
        # both run again, in either order: none more, and each returns its first result
        for title, key in (("Fix cart", "SHOP-8"), (" fix   LOGIN ", "SHOP-7")):
            got = self.op("add", title)
            self.assertEqual((got["again"], got["result"]), (True, {"key": key}))
        self.assertEqual(len(outbox.operations_of("chat:shop:1", storage=self.storage)), 2)

    def test_a_reworded_add_after_a_resend_is_refused_with_the_list(self):
        a = self.op("add", "Fix login")
        outbox.applied(a["op"], {"key": "SHOP-7"}, storage=self.storage)
        # the developer's chat, typed to its Assistant twice: the second try is a second pass
        outbox.deliver("chat:shop:1", "chat", [ASSISTANT], "Make a task to fix login.", sender="developer",
                       made="2026-12-01T09:12:00Z", storage=self.storage, tasks=tasks())
        outbox.typed("chat:shop:1", ASSISTANT, storage=self.storage)
        self.assertTrue(self.op("add", "Fix login")["again"], "its first pass's own target: the same operation")
        outbox.typed("chat:shop:1", ASSISTANT, storage=self.storage)
        with self.assertRaises(outbox.Refused) as e:
            self.op("add", "Repair the login")
        self.assertIn("Fix login", str(e.exception))
        self.assertIn("SHOP-7", str(e.exception))
        self.assertIn("--op new", str(e.exception))
        made = self.op("add", "Repair the login", new=True)
        self.assertEqual((made["op"], made["again"]), ("chat:shop:1:add:2", False))

    def test_one_title_twice_in_one_pass_makes_two_only_with_op_new(self):
        a = self.op("add", "Fix login")
        outbox.applied(a["op"], {"key": "SHOP-7"}, storage=self.storage)
        self.assertTrue(self.op("add", "Fix login")["again"], "the same target: the same operation")
        b = self.op("add", "Fix login", new=True)
        self.assertEqual((b["op"], b["again"]), ("chat:shop:1:add:2", False))

    def test_start_twice_with_one_re_starts_once(self):
        a = self.op("start", "SHOP-7")
        outbox.applied(a["op"], {"started": "SHOP-7"}, storage=self.storage)
        self.assertEqual(self.op("start", "SHOP-7")["result"], {"started": "SHOP-7"})

    def test_an_operation_whose_result_was_never_recorded_is_refused_not_redone(self):
        """A crash between the command's effect and its result: the same operation again may have been applied, so it
        is never applied a second time silently."""
        self.op("add", "Fix login")
        with self.assertRaises(outbox.Refused) as e:
            self.op("add", "Fix login")
        self.assertIn("may have", str(e.exception))
        self.assertEqual(self.op("add", "Fix login", new=True)["op"], "chat:shop:1:add:2")

    def test_what_the_message_did_is_the_messages_whoever_runs_it_again(self):
        """n counts the message's operations of that command: a second recipient adding the same task gets the first's
        result, never a second task."""
        a = self.op("add", "Fix login")
        outbox.applied(a["op"], {"key": "SHOP-7"}, storage=self.storage)
        b = self.op("add", "Fix login", caller="assistant:other")
        self.assertEqual((b["op"], b["again"], b["result"]), (a["op"], True, {"key": "SHOP-7"}))

    def test_a_held_mark_needs_its_cause(self):
        self.deliver()
        with self.assertRaises(outbox.Refused):
            outbox.mark("question:SHOP-7:1", ASSISTANT, Mark.HELD, storage=self.storage)

    def test_the_change_log_points_at_each_change(self):
        self.deliver()
        outbox.typed("question:SHOP-7:1", ASSISTANT, storage=self.storage)
        got = outbox.changes(0, self.storage)
        self.assertEqual([(r["kind"], r["subject"], r["revision"]) for r in got["rows"]],
                         [("message", "question:SHOP-7:1", 1), ("mark", "question:SHOP-7:1", 2)])
        self.assertFalse(got["reset"])
        later = outbox.changes(got["rows"][0]["seq"], self.storage)
        self.assertEqual([r["kind"] for r in later["rows"]], ["mark"])
        self.assertEqual(outbox.changes(got["seq"], self.storage)["rows"], [])
        self.assertTrue(outbox.changes(got["seq"] + 50, self.storage)["reset"], "a cursor past the log: read again")

    def test_the_pages_read_names_its_cursor_and_says_when_nothing_moved(self):
        # layer 12b: the service reads the store for the page (shepherdr-task messages --json): every conversation as
        # messages_of shows it, each mark with its seen and cause, and the change log's cursor; read from that cursor
        # while nothing moved, it says so and sends nothing else
        self.assertEqual(outbox.page_read(0, storage=self.storage), {"seq": 0, "conversations": [], "left_out": 0})
        self.deliver()
        outbox.mark("question:SHOP-7:1", ASSISTANT, Mark.HELD, cause=HeldCause.WORKING, storage=self.storage)
        got = outbox.page_read(0, storage=self.storage)
        self.assertEqual(got["seq"], outbox.changes(0, self.storage)["seq"])
        [c] = got["conversations"]
        self.assertEqual((c["id"], c["space"], c["messages"][0]["from"]), ("question:SHOP-7:1", "shop", WORKER))
        self.assertEqual(c["messages"][0]["marks"][ASSISTANT],
                         {**c["messages"][0]["marks"][ASSISTANT], "state": "held", "seen": "not-yet-confirmed", "cause": "working"})
        self.assertEqual(outbox.page_read(got["seq"], storage=self.storage), {"seq": got["seq"], "same": True})
        outbox.mark("question:SHOP-7:1", ASSISTANT, Mark.WITHDRAWN, storage=self.storage)
        again = outbox.page_read(got["seq"], storage=self.storage)
        self.assertEqual(again["conversations"][0]["messages"][0]["marks"][ASSISTANT]["seen"], "withdrawn")
        self.assertGreater(again["seq"], got["seq"])

    def test_the_pages_read_keeps_what_still_waits_past_its_limit(self):
        # the review's blocker: newer conversations elsewhere must never push one still waiting off the page
        self.deliver("question:SHOP-7:1")
        outbox.mark("question:SHOP-7:1", ASSISTANT, Mark.HELD, cause=HeldCause.WORKING, storage=self.storage)
        for n in (2, 3, 4):
            self.deliver(f"question:SHOP-7:{n}", f"Newer question {n}?")
            outbox.mark(f"question:SHOP-7:{n}", ASSISTANT, Mark.WITHDRAWN, storage=self.storage)
        got = outbox.page_read(0, limit=2, storage=self.storage)
        self.assertEqual(sorted(c["id"] for c in got["conversations"]),
                         ["question:SHOP-7:1", "question:SHOP-7:3", "question:SHOP-7:4"])
        self.assertEqual(got["left_out"], 1, "only the settled one past the limit is left out, and counted")

    def test_the_log_is_bounded_and_messages_stay(self):
        with mock.patch.object(outbox, "LOG_KEEP_ROWS", 3):
            for i in range(5):
                self.deliver(mid=f"question:SHOP-7:{i}", body=f"Question {i}")
            got = outbox.changes(0, self.storage)
        self.assertEqual(len(got["rows"]), 3)
        self.assertTrue(got["reset"], "a cursor older than the oldest kept row: read again")
        for i in range(5):
            self.assertIsNotNone(outbox.state(f"question:SHOP-7:{i}", self.storage), "no message leaves by the log's bound")

    def test_a_commit_that_fails_keeps_nothing(self):
        self.deliver()
        self.fail_commits()
        with self.assertRaises(outbox.NotSaved):
            self.deliver(mid="question:SHOP-7:2", body="Lost?")
        with self.assertRaises(outbox.NotSaved):
            outbox.typed("question:SHOP-7:1", ASSISTANT, storage=self.storage)
        self.stop_failing()
        self.assertIsNone(outbox.state("question:SHOP-7:2", self.storage))
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["marks"][ASSISTANT]["state"], "pending")
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), 1)


class Memory(Table, unittest.TestCase):
    def setUp(self):
        self.storage = MemoryConversations()

    def fail_commits(self):
        self.storage.fail_commit = True

    def stop_failing(self):
        self.storage.fail_commit = False


def _mint(folder, machine, n, q):
    try:
        _mints(folder, machine, n, q)
    except Exception as e:   # said at once, never a parent waiting a minute for a child that died
        q.put([f"failed: {e!r}"])


def _mints(folder, machine, n, q):
    with mock.patch.object(outbox, "machine", lambda: machine):
        q.put([outbox.deliver(None, "question", [ASSISTANT], f"{machine} {i}", sender=WORKER, made="2026-12-01T09:12:00Z",
                              payload={"need": "decision", "title": "x"}, storage=outbox.DbFile(folder),
                              tasks=tasks())["id"] for i in range(n)])


class Files(Table, unittest.TestCase):
    """The real adapter on a scratch store."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.storage = outbox.DbFile(self.dir)

    def fail_commits(self):
        self._p = mock.patch.object(outbox.DbFile, "commit_fault", True, create=True)
        self._p.start()
        self.addCleanup(self._p.stop)

    def stop_failing(self):
        self._p.stop()

    def test_on_disk_when_deliver_returns(self):
        self.deliver()
        db = sqlite3.connect(os.path.join(self.dir, outbox.FILE))
        try:
            self.assertEqual(db.execute("select id from messages").fetchall(), [("question:SHOP-7:1",)])
            self.assertEqual(db.execute("pragma user_version").fetchone()[0], len(outbox.MIGRATIONS))
        finally:
            db.close()

    def test_a_read_makes_nothing_and_needs_nothing_writable(self):
        self.assertIsNone(outbox.state("question:SHOP-7:1", self.storage))
        self.assertEqual(os.listdir(self.dir), [], "a read of no store makes none")
        self.deliver()
        os.chmod(self.dir, stat.S_IRUSR | stat.S_IXUSR)
        os.chmod(os.path.join(self.dir, outbox.FILE), stat.S_IRUSR)
        self.addCleanup(os.chmod, self.dir, stat.S_IRWXU)
        self.addCleanup(os.chmod, os.path.join(self.dir, outbox.FILE), stat.S_IRUSR | stat.S_IWUSR)
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["id"], "question:SHOP-7:1")

    def test_a_crash_before_the_commit_leaves_nothing(self):
        """A process killed between the row's write and its commit: no half message, and the retry records it once."""
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:   # the child: writes inside the transaction, then dies before the commit
            os.close(r)
            with mock.patch.object(outbox, "_after_insert", lambda: (os.write(w, b"x"), os._exit(9))):
                try:
                    self.deliver()
                finally:
                    os._exit(1)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"x")
        os.close(r)
        _, code = os.waitpid(pid, 0)
        self.assertEqual(os.WEXITSTATUS(code), 9)
        self.assertIsNone(outbox.state("question:SHOP-7:1", self.storage))
        rec = self.deliver()
        self.assertEqual(rec["marks"][ASSISTANT]["state"], "pending")
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), 1)

    def test_two_machines_minting_at_once(self):
        """Two machines, each its own store, minting at the same moment: no id in common, each names its machine."""
        q = multiprocessing.get_context("fork").Queue()
        a, b = tempfile.mkdtemp(), tempfile.mkdtemp()
        ps = [multiprocessing.get_context("fork").Process(target=_mint, args=(d, m, 50, q))
              for d, m in ((a, "mac-mini"), (b, "dev-vm"))]
        for p in ps:
            p.start()
        got = [q.get(timeout=60), q.get(timeout=60)]
        for p in ps:
            p.join(60)
        ids = got[0] + got[1]
        self.assertEqual(len(set(ids)), 100)
        self.assertEqual({i.split(".")[0] for i in ids}, {"mac-mini", "dev-vm"})

    def test_two_writers_at_once_both_kept(self):
        q = multiprocessing.get_context("fork").Queue()
        ps = [multiprocessing.get_context("fork").Process(target=_mint, args=(self.dir, "mac-mini", 30, q)) for _ in range(2)]
        for p in ps:
            p.start()
        got = [q.get(timeout=60), q.get(timeout=60)]
        for p in ps:
            p.join(60)
        for i in got[0] + got[1]:
            self.assertIsNotNone(outbox.state(i, self.storage))
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), 60)

    def test_a_newer_store_is_refused_never_written(self):
        self.deliver()
        db = sqlite3.connect(os.path.join(self.dir, outbox.FILE))
        db.execute(f"pragma user_version = {len(outbox.MIGRATIONS) + 1}")
        db.commit()
        db.close()
        with self.assertRaises(outbox.NotSaved) as e:
            self.deliver(mid="question:SHOP-7:2")
        self.assertIn("newer", str(e.exception))
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["id"], "question:SHOP-7:1",
                         "a newer store still reads what this version knows")

    def test_a_migration_cut_half_way_runs_again(self):
        """A step that fails half way leaves the store at the step before; the next open runs it again, once."""
        boom = outbox.MIGRATIONS + ("create table extra(x); create table extra(x);",)   # its second statement fails
        with mock.patch.object(outbox, "MIGRATIONS", boom):
            with self.assertRaises(outbox.NotSaved):
                self.deliver()
        db = sqlite3.connect(os.path.join(self.dir, outbox.FILE))
        try:
            self.assertEqual(db.execute("pragma user_version").fetchone()[0], len(outbox.MIGRATIONS))
            self.assertEqual(db.execute("select count(*) from sqlite_master where name = 'extra'").fetchone()[0], 0)
        finally:
            db.close()
        rec = self.deliver()   # the version that knows only the good steps opens it as it is
        self.assertEqual(rec["id"], "question:SHOP-7:1")
        self.deliver()
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), 1)

    def test_a_backup_restores_and_readers_reset(self):
        self.deliver()
        dest = os.path.join(tempfile.mkdtemp(), "conversations.db")
        outbox.backup(dest, self.storage)
        cursor = outbox.changes(0, self.storage)["seq"]
        self.assertEqual(cursor, 1)
        self.deliver(mid="question:SHOP-7:2", body="After the backup")
        outbox.typed("question:SHOP-7:1", ASSISTANT, storage=self.storage)
        reader = outbox.changes(0, self.storage)["seq"]
        outbox.restore(dest, self.storage)
        self.assertIsNone(outbox.state("question:SHOP-7:2", self.storage))
        self.assertEqual(outbox.state("question:SHOP-7:1", self.storage)["marks"][ASSISTANT]["state"], "pending")
        self.assertTrue(outbox.changes(reader, self.storage)["reset"], "a reader past the restored log reads again")
        self.assertFalse(outbox.changes(cursor, self.storage)["reset"])

    def test_the_down_step_from_a_populated_copy(self):
        """Rolled back to the tag before the outbox: its wait-for reads .asks-told.json alone. The down step writes
        each question's typed mark there (held, starting: pending), merged with what is there, and runs twice the same."""
        for i, m in ((1, Mark.TYPED), (2, Mark.HELD), (3, None)):
            self.deliver(mid=f"question:SHOP-7:a{i}")
            if m == Mark.HELD:
                outbox.mark(f"question:SHOP-7:a{i}", ASSISTANT, m, cause=HeldCause.STARTING, evidence={"to": "t9"},
                            storage=self.storage)
            elif m:
                outbox.typed(f"question:SHOP-7:a{i}", ASSISTANT, storage=self.storage)
        told = os.path.join(self.dir, ".asks-told.json")
        with open(told, "w") as f:
            json.dump({"told": {"old1": 5}, "pending": {}}, f)
        outbox.down(told, self.storage)
        outbox.down(told, self.storage)
        with open(told) as f:
            got = json.load(f)
        typed_at = outbox.state("question:SHOP-7:a1", self.storage)["marks"][ASSISTANT]["since"]
        self.assertEqual(got["told"], {"old1": 5, "a1": typed_at})
        self.assertEqual(got["pending"], {"a2": {"to": "t9", "at": outbox.state("question:SHOP-7:a2", self.storage)["marks"][ASSISTANT]["since"]}})
        self.assertTrue(os.path.exists(os.path.join(self.dir, outbox.FILE)), "the store stays beside it")


class Switch(unittest.TestCase):
    def test_off_unless_switched_on(self):
        with mock.patch.object(outbox, "plugin_on", lambda name: False):
            self.assertFalse(outbox.on())
        with mock.patch.object(outbox, "plugin_on", lambda name: name == "outbox"):
            self.assertTrue(outbox.on())


class Flow(unittest.TestCase):
    """The one real flow: a worker's typed ask, recorded in the outbox (on) and read back by wait-for (always)."""

    ASK = "0123456789abcdef"

    def setUp(self):
        from shepherdr_task.base import STORE
        self.store = STORE
        os.makedirs(STORE, exist_ok=True)
        self.addCleanup(self._clean)
        self.list = os.path.join(STORE, "shop.json")
        with open(self.list, "w") as f:
            json.dump({"folder": "/w/shop", "prefix": "SHOP", "tasks": [
                {"id": 7, "title": "Fix login", "state": "running", "space": "shop",
                 "ask": {"id": self.ASK, "q": "Rename the flag or keep it?", "choices": ["Rename", "Keep"], "at": 1_700_000_000_000}}]}, f)
        self.switch(True)

    def _clean(self):
        for n in os.listdir(self.store):
            p = os.path.join(self.store, n)
            if os.path.isfile(p):
                os.remove(p)

    def switch(self, on):
        p = mock.patch.object(outbox, "plugin_on", lambda name: on and name == "outbox")
        p.start()
        self.addCleanup(p.stop)

    def mid(self):
        return f"question:SHOP-7:{self.ASK}"

    def test_the_ask_is_recorded_as_a_question(self):
        rec = ask_outbox.record(self.ASK)
        self.assertEqual(rec["id"], self.mid())
        env = rec["envelope"]
        self.assertEqual((env["kind"], env["from"], env["to"], env["space"]), ("question", WORKER, [ASSISTANT], "shop"))
        self.assertEqual(env["body"], "Rename the flag or keep it?")
        self.assertEqual([o["label"] for o in env["payload"]["options"]], ["Rename", "Keep"])
        self.assertEqual(ask_wait.look(self.ASK)["state"], "queued")

    def test_switched_off_nothing_is_recorded(self):
        self.switch(False)
        self.assertIsNone(ask_outbox.record(self.ASK))
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        self.assertIsNone(outbox.state(self.mid()))
        self.assertEqual(ask_wait.told_at(self.ASK), 1_700_000_100_000, "off: the file, as today")

    def test_the_news_pass_replays_an_ask_the_crash_left_unrecorded(self):
        """ask saved the task and died before its row: the news pass records the same question before its mark."""
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_200_000)
        rec = outbox.state(self.mid())
        self.assertEqual(rec["marks"][ASSISTANT]["state"], "typed")
        self.assertEqual(len(outbox.changes(0)["rows"]), 3, "one message, its mark typed, and the second try kept beside "
                         "the first (layer 9d: every try keeps its place)")
        self.assertEqual(len(rec["marks"][ASSISTANT]["evidence"]["tries"]), 2)
        self.assertFalse(os.path.exists(ask_wait.record_path()), "on: the outbox is the one writer of the told mark")
        got = ask_wait.look(self.ASK)
        self.assertEqual(got["state"], "delivered")
        self.assertEqual(got["told_at"], rec["marks"][ASSISTANT]["since"])

    def test_no_line_is_typed_before_its_row_is_committed(self):
        """The news pass records each ask's question before it types its line; one whose row didn't commit isn't typed
        this pass (it stays in the news outbox for the next)."""
        line = {"ask": self.ASK, "text": "a typed ask"}
        other = {"key": "SHOP-8", "text": "a plain notice"}
        self.assertIsNone(outbox.state(self.mid()))
        self.assertEqual(ask_outbox.before_send([line, other]), [])
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "pending", "recorded before the try")
        with mock.patch.object(outbox, "deliver", side_effect=outbox.NotSaved("Not saved: disk full")):
            self.assertEqual(ask_outbox.before_send([line, other]), [line])
        self.switch(False)
        self.assertEqual(ask_outbox.before_send([line]), [], "off: as today")

    def test_a_typed_ask_line_never_goes_to_the_held_queue(self):
        """The held queue drops a line when its Assistant's terminal ends or after six hours: switched on, an ask's line
        stays in the news outbox instead, sent to whichever Assistant is there next."""
        line, other = {"ask": self.ASK, "text": "a typed ask"}, {"key": "SHOP-8", "text": "a plain notice"}
        self.assertEqual(ask_outbox.never_held([line, other]), [line])
        self.switch(False)
        self.assertEqual(ask_outbox.never_held([line, other]), [])

    def test_a_receipt_the_store_couldnt_commit_is_kept_in_the_old_file(self):
        """Its line went, then the typed mark failed to commit: the file keeps the receipt, so wait-for says delivered
        and the line is never typed again."""
        ask_outbox.record(self.ASK)
        with mock.patch.object(outbox, "typed", side_effect=outbox.NotSaved("Not saved: disk full")), \
                mock.patch("shepherdr_task.ask_wait.say"):
            ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "pending")
        self.assertEqual(ask_wait.told_at(self.ASK, "SHOP-7"), 1_700_000_100_000)
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered")

    def test_no_live_assistant_is_held_and_said(self):
        ask_outbox.unreachable([{"ask": self.ASK}])
        ask_outbox.unreachable([{"ask": self.ASK}])
        m = outbox.state(self.mid())["marks"][ASSISTANT]
        self.assertEqual((m["state"], m["cause"]), ("held", "no-agent"))
        got = ask_wait.look(self.ASK)
        self.assertEqual((got["state"], got["held"]), ("queued", "no-agent"))
        self.assertIn("no live Assistant", ask_wait.line(got, 30))
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_400_000)
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered")

    def test_an_assistant_started_with_it_is_held_until_it_took_it_up(self):
        ask_wait.note([self.ASK], 1_700_000_100_000, to="t9")
        m = outbox.state(self.mid())["marks"][ASSISTANT]
        self.assertEqual((m["state"], m["cause"], m["evidence"]), ("held", "starting", {"to": "t9"}))
        self.assertEqual(ask_wait.look(self.ASK)["state"], "queued")
        ask_wait.confirm(1_700_000_200_000, get=lambda a: {"state": "live", "status": {"state": "working"}, "turn": 1})
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "typed")
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered")

    def test_off_reads_what_on_wrote(self):
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        self.switch(False)
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered", "the reader isn't switched")


if __name__ == "__main__":
    unittest.main()
