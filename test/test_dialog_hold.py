"""Messages held while a dialog is open: a message never shows as delivered while its agent can't read it.

The Assistant's Claude Code opened its own dialog ("Teach auto mode about your environment?") while hc said idle; the
next message was typed into it and counted as gone in, never read. Every send to an agent now reads its screen right
before (only read, nothing pressed: news.typing -> "dialog"): while its own dialog is open the message is held, the
overdue row says it is not delivered and waits on a dialog only the person may answer (since when it was held), and it
goes once the dialog is gone, once. And a worker's typed ask: its delivery to its Assistant is recorded under its id,
and `shepherdr-task wait-for <that id>` says queued, then delivered, and returns the answer.

Fake screens and a fake hc; hc send is a stand-in that records what went. No real core."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import ask_wait, helper_wait, machines, news, overdue, store  # noqa: E402

RULE = "─" * 40 + "\n"
# Claude Code's own dialog, its status idle: the one that swallowed the person's message
TEACH = ("● Done.\n\n" + RULE + " Teach auto mode about your environment?\n\n ❯ 1. Yes\n   2. No, don't ask again\n\n"
         " Enter to confirm · Esc to cancel\n")
IDLE = "● Done.\n\n" + RULE + "❯ \x1b[2mTry \"refactor <filepath>\"\x1b[22m\n" + RULE


class SendsWaitOnItsOwnDialog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.k = {"address": "t3", "state": "live", "turn": 4, "status": {"app": "claude-code", "state": "idle"},
                  "foreground": {"name": "claude"},
                  "labels": {"shepherdr.role": "coordinator", "shepherdr.agent": "claude", "shepherdr.coordinator.space": "shop"}}
        self.screen, self.sent, self.keys = TEACH, [], []

        self.after_send = None

        def run(argv, **kw):
            if argv[:2] == ["hc", "send"]:
                self.sent.append(argv[3])
                if self.after_send:
                    self.screen = self.after_send
            elif argv[:2] == ["hc", "keys"]:
                self.keys.append(argv)
            return types.SimpleNamespace(returncode=0, stdout="{}", stderr="")
        overdue._saw.clear()
        for obj, name, value in ((news, "screen_raw", lambda address, there=None: self.screen),
                                 (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "NEWS", os.path.join(self.tmp, "news.json")),
                                 (news, "hc_json", lambda *a: self.k), (machines, "hc_json", lambda *a: self.k),
                                 (news, "run", run), (news, "guard", lambda *a: None),
                                 (news, "subprocess", types.SimpleNamespace(run=lambda argv, **kw: run(argv), PIPE=None)),
                                 (news, "asking", lambda *a, **k: False),
                                 (store, "store_files", lambda: []), (overdue, "_off", [False])):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def close_it(self):
        """the person answered it in its terminal"""
        self.screen = IDLE

    def test_typing_names_its_own_dialog_and_nothing_else(self):
        self.assertEqual(news.typing("t3", self.k), "dialog")
        self.close_it()
        self.assertIsNone(news.typing("t3", self.k))
        # the person's own numbered words in its input line are still the person writing, not a dialog
        self.screen = RULE + "❯ 1. fix the failing test\n" + RULE
        self.assertEqual(news.typing("t3", self.k), "input")
        # a sign-in's last line
        self.screen = "Login successful.\n\nPress Enter to continue\n"
        self.assertEqual(news.typing("t3", self.k), "dialog")

    def test_news_waits_and_goes_once_it_is_closed(self):
        self.assertFalse(news.news_send("t3", "news line"))
        self.assertEqual((self.sent, self.keys), ([], []))
        self.close_it()
        self.assertTrue(news.news_send("t3", "news line"))
        self.assertEqual(self.sent, ["news line"])

    def test_its_claim_is_asked_only_right_before_the_paste(self):
        """Layer 10d: a recorded try is claimed (unknown) only once every check passed, and never pasted without it."""
        asked = []
        self.assertFalse(news.news_send("t3", "news line", claim=lambda: asked.append(1) or True))
        self.assertEqual((asked, self.sent), ([], []), "a dialog open: no try, so nothing claimed")
        self.close_it()
        self.assertFalse(news.news_send("t3", "news line", claim=lambda: asked.append(1) or False))
        self.assertEqual((asked, self.sent), ([1], []), "a claim that couldn't be kept: nothing pasted")
        self.assertTrue(news.news_send("t3", "news line", claim=lambda: asked.append(2) or True))
        self.assertEqual((asked, self.sent), ([1, 2], ["news line"]))

    def test_a_claimed_try_whose_hc_never_started_is_not_sent(self):
        """The review's first blocker: hc couldn't be launched after the claim: nothing reached the agent, so it is
        said not sent (the caller moves the claim back to owed), never left as a try that may have gone."""
        self.close_it()

        def no_hc(argv, **kw):
            raise BlockingIOError("can't fork")
        with mock.patch.object(news, "subprocess", types.SimpleNamespace(run=no_hc, PIPE=None)):
            self.assertFalse(news.news_send("t3", "news line", claim=lambda: True))
            with self.assertRaises(OSError, msg="unclaimed sends fail as before"):
                news.news_send("t3", "news line")

    def test_an_exited_agents_restart_with_it_is_claimed_first(self):
        """The review's second blocker: its agent exited (a shell in front), and the notice would start it again as
        its first message: the try is claimed before that handoff, so a pass that dies after it never hands it again,
        and a claim that can't be kept hands nothing over."""
        self.close_it()
        order = []
        shell = dict(self.k, foreground={"name": "bash"})
        with mock.patch.object(news, "hc_json", lambda *a: shell), \
                mock.patch.object(news, "not_typed", lambda *a, **k: order.append("handed") or "restarted:t9"):
            self.assertEqual(news.news_send("t3", "news line", claim=lambda: order.append("claim") or True), "restarted")
            self.assertEqual(order, ["claim", "handed"])
            self.assertFalse(news.news_send("t3", "news line", claim=lambda: order.append("refused") and False))
            self.assertEqual(order, ["claim", "handed", "refused"], "no claim kept: nothing handed over")

    def test_the_persons_reply_is_held_not_delivered_then_goes_once(self):
        self.assertEqual(news.person_send("t3", "and the next step"), "held")
        self.assertEqual(self.sent, [])
        self.held_then_once("and the next step")

    def test_an_agents_message_is_held_not_delivered_then_goes_once(self):
        self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
        self.assertEqual(self.sent, [])
        self.held_then_once("a task's note")

    def test_tell_says_why_it_waits(self):
        self.assertEqual(machines._held_why("t3"), machines.HELD_WHY["dialog"])
        self.assertIn("only the person may answer", machines.HELD_WHY["dialog"])

    def test_words_about_a_dialog_above_its_input_line_are_no_dialog(self):
        # review round 1: its last answer quotes a trust screen; its own input line is out under it, so nothing waits
        self.screen = ("● It asked: Do you trust the files in this folder?\n  ❯ 1. Yes, I trust this folder\n"
                       "    2. No, exit\n  Enter to confirm · Esc to cancel\n\n" + IDLE)
        self.assertFalse(news.dialog_open(self.screen, self.k))
        self.assertIsNone(news.typing("t3", self.k))
        self.assertTrue(news.news_send("t3", "news line"))

    def test_a_dialog_the_first_batch_opened_holds_the_next(self):
        # review round 1: the held news went, and its dialog opened right after; the held message waits in its place
        news.hold("t3", "held news", how="news")
        news.hold("t3", "a task's note")
        self.close_it()
        self.after_send = TEACH
        news.held_pass({})
        self.assertEqual(self.sent, ["held news"])
        with open(news.HELD) as f:
            self.assertEqual([x["text"] for x in json.load(f)["t3"]], ["a task's note"])
        self.after_send = None
        self.close_it()
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, ["held news", "a task's note"])
        self.assertEqual(self.keys, [])

    def test_a_typed_ask_held_on_its_dialog_is_delivered_when_the_held_pass_types_it(self):
        # review round 1: an ask's line the held queue typed in counts as delivered, under its id
        line = (f'<shepherdr-news task="shop#7" event="waiting" needs="reply" wait="{ASK}" ask="typed">'
                'Rename the flag or keep it?</shepherdr-news>')
        news.hold("t3", line, how="news")
        news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertIsNone(ask_wait.told_at(ASK))
        self.close_it()
        with mock.patch.object(news, "now", lambda: 7000):
            news.held_pass({})
        self.assertEqual(self.sent, [line])
        self.assertEqual(ask_wait.told_at(ASK), 7000)

    def held_then_once(self, words):
        with open(news.HELD) as f:
            at = json.load(f)["t3"][0]["at"]
        # its dialog still open: the pass sends nothing and says why, since when it was held
        news.held_pass({})
        self.assertEqual((self.sent, self.keys), ([], []))
        rows = overdue.of_held({})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["since"], at)
        self.assertTrue(rows[0]["cause"].startswith("not delivered: it waits on its own dialog"), rows[0])
        self.assertIn("only you may answer", rows[0]["cause"])
        # closed: it goes with the next pass, once; later passes send nothing more
        self.close_it()
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, [words])
        self.assertEqual(self.keys, [])


ASK = "0123456789abcdef"


class AnAskFromQueuedToAnswered(unittest.TestCase):
    """An ask to a busy Assistant waits in the news outbox under its id; once its line goes, the delivery is recorded
    under the same id, and wait-for returns its answer."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.task = {"id": 7, "title": "Rename the flag", "ask": {"id": ASK, "q": "Rename the flag or keep it?", "at": 1}}
        self.news_file = os.path.join(self.tmp, "news.json")
        self.save_news({})
        for obj, name, value in ((news, "NEWS", self.news_file), (store, "store_files", lambda: ["/tasks/shop.json"]),
                                 (store, "read_list", lambda p: {"tasks": [self.task]}),
                                 (ask_wait, "say", lambda text: self.said.append(text))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.said = []

    def save_news(self, state):
        with open(self.news_file, "w") as f:
            json.dump(state, f)

    def deliver(self, got, at=5000):
        line = {"text": f'<shepherdr-wait id="{ASK}">Rename the flag or keep it?</shepherdr-wait>', "ask": ASK, "wait": ASK,
                "space": "shop"}
        ask_wait.told([line, {"text": "other news"}], got, at)

    def test_an_assistant_started_again_with_it_is_delivered_once_it_takes_it_up(self):
        # review round 1: its Assistant had exited and was started again with the ask as its first message; at its
        # start screen (a trust prompt, nothing read yet) the ask is still queued, and delivered once it works on it
        self.deliver("restarted")
        self.assertEqual(ask_wait.look(ASK)["state"], "queued")
        k = {"state": "live", "turn": 0, "status": {"state": "idle"}}
        ask_wait.confirm(6000, get=lambda a: k, coordinator=lambda space: "t9" if space == "shop" else None)
        self.assertEqual(ask_wait.look(ASK)["state"], "queued")
        k["status"]["state"] = "working"
        ask_wait.confirm(6500, get=lambda a: k, coordinator=lambda space: "t9" if space == "shop" else None)
        self.assertEqual((ask_wait.look(ASK)["state"], ask_wait.told_at(ASK)), ("delivered", 6500))

    def test_held_or_refused_is_not_delivered(self):
        self.deliver("held")
        self.deliver(False)
        self.assertEqual(ask_wait.look(ASK)["state"], "queued")

    def test_queued_while_its_assistant_cant_take_it_then_delivered_by_the_same_id(self):
        self.assertEqual(ask_wait.look(ASK)["state"], "queued")
        self.deliver(False)  # busy: nothing went
        self.assertEqual(ask_wait.look(ASK)["state"], "queued")
        self.deliver(True)
        got = ask_wait.look(ASK)
        self.assertEqual((got["state"], got["wait"], got["told_at"], got["task"]), ("delivered", ASK, 5000, "shop#7"))
        self.deliver(True)  # told again later (a conflict put it back): its first delivery stays
        self.assertEqual(ask_wait.told_at(ASK), 5000)

    def wait_for(self, then=None, timeout=5, mine="shop#7"):
        """shepherdr-task wait-for <ask id>, as the asking worker; then(): what happens on its first pause"""
        ticks = [0.0]

        def sleep(s):
            ticks[0] += s
            if then:
                then()
        out = io.StringIO()
        with mock.patch.object(ask_wait.time, "monotonic", lambda: ticks[0]), mock.patch.object(ask_wait.time, "sleep", sleep), \
                mock.patch("shepherdr_task.asks.caller", lambda: {"shepherdr.task": mine}), contextlib.redirect_stdout(out):
            code = helper_wait.cmd_wait_for(argparse.Namespace(name=ASK, timeout=timeout))
        return code, json.loads(out.getvalue())

    def test_wait_for_says_queued_then_delivered_and_returns_the_answer(self):
        def answered():
            if "told_at" not in (ask_wait.look(ASK) or {}):
                return self.deliver(True)
            self.task["ask"]["outcome"] = {"how": "answered", "at": 9000}
            self.task["said_to"] = [{"at": 9000, "how": "answer", "by": "assistant", "wait": ASK, "words": "Keep it."}]
        code, got = self.wait_for(answered)
        self.assertEqual(code, 0)
        self.assertEqual((got["state"], got["answer"], got["why"]), ("answered", "Keep it.", "done"))
        self.assertEqual(got["answered_at"], 9000, "when its answer was saved")
        said = "\n".join(self.said)
        self.assertLess(said.index("is queued"), said.index("delivered to your Assistant"))

    def test_wait_for_times_out_with_exit_3_and_refuses_another_tasks_ask(self):
        code, got = self.wait_for(timeout=3)
        self.assertEqual((code, got["why"], got["state"]), (3, "timeout", "queued"))
        with self.assertRaises(Exception):
            self.wait_for(mine="shop#8")

    def woken(self, then=None):
        """The asking worker's terminal t26 gets a message during its first pause (herdr-core's wait on it says so)."""
        def hc(*args):
            if args[0] == "get":
                return None
            if then:
                then()
            return {"ended": False, "reason": "message", "from": None}
        return mock.patch.object(helper_wait, "hc", hc), mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"})

    def test_a_message_ends_the_ask_wait_at_once(self):
        # dmalis/shepherdr#1144: the person's words or news end a 9-minute wait for an answer well before its limit
        hc, env = self.woken()
        with hc, env:
            code, got = self.wait_for(timeout=540)
        self.assertEqual((code, got["why"], got["state"]), (3, "message", "queued"))

    def test_the_answer_typed_to_it_ends_the_wait_as_done(self):
        def answered():
            self.task["ask"]["outcome"] = {"how": "answered", "at": 9000}
            self.task["said_to"] = [{"at": 9000, "how": "answer", "by": "assistant", "wait": ASK, "words": "Keep it."}]
        hc, env = self.woken(answered)
        with hc, env:
            code, got = self.wait_for(timeout=540)
        self.assertEqual((code, got["why"], got["answer"]), (0, "done", "Keep it."))

    def test_wait_for_an_ask_that_closed_unanswered(self):
        self.task["ask"]["outcome"] = {"how": "moved-on", "at": 9000}
        code, got = self.wait_for()
        self.assertEqual((code, got["state"], got["how"]), (4, "closed", "moved-on"))


if __name__ == "__main__":
    unittest.main()
