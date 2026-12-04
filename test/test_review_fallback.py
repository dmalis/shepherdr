"""A reviewer that ends in an error waits for no one's go-ahead it doesn't need, and a task with no commits skips
review and says so (dmalis/shepherdr#920, cases 3 and 4; must-keeps for layer 13, docs/specs/rebuild.md).

- An error known not to be a refusal starts the same reviewer once more, then the other reviewer CLI on that commit,
  said on the task and the hand-in; with none left the hand-in says "Not reviewed", with no go-ahead.
- A limit or plan stop stays stopped and the developer's: the one launch gate after a provider's stop (#754) starts it
  again only on their word. Its reset time, when its words give one, shows on the task page, counted from the error's
  own log time. A sign-in and anything nothing places stay the developer's too.
- A task that hands in no commits skips review and its hand-in says so.

The fixtures are the ones those commands' own tests use (reused as class attributes, never subclassed, so their tests
don't run twice); hc and gh are always fakes, nothing real starts."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import datetime
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import task_kit  # noqa: E402,F401
import test_answer_first  # noqa: E402
import test_review_records  # noqa: E402
import test_task_delivery  # noqa: E402


# ---- 3. a reviewer that ends in an error -----------------------------------------------------------------------------

class ReviewerError(unittest.TestCase):
    _r = test_review_records.ReviewedStartsAndRecords
    git, commit, reviewed = _r.git, _r.commit, _r.reviewed
    del _r

    def setUp(self):
        test_review_records.ReviewedStartsAndRecords.setUp(self)
        from shepherdr_task import review_fallback
        self.fb = review_fallback
        self.other_ready = True
        p = mock.patch.object(review_fallback, "cli_ready", lambda agent: self.other_ready)
        p.start()
        self.addCleanup(p.stop)

    def fail_with(self, row, message, at=None):
        """Its reviewer's turn ended in an error with these words in its own log (a Codex rollout)."""
        day = datetime.date.today()
        self.addCleanup(__import__("shutil").rmtree, os.path.join(test_review_records.HOME, ".codex"), True)
        with open(row["prompt"]) as f:
            prompt = f.read()
        rows = test_review_records.codex_rows(prompt, None, end=None, cwd=self.wt) + [
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": None,
                                              "error": {"message": message}},
             **({"timestamp": datetime.datetime.fromtimestamp(at / 1000, datetime.timezone.utc).isoformat()} if at else {})}]
        test_review_records.write(os.path.join(test_review_records.HOME, ".codex", "sessions", f"{day:%Y}", f"{day:%m}",
                                               f"{day:%d}", f"rollout-{row['id']}-0000-0000-0000-000000000000.jsonl"), rows)
        self.hc.terms[row["address"]].update(turn=1, state="finished", status={"state": "error"})

    def starts(self):
        return [c for c in self.hc.calls if c[:2] == ["hc", "run"]]

    def launch(self):
        return self.task["review_launches"][-1]

    def test_a_dropped_connection_starts_once_more_then_falls_back_to_the_other_cli(self):
        a = self.commit("fixed")
        self.reviewed()
        self.fail_with(self.launch(), "stream disconnected before completion: connection reset")
        v, text = self.reviewed()
        self.assertFalse(v.get("refused"), "not a refusal: nothing waits for a go-ahead")
        self.assertIn("starts it once more", text)
        v, text = self.reviewed()   # once more, the same reviewer, no one's go-ahead
        self.assertEqual(len(self.starts()), 2)
        self.assertIn("shepherdr.agent=codex", self.starts()[-1])
        self.fail_with(self.launch(), "stream disconnected before completion: connection reset")
        v, text = self.reviewed()
        self.assertIn("falls back to Claude Code", text)
        v, text = self.reviewed()   # the fallback starts
        self.assertEqual(len(self.starts()), 3)
        self.assertIn("shepherdr.agent=claude", self.starts()[-1])
        [fb] = self.task["review_fallback"]
        self.assertEqual((fb["from"], fb["to"], fb["sha"]), ("codex", "claude", a))
        # said on the task (its Reviewer line's notice: FallbackOnTheTask) and on the hand-in
        self.assertIn("runs on Claude Code instead", self.fb.notice(self.task))
        self.assertIn("runs on Claude Code instead", self.task["review_notice"]["text"], "the task page's notice")
        self.assertIn("Codex's reviewer ended in an error that wasn't a refusal (Connection dropped) twice, so Herdr "
                      "started Claude Code instead", self.fb.note(self.task))

    def test_no_fallback_left_hands_in_not_reviewed_without_a_go_ahead(self):
        from shepherdr_task import review_records
        from shepherdr_task.review_ledger import review_refusal
        self.other_ready = False
        a = self.commit("fixed")
        for _ in range(2):
            self.reviewed()
            self.fail_with(self.launch(), "503 Service Unavailable")
            v, text = self.reviewed()
        self.assertIn("Not reviewed", text)
        self.assertNotIn("--go-ahead", text)
        self.assertEqual(self.task["review_without"]["by"], "shepherdr")
        self.task["head"] = a
        self.assertIsNone(review_records.refusal(self.store, self.task, self.wt, review_refusal, lambda *x: False),
                          "ready takes it")
        from shepherdr_task.review_without import note
        self.assertTrue(note(self.task).startswith("Not reviewed: its Codex reviewer ended in an error that wasn't a "
                                                    "refusal (Provider server error) twice"), note(self.task))

    def limited_at_noon(self):
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.fail_with(row, "You've hit your usage limit. Try again at 5:00 PM.")
        noon = int(datetime.datetime.combine(datetime.date.today(), datetime.time(12, 0)).timestamp() * 1000)
        row["at"] = noon   # it began at noon: its reset time is the next 17:00 after that
        with mock.patch.object(self.fb, "now", lambda: noon):
            self.reviewed()
        return row, noon, noon + 5 * 3600 * 1000

    def test_a_limit_shows_its_reset_time_and_passing_it_starts_nothing(self):
        """The one launch gate (#754): after a provider's stop only the developer's own word starts it again."""
        from shepherdr_task.base import Fail
        row, noon, reset = self.limited_at_noon()
        self.assertEqual(row["limit"]["until"], reset)
        self.assertEqual(self.task["review_notice"]["text"], "Reviewer: stopped by its provider's limit (Out of "
                         "allowance until 5:00 PM), which resets at 17:00. It stays stopped until you say to start it "
                         "again.")
        with mock.patch.object(self.fb, "now", lambda: reset + 3600_000), self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertIn("--go-ahead", str(e.exception), "the developer's word")
        self.assertEqual(len(self.starts()), 1, "passing the reset time started nothing")

    def test_its_reset_time_counts_from_the_error_itself(self):
        """Review round 3's repro: started at 16:00, its error at 18:00 said 5:00 PM: that is 17:00 the next day."""
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        day = datetime.date.today()
        at = lambda h: int(datetime.datetime.combine(day, datetime.time(h, 0)).timestamp() * 1000)  # noqa: E731
        row["at"] = at(16)
        self.fail_with(row, "You've hit your usage limit. Try again at 5:00 PM.", at=at(18))
        with mock.patch.object(self.fb, "now", lambda: at(19)):
            self.reviewed()
        self.assertEqual(row["limit"]["until"], at(17) + 24 * 3600_000)

    def test_an_older_commits_not_reviewed_record_never_speaks_for_a_newer_commit(self):
        """Review round 2's repro: Not reviewed on commit a, then a limit on commit b: reviewed said the person had chosen
        to hand it in without review."""
        from shepherdr_task.base import Fail
        self.other_ready = False
        self.commit("fixed")
        for _ in range(2):
            self.reviewed()
            self.fail_with(self.launch(), "503 Service Unavailable")
            self.reviewed()
        self.assertEqual(self.task["review_without"]["by"], "shepherdr")
        self.commit("more")
        self.reviewed()
        self.assertEqual(len(self.starts()), 3, "the new commit is reviewed")
        row = self.launch()
        self.fail_with(row, "You've hit your usage limit. Try again at 5:00 PM.")
        noon = int(datetime.datetime.combine(datetime.date.today(), datetime.time(12, 0)).timestamp() * 1000)
        row["at"] = noon
        with mock.patch.object(self.fb, "now", lambda: noon):
            self.reviewed()
        with self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertNotIn("hand it in without review", str(e.exception))
        self.assertIn("--go-ahead", str(e.exception), "the developer's word, as for any provider's stop")

    def test_the_watchdog_keeps_a_timed_limit_the_persons(self):
        """Review round 3: the watchdog and reviewed gave opposite words for one timed limit: both leave it stopped."""
        from shepherdr_task import reviewers
        k = {"name": "shep-1-review", "address": "t9", "argv": [], "labels": {"shepherdr.review": "rv-1"}}
        said = reviewers.message(k, "error", "You've hit your usage limit. Try again at 5:00 PM.", True)
        self.assertIn("Ask the person", said)
        self.assertNotIn("starts the same reviewer again", said)

    def test_a_sign_in_stays_the_developers(self):
        from shepherdr_task.base import Fail
        self.commit("fixed")
        self.reviewed()
        self.fail_with(self.launch(), "Your access token could not be refreshed. Please log out and sign in again.")
        v, text = self.reviewed()
        self.assertTrue(v.get("refused"))
        self.assertIn("only the person can sign in", text)
        with self.assertRaises(Fail):
            self.reviewed()
        self.assertEqual(len(self.starts()), 1, "never started again, never moved to the other CLI")


class FallbackOnTheTask(unittest.TestCase):
    """The fallback shows on the task page's Reviewer line, as its notice (settings.task_settings)."""
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, edit, open_review_wait = _a.run_cmd, _a.add, _a.edit, _a.open_review_wait
    del _a
    setUp = test_answer_first.AnAnswerReachesTheWorkerFirst.setUp

    def test_the_reviewer_line_says_what_runs_instead_and_why(self):
        from shepherdr_task.settings import task_settings
        from shepherdr_task.base import now
        self.edit(set={"review": "on"}, reviewer="codex", review_fallback=[{"from": "codex", "to": "claude", "sha": "abcdef1234", "why": "Connection dropped",
                                    "at": now()}])
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            line = next(x for x in task_settings(s, s.find(self.ref)) if x["label"] == "Reviewer")
        self.assertEqual(line.get("notice"), "Reviewer: asked for Codex, runs on Claude Code instead, because Codex's "
                         "reviewer ended in an error that wasn't a refusal (Connection dropped) twice on commit abcdef1.")


class ResetTime(unittest.TestCase):

    def test_the_words_a_limit_gives(self):
        from shepherdr_task.review_fallback import reset_at
        at = datetime.datetime(2026, 12, 2, 12, 0).timestamp() * 1000
        h = 3600 * 1000
        for words, want in (("Out of allowance until 5:00 PM", at + 5 * h), ("Out of allowance until 17:30", at + 5.5 * h),
                            ("Out of allowance until 9am", at + 21 * h), ("Out of allowance until in 2 hours", None),
                            ("Out of allowance until 45 minutes", None), ("Out of allowance", None),
                            ("Out of allowance until Dec 9", None)):
            with self.subTest(words):
                self.assertEqual(reset_at(words, int(at)), want if want is None else int(want))


# ---- 4. nothing to review, no review ---------------------------------------------------------------------------------

class NothingToReview(unittest.TestCase):
    G = test_task_delivery.ReadyMergeGit
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    del G

    def stored(self, loc, ref):
        import shepherdr_task.store as store
        with store.Store(loc, write=False) as s:
            return dict(s.find(ref))

    def ready(self, loc, ref):
        import shepherdr_task.github as github
        import shepherdr_task.store as store
        self.patch(github, "live_agents", lambda key: [])   # ready may go on to land it: no live agents here
        self.patch(github, "live_helpers", lambda key: [])
        with store.Store(loc) as s:
            github.own_work(s, s.find(ref))
        here = os.getcwd()
        os.chdir(self.main)
        try:
            self.commands.cmd_ready(self.ready_args(ref))
        finally:
            os.chdir(here)

    def test_a_deploy_task_with_no_commits_hands_in_with_no_review_and_says_so(self):
        loc, ref = self.ready_on_disk(rounds=2)
        self.ready(loc, ref)
        t = self.stored(loc, ref)
        self.assertNotEqual(t["state"], "running")   # handed in (and landed, when Merge lands on its own)
        self.assertFalse(t.get("override_asks"))
        self.assertIn("No review: it hands in no commits, so there was nothing to review.", t.get("details") or "")


if __name__ == "__main__":
    unittest.main()
