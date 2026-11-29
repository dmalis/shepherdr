"""The reviewer's risk line (dmalis/shepherdr#266) and the final check (#5); fork/specs/review-risk-final-check.md.

The same throwaway git repo, fake hc and made-up Codex logs as test_review_records.py's ReviewedStartsAndRecords (its
setUp and helpers reused as class attributes, never subclassed, so its own tests don't run twice)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from herdr_task import review_log, review_records, review_risk  # noqa: E402
import herdr_task.commands as commands  # noqa: E402
from herdr_task.base import Fail  # noqa: E402
import test_review_records  # noqa: E402  (its class reused below, never imported by name: it would run here too)

CLEAR = "Nothing at or above major.\nRisky change: no\nVerdict: nothing to fix"
RISKY = "Nothing at or above major.\nRisky change: yes, it rewrites the database migration\nVerdict: nothing to fix"


class TheRiskLine(unittest.TestCase):
    """#266: read only from the line right above the verdict, as the prompt asks."""

    def test_yes_with_its_reason_and_no(self):
        self.assertEqual(review_log.risk(RISKY), {"risky": True, "why": "it rewrites the database migration"})
        self.assertEqual(review_log.risk(CLEAR), {"risky": False})
        self.assertEqual(review_log.risk("**Risky change:** yes — deletes user data\n**Verdict:** must fix"),
                         {"risky": True, "why": "deletes user data"})

    def test_missing_misplaced_or_quoted_is_none(self):
        self.assertIsNone(review_log.risk("Verdict: nothing to fix"))
        # a finding that quotes the format, the real line forgotten: never a no
        self.assertIsNone(review_log.risk("1. minor: the prompt says `Risky change: no`.\nFollow-up: none.\nVerdict: nothing to fix"))
        self.assertIsNone(review_log.risk("Risky change: no\nNothing more."), "no verdict line: none")

    def test_hold_words(self):
        self.assertIsNone(review_risk.hold_words({"verdict": "clear"}), "a record from before the line holds nothing")
        self.assertIsNone(review_risk.hold_words({"risk": {"risky": False}}))
        self.assertIn("gave no risk line", review_risk.hold_words({"risk": None}))
        self.assertIn("marked it a risky change: x.", review_risk.hold_words({"risk": {"risky": True, "why": "x"}}))


class Base(unittest.TestCase):
    _r = test_review_records.ReviewedStartsAndRecords
    setUp, git, commit, reviewed, answer = _r.setUp, _r.git, _r.commit, _r.reviewed, _r.answer
    del _r

    def refusal(self):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)

    def round(self, words):
        """Commit, start its reviewer, answer, record: the record."""
        self.reviewed()
        self.answer(self.task["review_launches"][-1], words)
        self.reviewed()
        return self.task["reviews"][-1]


class RiskOnTheRecordAndTheMerge(Base):

    def test_the_prompt_asks_for_it_and_the_record_keeps_it(self):
        self.commit("fixed")
        self.reviewed()
        prompt = self.hc.calls[-1][-1]
        self.assertIn("the risk line: the words Risky change and a colon", prompt)
        self.answer(self.task["review_launches"][-1], RISKY)
        v, text = self.reviewed()
        rec = self.task["reviews"][-1]
        self.assertEqual(rec["risk"], {"risky": True, "why": "it rewrites the database migration"})
        self.assertIn("Risky change: yes (it rewrites the database migration): an automatic merge waits for the person.", text)
        self.assertEqual(v.get("risk"), rec["risk"])

    def policy(self, merge="auto"):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return review_risk.policy(self.store, self.task, merge)

    def test_a_clear_change_still_merges_on_its_own(self):
        self.commit("fixed")
        self.round(CLEAR)
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("risk_held", self.task)
        self.assertEqual(self.task["risk_checked"], self.task["head"])

    def test_a_risky_or_unsaid_change_waits_for_the_person(self):
        self.commit("fixed")
        self.round(RISKY)
        self.assertEqual(self.policy("checks"), "ask")
        self.assertIn("database migration", self.task["risk_held"]["why"])
        self.assertEqual(self.policy("ask"), "ask", "Merge ask me first: as before, the card says why")
        self.assertIn("risk_held", self.task, "kept: an earlier Accept never takes a risk on this commit")
        self.commit("again")
        self.round("Fine.\nVerdict: nothing to fix")
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("gave no risk line", self.task["risk_held"]["why"])

    def test_a_known_risk_holds_through_an_unreviewed_fix_and_a_reviewers_no_clears_it(self):
        self.commit("fixed")
        self.round(RISKY)
        self.commit("a last fix no round read")
        self.assertEqual(self.policy("auto"), "ask", "a fix never makes a risky change safe")
        self.round(CLEAR)
        self.assertEqual(self.policy("auto"), "auto", "a re-review of the whole change says no")

    def test_no_reviewer_records_or_review_off_changes_nothing(self):
        self.commit("fixed")
        self.round(RISKY)
        self.rounds = 2
        with mock.patch.object(commands, "review_limits", lambda *a: (False, 2)):
            self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("risk_checked", self.task)
        self.task["review_records"] = False
        self.assertEqual(self.policy("auto"), "auto")

    def test_a_merge_at_another_commit_is_parked_but_an_accept_or_a_restack_merges(self):
        a = self.commit("fixed")
        self.round(CLEAR)
        self.policy("auto")
        self.task["auto_merge"] = "auto"
        self.assertIsNone(review_risk.merge_hold(self.task, a))
        self.assertEqual(review_risk.merge_hold(self.task, "f" * 40), review_risk.HELD)
        self.assertNotIn("auto_merge", self.task)
        self.assertIn("another commit", self.task["waits_why"])
        self.assertTrue(commands.merge_waits(review_risk.HELD), "a wait, never its agent's merge failure")
        # Herdr's own restack of the same reviewed work
        self.task["moved"] = [{"from": a, "to": "e" * 40}]
        with mock.patch.object(commands, "moved_reviewed", lambda t, heads: {"e" * 40} if a in heads else set()):
            self.assertIsNone(review_risk.merge_hold(self.task, "e" * 40))
        # the person's Accept of that commit: a later re-queue of it merges too
        self.assertIsNone(review_risk.merge_hold(self.task, "f" * 40, accept=True))
        self.assertEqual(self.task["risk_checked"], "f" * 40)
        self.assertIsNone(review_risk.merge_hold(self.task, "f" * 40))


class FinalCheck(Base):
    """#5: off changes nothing; on, one more round of the last fix once all rounds are used."""

    def on(self, v=True):
        self.task.setdefault("set", {})["final_check"] = "on" if v else "off"

    def test_off_changes_nothing(self):
        self.rounds = 1
        self.on(False)
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        self.commit("the fix")
        self.assertIsNone(self.refusal(), "all rounds used: ready takes the last fix unreviewed, as before")
        with self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertIn("All 1 review rounds", str(e.exception))

    def test_the_last_round_passed_needs_no_final_check(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round(CLEAR)
        self.assertIsNone(self.refusal())

    def test_it_reviews_the_last_fix_once_and_ready_takes_it_when_clear(self):
        self.rounds = 1
        self.on()
        a = self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        b = self.commit("the fix")
        why = self.refusal()
        self.assertIn("Final check is on", why)
        self.assertIn("one more review", why)
        v, text = self.reviewed()
        self.assertIn("the final check: one more round after all 1, of your last fix", text)
        self.assertTrue(v.get("final"))
        prompt = self.hc.calls[-1][-1]
        self.assertIn("the final check", prompt)
        self.assertIn(f"diff {a}..{b}", prompt, "only the fix")
        self.answer(self.task["review_launches"][-1], CLEAR)
        v, text = self.reviewed()
        rec = self.task["reviews"][-1]
        self.assertEqual((rec["result"], rec.get("final"), rec["head"]), ("report", True, b))
        self.assertEqual(commands.rounds_used(self.task), 1, "recorded like any round, but not one of its rounds")
        self.assertIn("the final check (one more round after all 1) recorded", text)
        self.assertIsNone(self.refusal())
        # never a second one
        self.commit("one more change")
        why = self.refusal()
        self.assertIn("final check (on", why)
        self.assertTrue(self.task.get("review_out"), "Needs you")
        with self.assertRaises(Fail):
            self.reviewed()

    def test_a_must_fix_there_waits_for_the_person_never_ready(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        self.commit("the fix")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: still x.\nRisky change: no\nVerdict: must fix")
        v, text = self.reviewed()
        self.assertIn("The final check found what must be fixed", text)
        self.assertTrue(self.task.get("review_out"))
        why = self.refusal()
        self.assertIn("The final check found what must be fixed", why)
        # the person adds a round (review-more): its reviewer reads the fix; no second final check after it
        self.task.pop("review_out")
        self.rounds = 2
        self.commit("the second fix")
        v, text = self.reviewed()
        self.assertIn("round 2 of 2", text)
        self.assertFalse(v.get("final"))
        self.answer(self.task["review_launches"][-1], CLEAR)
        self.reviewed()
        self.assertIsNone(self.refusal())

    def test_a_restacked_or_carried_final_commit_is_no_new_round(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        b = self.commit("the fix")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], CLEAR)
        self.reviewed()
        with mock.patch.object(commands, "moved_reviewed", lambda t, heads: {"e" * 40} if b in heads else set()):
            self.assertTrue(review_records.passed_for(self.store, self.task, self.wt, "e" * 40))
        self.assertTrue(review_records.passed_for(self.store, self.task, self.wt, "c" * 40, lambda *a: True))


class TheBriefsFinalCheck(unittest.TestCase):

    def test_it_snapshots_its_setting_and_its_own_set_wins(self):
        t = {"mode": "worktree", "review_records": True, "brief_review": {"on": True, "final_check": False}}
        with mock.patch("herdr_task.settings.settings_for", lambda s, sp: {"tasks": {"final_check": True}}):
            self.assertEqual(review_records.final_check(None, t), (False, None), "its brief's, never the live setting")
            t["set"] = {"final_check": "on"}
            self.assertEqual(review_records.final_check(None, t), (True, "task"))
            t.pop("brief_review")
            t.pop("set")
            with mock.patch("herdr_task.settings.by_layer", lambda *a: "all"):
                self.assertEqual(review_records.final_check(None, t), (True, "all"))
        self.assertEqual(review_records.final_check(None, {"mode": "folder", "set": {"final_check": "on"}}), (False, None),
                         "only where its reviewer's records cover it")


if __name__ == "__main__":
    unittest.main()
