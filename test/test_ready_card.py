"""A hand-in its review didn't clear says so on its Ready card and offers Review again (dmalis/shepherdr#673).

On test_review_records' real git worktree and reviewer fakes (its setUp and helpers, reused as class attributes so its
own tests don't run twice here): the card's line from the task's own record, the merge it holds, and the person's
Review again through #617's person-only path."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import inspect
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_review_records as trr  # noqa: E402  (its classes are read, never imported by name: they'd run here too)
from herdr_task import commands, ready_card, review_risk  # noqa: E402
# imported here, never first inside a test: a module imported while a test fakes news.send_or_hold or commands.workers
# keeps the fake for good (`from .news import send_or_hold`), and later test files' sends go nowhere
from herdr_task import cli, link, news, overrides, review_without  # noqa: E402,F401
from herdr_task.base import Fail  # noqa: E402

_R = trr.ReviewedStartsAndRecords
FINDINGS = ("Must fix:\n1. major: the login still says broken on retry, after the second try.\n"
            "2. major: the error page keeps the old words.\nFollow-up:\n- minor: a typo.\nRisky change: no\nVerdict: must fix")


class TheCardsLine(unittest.TestCase):
    setUp, git, commit, reviewed, answer = _R.setUp, _R.git, _R.commit, _R.reviewed, _R.answer

    def refuse(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed()
        return a

    def test_an_unreviewed_hand_in_names_the_commit_and_holds_its_merge(self):
        a = self.refuse()
        self.reviewed(without="Ready without review")
        self.task["head"] = a
        self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "ask")
        self.assertEqual(self.task["risk_held"], {"head": a, "why": f"Not reviewed: its reviewer stopped with an error on {a[:7]}.",
                                                  "again": "unreviewed"})
        self.assertEqual(review_risk.card_words(self.task), f"Not reviewed: its reviewer stopped with an error on {a[:7]}.")

    def test_an_earlier_verdicts_risk_comes_along_in_one_line(self):
        a = self.commit("first")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "Must fix:\n1. major: x.\nRisky change: yes, it rewrites the **login** "
                                                      "store\nVerdict: must fix")
        self.reviewed()
        b = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed()
        self.reviewed(without="Ready without review")
        self.task["head"] = b
        review_risk.policy(self.store, self.task, "auto")
        self.assertEqual(self.task["risk_held"]["why"], f"Not reviewed: its reviewer stopped with an error on {b[:7]}. An "
                                                        "earlier review flagged a risk: it rewrites the login store.")
        self.assertNotEqual(a, b)

    def test_rounds_used_with_a_must_fix_open_says_so_and_waits_for_the_person(self):
        a = self.commit("first")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], FINDINGS)
        self.reviewed()
        self.rounds = 1   # all used: ready takes the fix no reviewer read
        b = self.commit("fixed")
        self.task["head"] = b
        self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "ask", "never merged as if it were reviewed")
        self.assertEqual(self.task["risk_held"]["again"], "must_fix")
        self.assertEqual(self.task["risk_held"]["why"], "Reviewed once, 2 must-fixes still open: major: the login still "
                                                        "says broken on retry, after the second try.")
        self.assertLessEqual(len(self.task["risk_held"]["why"]), 200, "the service keeps a line's first 200 characters")
        # on the very commit it found it on, ready refuses it already: nothing for the card
        self.task["head"] = a
        self.assertNotIn("again", self.task.get("risk_held") or {} if review_risk.policy(self.store, self.task, "auto") else {})

    def test_a_clear_last_round_holds_nothing(self):
        self.commit("first")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "Must fix: none.\nRisky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.task["head"] = self.commit("more")
        self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "auto")
        self.assertNotIn("risk_held", self.task)


class TheFindingsList(unittest.TestCase):
    def test_must_fix_items_as_reviewer_md_asks_for_them(self):
        self.assertEqual(ready_card.must_fix(FINDINGS), ["major: the login still says broken on retry, after the second try.",
                                                         "major: the error page keeps the old words."])
        self.assertEqual(ready_card.must_fix("**Must fix:** major: one thing\nFollow-up: none\nVerdict: must fix"),
                         ["major: one thing"])
        self.assertEqual(ready_card.must_fix("Must fix: none\nVerdict: must fix"), [])
        self.assertEqual(ready_card.must_fix("Verdict: must fix"), [], "the verdict line is no list")
        self.assertEqual(ready_card.one_line("**a** `b`   c", 80), "a b c")
        self.assertEqual(len(ready_card.one_line("x" * 300, 110)), 110)


class ReviewAgain(unittest.TestCase):
    """The person's Review again: one round through #617's person-only path, back to work, its worker told; never an
    agent's."""
    setUp_, git, commit, reviewed, answer = _R.setUp, _R.git, _R.commit, _R.reviewed, _R.answer
    refuse = TheCardsLine.refuse

    def setUp(self):
        self.setUp_()
        self.labels, self.sent, self.out = {}, [], []
        self.live = [{"address": "w1"}]
        from herdr_task import feedback_page, launch, news, output, store
        for obj, name, value in ((launch, "caller_labels", lambda: self.labels), (store, "open_store", lambda args, **kw: self.store),
                                 (output, "say", lambda args, v, text=None: self.out.append((v, text))),
                                 (output, "view", lambda s, t, **kw: {}), (commands, "workers", lambda s, t: self.live),
                                 (news, "send_or_hold", lambda address, text, how="send": self.sent.append((address, text)) or "sent"),
                                 (feedback_page, "in_agent_terminal", lambda: False)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def press(self):
        ready_card.cmd_review_again(argparse.Namespace(id="SHEP-1", json=False, folder=None))
        return self.out[-1]

    def hand_in_unreviewed(self, rounds):
        a = self.refuse()
        self.reviewed(without="Ready without review")
        self.task["head"], self.task["state"] = a, "ready"
        self.rounds = rounds
        with mock.patch.object(commands, "rounds_used", lambda t: 1 + int(t.get("review_rounds_added") or 0)):
            review_risk.policy(self.store, self.task, "auto")
        return a

    def test_only_the_person_presses_it(self):
        self.hand_in_unreviewed(rounds=2)
        for labels in ({"herdr.role": "coordinator"}, {"herdr.role": "worker", "herdr.task": "f#1"}, {"herdr.role": "reviewer"}):
            self.labels = labels
            with self.assertRaises(Fail) as e:
                self.press()
            self.assertIn("Only the person", str(e.exception))
        self.assertEqual(self.task["state"], "ready", "nothing moved")
        self.assertIn("review_without", self.task)

    def test_unreviewed_with_rounds_left_starts_the_same_reviewer_again(self):
        self.hand_in_unreviewed(rounds=2)
        v, text = self.press()
        self.assertEqual((v["again"], v["added"]), ("unreviewed", False), "the refused start used no round")
        self.assertEqual(self.task["state"], "running")
        for k in ("review_without", "waits_why"):
            self.assertNotIn(k, self.task)
        # the merge hold stands until the next hand-in is judged again: the same unreviewed commit never merges on its own
        a = self.task["head"]
        self.assertEqual(review_risk.merge_hold(self.task, a), review_risk.HELD)
        self.assertEqual(review_risk.merge_hold(self.task, "other"), review_risk.HELD)
        self.assertIsNone(review_risk.merge_hold(self.task, a, accept=True), "the person's own Accept still merges it")
        self.task["risk_held"] = {"head": a, "why": "x", "again": "unreviewed"}
        [(to, note)] = self.sent
        self.assertEqual(to, "w1")
        self.assertIn('--go-ahead "Review again"', note)
        self.assertIn("never the other CLI", note)
        # the worker's reviewed with those words starts it again
        self.reviewed(go_ahead="Review again")
        self.assertEqual(self.task["review_launches"][-1]["state"], "running")

    def test_rounds_used_adds_one_through_the_persons_path(self):
        with mock.patch.object(commands, "rounds_used", lambda t: 1 + int(t.get("review_rounds_added") or 0)):
            self.hand_in_unreviewed(rounds=1)
            v, text = self.press()
        self.assertTrue(v["added"])
        self.assertEqual(self.task["review_rounds_added"], 1)
        self.assertEqual(self.task["round_grants"][-1]["by"], "person")
        self.assertIn("2 rounds now", text)

    def test_nothing_to_review_again_on_an_ordinary_ready_card(self):
        self.task["state"] = "ready"
        with self.assertRaises(Fail) as e:
            self.press()
        self.assertIn("nothing to review again", str(e.exception))

    def test_no_agent_running_keeps_the_message(self):
        from herdr_task import news
        self.hand_in_unreviewed(rounds=2)
        kept = []
        with mock.patch.object(news, "send_or_hold", lambda *a, **k: news.NO_AGENT), \
                mock.patch.object(news, "hold", lambda address, text, how, task=None: kept.append(address)):
            v, text = self.press()
        self.assertEqual(kept, ["w1"])
        self.assertIn("once it is restarted", text)

    def test_a_stopped_worker_gets_it_when_the_task_restarts(self):
        from herdr_task import news
        self.hand_in_unreviewed(rounds=2)
        self.live, kept = [], []
        with mock.patch.object(news, "hold", lambda address, text, how, task=None: kept.append((address, task, text))):
            v, text = self.press()
        [(address, task, note)] = kept
        self.assertEqual((address, task), (f"task:{self.store.key(self.task)}", self.store.key(self.task)), "kept for the task's next agent (news.take_kept)")
        self.assertIn('--go-ahead "Review again"', note)
        self.assertIn("once it is restarted", text)
        self.assertEqual(self.sent, [])

    def assistant_more(self, n=1, who='assistant'):
        """the Assistant's review-more on the held card: its settings let it add n rounds, its task's questions are who's"""
        from herdr_task import overrides, review_decide
        self.labels = {"herdr.role": "coordinator"}
        with mock.patch.object(commands, "rounds_used", lambda t: 1 + int(t.get("review_rounds_added") or 0)), \
                mock.patch.object(overrides, "allowance", lambda s, t: (n, None)), \
                mock.patch.object(review_decide, "route", lambda s, t: who), \
                mock.patch.object(commands, "caller_labels", lambda: self.labels):
            commands.cmd_review_more(argparse.Namespace(id="SHEP-1", json=False, folder=None, why=None))
        return self.out[-1]

    def held_used_up(self):
        """a Ready card held with a must-fix still open, its one round used"""
        self.commit("first")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], FINDINGS)
        self.reviewed()
        self.rounds = 1
        self.task["head"], self.task["state"] = self.commit("fixed"), "ready"
        self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "ask")
        self.assertEqual(self.task["risk_held"]["again"], "must_fix")

    def test_the_assistants_review_more_takes_the_same_path_within_its_settings(self):
        """Found live: a held Ready card said review-more had nothing to decide, though the settings let it add rounds."""
        self.held_used_up()
        v, text = self.assistant_more(n=1)
        self.assertTrue(v["added"])
        self.assertEqual(self.task["review_rounds_added"], 1)
        g = self.task["round_grants"][-1]
        self.assertEqual((g["by"], g["n"], g["of"]), ("assistant", 1, 1))
        self.assertTrue(g["for"].startswith("ready:"), "one per hand-in")
        self.assertEqual(self.task["state"], "running")
        self.assertIn("added by you (1 of 1)", text)
        [(to, note)] = self.sent
        self.assertIn("Your Assistant asked for another review", note)
        self.assertNotIn("--go-ahead", note, "a must-fix round, never a retry after an error")
        a = self.task["head"]
        self.assertEqual(review_risk.merge_hold(self.task, a), review_risk.HELD, "the merge hold stands, as with the button")

    def test_past_the_settings_the_card_stays_the_persons(self):
        for n, who, words in ((0, "assistant", "let you add no review round"), (1, "person", "questions are the person's")):
            self.setUp()
            self.held_used_up()
            with self.assertRaises(Fail) as e:
                self.assistant_more(n=n, who=who)
            self.assertIn(words, str(e.exception))
            self.assertIn("press Review again there", str(e.exception))
            self.assertEqual(self.task["state"], "ready", "nothing moved")
            self.assertNotIn("review_rounds_added", self.task)
            self.assertEqual(self.sent, [])

    def test_never_a_retry_after_a_reviewer_error(self):
        """Round 2: an unreviewed hand-in's reviewer ended in an error (maybe its provider refusing it): starting it again
        is the person's alone, whatever the Assistant's rounds allow"""
        with mock.patch.object(commands, "rounds_used", lambda t: 1 + int(t.get("review_rounds_added") or 0)):
            self.hand_in_unreviewed(rounds=1)
        with self.assertRaises(Fail) as e:
            self.assistant_more(n=3)
        self.assertIn("only the person starts it again", str(e.exception))
        self.assertEqual((self.task["state"], self.sent), ("ready", []), "nothing moved, nothing sent")
        self.assertNotIn("review_rounds_added", self.task)
        self.assertIn("review_without", self.task, "the person's hand-in without review stands")

    def test_a_held_message_is_kept_by_the_tasks_key(self):
        """Round 2: a live worker whose input holds unsent words: held by the task's key too, so it outlives the
        terminal (news.held_pass keeps a task's held messages when its terminal is gone)"""
        from herdr_task import news
        self.hand_in_unreviewed(rounds=2)
        held = {"w1": [{"text": "someone else's", "how": "send"}]}

        @contextlib.contextmanager
        def store():
            yield held

        def hold(address, text, how="send"):
            held.setdefault(address, []).append({"text": text, "how": how})
            return "held"
        with mock.patch.object(news, "send_or_hold", hold), mock.patch.object(news, "held_messages", store):
            v, text = self.press()
        self.assertEqual([x.get("task") for x in held["w1"]], [None, self.store.key(self.task)], "only its own")
        self.assertEqual(v["delivered"], "queued")
        self.assertIn("waits", text)
        self.assertEqual(list(inspect.signature(news.send_or_hold).parameters), ["address", "text", "how"],
                         "as fork/tests/test_held_there.py pins it")
        self.assertIn('held.setdefault(address, []).append(held_item(text, how', inspect.getsource(news.hold))

    def test_a_refused_send_is_kept_not_lost(self):
        from herdr_task import news
        self.hand_in_unreviewed(rounds=2)
        kept = []
        with mock.patch.object(news, "send_or_hold", lambda *a, **k: None), \
                mock.patch.object(news, "hold", lambda address, text, how, task=None: kept.append((address, task))):
            v, text = self.press()
        self.assertEqual(kept, [("w1", self.store.key(self.task))])
        self.assertEqual((v["told"], v["delivered"]), (None, "queued"))
        self.assertIn("is kept", text)

    def test_one_per_hand_in(self):
        self.held_used_up()
        h = self.task["risk_held"]["head"]
        self.task["round_grants"] = [{"by": "person", "for": f"ready:{h}"}]
        with self.assertRaises(Fail) as e:
            self.assistant_more(n=2)
        self.assertIn("already has a round added for this hand-in", str(e.exception))

    def test_the_seams_it_relies_on(self):
        """#673 pins: #617's add_round and its person-only plan, back_to_work, review_without's record, the CLI's verb."""
        import inspect
        self.assertEqual(list(inspect.signature(commands.add_round).parameters), ["s", "t", "labels", "wait", "why", "grant"])
        self.assertIn("ready_card.takes_more(args, labels)", inspect.getsource(commands.cmd_review_more))
        self.assertTrue(callable(overrides.allowance) and callable(overrides.assistant_grants) and callable(overrides.grants))
        self.assertIn("ready_card.hold(s, t, head, rec)", inspect.getsource(review_risk.policy))
        self.assertTrue(callable(commands.back_to_work) and callable(review_without.holds) and callable(overrides.kind))
        self.assertIn("review-again", link.ACTIONS)
        self.assertIn('"review-again", ready_card.cmd_review_again', inspect.getsource(cli))
        # to another machine, from an agent's terminal: refused before anything is sent (its labels can't go along)
        from herdr_task import feedback_page
        with mock.patch.object(feedback_page, "in_agent_terminal", lambda: True):
            self.assertIn("Nothing was sent", overrides.refusal(["--on", "mini", "review-again", "1"]))
        self.assertIsNone(overrides.refusal(["--on", "mini", "review-again", "1"]), "the person's app: it goes")


class AHandInFromBefore(unittest.TestCase):
    """A Ready card held unreviewed before #673 (risk_held without "again"): the tick gives it the line and Review again."""
    setUp, git, commit, reviewed, answer = _R.setUp, _R.git, _R.commit, _R.reviewed, _R.answer
    refuse = TheCardsLine.refuse

    def test_the_tick_upgrades_it_once(self):
        a = self.refuse()
        self.reviewed(without="Ready without review")
        self.task.update(head=a, state="ready", risk_checked=a, risk_held={"head": a, "why": "Not reviewed: handed in without review."}, waits_why="Not reviewed: handed in without review.")
        ready_card.upgrade(self.store, self.task)
        self.assertEqual(self.task["risk_held"]["again"], "unreviewed")
        self.assertEqual(ready_card.again_of(self.task), "unreviewed")
        self.assertEqual(self.task["waits_why"], f"Not reviewed: its reviewer stopped with an error on {a[:7]}.")
        # one held for another reason (a risk line) is looked at once, and keeps its words
        self.task.update(risk_held={"head": a, "why": "Waits: risky."}, waits_why="Waits: risky.")
        self.task.pop("review_without")
        ready_card.upgrade(self.store, self.task)
        self.assertEqual(self.task["risk_held"], {"head": a, "why": "Waits: risky.", "again": None})
        self.assertEqual(self.task["waits_why"], "Waits: risky.")
        self.assertIsNone(ready_card.again_of(self.task))

    def test_the_tick_calls_it(self):
        import inspect
        from herdr_task import tick
        self.assertIn("ready_card.upgrade(s, t)", inspect.getsource(tick.tick_turn))


del _R  # its tests run in test_review_records only


if __name__ == "__main__":
    unittest.main()

