"""The reviewer's risk line (dmalis/shepherdr#266) and the final check (#5); docs/specs/review-risk-final-check.md.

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

from shepherdr_task import review_log, review_records, review_risk  # noqa: E402
from cmdspace import commands  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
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
    git, commit, reviewed, answer = _r.git, _r.commit, _r.reviewed, _r.answer

    def setUp(self, _setup=_r.setUp):
        _setup(self)
        # dmalis/shepherdr#730: a task briefed before landing.py: it finishes under its old path (its risk line, the
        # final check), which these tests keep
        self.task["brief_review"] = {"on": True}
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
        self.assertIn("the final check (1 of 2): one more round after all 1, of your last fix", text)
        self.assertTrue(v.get("final"))
        prompt = self.hc.calls[-1][-1]
        self.assertIn("the final check (1 of 2)", prompt)
        self.assertIn(f"diff {a}..{b}", prompt, "only the fix")
        self.answer(self.task["review_launches"][-1], CLEAR)
        v, text = self.reviewed()
        rec = self.task["reviews"][-1]
        self.assertEqual((rec["result"], rec.get("final"), rec["head"]), ("report", True, b))
        self.assertEqual(commands.rounds_used(self.task), 1, "recorded like any round, but not one of its rounds")
        self.assertIn("the final check (1 of 2, one more round after all 1) recorded", text)
        self.assertIsNone(self.refusal())
        # #558: a change after it gets the second, of only that change
        c = self.commit("one more change")
        why = self.refusal()
        self.assertIn("final check 2 of 2, the last", why)
        self.assertFalse(self.task.get("review_out"), "not out of review while a final check is left")
        v, text = self.reviewed()
        self.assertTrue(v.get("final"))
        self.assertIn(f"diff {b}..{c}", self.hc.calls[-1][-1])
        self.answer(self.task["review_launches"][-1], CLEAR)
        self.reviewed()
        self.assertIsNone(self.refusal())
        # never a third one
        self.commit("and another")
        why = self.refusal()
        self.assertIn("final checks (the last on", why)
        self.assertTrue(self.task.get("review_out"), "Needs you")
        n = len(self.task["review_launches"])
        with self.assertRaises(Fail):
            self.reviewed()
        self.assertEqual(len(self.task["review_launches"]), n)

    def test_a_must_fix_there_has_its_fix_checked_once_more_on_its_own(self):
        """#558: the first final check's must-fix: no wait, no round asked for; the worker's next reviewed runs the second
        final check, of only the fix, against its findings; clear, ready takes it."""
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        b = self.commit("the fix")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: still x on retry.\nRisky change: no\nVerdict: must fix")
        v, text = self.reviewed()
        self.assertIn("The final check found what must be fixed: fix it and commit, then run", text)
        self.assertIn("(final check 2 of 2, the last)", text)
        self.assertIn("Don't ask for a review round", text)
        self.assertNotIn("question tool", text)
        self.assertFalse(self.task.get("review_out"), "not Needs you")
        self.assertNotIn("ask", self.task, "no wait")
        why = self.refusal()
        self.assertIn("Herdr runs a final check of your fix (2 of 2, the last", why)
        self.assertNotIn("out of", why.lower())
        self.assertFalse(self.task.get("review_out"))
        c = self.commit("the second fix")
        v, text = self.reviewed()
        self.assertIn("the final check (2 of 2, the last)", text)
        prompt = self.hc.calls[-1][-1]
        self.assertIn(f"diff {b}..{c}", prompt, "only the second fix")
        self.assertIn("still x on retry", prompt, "against the first final check's findings")
        self.answer(self.task["review_launches"][-1], CLEAR)
        self.reviewed()
        self.assertEqual(len(review_records.finals(self.task)), 2)
        self.assertEqual(commands.rounds_used(self.task), 1, "no round added by hand")
        self.assertIsNone(self.refusal())

    def test_the_bound_reached_waits_once_with_the_findings(self):
        """#558: the second final check's must-fix: Needs you, and one wait, its findings in it, for whoever decides;
        ready's refusals after never open another."""
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        for n, words in enumerate(("still x", "x again on the second fix")):
            self.commit(f"fix {n}")
            self.reviewed()
            self.answer(self.task["review_launches"][-1], f"1. major: {words}.\nRisky change: no\nVerdict: must fix")
            v, text = self.reviewed()
        self.assertIn("The last final check found what must be fixed", text)
        self.assertTrue(self.task.get("review_out"))
        ask = self.task["ask"]
        self.assertEqual(ask.get("by"), "herdr")
        self.assertIn("1 of 1 rounds and 2 of 2 final checks", ask["q"])
        self.assertIn("the last final check found a must-fix", ask["q"])
        self.assertIn("1. major: x again on the second fix.", ask["q"], "its findings in the wait")
        self.assertEqual(ask["choices"], ["Add a review round", "Move it to a follow-up issue", "Turn Final check off for it"])
        self.assertEqual(self.task["wait"]["id"], ask["id"])
        self.assertTrue(self.task["wait"].get("typed"))
        self.assertIn(f"(wait {ask['id']})", text)
        self.assertIn("Don't ask for a round yourself", text)
        why = self.refusal()
        self.assertIn("The last final check found what must be fixed on", why)
        self.assertEqual(self.task["ask"]["id"], ask["id"], "once: ready's refusal keeps the same wait")
        self.commit("a third fix")
        self.assertIn("final checks (the last on", self.refusal())
        self.assertEqual(self.task["ask"]["id"], ask["id"], "a fix after it is the same wait")
        n = len(self.task["review_launches"])
        with self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertIn(ask["id"], str(e.exception))
        self.assertEqual(len(self.task["review_launches"]), n, "never a third final check")
        # the person adds a round (review-more): its reviewer reads the fix; no final check after it
        self.task.pop("review_out")
        self.rounds = 2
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


class AMustFixMovedToAFollowUp(Base):
    """#558: the deciding side moves a must-fix to a follow-up issue (`answer --follow-up`): ready takes that commit, and
    its card and pull request name the issue; nobody turns the final check off to hand it in."""

    def setUp(self):
        Base.setUp(self)
        import contextlib
        from shepherdr_task import asks, news
        self.sent = []
        self.me = {"shepherdr.role": "coordinator"}
        for obj, name, value in ((asks, "open_store", lambda args, wait=None: self.store), (asks, "caller", lambda: self.me),
                                 (asks, "worker_of", lambda s, t: None), (asks, "say", lambda args, v, text=None: self.said.append((v, text))),
                                 (news, "hold", lambda addr, line, kind, task=None: self.sent.append(line)),
                                 (news, "held_messages", contextlib.contextmanager(lambda: (yield {})))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.rounds = 1
        self.task.setdefault("set", {})["final_check"] = "on"

    def answer_wait(self, follow, text="", wait=None):
        from shepherdr_task import asks
        asks.cmd_answer(argparse.Namespace(id="SHEP-1", json=False, text=text, wait=wait or self.task["wait"]["id"],
                                           settled=False, follow_up=follow))
        return self.said[-1]

    def out_of_review(self):
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        for n in range(2):
            self.commit(f"fix {n}")
            self.reviewed()
            self.answer(self.task["review_launches"][-1], "1. major: retry still loses the draft.\nRisky change: no\nVerdict: must fix")
            self.reviewed()
        self.assertTrue(self.task.get("review_out"))
        return self.git(self.wt, "rev-parse", "HEAD")

    def test_ready_takes_the_commit_and_names_the_issue(self):
        head = self.out_of_review()
        self.assertIn("The last final check found what must be fixed", self.refusal())
        v, text = self.answer_wait("#548", "Move it to #548, the restart follow-up.")
        f = self.task["review_follow_up"]
        self.assertEqual((f["issue"], f["head"], f["by"]), ("#548", head, "assistant"))
        self.assertNotIn("review_out", self.task)
        [line] = self.sent
        self.assertIn("Move it to #548, the restart follow-up.", line)
        self.assertIn(f"moves to follow-up #548, so ready takes commit {head[:7]} as it is", line)
        self.assertIsNone(self.refusal(), "ready takes it, Final check still on")
        self.assertEqual(self.task["set"]["final_check"], "on")
        v, text = self.reviewed()
        self.assertIn("moved to follow-up #548", text)
        from shepherdr_task import review_decide, github
        self.assertIn("Must-fix moved to a follow-up: #548.", review_decide.with_note("- Fixed the login", self.task))
        self.assertTrue(review_decide.note(self.task).endswith("was moved there by its Assistant."))
        self.task["details"] = "- Fixed the login"
        body = github.pr_body(self.store, self.task, "The login says fixed")
        self.assertIn("Must-fix moved to a follow-up: #548", body)
        # round 1's finding 1: the answer's own words are the worker's, never in the public pull request
        self.assertNotIn("the restart follow-up", body)
        self.task["pr_body"] = "My own words."
        self.assertNotIn("the restart follow-up", github.pr_body(self.store, self.task, "The login says fixed"))
        self.assertEqual(self.policy(), "auto", "the commit the reviewer read: its own risk line, as before")
        # a newer commit is no longer what was decided
        self.commit("one more change")
        self.assertIsNotNone(self.refusal())

    def policy(self, merge="auto"):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return review_risk.policy(self.store, self.task, merge)

    def test_the_bound_is_the_persons_at_once_with_its_findings(self):
        """Round 1's finding 5: today the person decides, so the wait is handed up at once, the findings and choices
        on its card."""
        self.task["brief_decides"] = {"value": "person", "by": "task"}   # #603: Approvals' Auto is the default now
        self.out_of_review()
        w = self.task["wait"]
        self.assertEqual(w["id"], self.task["ask"]["id"])
        up = w.get("up") or {}
        self.assertTrue(up.get("what", "").startswith("Review is used up: the last final check found a must-fix"), up)
        self.assertIn("retry still loses the draft", up.get("why", ""))
        from shepherdr_task import review_decide
        self.assertEqual(up.get("choices"), list(review_decide.CHOICES))
        self.assertEqual(up.get("lead"), w["id"])

    def test_with_its_assistant_deciding_the_bound_is_the_assistants(self):
        """#551's Who decides "Shepherdr" (as its brief said): the same wait, its Assistant's typed one, not handed up."""
        self.task["brief_decides"] = {"value": "assistant", "by": "task"}
        self.out_of_review()
        w = self.task["wait"]
        self.assertEqual(w["id"], self.task["ask"]["id"])
        self.assertTrue(w.get("typed"))
        self.assertNotIn("up", w)
        self.assertIn("retry still loses the draft", self.task["ask"]["q"])

    def test_a_fix_no_reviewer_read_waits_for_the_persons_accept(self):
        """Round 1's finding 2: the worker commits its fix after the second final check (as it is told), then the
        follow-up is recorded on that commit: ready takes it, but it never merges on its own."""
        self.out_of_review()
        fixed = self.commit("fix after the last final check")
        self.answer_wait("#548")
        self.assertEqual(self.task["review_follow_up"]["head"], fixed)
        self.assertIsNone(self.refusal())
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("its must-fix was moved to a follow-up (#548)", self.task["risk_held"]["why"])
        self.assertEqual(self.policy("checks"), "ask")
        self.assertEqual(self.policy("ask"), "ask")

    def test_a_commit_after_the_answer_gets_a_new_wait_it_can_reach(self):
        """Round 1's finding 3: the answer lands before the worker's fix; the fix's commit is refused again: a new open
        wait, never the answered one's id; refused again, the same one."""
        self.out_of_review()
        self.answer_wait("#548")
        old = self.task["wait"]["id"]
        self.commit("fix after the answer")
        said = self.refusal()
        new = self.task["wait"]["id"]
        self.assertNotEqual(new, old)
        self.assertIn(f"(wait {new})", said)
        self.assertNotIn(old, said)
        from shepherdr_task import wait_record
        self.assertEqual(wait_record.open_wait(self.task)["id"], new)
        self.refusal()
        self.assertEqual(self.task["wait"]["id"], new, "the same unanswered decision: quiet")
        self.answer_wait("#548")   # reachable: the follow-up on the new commit
        self.assertIsNone(self.refusal())

    def test_an_open_pull_request_gets_the_follow_up_line(self):
        """Round 1's finding 4: an open pull request whose description isn't Herdr's (a person's, its agent's own) got
        no follow-up line at ready; GitHub refusing the edit fails ready."""
        from shepherdr_task import github
        from shepherdr_task.base import Fail
        self.out_of_review()
        self.answer_wait("#548", "Private words.")
        self.task["pr"] = {"number": 4, "repo": "o/r"}
        self.task["pr_body"] = "My own words."
        sent, shown = [], {"body": "My own words."}

        def gh(*args, cwd=None):
            if args[:2] == ("pr", "view"):
                return True, shown["body"], ""
            if args[:2] == ("pr", "edit"):
                sent.append(args[args.index("--body") + 1])
                shown["body"] = sent[-1]
            return True, "", ""
        with mock.patch.object(github, "gh", gh), mock.patch("shepherdr_task.merge_guard.edited", lambda t: None):
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertEqual(len(sent), 1)
            self.assertTrue(sent[0].startswith("My own words.\n\nMust-fix moved to a follow-up: #548."), sent[0])
            self.assertNotIn("Private words", sent[0])
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertEqual(len(sent), 1, "once")
        shown["body"] = "My own words."
        with mock.patch.object(github, "gh", lambda *a, cwd=None: (True, shown["body"], "") if a[1] == "view"
                               else (False, "", "HTTP 403")), \
                mock.patch("shepherdr_task.merge_guard.edited", lambda t: None), self.assertRaises(Fail) as e:
            github.pr_describe(self.store, self.task, "Says fixed")
        self.assertIn("Couldn't add the follow-up line to pull request #4", str(e.exception))
        # the final check's finding 1: through ready, GitHub failing its state lookup (a limit, an outage) skipped the
        # description and the task went Ready with Merge's auto merge
        self.task["state"] = "running"
        for said in ("API rate limit exceeded", "HTTP 503"):
            self.task["pr"] = {"number": 4, "repo": "o/r"}
            with mock.patch.object(commands, "github", lambda s: "o/r"), mock.patch.object(github, "pr_push", lambda *a: None), \
                    mock.patch.object(github, "gh", lambda *a, cwd=None, said=said: (False, "", said)), \
                    self.assertRaises(github.Unsaid) as e:
                commands.finalize(self.store, self.task)
            self.assertIn("isn't known to say its must-fix moved to #548", str(e.exception))
            self.assertEqual(self.task["state"], "running", said)
            self.assertNotIn("auto_merge", self.task)

    def test_the_wait_names_one_command_per_choice_and_review_more_answers_it(self):
        """dmalis/shepherdr#580: the wait names `answer --wait <id> --review-more` (and --final-check off): one command
        adds the round and answers, its words first, the round's notice right after them; a second round runs then."""
        self.task["brief_decides"] = {"value": "assistant", "by": "task"}
        self.out_of_review()
        wid, q = self.task["wait"]["id"], self.task["ask"]["q"]
        for form in (f'answer --wait {wid} --review-more "<what to fix>"', f"answer --wait {wid} --final-check off",
                     f"answer --wait {wid} --follow-up <issue>"):
            self.assertIn(form, q)
        from shepherdr_task import asks, overrides
        # dmalis/shepherdr#617: the Assistant's own round, as its settings allow one
        with mock.patch.object(commands, "review_limits",
                               lambda s, t: (True, self.rounds + int(t.get("review_rounds_added") or 0))), \
                mock.patch.object(overrides, "allowance", lambda s, t: (1, "all")):
            asks.cmd_answer(argparse.Namespace(id="SHEP-1", json=False, text="Fix the draft loss only.", wait=wid,
                                               settled=False, follow_up=None, review_more=True, final_check=None))
        [message] = self.sent  # one held entry: it goes, or waits, whole
        answer, notice = message.split("\n\n", 1)
        self.assertTrue(answer.startswith(f'<shepherdr-answer task="SHEP-1" wait="{wid}">Fix the draft loss only. (Herdr '
                                          "recorded it: one review round added, 2 in all.)"), answer)
        self.assertIn("Your Assistant added one review round", notice)
        self.assertEqual(self.task["review_rounds_added"], 1)
        self.assertTrue(self.task["wait"]["answer"])
        self.assertNotIn("review_out", self.task)

    def test_the_person_in_their_own_shell_may_record_it(self):
        self.out_of_review()
        self.me = {}
        self.answer_wait("dmalis/shepherdr#548")
        self.assertEqual(self.task["review_follow_up"]["by"], "person")
        self.assertIsNone(self.refusal())

    def test_it_refuses_what_isnt_a_follow_up(self):
        self.out_of_review()
        for bad in ("later", "#", "the restart issue"):
            with self.assertRaises(Fail) as e:
                self.answer_wait(bad)
            self.assertIn("--follow-up takes the issue", str(e.exception))
        self.assertNotIn("review_follow_up", self.task)
        self.assertFalse(review_decide_answered(self.task), "nothing answered")
        self.me = {"shepherdr.task": "f#1"}
        with self.assertRaises(Fail):
            self.answer_wait("#548")   # its own worker never decides it
        self.assertNotIn("review_follow_up", self.task)

    def test_no_must_fix_nothing_to_move(self):
        self.commit("fixed")
        self.round(CLEAR)
        self.task["wait"] = {"id": "w1", "kind": "reply", "first": 0, "deadline": 0}
        with self.assertRaises(Fail) as e:
            self.answer_wait("#548", wait="w1")
        self.assertIn("nothing to move", str(e.exception))


def review_decide_answered(t):
    from shepherdr_task import wait_record
    return wait_record.answered(t.get("wait"))


class TheReviewersFindings(Base):
    """Round 1's must-fix findings (its reviewer, on the design's first build), each as it failed."""

    def policy(self, merge="auto"):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return review_risk.policy(self.store, self.task, merge)

    def test_1_a_held_risk_holds_a_requeue_at_its_own_commit_till_the_persons_accept(self):
        a = self.commit("fixed")
        self.round(RISKY)
        self.policy("auto")
        self.assertEqual(self.task["risk_checked"], a)
        # systemic's re-queue merges at risk_checked with auto_merge long gone: held all the same
        self.assertEqual(review_risk.merge_hold(self.task, a), review_risk.HELD)
        self.assertIn("database migration", self.task["waits_why"])
        # the person's Accept, kept before anything else can wait (checks still running): a later pass merges it
        review_risk.accepted(self.task)
        self.assertNotIn("risk_held", self.task)
        self.assertIsNone(review_risk.merge_hold(self.task, a))
        self.assertEqual(review_risk.merge_hold(self.task, "f" * 40), review_risk.HELD, "never another commit")

    def test_2_an_undecided_risk_line_is_no_no(self):
        for line in ("Risky change: no idea whether this deletes data", "Risky change: no, but it may drop a table",
                     "Risky change: no (unsure)"):
            self.assertIsNone(review_log.risk(line + "\nVerdict: nothing to fix"), line)
        for line in ("Risky change: no", "Risky change: no.", "**Risky change:** no"):
            self.assertEqual(review_log.risk(line + "\nVerdict: nothing to fix"), {"risky": False}, line)

    def test_3_a_changed_github_head_parks_for_the_person_never_its_worker(self):
        a = self.commit("fixed")
        self.round(CLEAR)
        self.policy("auto")
        self.task.update(pr={"number": 7, "repo": "o/r"}, pushed={"sha": a, "at": 0}, auto_merge="auto")
        v = {"state": "OPEN", "headRefOid": "f" * 40}
        with mock.patch.object(commands, "pr_view", lambda t: v), mock.patch.object(commands, "note_checks", lambda *x: None), \
                mock.patch.object(commands.merge_guard, "read", lambda s, t, v: v), \
                mock.patch.object(commands.merge_guard, "note", lambda t, v: None), \
                mock.patch.object(commands.ghbudget, "held", lambda *x: None):
            err = commands._merge_now(self.store, self.task)
        self.assertEqual(err, review_risk.HELD)
        self.assertTrue(commands.merge_waits(err), "a wait: the tick never sends it to its worker")
        self.assertNotIn("auto_merge", self.task)
        self.assertNotIn("attention", self.task)

    def test_4_a_task_whose_record_never_asked_gets_no_hold(self):
        self.commit("fixed")
        rec = self.round(CLEAR)
        rec.pop("risk")   # a record from before the risk line
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("risk_checked", self.task)
        self.assertIsNone(review_risk.merge_hold(self.task, "f" * 40), "a later re-queue at another commit merges as before")

    def on(self):
        self.task.setdefault("set", {})["final_check"] = "on"

    def test_5_a_dispute_after_all_rounds_never_spends_the_final_check(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        n = len(self.task["review_launches"])
        v, text = self.reviewed(report="x is wrong: it was never reachable")
        self.assertEqual(len(self.task["review_launches"]), n, "no reviewer started on the same must-fix commit")
        self.assertIn("Must-fix disputed", text)
        self.assertIn("Don't ask for a round yourself", text)
        self.assertFalse(review_records.finals(self.task))

    def test_6_an_amended_fix_keeps_the_final_check_on_the_fix_and_its_findings(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        a = self.round("1. major: the login never says fixed.\nRisky change: no\nVerdict: must fix")["head"]
        with open(os.path.join(self.wt, "login.txt"), "a") as f:
            f.write("the fix\n")
        self.git(self.wt, "commit", "-q", "-a", "--amend", "-m", "fixed, amended")
        b = self.git(self.wt, "rev-parse", "HEAD")
        v, text = self.reviewed()
        self.assertTrue(v.get("final"))
        prompt = self.hc.calls[-1][-1]
        self.assertIn(f"diff {a}..{b}", prompt, "only the fix, never the whole task again")
        self.assertIn("the login never says fixed", prompt, "the last round's findings")
        self.assertIn("no longer in this branch's history", prompt)

    def test_7_a_final_check_with_no_verdict_passes_nothing(self):
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        b = self.commit("the fix")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: it deletes user data.")
        v, text = self.reviewed()
        self.assertIsNone(self.task["reviews"][-1]["verdict"])
        self.assertIn("no verdict line", text)
        self.assertTrue(self.task.get("review_out"), "Needs you")
        self.assertFalse(review_records.passed_for(self.store, self.task, self.wt, b))
        self.task.pop("review_out")
        self.assertIn("no verdict line", self.refusal())
        self.assertTrue(self.task.get("review_out"))

    def test_8_a_handoff_keeps_the_final_check_its_words_promised(self):
        # an old task's handoff: its brief_review kept from its first brief, no Final check line kept yet
        self.task["brief_review"] = {"on": True}
        with mock.patch.object(review_records, "final_check", lambda s, t: (True, "repo")), \
                mock.patch.object(review_records, "setting_on", lambda s, t: True):
            self.assertTrue(review_records.brief_words(self.store, self.task, "shepherdr-task", "f"), "a handoff's words")
        self.assertEqual(self.task["brief_final_check"], {"on": True, "by": "repo"})
        with mock.patch("shepherdr_task.settings.settings_for", lambda s, sp: {"tasks": {"final_check": False}}):
            self.assertEqual(review_records.final_check(self.store, self.task), (True, "repo"),
                             "the repo setting changed after: the task keeps what it was told")
        # dmalis/shepherdr#730: a handoff with no brief before it lands by landing.py: stamped, no Final check kept
        t = {k: v for k, v in self.task.items() if k not in ("brief_review", "brief_final_check")}
        with mock.patch.object(review_records, "setting_on", lambda s, t: True):
            review_records.brief_words(self.store, t, "shepherdr-task", "f")
        self.assertEqual((t.get("landing_v"), "brief_final_check" in t), (2, False))

    def test_9_an_error_maybe_its_providers_refusal_is_never_started_again_on_its_own(self):
        self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        v, text = self.reviewed()
        self.assertIn("Don't start it again", text)
        n = len(self.task["review_launches"])
        with self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertIn("its provider refusing it", str(e.exception))
        self.assertEqual(len(self.task["review_launches"]), n)
        # #578: a worker's words (a dispute, an answer) are never the person's go-ahead
        for words in ({"report": "The finding is wrong."}, {"answer": "Fixed it."}):
            with self.assertRaises(Fail) as e:
                self.reviewed(**words)
            self.assertIn('--go-ahead "<their own words>"', str(e.exception))
            self.assertEqual(len(self.task["review_launches"]), n)
        self.reviewed(go_ahead="The person said to try again.")
        self.assertEqual(len(self.task["review_launches"]), n + 1, "on the person's word, through the worker")
        self.assertEqual(self.task["review_launches"][-1]["go_ahead"], "The person said to try again.")

    def test_a_clear_final_check_on_an_older_commit_is_checked_again_then_waits(self):
        """#558: what changed while the first final check read gets the second; while the second reads, the person's."""
        self.rounds = 1
        self.on()
        self.commit("fixed")
        self.round("1. major: x.\nRisky change: no\nVerdict: must fix")
        self.commit("the fix")
        self.reviewed()
        c = self.commit("a change while it read")
        self.answer(self.task["review_launches"][-1], CLEAR)
        v, text = self.reviewed()
        self.assertFalse(self.task.get("review_out"))
        self.assertIn(f"moved on to {c[:7]} while the final check read this commit: run", text)
        self.reviewed()
        d = self.commit("another change while it read")
        self.answer(self.task["review_launches"][-1], CLEAR)
        v, text = self.reviewed()
        self.assertTrue(self.task.get("review_out"))
        self.assertIn(f"moved on to {d[:7]} while the last final check read", text)
        self.assertIn(f"the branch moved on to {d[:7]}", self.task["ask"]["q"])


class TheBriefsFinalCheck(unittest.TestCase):

    def test_it_snapshots_its_setting_and_its_own_set_wins(self):
        t = {"mode": "worktree", "review_records": True, "brief_review": {"on": True, "final_check": False}}
        with mock.patch("shepherdr_task.settings.settings_for", lambda s, sp: {"tasks": {"final_check": True}}):
            self.assertEqual(review_records.final_check(None, t), (False, None), "its brief's, never the live setting")
            t["set"] = {"final_check": "on"}
            self.assertEqual(review_records.final_check(None, t), (True, "task"))
            t.pop("brief_review")
            t.pop("set")
            with mock.patch("shepherdr_task.settings.by_layer", lambda *a: "all"):
                # dmalis/shepherdr#730: a task not briefed yet lands by landing.py: Final check is gone for it
                self.assertEqual(review_records.final_check(None, t), (False, None))
                t["landing_v"] = 2
                t["set"] = {"final_check": "on"}
                self.assertEqual(review_records.final_check(None, t), (False, None), "nor can its own --set bring it back")
        self.assertEqual(review_records.final_check(None, {"mode": "folder", "set": {"final_check": "on"}}), (False, None),
                         "only where its reviewer's records cover it")


if __name__ == "__main__":
    unittest.main()
