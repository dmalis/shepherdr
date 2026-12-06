"""dmalis/shepherdr#1146: a handed-in task's agent is woken only when there is real work for it.

A branch that rebases cleanly never wakes it: a push of Herdr's rebase that failed is tried again, a base that couldn't
be fetched is waited for, and a merge GitHub refused only for now waits (land_line.bring_up and merge_wait.after_refusal,
on real git). A failing check its base fails too never wakes it, and a failure of its own reaches it once, with only its
failing lines (ghnews.pr_news; GitHub faked)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import datetime
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import no_base_ci  # noqa: E402
import test_land_up_to_date as up  # noqa: E402  (its real-git fixture, used as class attributes)
import test_task_delivery as delivery  # noqa: E402  (its systemic-hold fixture, used as class attributes)
from shepherdr_task import github, github_port, land_line, merge_gate, merge_wait  # noqa: E402


def setUpModule():
    no_base_ci.base_without_ci()


def tearDownModule():
    no_base_ci.restore()


class Real(unittest.TestCase):
    """A remote, the project's folder and a task's worktree on real git, all in this test's temp folder."""
    setUp_git, git, write, main_moves = up.RebaseHere.setUp, up.RebaseHere.git, up.RebaseHere.write, up.RebaseHere.main_moves

    def setUp(self):
        self.setUp_git()
        patch = mock.patch.object(github, "mid_turn", lambda s, t: False)
        patch.start()
        self.addCleanup(patch.stop)
        self.git(self.main, "config", "user.name", "t")
        self.git(self.main, "config", "user.email", "t@t")

    def bring_up(self, tip):
        return land_line.bring_up(self.s, self.t, self.t["pushed"]["sha"], "main", tip)

    def remote_head(self):
        return self.git(self.remote, "rev-parse", "task/b")

    def refuse_pushes(self, refuse=True):
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        if not refuse:
            os.remove(hook)
            return
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho 'not now' >&2\nexit 1\n")
        os.chmod(hook, 0o755)


class ACleanRebaseWakesNoOne(Real):
    def test_a_push_that_failed_is_tried_again_and_lands_without_the_agent(self):
        tip = self.main_moves("one\nTWO\nthree\n")
        self.t["landing_accepted"] = {"head": self.head, "base": "main"}
        self.refuse_pushes()
        words = self.bring_up(tip)
        self.assertTrue(words.startswith(land_line.PUSH_WAIT), words)
        self.assertEqual(self.remote_head(), self.head, "nothing went out")
        self.refuse_pushes(False)
        words = self.bring_up(tip)
        self.assertTrue(words.startswith(land_line.UPDATED), words)
        new = self.git(self.wt, "rev-parse", "HEAD")
        self.assertEqual((self.remote_head(), self.t["pushed"]["sha"]), (new, new))
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD~1"), tip)
        self.assertEqual(self.t["landing_accepted"]["head"], new, "the person's Accept carries")

    def test_main_moving_again_before_the_retry_still_wakes_no_one(self):
        first = self.main_moves("one\nTWO\nthree\n")
        self.refuse_pushes()
        self.bring_up(first)
        self.refuse_pushes(False)
        tip = self.main_moves("one\nTWO\nTHREE\n")
        words = self.bring_up(tip)
        self.assertTrue(words.startswith(land_line.UPDATED), words)
        new = self.git(self.wt, "rev-parse", "HEAD")
        self.assertEqual((self.remote_head(), self.git(self.wt, "rev-parse", "HEAD~1")), (new, tip))

    def test_a_commit_its_agent_added_on_top_is_never_pushed_for_it(self):
        tip = self.main_moves("one\nTWO\nthree\n")
        self.refuse_pushes()
        self.bring_up(tip)
        self.refuse_pushes(False)
        self.write(self.wt, "more.txt", "more\n")
        self.git(self.wt, "add", ".")
        self.git(self.wt, "commit", "-q", "-m", "More")
        words = self.bring_up(tip)
        self.assertFalse(merge_gate.merge_waits(words), "its agent's to hand in")
        self.assertEqual(self.remote_head(), self.head, "never pushed unseen")

    def test_a_base_that_could_not_be_fetched_is_waited_for(self):
        other = os.path.join(self.root, "other")
        self.git(self.root, "clone", "-q", self.remote, other)
        self.write(other, "app.txt", "one\nTWO\nthree\n")
        self.git(other, "commit", "-qam", "Fix login")
        self.git(other, "push", "-q", "origin", "HEAD:main")
        tip = self.git(other, "rev-parse", "HEAD")   # on GitHub, and the project's folder can't fetch it
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "gone.git"))
        words = self.bring_up(tip)
        self.assertTrue(merge_gate.merge_waits(words), words)
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD"), self.head)


class AMergeRefusedOnlyForNow(Real):
    QUEUED = ('GraphQL: Repository rule violations found\n\nRequired status check "fork-check" is %s.\n\n '
              '(mergePullRequest)')
    UNCLEAN = ("X Pull request o/r#2 is not mergeable: the merge commit cannot be cleanly created.\n"
               "To have the pull request merged after all the requirements have been met, add the `--auto` flag.")

    def setUp(self):
        super().setUp()
        self.clock = [10_000_000_000]
        patch = mock.patch.object(github, "now", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)
        self.t["pushed"] = {"sha": self.head, "at": 1}

    def refused(self, err):
        again = {"state": "OPEN", "headRefOid": self.head, "mergeable": "MERGEABLE", "statusCheckRollup": up.GREEN}
        return merge_wait.after_refusal(self.s, self.t, again, err)

    def test_a_required_check_github_says_is_not_done_yet_is_waited_for(self):
        for state in ("queued", "expected", "in progress", "pending"):
            self.t["pr"].pop("refused", None)
            self.assertTrue(self.refused(self.QUEUED % state), state)

    def test_a_required_check_github_says_failed_is_said(self):
        self.assertFalse(self.refused(self.QUEUED % "failing"))

    def test_one_that_never_comes_is_said_in_the_end(self):
        self.assertTrue(self.refused(self.QUEUED % "expected"))
        self.clock[0] += github.CHECKS_START_MS + 1
        self.assertFalse(self.refused(self.QUEUED % "expected"))

    def test_not_cleanly_created_while_it_merges_cleanly_here_waits_a_while(self):
        self.assertTrue(self.refused(self.UNCLEAN), "GitHub still works the new base out")
        self.clock[0] += merge_wait.MERGEABLE_WAIT_MS + 1
        self.assertFalse(self.refused(self.UNCLEAN))

    def test_not_cleanly_created_over_a_real_conflict_is_said(self):
        self.write(self.wt, "app.txt", "one\nmine\nthree\n")
        self.git(self.wt, "commit", "-qam", "Change two")
        self.head = self.git(self.wt, "rev-parse", "HEAD")
        self.t["pushed"] = {"sha": self.head, "at": 1}
        self.main_moves("one\ntheirs\nthree\n")
        self.git(self.main, "fetch", "-q", "origin")
        self.assertFalse(self.refused(self.UNCLEAN))


def iso(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


MINUTE = 60000


class ChecksOnAHandedInTask(unittest.TestCase):
    """main's push runs: self.main_runs, newest first as (sha, minutes ago, {check: conclusion or None while running})."""
    setUp_flow, patch, git, commit = (delivery.TaskFlow.setUp, delivery.TaskFlow.patch, delivery.TaskFlow.git,
                                      delivery.TaskFlow.commit)
    setUp_systemic = delivery.Systemic.setUp

    def setUp(self):
        self.setUp_systemic()
        self.now = self.clock[0]
        self.main_runs = [("m1", 60, {"unit": "success", "lint": "success", "check": "success"})]
        self.patch(self.systemic, "base_history", self.history)
        self.patch(self.systemic, "check_rows", self.rows)
        self.patch(self.ghnews, "resting", lambda s, t: {"address": "t1"})
        self.patch(self.ghnews, "pr_comments", lambda repo, n: [])
        self.log = ""
        self.logs = {}      # job id -> its failed log; self.log answers any other
        self.asked = []
        self.has_tip = False   # its head has the base's newest commit

        def gh(*a, **k):
            if a[:2] != ("run", "view"):
                return False, "", ""
            self.asked.append(a)
            job = a[a.index("--job") + 1] if "--job" in a else None
            return True, self.logs.get(job, self.log), ""
        self.patch(self.ghnews, "gh", gh)
        self.patch(github_port.GhCli, "contains", lambda me, repo, head, sha: self.has_tip)
        self.brought = []
        self.bring = land_line.UPDATED + "main (m2): its checks run again."
        self.patch(land_line, "bring_up", lambda s, t, head, into, tip: (self.brought.append((head, into, tip)), self.bring)[1])
        self.task["ready_at"] = 1

    def history(self, repo, base):
        runs = []
        for sha, ago, checks in self.main_runs:
            done = all(checks.values())
            runs.append({"headSha": sha, "status": "completed" if done else "in_progress", "url": "u", "workflowName": "Check",
                         "conclusion": ("failure" if "failure" in checks.values() else "success") if done else "",
                         "createdAt": iso(self.now - ago * MINUTE)})
        return [r[0] for r in self.main_runs], runs

    def rows(self, repo, sha):
        checks = next((c for s, _, c in self.main_runs if s == sha), {})
        return [{"name": n, "status": "COMPLETED" if c else "IN_PROGRESS", "conclusion": (c or "").upper()}
                for n, c in checks.items()], True

    def check(self, name, conclusion="FAILURE", started=10, done=5):
        row = {"name": name, "detailsUrl": "https://github.com/o/r/actions/runs/9/job/1",
               "startedAt": iso(self.now - started * MINUTE)}
        if conclusion is None:
            return {**row, "status": "IN_PROGRESS", "conclusion": ""}
        return {**row, "status": "COMPLETED", "conclusion": conclusion, "completedAt": iso(self.now - done * MINUTE)}

    def look(self, *checks, head="abc"):
        """The tick reads its pull request. -> the news waiting for its agent, or None."""
        v = {"state": "OPEN", "headRefOid": head, "mergeable": "MERGEABLE", "statusCheckRollup": list(checks)}
        self.ghnews.pr_news(self.store, self.task, v, {})
        self.row = self.ghnews.red_waits(self.task, v)   # what its row says while nothing is its agent's
        return (self.task["pr"].pop("news", None) or {}).get("text")

    def later(self, minutes=3):
        self.clock[0] += minutes * MINUTE
        self.now = self.clock[0]

    def test_a_failure_of_its_own_reaches_its_agent_without_the_one_main_has(self):
        self.main_runs = [("m1", 30, {"unit": "failure", "lint": "success"})]
        news = self.look(self.check("unit"), self.check("lint"))
        self.assertIn('Check "lint" failed', news)
        self.assertNotIn('Check "unit"', news)

    def test_a_check_main_failed_when_it_ran_and_passes_now_is_brought_up_not_told(self):
        self.main_runs = [("m2", 2, {"unit": "success"}), ("m1", 30, {"unit": "failure"})]
        self.assertIsNone(self.look(self.check("unit", started=10, done=5)))
        self.assertEqual(self.brought, [("abc", "main", "m2")])
        self.assertEqual(self.row, self.bring)
        self.later()
        self.assertIsNone(self.look(self.check("unit", started=13, done=8)))
        self.assertEqual(len(self.brought), 1, "once per commit")

    def test_a_conflict_while_bringing_it_up_goes_to_its_agent(self):
        self.main_runs = [("m2", 2, {"unit": "success"}), ("m1", 30, {"unit": "failure"})]
        self.bring = "It is behind main, and it conflicts with main's newest commit (m2) in app.txt. Rebase onto main."
        self.assertIn("conflicts with main's newest commit", self.look(self.check("unit")))

    def test_a_push_that_did_not_go_out_is_tried_again_without_a_word(self):
        self.main_runs = [("m2", 2, {"unit": "success"}), ("m1", 30, {"unit": "failure"})]
        self.bring = land_line.PUSH_WAIT + " its branch, rebased onto main: HTTP 502"
        self.assertIsNone(self.look(self.check("unit")))
        self.later()
        self.assertIsNone(self.look(self.check("unit")))
        self.assertEqual(len(self.brought), 2)

    def test_a_check_on_a_branch_that_has_main_s_fix_is_its_own(self):
        """Which base a run tested is read from the branch, never a clock: a run queued across the fix is either."""
        self.main_runs = [("m2", 20, {"unit": "success"}), ("m1", 40, {"unit": "failure"})]
        self.has_tip = True
        self.assertIn('Check "unit" failed', self.look(self.check("unit", started=10)))
        self.assertEqual(self.brought, [])

    def test_a_job_main_skips_now_is_no_wait_on_main(self):
        self.main_runs = [("m2", 20, {"unit": "skipped"}), ("m1", 40, {"unit": "failure"})]
        self.assertIsNone(self.look(self.check("unit")))
        self.assertEqual(self.brought, [("abc", "main", "m2")])

    def test_a_failure_main_no_longer_has_is_not_waited_on_for_ever(self):
        self.main_runs = [("m2", 20, {"unit": "success"}), ("m1", 40, {"unit": "failure"})]
        self.has_tip = True
        self.task["base_hold"] = None
        self.assertNotEqual(self.look(self.check("unit")) or "", "")
        self.assertIsNone(self.ghnews.red_waits(self.task, {"headRefOid": "abc"}))

    def test_with_land_only_up_to_date_off_the_branch_is_never_rewritten(self):
        self.main_runs = [("m2", 2, {"unit": "success"}), ("m1", 30, {"unit": "failure"})]
        self.patch(land_line, "on", lambda s, t: False)
        self.assertIn('Check "unit" failed', self.look(self.check("unit")))
        self.assertEqual(self.brought, [])

    def test_a_check_failing_after_the_wait_ran_out_is_no_second_wake_for_the_commit(self):
        first = self.look(self.check("unit", done=25), self.check("slow", None))
        self.assertIn('Check "unit" failed', first)
        self.later()
        self.assertIsNone(self.look(self.check("unit", done=28), self.check("slow", "FAILURE", done=1)))

    def test_main_still_running_the_commit_it_ran_on_is_waited_for(self):
        self.main_runs = [("m2", 12, {"unit": None}), ("m1", 40, {"unit": "success"})]
        self.assertIsNone(self.look(self.check("unit", started=10, done=5)))
        self.main_runs = [("m2", 15, {"unit": "failure"}), ("m1", 43, {"unit": "success"})]
        self.later()
        self.assertIsNone(self.look(self.check("unit", started=13, done=8)))
        self.assertIn("base_hold", self.task, "main's own: held for main")

    def test_main_that_takes_too_long_to_say_is_not_waited_for(self):
        self.main_runs = [("m2", 40, {"unit": None}), ("m1", 60, {"unit": "success"})]
        self.assertIn('Check "unit" failed', self.look(self.check("unit", started=35, done=25)))

    def test_one_commit_s_red_checks_are_told_once_when_all_have_finished(self):
        self.assertIsNone(self.look(self.check("unit"), self.check("lint", None), self.check("check", None)))
        self.later()
        news = self.look(self.check("unit"), self.check("lint"), self.check("check"))
        for name in ("unit", "lint", "check"):
            self.assertIn(f'Check "{name}" failed', news)
        self.later()
        self.assertIsNone(self.look(self.check("unit"), self.check("lint"), self.check("check")))

    def test_a_check_that_never_finishes_does_not_hold_the_failure_back(self):
        self.assertIn('Check "unit" failed', self.look(self.check("unit", done=25), self.check("slow", None)))

    def test_a_log_with_no_failing_line_is_not_sent(self):
        self.logs["1"] = "tests\trun\t2026-12-06T10:00:00.000Z everything fine\n" * 50
        news = self.look(self.check("unit"))
        self.assertIn('Check "unit" failed', news)
        self.assertNotIn("everything fine", news)

    def test_another_job_s_failing_lines_are_never_sent(self):
        self.main_runs = [("m1", 30, {"unit": "failure", "lint": "success"})]
        self.logs["1"] = "tests\trun\t2026-12-06T10:00:00.000Z AssertionError: lint is the one\n"
        self.logs["2"] = "tests\trun\t2026-12-06T10:00:00.000Z AssertionError: unit is main's\n"
        lint = {**self.check("lint"), "detailsUrl": "https://github.com/o/r/actions/runs/9/job/1"}
        unit = {**self.check("unit"), "detailsUrl": "https://github.com/o/r/actions/runs/9/job/2"}
        news = self.look(unit, lint)
        self.assertIn("lint is the one", news)
        self.assertNotIn("unit is main", news)

    def test_its_agent_gets_the_failing_lines_not_the_log(self):
        noise = [f"tests\trun\t2026-12-06T10:00:00.000Z test_{i} (a.B) ... ok" for i in range(200)]
        failing = ["FAIL: test_login (test_app.Login)", "Traceback (most recent call last):",
                   '  File "test_app.py", line 8, in test_login', "AssertionError: 'in' != 'out'"]
        self.logs["1"] = "\n".join(noise[:100] + [f"tests\trun\t2026-12-06T10:00:01.000Z {x}" for x in failing] + noise[100:])
        news = self.look(self.check("unit"))
        for line in failing:
            self.assertIn(line, news.replace("&lt;", "<"))
        self.assertIn(("run", "view", "9", "--repo", "o/r", "--log-failed", "--job", "1"), self.asked)
        self.assertNotIn("test_199", news)
        self.assertNotIn("2026-12-06T10:00:01", news)
        self.assertLess(len(news), 1800)


if __name__ == "__main__":
    unittest.main()
