"""#965: a worker's typed ask past its Late after, while its space's Assistant sits idle, gets its delivery checked and
one resend under the same id before it shows as stalled; a task never carries the space "null" (the Assistant's own
SPACE line printed it when its terminal had no space label), and one that does finds its Assistant again.

The live evidence (#965): two typed asks of one project waited 19 and 36 minutes in the news outbox under the space
"null", which no Assistant has, so neither was ever typed in; its Assistant sat idle at its prompt. A throwaway news file
and store; hc is never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)
from test_task_needs import AcceptCommandNews  # noqa: E402

ASK = "d" * 16
IDLE = {"state": "live", "status": {"state": "done"}, "turn": 3, "labels": {"shepherdr.space": "sp1"}}
WORKING = {"state": "live", "status": {"state": "working"}, "turn": 3, "labels": {"shepherdr.space": "sp1"}}


class CheckRules(unittest.TestCase):
    """The rule alone: what the check finds, and when it sends the question again."""

    def setUp(self):
        import shepherdr_task.delivery_check as dc
        self.dc = dc

    def test_what_it_finds(self):
        dc = self.dc
        self.assertEqual(dc.found(None, None, None, None), dc.NO_ASSISTANT)
        self.assertEqual(dc.found("t1", {"state": "ended"}, None, None), dc.NO_ASSISTANT)
        self.assertEqual(dc.found("t1", IDLE, "input", 5), dc.DEVELOPER_TYPING)
        self.assertEqual(dc.found("t1", IDLE, "chat", None), dc.DEVELOPER_TYPING)
        self.assertEqual(dc.found("t1", IDLE, None, 5), dc.TYPED)
        self.assertEqual(dc.found("t1", IDLE, None, None), dc.NOT_TYPED)

    def test_one_resend_only_to_an_idle_assistant_that_has_it_or_lost_it(self):
        dc = self.dc
        chk, again = dc.step({}, dc.TYPED, idle=True, queued=False, at=100)
        self.assertEqual((chk, again), ({"found": dc.TYPED, "since": 100, "retry": 100}, True))
        # queued: never twice while it waits in the outbox
        self.assertEqual(dc.step({"check": chk}, dc.TYPED, idle=True, queued=True, at=150), (chk, False))
        # typed in (its own record): resent, and never again, even with the wait's check lost to a failed save
        chk2, again = dc.step({"check": chk}, dc.TYPED, idle=True, queued=False, at=200, retold=160)
        self.assertEqual((chk2, again), ({**chk, "resent": 160}, False), "once per wait")
        self.assertFalse(dc.step({}, dc.TYPED, idle=True, queued=False, at=300, retold=160)[1])
        # gone from the outbox and never typed in (a lost save, a held queue that dropped it): queued again
        self.assertEqual(dc.step({"check": chk}, dc.TYPED, idle=True, queued=False, at=400), ({**chk, "retry": 400}, True))
        # a line never typed and no longer queued is lost: sent again; one still queued waits its turn
        self.assertTrue(dc.step({}, dc.NOT_TYPED, idle=True, queued=False, at=1)[1])
        self.assertFalse(dc.step({}, dc.NOT_TYPED, idle=True, queued=True, at=1)[1])
        # an Assistant at work, one behind the developer's words, or none: no resend, its cause kept
        self.assertFalse(dc.step({}, dc.TYPED, idle=False, queued=False, at=1)[1])
        self.assertEqual(dc.step({}, dc.DEVELOPER_TYPING, idle=True, queued=True, at=7), ({"found": dc.DEVELOPER_TYPING, "since": 7}, False))
        self.assertEqual(dc.step({}, dc.NO_ASSISTANT, idle=False, queued=True, at=7), ({"found": dc.NO_ASSISTANT, "since": 7}, False))
        # its since stays while it finds the same, and moves when it finds something else
        held = {"check": {"found": dc.DEVELOPER_TYPING, "since": 7}}
        self.assertEqual(dc.step(held, dc.DEVELOPER_TYPING, idle=True, queued=True, at=9)[0]["since"], 7)
        self.assertEqual(dc.step(held, dc.TYPED, idle=False, queued=False, at=9)[0], {"found": dc.TYPED, "since": 9})


class SpaceNull(unittest.TestCase):
    """The Assistant's SPACE line (templates/assistant.md) printed "null" with no label: never a space."""

    def test_a_space_that_names_none_is_no_space(self):
        from shepherdr_task.launch import real_space
        for junk in ("null", "NULL", "undefined", "None", "", "  ", None):
            self.assertIsNone(real_space(junk), junk)
        self.assertEqual(real_space("sp1"), "sp1")
        self.assertEqual(real_space("vm/sp1"), "vm/sp1")

    def test_the_command_line_reads_it_as_not_given(self):
        from shepherdr_task.cli import given_space
        a = argparse.Namespace(space="null", folder="x")
        given_space(a)
        self.assertIsNone(a.space)
        b = argparse.Namespace(space="sp2")
        given_space(b)
        self.assertEqual(b.space, "sp2")
        given_space(argparse.Namespace(folder="x"))  # a command with no --space

    def test_the_assistant_template_never_prints_null(self):
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            line = next(x for x in f if x.startswith("SPACE="))
        self.assertIn("// empty", line)


class OverdueAskToAnIdleAssistant(unittest.TestCase):
    """The news pass, end to end on a throwaway store: told once on time; late, with its Assistant idle, sent again
    once under its own id, the check kept on its wait; behind the developer's words, never typed over them."""
    setUp = AcceptCommandNews.setUp

    def begin(self, space="sp1", **task):
        from shepherdr_task.base import now
        import shepherdr_task.wait_record as wr
        self.now = now
        self.hc = {"asst-1": IDLE}
        self.typing = None
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False, space=space, agents=[{"address": "t1", "at": 1, "parent": "asst-1"}], **task)
        self.task["ask"] = {"id": ASK, "q": "Merge it, or one targeted fix?", "at": now() - 60_000}
        wr.open_typed(self.task, self.task["ask"])

    def tick(self):
        v = {"status": "needs", "needs": "reply", "why": "Merge it, or one targeted fix?"}
        m = self.mock.patch.object
        with m(self.news, "live_agents", return_value=[]), m(self.news, "task_agents", return_value=([], [])), \
                m(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), m(self.news, "stall_of", lambda *a: None), \
                m(self.news, "turn_began", lambda t: None), m(self.news, "last_question", lambda t: None), \
                m(self.news, "written_since", lambda *a, **k: False), \
                m(self.news, "coordinator_in", lambda space: "asst-1" if space == "sp1" else None), \
                m(self.news, "hc_json", lambda *a: self.hc.get(a[1]) if len(a) > 1 and a[0] == "get" else {}), \
                m(self.news, "typing", lambda address, k=None, there=None: self.typing):
            self.sent.clear()
            self.news.news_pass({})
        return [x for _, text in self.sent for x in text.split("\n")]

    def asked(self, lines):
        return [x for x in lines if f'wait="{ASK}" ask="typed"' in x]

    def late(self):
        self.task["wait"]["deadline"] = self.now() - 1

    def test_late_and_idle_it_is_sent_again_once_under_its_id(self):
        self.begin()
        self.assertEqual(len(self.asked(self.tick())), 1, "told once, on time")
        self.assertEqual(self.asked(self.tick()), [])
        self.late()
        again = self.asked(self.tick())
        self.assertEqual(len(again), 1, "late, its Assistant idle: the same question again")
        chk = self.task["wait"]["check"]
        self.assertEqual((chk["found"], bool(chk.get("retry"))), ("typed", True))
        self.assertEqual(self.asked(self.tick()), [], "one resend only")
        self.assertTrue(self.task["wait"]["check"].get("resent"), "its retry's delivery kept apart")
        # the task list's save lost after it went: its own record keeps it from going twice
        self.task["wait"].pop("check")
        self.assertEqual(self.asked(self.tick()), [], "never twice")

    def test_a_landing_decision_is_asked_again_each_late_after_while_its_assistant_rests(self):
        """#1116: a landing decision request is its Assistant's alone, so one resend is no answer: while its Assistant
        rests with it unanswered, the same question goes again under the same id every Late after (at least
        LANDING_AGAIN_MS), and its late line says how to answer, never to hand it up."""
        self.begin()
        self.task["ask"]["landing"] = "a" * 40
        self.assertEqual(len(self.asked(self.tick())), 1, "told once, on time")
        self.late()
        lines = self.tick()
        self.assertEqual(len(self.asked(lines)), 1, "late: the same question again")
        late = [x for x in lines if "is late:" in x]
        self.assertTrue(late and "--land" in late[0] and "hand it up" not in late[0], lines)
        self.assertEqual(self.asked(self.tick()), [], "not again before its next Late after")
        later = self.now() + self.news.LANDING_AGAIN_MS + 1_000
        with self.mock.patch.object(self.news, "now", lambda: later):
            self.assertEqual(len(self.asked(self.tick())), 1, "again, under the same id, a Late after later")
        self.assertEqual(self.task["wait"]["id"], ASK)
        # an ordinary ask keeps its one resend
        dc = __import__("shepherdr_task.delivery_check", fromlist=["step"])
        self.assertFalse(dc.step({}, dc.TYPED, idle=True, queued=False, at=10 ** 9, retold=1)[1])
        self.assertTrue(dc.step({}, dc.TYPED, idle=True, queued=False, at=10 ** 9, retold=1, every=5)[1])
        self.assertFalse(dc.step({}, dc.TYPED, idle=True, queued=False, at=4, retold=1, every=5)[1])

    def test_a_landing_decision_waits_queued_while_its_assistant_is_gone_and_goes_when_one_is_back(self):
        """#1116 review: its Assistant closed before answering: the request stays queued under its id (never dropped,
        never a second copy), the wait shows its cause, and the next Assistant of its space gets it."""
        import json
        self.begin()
        self.task["ask"]["landing"] = "a" * 40
        self.tick()
        self.late()
        self.hc = {}   # its Assistant's terminal is gone
        with self.mock.patch.object(self.news, "news_send", lambda *a, **k: False):
            self.tick()
            self.tick()
        self.assertEqual(self.task["wait"]["check"]["found"], "no-assistant")
        with open(self.news.NEWS) as f:
            queued = [x for x in json.load(f)["outbox"] if x.get("ask") == ASK and x.get("retry")]
        self.assertEqual(len(queued), 1, "queued once under its id, kept while nobody can take it")
        self.hc = {"asst-1": IDLE}   # an Assistant again
        self.assertEqual(len(self.asked(self.tick())), 1, "it goes to the Assistant that is back")
        self.assertEqual(self.task["wait"]["id"], ASK)

    def test_a_retry_lost_before_it_went_is_queued_again(self):
        self.begin()
        self.tick()
        self.late()
        self.hc = {"asst-1": WORKING}
        self.tick()  # at work: nothing yet
        self.hc = {"asst-1": IDLE}
        with self.mock.patch.object(self.news, "news_send", lambda *a, **k: False):
            self.tick()  # queued, and not typed in
        import json
        with open(self.news.NEWS) as f:
            state = json.load(f)
        self.assertEqual([x.get("retry") for x in state["outbox"] if x.get("ask") == ASK], [True])
        state["outbox"] = []  # lost: the outbox's save failed
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.assertEqual(len(self.asked(self.tick())), 1, "queued again and sent")
        self.assertEqual(self.asked(self.tick()), [])
        self.assertEqual(self.task["wait"]["id"], ASK, "the same wait, under the same id")

    def test_an_assistant_at_work_gets_no_resend_yet(self):
        self.begin()
        self.tick()
        self.hc = {"asst-1": WORKING}
        self.late()
        self.assertEqual(self.asked(self.tick()), [])
        self.assertNotIn("retry", self.task["wait"]["check"])
        self.hc = {"asst-1": IDLE}
        self.assertEqual(len(self.asked(self.tick())), 1, "sent again once it rests")

    def test_behind_the_developers_words_it_is_held_and_said(self):
        self.begin()
        self.typing = "input"
        self.tick()
        self.late()
        self.tick()
        chk = self.task["wait"]["check"]
        self.assertEqual(chk["found"], "developer-typing")
        self.assertNotIn("retry", chk)

    def test_a_task_in_space_null_finds_its_assistant_again(self):
        """#965's live case: never told, its Assistant idle. Its space is read again from the Assistant that started
        it (its agent's parent), kept, and its question goes there."""
        self.begin(space="null")
        lines = self.tick()
        self.assertEqual(self.task["space"], "sp1")
        self.assertEqual(len(self.asked(lines)), 1)
        self.assertEqual(self.sent[0][0], "asst-1")

    def test_its_starting_assistant_ended_and_replaced_its_space_is_still_found(self):
        """Review round 1: the Assistant that started it has ended (its labels outlast it); a new one runs in its
        space. The task gets its space back and its question reaches the new one."""
        self.begin(space="null")
        self.task["agents"][0]["parent"] = "asst-0"
        self.hc["asst-0"] = {"state": "ended", "labels": {"shepherdr.space": "sp1"}}
        lines = self.tick()
        self.assertEqual(self.task["space"], "sp1")
        self.assertEqual(len(self.asked(lines)), 1)
        self.assertEqual(self.sent[0][0], "asst-1")

    def test_with_its_assistant_gone_another_task_it_started_names_the_space(self):
        from shepherdr_task.launch import space_of_parent
        t = {"space": "null", "agents": [{"parent": "asst-0"}]}
        sibling = {"space": "sp1", "agents": [{"parent": "asst-0"}]}
        stranger = {"space": "sp9", "agents": [{"parent": "asst-7"}]}
        self.assertEqual(space_of_parent(t, get=lambda a: None, tasks=[t, stranger, sibling]), "sp1")
        self.assertIsNone(space_of_parent(t, get=lambda a: None, tasks=[t, stranger]), "never a guess")

    def test_a_line_left_in_space_null_moves_on_a_later_pass(self):
        """The task's space was found and saved, the outbox's save lost: its line still says "null". It moves."""
        self.begin()
        self.tick()
        self.late()
        with self.mock.patch.object(self.news, "news_send", lambda *a, **k: False):
            self.tick()
        import json
        with open(self.news.NEWS) as f:
            state = json.load(f)
        for x in state["outbox"]:
            x["space"] = "null"
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.hc = {"asst-1": WORKING}  # no new retry now: only the line moved can reach it
        self.assertEqual(len(self.asked(self.tick())), 1)
        self.assertEqual(self.sent[0][0], "asst-1")


class HeldBehindTypedWords(unittest.TestCase):
    """#965's second live case: the developer's own "whats the status?" sat unsent in an Assistant's message box, and
    every message to it waited behind it, unseen. Each pass now marks such an agent (its label, since when, which its
    chat shows) and unmarks it once the words are gone. Nothing is typed into it or cleared. hc is never run."""

    def setUp(self):
        from unittest import mock
        import shepherdr_task.news as news
        self.news, self.mock = news, mock
        self.labels = []
        self.box = {}
        for name, value in (("_label", lambda a, v: self.labels.append((a, v))),
                            ("typing", lambda a, k=None, there=None: self.box.get(a))):
            p = mock.patch.object(news, name, value)
            p.start()
            self.addCleanup(p.stop)
        news._behind.clear()

    def test_a_send_refused_for_typed_words_marks_it_once_and_unmarks_it_after(self):
        news, state = self.news, {}
        self.box["asst-1"] = "input"
        with self.mock.patch.object(news, "hc_json", lambda *a: {"state": "live"}), \
                self.mock.patch.object(news, "front", lambda k: "agent"):
            self.assertFalse(news.news_send("asst-1", "news"))
        news.held_marks(state, at=100)
        self.assertEqual((self.labels, state["behind"]), ([("asst-1", 100)], {"asst-1": 100}))
        # a later pass that sent it nothing reads its box again: still there, still marked, its since kept
        news.held_marks(state, at=200)
        self.assertEqual((self.labels, state["behind"]), ([("asst-1", 100)], {"asst-1": 100}))
        # the words sent or cleared: the mark goes
        self.box.pop("asst-1")
        news.held_marks(state, at=300)
        self.assertEqual((self.labels[-1], state["behind"]), (("asst-1", ""), {}))

    def test_a_label_write_that_failed_is_tried_again(self):
        news, state = self.news, {}
        self.box["asst-1"] = "input"

        def fails(a, v):
            raise RuntimeError("hc label failed")
        with self.mock.patch.object(news, "_label", fails):
            news.behind("asst-1")
            news.held_marks(state, at=100)
        self.assertEqual(state["behind"], {}, "not kept as marked")
        news.behind("asst-1")
        news.held_marks(state, at=200)
        self.assertEqual((self.labels, state["behind"]), ([("asst-1", 200)], {"asst-1": 200}))

    def test_a_dialog_or_a_question_is_no_typed_words(self):
        news = self.news
        self.box["asst-1"] = "dialog"
        with self.mock.patch.object(news, "hc_json", lambda *a: {"state": "live"}), \
                self.mock.patch.object(news, "front", lambda k: "agent"):
            self.assertFalse(news.news_send("asst-1", "news"))
        news.held_marks({}, at=1)
        self.assertEqual(self.labels, [])


if __name__ == "__main__":
    unittest.main()
