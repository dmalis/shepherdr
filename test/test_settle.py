"""Settlement (layer 9b, docs/specs/layers/9-safe-delivery-and-settlement.md, "Part 9b"): settle and messages_of on layer
7's conversation store, through their interface, over both adapters; what only the real file can show (two settles at
once, a crash inside one, a member added during a take-back); the hand-up's must-keeps (#833, from #883); wait-for
reading the store and returning what arrived while it waited; the shadow beside `shepherdr-task answer`; and 7b's
follow-up, a crash across the real send and its receipt."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import ask_outbox, ask_wait, outbox, send_gate, settle_shadow  # noqa: E402
from shepherdr_task.protocol_gen import Refusal  # noqa: E402
from memory_ports import MemoryConversations, MemoryLists  # noqa: E402

WORKER, WORKER8, ASSISTANT, DEV = "worker:SHOP-7", "worker:SHOP-8", "assistant:shop", "developer"
Q7, Q8 = "question:SHOP-7:1", "question:SHOP-8:1"
OPTIONS = [{"id": "rename", "label": "Rename", "changes": "The flag gets a new name"},
           {"id": "keep", "label": "Keep", "changes": "Nothing moves"}]


def tasks():
    return MemoryLists([{"folder": "/w/shop", "prefix": "SHOP", "tasks": [
        {"id": 7, "title": "Fix login", "space": "shop"}, {"id": 8, "title": "Fix cart", "space": "shop"}]}])


class Base:
    """setUp makes `self.storage`, empty."""

    def ask(self, mid=Q7, sender=WORKER, options=True, **payload):
        p = {"need": "decision", "title": "Rename the flag or keep it?", **({"options": OPTIONS} if options else {}),
             **payload}
        return outbox.deliver(mid, "question", [ASSISTANT], "Rename the flag or keep it?", re=f"task:{sender.split(':')[1]}",
                              sender=sender, payload=p, made="2026-12-03T09:00:00Z", storage=self.storage, tasks=tasks())

    def hand_up(self, mid="hand-up:shop:1", covers=(Q7, Q8), supersedes=None):
        return outbox.deliver(mid, "hand-up", [DEV], "Both tasks ask the same.", sender=ASSISTANT, storage=self.storage,
                              payload={"need": "decision", "title": "Rename the flag or keep it?", "covers": list(covers), "recommended": "keep",
                                       "options": OPTIONS}, supersedes=supersedes, made="2026-12-03T09:05:00Z",
                              tasks=tasks())

    def settle(self, mid=Q7, how="answered", words="", by=ASSISTANT, **kw):
        return outbox.settle(mid, how, words, by=by, storage=self.storage, **kw)

    def conv(self, mid, scope=None):
        got = outbox.messages_of(scope, storage=self.storage)["conversations"]
        return next(c for c in got if c["id"] == mid)


class Table(Base):
    def test_an_answer_closes_its_question_and_goes_to_its_asker(self):
        self.ask()
        c = self.settle(pick="rename", words="Rename it to --fast")
        self.assertEqual(c["state"], "closed")
        closing = c["messages"][-1]
        self.assertEqual((closing["id"], closing["kind"], closing["from"], closing["to"]),
                         (f"answer:{Q7}", "answer", ASSISTANT, [WORKER]))
        self.assertEqual(closing["payload"], {"outcome": "answered", "pick": "rename", "words": "Rename it to --fast"})
        self.assertEqual(closing["marks"][WORKER]["state"], "pending")
        self.assertEqual(closing["marks"][WORKER]["seen"], "not-yet-confirmed")
        self.assertEqual(c["closed"], {"how": "answered", "by": ASSISTANT, "with": f"answer:{Q7}",
                                       "at": closing["marks"][WORKER]["since"],
                                       "answer": {"pick": "rename", "label": "Rename", "words": "Rename it to --fast"}})

    def test_the_same_answer_again_is_the_first_result(self):
        """#731: settle by id after any wait's deadline gives the same result; nothing new is written."""
        self.ask()
        first = self.settle(pick="rename")
        rows = len(outbox.changes(0, self.storage)["rows"])
        with mock.patch.object(outbox, "now", lambda: 1_900_000_000_000):   # hours later
            again = self.settle(pick="rename")
        self.assertEqual(again, first)
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), rows)

    def test_a_second_answer_is_told_what_won(self):
        self.ask()
        self.settle(pick="keep", by=DEV)
        with self.assertRaises(outbox.Refused) as e:
            self.settle(pick="rename")
        self.assertEqual(e.exception.reason, Refusal.CLOSED)
        self.assertIn("already settled by the developer's card", str(e.exception))
        self.assertIn("Keep", str(e.exception))
        self.assertEqual(self.conv(Q7)["messages"][-1]["payload"]["pick"], "keep", "the first answer stands")

    def test_no_answer_needed_closes_it_and_tells_its_asker(self):
        self.ask()
        c = self.settle(how="no-answer-needed", words="Already decided in the brief")
        self.assertEqual((c["state"], c["closed"]["how"]), ("closed", "no-answer-needed"))
        self.assertEqual(c["messages"][-1]["to"], [WORKER])

    def test_withdrawn_and_moved_on_are_the_askers(self):
        self.ask()
        with self.assertRaises(outbox.Refused) as e:
            self.settle(how="withdrawn", words="not needed", by=ASSISTANT)   # a question's withdraw_by is its sender
        self.assertEqual(e.exception.reason, Refusal.NOT_ALLOWED)
        c = self.settle(how="moved-on", words="replaced by a newer question", by=WORKER)
        self.assertEqual((c["state"], c["closed"]["how"], c["closed"]["by"]), ("withdrawn", "moved-on", WORKER))
        self.assertEqual(c["messages"][-1]["kind"], "withdrawal")

    def test_a_pick_outside_its_choices_is_refused_and_writes_nothing(self):
        self.ask()
        rows = len(outbox.changes(0, self.storage)["rows"])
        with self.assertRaises(outbox.Refused) as e:
            self.settle(pick="drop")
        self.assertEqual(e.exception.reason, Refusal.WRONG_TARGET)
        self.assertEqual(self.conv(Q7)["state"], "open")
        self.assertEqual(len(outbox.changes(0, self.storage)["rows"]), rows)

    def test_who_may_not_settle_is_refused(self):
        self.ask()
        with self.assertRaises(outbox.Refused) as e:
            self.settle(pick="rename", may_settle=lambda conversation, caller, copy: caller == DEV)
        self.assertEqual(e.exception.reason, Refusal.NOT_ALLOWED)
        self.assertEqual(self.settle(pick="rename", by=DEV, may_settle=lambda c, caller, copy: caller == DEV)["state"], "closed")

    def test_staff_never_settles_and_an_unknown_id_is_refused(self):
        self.ask()
        with self.assertRaises(outbox.Refused):
            self.settle(pick="rename", by=WORKER8)
        with self.assertRaises(outbox.Refused) as e:
            self.settle("question:SHOP-7:nope", pick="rename")
        self.assertEqual(e.exception.reason, Refusal.UNKNOWN_CONVERSATION)

    def test_a_question_with_no_options_takes_words_never_a_pick(self):
        """9a's follow-up: a free-text question requires words; no pick is invented for it."""
        self.ask(options=False)
        with self.assertRaises(outbox.Refused) as e:
            self.settle(pick="whatever")
        self.assertEqual(e.exception.reason, Refusal.WRONG_TARGET)
        self.assertEqual(self.settle(words="Rename it")["state"], "closed")

    def test_messages_of_a_task_in_order_with_what_each_recipient_sees(self):
        self.ask()
        self.ask(Q8, WORKER8)
        outbox.confirm(Q7, ASSISTANT, {"log": None, "rested": False, "cited": True}, storage=self.storage)
        self.settle(pick="rename")
        got = outbox.messages_of("task:SHOP-7", storage=self.storage)
        self.assertEqual(got["left_out"], 0)
        self.assertEqual([c["id"] for c in got["conversations"]], [Q7], "only its own task's")
        msgs = got["conversations"][0]["messages"]
        self.assertEqual([m["id"] for m in msgs], [Q7, f"answer:{Q7}"])
        self.assertEqual(msgs[0]["marks"][ASSISTANT]["seen"], "delivered")
        self.assertEqual(outbox.messages_of("space:shop", storage=self.storage)["conversations"][0]["id"], Q7,
                         "newest activity first")
        self.assertEqual(len(outbox.messages_of(storage=self.storage)["conversations"]), 2)

    def test_messages_of_says_how_many_it_left_out(self):
        """#634: the notice of what was cut is outside what was cut."""
        for i in range(5):
            self.ask(f"question:SHOP-7:{i}")
        got = outbox.messages_of("task:SHOP-7", limit=3, storage=self.storage)
        self.assertEqual((len(got["conversations"]), got["left_out"]), (3, 2))

    def test_open_conversations_of_a_task_are_listed(self):
        """Gap 10: a worker resumed from a summary can list its open waits."""
        self.ask("question:SHOP-7:a")
        self.ask("question:SHOP-7:b")
        self.settle("question:SHOP-7:a", pick="keep")
        got = outbox.messages_of("task:SHOP-7", storage=self.storage)["conversations"]
        self.assertEqual([c["id"] for c in got if c["state"] == "open"], ["question:SHOP-7:b"])

    def test_a_crash_inside_settle_keeps_nothing(self):
        self.ask()
        self.fail_commits()
        with self.assertRaises(outbox.NotSaved):
            self.settle(pick="rename")
        self.stop_failing()
        self.assertEqual(self.conv(Q7)["state"], "open")
        self.assertEqual(self.settle(pick="keep")["messages"][-1]["payload"]["pick"], "keep")


class HandUp(Base):
    """#833's must-keeps from the hand-up group task (#883): one record per question, under one lock."""

    def setUp(self):
        super().setUp()
        self.ask()
        self.ask(Q8, WORKER8)
        self.hand_up()

    def test_the_developers_answer_closes_every_covered_question_in_one_write(self):
        c = self.settle("hand-up:shop:1", pick="keep", by=DEV)
        self.assertEqual(c["state"], "closed")
        self.assertEqual(sorted(c["messages"][-1]["to"]), sorted([ASSISTANT, WORKER, WORKER8]))
        self.assertEqual((self.conv(Q7)["state"], self.conv(Q8)["state"]), ("closed", "closed"))
        self.assertEqual(self.conv(Q7)["closed"]["with"], "answer:hand-up:shop:1")

    def test_1_a_settled_question_is_never_handed_up_again(self):
        self.settle(Q7, pick="keep", by=DEV)
        with self.assertRaises(outbox.Refused) as e:
            self.hand_up("hand-up:shop:2", covers=(Q7,))
        self.assertEqual(e.exception.reason, Refusal.CLOSED)
        with self.assertRaises(outbox.Refused):   # nor extended by a newer hand-up that still names it
            self.hand_up("hand-up:shop:3", covers=(Q7, Q8), supersedes="hand-up:shop:1")
        self.assertIsNone(outbox.state("hand-up:shop:2", self.storage))

    def test_2_a_take_back_settles_every_member_or_none(self):
        c = self.settle("hand-up:shop:1", how="withdrawn", words="Keep it: the brief says so", by=ASSISTANT)
        self.assertEqual((c["state"], c["closed"]["how"]), ("withdrawn", "withdrawn"))
        for q, w in ((Q7, WORKER), (Q8, WORKER8)):
            got = self.conv(q)
            self.assertEqual((got["state"], got["closed"]["by"]), ("closed", ASSISTANT))
            self.assertEqual(got["messages"][-1]["to"], [w])
        again = self.settle("hand-up:shop:1", how="withdrawn", words="Keep it: the brief says so", by=ASSISTANT)
        self.assertEqual(again, c, "a retry is the first result")

    def test_2_a_take_back_one_member_refuses_settles_nothing(self):
        def may(conversation, caller, copy):
            return conversation != Q8 or caller == DEV   # Who decides leaves SHOP-8's question to the developer
        with self.assertRaises(outbox.Refused) as e:
            self.settle("hand-up:shop:1", how="withdrawn", words="Keep it", by=ASSISTANT, may_settle=may)
        self.assertEqual(e.exception.reason, Refusal.NOT_ALLOWED)
        self.assertEqual([self.conv(q)["state"] for q in (Q7, Q8, "hand-up:shop:1")], ["open", "open", "open"])

    def test_the_last_member_settled_on_its_own_takes_the_hand_up_back(self):
        self.settle(Q7, pick="keep")
        self.assertEqual(self.conv("hand-up:shop:1")["state"], "open")
        self.settle(Q8, pick="rename")
        h = self.conv("hand-up:shop:1")
        self.assertEqual((h["state"], h["closed"]["how"]), ("withdrawn", "taken-back"))
        with self.assertRaises(outbox.Refused) as e:   # the developer's later answer is told what won
            self.settle("hand-up:shop:1", pick="keep", by=DEV)
        self.assertEqual(e.exception.reason, Refusal.CLOSED)

    def test_3_a_take_back_settles_only_its_own_members(self):
        other = "question:SHOP-7:2"
        self.ask(other)   # the same task, another question, not in the hand-up
        self.settle("hand-up:shop:1", how="withdrawn", words="Keep it", by=ASSISTANT)
        self.assertEqual(self.conv(other)["state"], "open")

    def test_4_a_plain_answer_is_never_a_hand_up(self):
        c = self.settle(Q7, words="Keep it")
        self.assertEqual(c["messages"][-1]["kind"], "answer")
        self.assertEqual(self.conv("hand-up:shop:1")["state"], "open", "one member left: the hand-up stays")
        self.assertNotIn("covers", c["messages"][-1]["payload"])

    def test_5_a_member_added_after_a_take_back_is_refused(self):
        self.ask("question:SHOP-8:2", WORKER8)
        self.settle("hand-up:shop:1", how="withdrawn", words="Keep it", by=ASSISTANT)
        with self.assertRaises(outbox.Refused):
            self.hand_up("hand-up:shop:4", covers=(Q7, Q8, "question:SHOP-8:2"), supersedes="hand-up:shop:1")
        self.assertEqual(self.conv("question:SHOP-8:2")["state"], "open", "its own question stays, unanswered")

    def test_a_task_page_shows_the_hand_up_covering_its_question(self):
        got = outbox.messages_of("task:SHOP-8", storage=self.storage)["conversations"]
        self.assertEqual(sorted(c["id"] for c in got), sorted([Q8, "hand-up:shop:1"]))


class MemoryTable(Table, unittest.TestCase):
    def setUp(self):
        self.storage = MemoryConversations()

    def fail_commits(self):
        self.storage.fail_commit = True

    def stop_failing(self):
        self.storage.fail_commit = False


class MemoryHandUp(HandUp, unittest.TestCase):
    def setUp(self):
        self.storage = MemoryConversations()
        super().setUp()


def _settle(folder, pick, q):
    try:
        got = outbox.settle(Q7, "answered", by=ASSISTANT if pick == "rename" else DEV, pick=pick,
                            storage=outbox.DbFile(folder))
        q.put(("won", got["closed"]["by"]))
    except outbox.Refused as e:
        q.put(("refused", str(e)))
    except Exception as e:   # said at once, never a parent waiting for a child that died
        q.put(("failed", repr(e)))


def _supersede(folder, q):
    try:
        outbox.deliver("hand-up:shop:9", "hand-up", [DEV], "", sender=ASSISTANT, storage=outbox.DbFile(folder),
                       supersedes="hand-up:shop:1", made="2026-12-03T09:06:00Z", tasks=tasks(),
                       payload={"need": "decision", "title": "x", "covers": [Q7, Q8, "question:SHOP-8:2"], "recommended": "keep", "options": OPTIONS})
        q.put("added")
    except outbox.Refused:
        q.put("refused")
    except Exception as e:
        q.put(f"failed: {e!r}")


def _take_back(folder, q):
    try:
        outbox.settle("hand-up:shop:1", "withdrawn", "Keep it", by=ASSISTANT, storage=outbox.DbFile(folder))
        q.put("taken back")
    except outbox.Refused:
        q.put("refused")
    except Exception as e:
        q.put(f"failed: {e!r}")


class Files(Base, unittest.TestCase):
    """The real file, two processes at once."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.storage = outbox.DbFile(self.dir)

    def test_two_settles_at_once_one_wins(self):
        self.ask()
        ctx = multiprocessing.get_context("fork")
        q = ctx.Queue()
        ps = [ctx.Process(target=_settle, args=(self.dir, pick, q)) for pick in ("rename", "keep")]
        for p in ps:
            p.start()
        got = sorted([q.get(timeout=60), q.get(timeout=60)])
        for p in ps:
            p.join(60)
        self.assertEqual([g[0] for g in got], ["refused", "won"])
        winner = self.conv(Q7)["closed"]["by"]
        self.assertEqual(got[1][1], winner)
        self.assertIn("already settled", got[0][1])
        # a reconnect (the winner asking again) reads the same result
        pick = "rename" if winner == ASSISTANT else "keep"
        self.assertEqual(self.settle(pick=pick, by=winner)["closed"]["by"], winner)

    def test_a_crash_inside_settle_leaves_nothing(self):
        self.ask()
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(r)
            with mock.patch.object(outbox, "_after_insert", lambda: (os.write(w, b"x"), os._exit(9))):
                try:
                    self.settle(pick="rename")
                finally:
                    os._exit(1)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"x")
        os.close(r)
        _, code = os.waitpid(pid, 0)
        self.assertEqual(os.WEXITSTATUS(code), 9)
        self.assertEqual(self.conv(Q7)["state"], "open")
        self.assertIsNone(outbox.state(f"answer:{Q7}", self.storage))
        self.assertEqual(self.settle(pick="keep")["closed"]["by"], ASSISTANT)

    def test_a_member_added_during_a_take_back(self):
        """Must-keep 5, on the real lock: either the new member is refused, or it is in the hand-up the take-back
        settles; never added and left open."""
        self.ask()
        self.ask(Q8, WORKER8)
        self.ask("question:SHOP-8:2", WORKER8)
        self.hand_up()
        ctx = multiprocessing.get_context("fork")
        q = ctx.Queue()
        ps = [ctx.Process(target=_supersede, args=(self.dir, q)), ctx.Process(target=_take_back, args=(self.dir, q))]
        for p in ps:
            p.start()
        got = sorted([q.get(timeout=60), q.get(timeout=60)])
        for p in ps:
            p.join(60)
        self.assertNotIn("failed", " ".join(got))
        new = self.conv("question:SHOP-8:2")["state"]
        if "added" in got:
            # the extension came first: the old hand-up is superseded, so the take-back of it was refused; the new
            # member is in an open hand-up, shown, and its take-back settles it
            self.assertEqual(got, ["added", "refused"])
            self.assertEqual(self.conv("hand-up:shop:9")["state"], "open")
            outbox.settle("hand-up:shop:9", "withdrawn", "Keep it", by=ASSISTANT, storage=self.storage)
            self.assertEqual(self.conv("question:SHOP-8:2")["state"], "closed")
        else:
            self.assertEqual(got, ["refused", "taken back"])
            self.assertEqual(new, "open", "refused: it stays its own open question")
        for q_ in (Q7, Q8):
            self.assertEqual(self.conv(q_)["state"], "closed")

    def test_a_read_needs_nothing_writable(self):
        self.ask()
        self.settle(pick="rename")
        os.chmod(self.dir, stat.S_IRUSR | stat.S_IXUSR)
        os.chmod(os.path.join(self.dir, outbox.FILE), stat.S_IRUSR)
        self.addCleanup(os.chmod, self.dir, stat.S_IRWXU)
        self.addCleanup(os.chmod, os.path.join(self.dir, outbox.FILE), stat.S_IRUSR | stat.S_IWUSR)
        self.assertEqual(self.conv(Q7)["state"], "closed")
        self.assertEqual(outbox.messages_of(storage=outbox.DbFile(tempfile.mkdtemp())),
                         {"conversations": [], "left_out": 0}, "no store reads as none, and makes none")


class Flow(unittest.TestCase):
    """The ask flow on the real store: wait-for reads it, the shadow writes it."""

    ASK = "0123456789abcdef"

    def setUp(self):
        from shepherdr_task.base import STORE
        self.store = STORE
        os.makedirs(STORE, exist_ok=True)
        self.addCleanup(self._clean)
        self.list = os.path.join(STORE, "shop.json")
        self.write_task()
        self.switch(True)
        ask_outbox.record(self.ASK)

    def write_task(self, **ask):
        with open(self.list, "w") as f:
            json.dump({"folder": "/w/shop", "prefix": "SHOP", "tasks": [
                {"id": 7, "title": "Fix login", "state": "running", "space": "shop",
                 "ask": {"id": self.ASK, "q": "Rename the flag or keep it?", "choices": ["Rename", "Keep"],
                         "at": 1_700_000_000_000, **ask}}]}, f)

    def _clean(self):
        for n in os.listdir(self.store):
            p = os.path.join(self.store, n)
            if os.path.isfile(p):
                os.remove(p)

    def switch(self, on):
        for module in (outbox, settle_shadow):
            p = mock.patch.object(module, "plugin_on", lambda name: on and name in ("outbox", "safe-delivery"))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(send_gate, "on", lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def mid(self):
        return f"question:SHOP-7:{self.ASK}"


class Wait(Flow):
    def test_wait_for_reads_an_answer_the_store_has(self):
        """Settle needs no live recipient: an answer the store holds is wait-for's, though the task has none yet."""
        outbox.settle(self.mid(), "answered", "Rename it", by=ASSISTANT)
        got = ask_wait.wait(self.ASK, 1, clock=iter(range(100)).__next__, sleep=lambda s: None)
        self.assertEqual((got["state"], got["answer"], got["why"]), ("answered", "Rename it", "done"))

    def test_a_hand_up_cards_answer_reaches_the_covered_asks_wait(self):
        """The review round's blocker: the developer answers the card, the worker waiting on its own ask gets it."""
        outbox.deliver("hand-up:shop:1", "hand-up", [DEV], "", sender=ASSISTANT, made="2026-12-03T09:05:00Z",
                       payload={"need": "decision", "title": "Rename?", "covers": [self.mid()], "recommended": "keep",
                                "options": OPTIONS})
        outbox.settle("hand-up:shop:1", "answered", "Keep it for now", by=DEV, pick="keep")
        got = ask_wait.look(self.ASK)
        self.assertEqual((got["state"], got["answer"]), ("answered", "Keep · Keep it for now"))

    def test_a_disagreement_keeps_the_tasks_answer_and_is_logged(self):
        outbox.settle(self.mid(), "answered", "Rename it", by=ASSISTANT)
        self.write_task(outcome={"how": "settled", "at": 1_700_000_100_000})
        got = ask_wait.look(self.ASK)
        self.assertEqual(got["state"], "settled", "today's record stands until the cutover")
        rows = settle_shadow.read()
        self.assertEqual(rows[-1]["kind"], "wait-for")
        self.assertEqual((rows[-1]["today"], rows[-1]["settle"]), ("settled", "answered"))

    def test_wait_for_returns_what_arrived(self):
        """#833: what came in for the waiter while it waited, with sender and text (42 empty results before)."""
        def clock():
            clock.t += 1
            if clock.t == 3:   # mid-wait: the Assistant's answer to another of its questions lands
                outbox.deliver("question:SHOP-7:other", "question", [ASSISTANT], "x", re="task:SHOP-7", sender=WORKER,
                               payload={"need": "decision", "title": "x"}, made="2026-12-03T09:00:00Z")
                outbox.settle("question:SHOP-7:other", "answered", "Yes, both", by=ASSISTANT)
            return clock.t
        clock.t = 0
        got = ask_wait.wait(self.ASK, 5, clock=clock, sleep=lambda s: None)
        self.assertEqual(got["why"], "timeout")
        self.assertEqual([(a["from"], a["kind"], a["payload"].get("words")) for a in got["arrived"]],
                         [(ASSISTANT, "answer", "Yes, both")])
        # Feedback 57: its words and sender in wait-for's last line, not only in the JSON
        from shepherdr_task.helper_wait import came_in
        # (review round 1: still pending for the worker, it says so, never that it arrived)
        self.assertIn(f"From {ASSISTANT}, not typed into your terminal yet (pending): “Yes, both”.", came_in(got))

    def test_a_helper_wait_returns_what_arrived(self):
        from shepherdr_task import helper_wait
        outbox.settle(self.mid(), "answered", "Rename it", by=ASSISTANT)
        got = helper_wait.arrived("shop-7-review", since=0)
        self.assertEqual([a["id"] for a in got], [f"answer:{self.mid()}"])
        self.assertEqual(helper_wait.arrived("shop-7-review", since=10 ** 15), [])


class Shadow(Flow):
    def test_switched_on_answer_also_settles_the_question(self):
        settle_shadow.answered("SHOP-7", self.ASK, "answered", "Rename it", ASSISTANT)
        c = outbox.messages_of("task:SHOP-7")["conversations"][0]
        self.assertEqual((c["state"], c["messages"][-1]["payload"]["words"]), ("closed", "Rename it"))
        self.assertEqual(settle_shadow.read(), [], "they agree: nothing to log")

    def test_a_second_answer_today_took_is_a_logged_difference(self):
        settle_shadow.answered("SHOP-7", self.ASK, "answered", "Rename it", ASSISTANT)
        settle_shadow.answered("SHOP-7", self.ASK, "settled", "", ASSISTANT)
        rows = settle_shadow.read()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["kind"], rows[0]["today"]), ("answer", "settled"))
        self.assertIn("already settled", rows[0]["settle"])

    def test_switched_off_nothing_is_settled(self):
        self.switch(False)
        settle_shadow.answered("SHOP-7", self.ASK, "answered", "Rename it", ASSISTANT)
        self.assertEqual(outbox.messages_of("task:SHOP-7")["conversations"][0]["state"], "open")


class Delivered(Flow):
    """Layer 9d: the marks of the ask's two messages through evidence.judge, and U2's delivery mark (#861)."""

    def answer(self, words="Rename it"):
        settle_shadow.answered("SHOP-7", self.ASK, "answered", words, ASSISTANT)
        return f'<shepherdr-answer task="SHOP-7" wait="{self.ASK}">{words}</shepherdr-answer>'

    def answer_mark(self):
        return outbox.state(f"answer:{self.mid()}")["marks"][WORKER]

    def test_an_answer_typed_into_the_workers_terminal_carries_a_mark_tied_to_its_ask(self):
        """#861: U2's "reaches its asker" read from a mark, not only from its effect."""
        line = self.answer()
        self.assertEqual(self.answer_mark()["state"], "pending")
        self.assertNotIn("answer_typed_at", ask_wait.look(self.ASK))
        ask_outbox.answers_typed(f"before\n\n{line}\n\nafter")
        m = self.answer_mark()
        self.assertEqual(m["state"], "typed")
        self.assertEqual(ask_wait.look(self.ASK)["answer_typed_at"], m["evidence"]["tries"][0]["at"])
        self.assertLessEqual(abs(m["evidence"]["tries"][0]["at"] - m["since"]), 1000)
        # typed again (a second try): one more try kept, the mark the same
        ask_outbox.answers_typed(line)
        self.assertEqual(len(self.answer_mark()["evidence"]["tries"]), 2)

    def test_an_answer_its_worker_took_as_a_message_is_delivered_from_its_log(self):
        """Task "Delivered once the agent acts": the worker got its answer as a message (never through wait-for) and
        went on working: its log is the receipt. Live, every such answer said "not yet confirmed" for good."""
        from shepherdr_task import receipts
        line = self.answer()
        ask_outbox.answers_typed(line, "t7")
        log = os.path.join(self.store, "worker.jsonl")
        rows = [{"type": "user", "message": {"role": "user", "content": "Earlier words"}},
                {"type": "user", "message": {"role": "user", "content": line}}]
        with open(log, "w") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")
        receipts.receipt_pass({}, log_for={"t7": log}.get)
        self.assertEqual(self.answer_mark()["state"], "typed", "in its log, but its worker did nothing after it yet")
        with open(log, "a") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Renaming."}]}}) + "\n")
        report = {}
        receipts.receipt_pass(report, log_for={"t7": log}.get)
        m = self.answer_mark()
        self.assertEqual((m["state"], m["evidence"]["by"]), ("taken", "in-log"))
        self.assertEqual(report["delivered"], [f"answer:{self.mid()}"])

    def test_an_answer_line_with_no_recorded_answer_marks_nothing(self):
        ask_outbox.answers_typed(f'<shepherdr-answer task="SHOP-7" wait="{self.ASK}">x</shepherdr-answer>')
        self.assertIsNone(outbox.state(f"answer:{self.mid()}"))
        ask_outbox.answers_typed('<shepherdr-answer task="SHOP-9" wait="ffffffffffffffff">x</shepherdr-answer>')

    def test_the_workers_wait_for_returning_its_answer_is_evidence_it_has_it(self):
        """Evidence 3 (cited): the asker used the ask's id in a typed command, and got the answer back."""
        self.answer()
        self.write_task(outcome={"how": "answered", "at": 1_700_000_100_000})
        # another caller's look (the person's shell, the end-to-end runner: no task of its own) is no evidence
        got = ask_wait.wait(self.ASK, 1, clock=iter(range(100)).__next__, sleep=lambda s: None)
        self.assertEqual((got["why"], self.answer_mark()["state"]), ("done", "pending"))
        got = ask_wait.wait(self.ASK, 1, mine="shop#7", clock=iter(range(100)).__next__, sleep=lambda s: None)
        self.assertEqual(got["why"], "done")
        m = self.answer_mark()
        self.assertEqual((m["state"], m["evidence"]["by"]), ("taken", "cited"))

    def test_the_assistant_answering_by_the_asks_id_is_evidence_it_had_the_question(self):
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "typed")
        ask_outbox.cited("SHOP-7", self.ASK)
        m = outbox.state(self.mid())["marks"][ASSISTANT]
        self.assertEqual((m["state"], m["evidence"]["by"]), ("taken", "cited"))
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered")

    def test_switched_off_nothing_is_marked(self):
        line = self.answer()
        self.switch(False)
        ask_outbox.answers_typed(line)
        ask_outbox.cited("SHOP-7", self.ASK)
        self.assertEqual(self.answer_mark()["state"], "pending")
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "pending")

    def test_the_store_on_and_safe_delivery_off_moves_no_mark(self):
        """Review round 1: a citation moved a mark to taken with only the outbox switch on."""
        line = self.answer()
        ask_wait.told([{"ask": self.ASK}], True, 1_700_000_100_000)
        with mock.patch.object(send_gate, "on", lambda: False):
            ask_outbox.answers_typed(line)
            ask_outbox.cited("SHOP-7", self.ASK)
            ask_outbox.answer_reached("SHOP-7", self.ASK)
        self.assertEqual(self.answer_mark()["state"], "pending")
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "typed")


FAKE_HC = """#!/bin/sh
# a fake hc: `hc send <to> <text>` logs the text as the terminal took it
if [ "$1" = send ]; then printf '%s\\n' "$3" >> "$HC_LOG"; fi
"""


class Crash(Flow):
    """7b's follow-up: the news pass's real send (an hc process) and its receipt (the mark's commit), killed between."""

    def setUp(self):
        super().setUp()
        self.bin = tempfile.mkdtemp()
        with open(os.path.join(self.bin, "hc"), "w") as f:
            f.write(FAKE_HC)
        os.chmod(os.path.join(self.bin, "hc"), 0o755)
        self.log = os.path.join(self.bin, "typed.log")
        self.line = {"ask": self.ASK, "key": "shop#7", "at": 1_700_000_050_000, "text": f'<shepherdr-news ask="typed" wait="{self.ASK}">x</shepherdr-news>'}

    def a_pass(self, die=None):
        """One news pass over the ask's line, as news_pass orders it: dropped when it went already, recorded, sent by
        a real hc process, then its receipt. die: 'after-send' or 'after-receipt' ends the process there."""
        batch = [self.line]
        if ask_outbox.went(batch):
            return "went already"
        if ask_outbox.before_send(batch):
            return "not recorded"
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HC_LOG=self.log)
        subprocess.run(["hc", "send", "t1", self.line["text"]], env=env, check=True)
        if die == "after-send":
            os._exit(9)
        ask_wait.told(batch, True, 1_700_000_100_000)
        if die == "after-receipt":
            os._exit(9)   # before the news outbox's save: the line is still there for the next pass
        return "sent"

    def in_child(self, die):
        pid = os.fork()
        if pid == 0:
            try:
                self.a_pass(die)
            finally:
                os._exit(1)
        _, code = os.waitpid(pid, 0)
        self.assertEqual(os.WEXITSTATUS(code), 9)

    def typed(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def test_killed_after_the_send_it_goes_again_as_the_same_message(self):
        self.in_child("after-send")
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "pending", "its receipt was lost")
        self.assertEqual(self.a_pass(), "sent")
        self.assertEqual(len(self.typed()), 2, "G3: a question may go again; its answer applies once, by its id")
        self.assertEqual(len({t for t in self.typed()}), 1, "the same message, the same wait id")
        self.assertEqual(outbox.state(self.mid())["marks"][ASSISTANT]["state"], "typed")
        self.assertEqual(len(outbox.changes(0)["rows"]), 2, "one message, one mark")
        self.assertEqual(self.a_pass(), "went already")

    def test_killed_after_the_receipt_it_never_goes_again(self):
        self.in_child("after-receipt")
        self.assertEqual(self.a_pass(), "went already")
        self.assertEqual(len(self.typed()), 1)
        self.assertEqual(ask_wait.look(self.ASK)["state"], "delivered")

    def test_a_line_queued_after_it_was_told_goes(self):
        """The ask is the task's wait again (after a conflict) and is queued anew: a new telling, never dropped."""
        self.assertEqual(self.a_pass(), "sent")
        from shepherdr_task.base import now
        self.line = dict(self.line, at=now() + 60_000)
        self.assertEqual(self.a_pass(), "sent")


if __name__ == "__main__":
    unittest.main()
