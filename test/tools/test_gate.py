"""The sync PR's one merge route and main's checks (docs/specs/sync-pipeline.md, "Merge and finish", build task 3):
every gate of `tools/pipeline merge` holds the run on its own, the merge is a real merge commit in a bare stand-in for
the fork (gh faked), its verification catches a squash, and main's checks read upstream's own push trigger. Plus
pins on the two workflows the gates read by name."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import time  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

from syncworld import GREEN, World, git  # noqa: E402
from sync import gate, release, state  # noqa: E402

RUNNING = [{"name": "check", "status": "in_progress", "conclusion": None},
           {"name": "fork-check", "status": "completed", "conclusion": "success"}]


class Merge(World):
    def setUp(self):
        super().setUp()
        self.rel = self.upstream_release("v3.2.22")
        self.assertEqual(self.sync("select")[1]["path"], "take")
        self.merge, self.head = self.sync_branch("v3.2.22", self.rel)
        self.assertEqual(self.sync("review-inputs", paths_ok=True)[0], 0)
        with state.locked(self.p) as st:
            state.record_trial(st, self.head, release.tree(self.wt, self.head))
        self.assertEqual(self.st()["phase"], "tried")
        self.pr = {"number": 7, "state": "OPEN", "isDraft": False, "baseRefName": "main",
                   "headRefName": "sync/v3.2.22", "headRefOid": self.head, "isCrossRepository": False,
                   "headRepository": {"name": "shepherdr"}, "mergeCommit": None}
        self.set_gh(prs={"7": self.pr})
        self.reviewed(self.head)

    def reviewed(self, head):
        self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 1, "of": 2,
                                                                       "last": {"head": head, "text": "No findings.\n\nRisky change: no\nVerdict: nothing to fix"}}}})

    def held_at(self, gate_name, *args):
        code, out = self.sync("merge", "7", *args)
        self.assertEqual((code, out.get("outcome"), out.get("kind"), out.get("gate")), (1, "held", "gate", gate_name),
                         out)
        self.assertFalse([c for c in self.gh_calls() if c[:2] == ["pr", "merge"]], "nothing merged")
        self.assertEqual(self.st()["phase"], "tried")
        return out

    def test_it_merges_verifies_and_reads_mains_checks(self):
        code, out = self.sync("merge", "7")
        self.assertEqual(code, 0, out)
        mc = out["candidate"]
        self.assertEqual(git(self.origin, "rev-parse", "main"), mc)
        self.assertEqual(git(self.origin, "rev-list", "--parents", "-n", "1", mc).split()[1:], [self.main0, self.head])
        st = self.st()
        self.assertEqual((st["phase"], st["candidate"], st["release"]["merged"], st["run"]["merged"]),
                         ("merged", mc, True, True))
        self.assertTrue(state.checks_passed(st, mc))
        merges = [c for c in self.gh_calls() if c[:2] == ["pr", "merge"]]
        self.assertEqual(merges, [["pr", "merge", "7", "-R", "dmalis/shepherdr", "--merge", "--match-head-commit",
                                   self.head]])
        for c in self.gh_calls():
            self.assertTrue("dmalis/shepherdr" in c or any(x.startswith("repos/dmalis/shepherdr/") for x in c), c)
        # called again (a resume): main's checks only, no second merge
        code, out = self.sync("merge", "7")
        self.assertEqual((code, out["candidate"]), (0, mc))
        self.assertEqual(len([c for c in self.gh_calls() if c[:2] == ["pr", "merge"]]), 1)

    def test_the_pull_request_gate(self):
        for change in ({"state": "CLOSED"}, {"isDraft": True}, {"baseRefName": "release"},
                       {"headRefName": "sync/v3.2.21"}, {"isCrossRepository": True}, {"headRefOid": self.main0}):
            with self.subTest(change):
                self.set_gh(prs={"7": dict(self.pr, **change)})
                self.held_at("pr")

    def test_the_review_gate_wants_a_round_on_the_exact_head(self):
        self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 0, "of": 2}}})
        self.held_at("review")
        self.reviewed(self.merge)
        out = self.held_at("review")
        self.assertIn(self.merge[:12], out["why"])
        # rounds used up and the last one on an earlier commit: still held, the person decides
        self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 2, "of": 2,
                                                                       "last": {"head": self.merge}}}})
        self.held_at("review")

    def test_a_round_that_ends_in_must_fix_holds(self):
        """The round on the head is the reviewer's own words, read by Herdr's rules (review_log): must fix on its last
        line holds the merge, bold or not; only nothing to fix merges."""
        for line in ("Verdict: must fix", "Verdict: **must fix**", "**Verdict:** Must-fix"):
            with self.subTest(line):
                self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 1, "of": 2, "last": {
                    "head": self.head, "text": "## Must fix\n\n- **Major**: x\n\nRisky change: no\n" + line}}}})
                out = self.held_at("review")
                self.assertIn("must fix", out["why"])
        self.assertEqual(gate.review_words("Verdict: must fix\n\nVerdict: nothing to fix")[0], "clear",
                         "its last line counts")
        self.assertEqual(gate.review_words("No findings."), (None, "no risk line"))
        self.assertEqual(gate.review_words(None), (None, "no risk line"))

    def test_a_round_without_a_clear_verdict_holds(self):
        """The review of #733: a worker's `reviewed --report` saves the report on one line (" ".join(report.split()),
        commands.py), so its "Verdict: must fix" can't be read as a verdict line. Such a round, or one with no
        verdict at all, holds: only the reviewer's clear verdict on the exact head merges."""
        report = "## Must fix\n\n- **Blocker**: x\n\nRisky change: yes, x\nVerdict: must fix"
        saved = " ".join(report.split())[:2000]           # what the --report record keeps
        self.assertEqual(gate.review_words(saved)[0], None)
        for text in (saved, "No findings.", ""):
            with self.subTest(text):
                self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 1, "of": 2, "last": {
                    "head": self.head, "text": text}}}})
                out = self.held_at("review")
                self.assertIn("no clear verdict", out["why"])

    def test_the_risk_line_is_read_and_doesnt_hold(self):
        """AGENTS.md: a sync merges once its checks pass. The reviewer's risk line, by Herdr's rule, goes into merge's
        output for the run's summary."""
        self.set_ht({self.RUN: {"state": "running", "review_rounds": {"used": 1, "of": 2, "last": {
            "head": self.head, "text": "Nothing.\n\nRisky change: yes, migrates saved task data\nVerdict: nothing to fix"}}}})
        code, out = self.sync("merge", "7")
        self.assertEqual((code, out["risk"]), (0, "yes: migrates saved task data"), out)
        self.assertEqual(gate.review_words("x\nRisky change: no\nVerdict: nothing to fix"), ("clear", "no"))
        self.assertEqual(gate.review_words("x\nVerdict: nothing to fix"), ("clear", "no risk line"))

    def test_main_moved_on_is_not_up_to_date(self):
        moved = self.our_merge()
        out = self.held_at("up-to-date")
        self.assertEqual(out["why"], f"{moved} is not an ancestor of {self.head}")

    def test_main_moving_while_the_checks_ran_is_caught_before_the_merge(self):
        self.set_gh(advance_on_checks=self.head)
        out = self.held_at("up-to-date")
        moved = git(self.origin, "rev-parse", "main")
        self.assertNotEqual(moved, self.main0)
        self.assertEqual(out["why"], f"{moved} is not an ancestor of {self.head}")

    def test_a_run_that_takes_the_lease_over_resumes_the_merge(self):
        """The run that tried the head ended (done) before merging; the next run takes the lease over and merges,
        the review rounds read from the run that recorded the head."""
        self.set_ht({self.RUN: {"state": "done", "review_rounds": {"used": 1, "of": 2, "last": {
                         "head": self.head, "text": "No findings.\nVerdict: nothing to fix"}}},
                     "SYNC-2": {"state": "running"}})
        with state.locked(self.p) as st:          # preflight's takeover (its CLI wiring: test_state's SyncCommand)
            self.assertEqual(state.take_lease(st, "SYNC-2", self.space, owner=lambda *a: "done"),
                             {"run": self.RUN, "was": "done"})
            self.assertEqual(state.adopt_run(st, "SYNC-2", self.space, start=self.head), self.RUN)
        r = self.st()["run"]
        self.assertEqual((r["key"], r["took_from"], r["path"]), ("SYNC-2", self.RUN, "take"))
        code, out = self.sync("merge", "7")
        self.assertEqual(out["outcome"], "stop", "the earlier run no longer owns it")
        code, out = self.sync("merge", "7", run="SYNC-2")
        self.assertEqual((code, self.st()["phase"]), (0, "merged"), out)
        code, out = self.sync("finish", run="SYNC-2", paths_ok=True)
        self.assertIn("hasn't ended (phase merged)", out["why"], "the install steps come next, in this run")

    def test_the_release_must_be_an_ancestor_of_the_head(self):
        other = self.upstream_commit("after the release")
        self.edit(release={"tag": "v3.2.22", "sha": other})
        out = self.held_at("ancestry")
        self.assertEqual(out["why"], f"{other} is not an ancestor of {self.head}", "facts, never a guess at why")

    def test_the_heads_checks(self):
        self.set_gh(checks={self.head: [GREEN[0], dict(GREEN[1], conclusion="failure")]})
        self.held_at("checks")
        self.set_gh(checks={self.head: [GREEN[1]]})          # check hasn't appeared yet: wait, then call again
        code, out = self.sync("merge", "7")
        self.assertEqual((code, out["outcome"]), (1, "wait"), out)
        self.set_gh(checks={self.head: RUNNING})
        code, out = self.sync("merge", "7")
        self.assertEqual(out["outcome"], "wait")
        first = self.st()["waits"][f"pr:{self.head}"]
        self.sync("merge", "7")
        self.assertEqual(self.st()["waits"][f"pr:{self.head}"], first, "the 30 minutes count from the first wait")
        with state.locked(self.p) as st:                      # 30 minutes on, still running: held
            st["waits"][f"pr:{self.head}"] = state.stamp(time.time() - gate.CHECKS_WAIT_S - 5)
        out = self.held_at("checks")
        self.assertIn("30 minutes", out["why"])
        self.set_gh(checks_unread=True)
        self.held_at("checks")

    def test_a_cancelled_head_check_with_a_newer_passed_run_merges(self):
        # #738: the head's own check cancelled by a second run of it on the same head, which passed
        self.set_gh(checks={"*": GREEN, self.head: [dict(GREEN[0], conclusion="cancelled", id=1),
                                                    dict(GREEN[0], id=2), GREEN[1]]})
        code, out = self.sync("merge", "7")
        self.assertEqual((code, self.st()["phase"]), (0, "merged"), out)

    def test_the_trial_must_have_passed_on_the_head(self):
        with state.locked(self.p) as st:
            st["trials"] = []
        self.held_at("trial")

    def test_a_squash_fails_verification(self):
        self.set_gh(merge="squash")
        code, out = self.sync("merge", "7")
        self.assertEqual((code, out["outcome"], out["gate"]), (1, "held", "verify"), out)
        self.assertIn("parents", out["why"])
        self.assertEqual(self.st()["phase"], "tried", "never recorded as the candidate")

    def test_a_merge_that_died_before_its_record_is_verified_on_the_next_call(self):
        self.set_gh(merge="fail")
        code, out = self.sync("merge", "7")
        self.assertEqual((code, out["gate"]), (1, "merge"))
        self.assertEqual(self.st()["sync"]["main_before"], self.main0)
        self.set_gh(merge="merge")
        # GitHub merged it after all (the call died after the merge): the next call verifies, merges nothing
        import subprocess
        subprocess.run([os.path.join(self.bin, "gh"), "pr", "merge", "7", "-R", "dmalis/shepherdr", "--merge",
                        "--match-head-commit", self.head], env=self.env(), check=True)
        n = len(self.gh_calls())
        code, out = self.sync("merge", "7")
        self.assertEqual((code, self.st()["phase"]), (0, "merged"), out)
        self.assertFalse([c for c in self.gh_calls()[n:] if c[:2] == ["pr", "merge"]])

    def test_mains_checks_hold_or_wait_after_the_merge(self):
        self.set_gh(checks={"*": GREEN, self.head: GREEN})
        # the merge commit's own checks: fork-check failed
        def merged_with(checks):
            self.set_gh(checks={self.head: GREEN, "*": checks})
            return self.sync("merge", "7")
        code, out = merged_with([GREEN[0], dict(GREEN[1], conclusion="cancelled")])
        self.assertEqual((code, out["gate"]), (1, "main-checks"), out)
        self.assertIn("fork-check failed: cancelled", out["why"], "fork-check runs per SHA: no newer push cancels it")
        self.assertEqual(self.st()["phase"], "merged", "merged: the install waits on main's checks")
        # upstream's check cancelled is no verdict: it waits for the newer run, never holds as failed
        code, out = merged_with([dict(GREEN[0], conclusion="cancelled"), GREEN[1]])
        self.assertEqual(out["outcome"], "wait", out)
        self.assertIn("check waiting for the newer run", out["why"])
        self.assertNotIn("cancelled", out["why"])
        code, out = merged_with(RUNNING)
        self.assertEqual(out["outcome"], "wait")
        code, out = merged_with(GREEN)
        self.assertEqual(code, 0)

    def test_only_the_leases_owner_after_its_trial(self):
        code, out = self.sync("merge", "7", run="SYNC-2")
        self.assertEqual(out["outcome"], "stop")
        self.edit(phase="branch-pushed")
        code, out = self.sync("merge", "7")
        self.assertEqual(out["outcome"], "stop")
        self.assertIn("after its trial", out["why"])


class MainChecks(World):
    """Main's checks on a candidate: fork-check always, upstream's check when its push trigger would run."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml")) as f:
            self.write(self.ours, ".github/workflows/check.yml", f.read())
        self.with_yml = self.commit(self.ours, "the workflow")
        git(self.ours, "push", "-q", "origin", "main")
        git(self.wt, "fetch", "-q", "origin")
        env = mock.patch.dict(os.environ, self.env())     # in-process: the fakes first on PATH
        env.start()
        self.addCleanup(env.stop)

    def candidate(self, path, text="x\n"):
        old = git(self.ours, "rev-parse", "HEAD")
        self.write(self.ours, path, text)
        sha = self.commit(self.ours, path)
        git(self.ours, "push", "-q", "origin", "main")
        git(self.wt, "fetch", "-q", "origin")
        return old, sha

    def test_a_code_change_expects_check(self):
        old, sha = self.candidate("bin/tool.py")
        self.assertEqual(gate.check_expected(self.wt, sha, old), (True, ["*.md", "docs/**", ".agents/**/*.md", ".claude/**/*.md", ".github/**/*.md", "test/**/*.md", "tools/**/*.md"]))
        self.set_gh(checks={sha: [GREEN[1]]})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "wait")
        self.set_gh(checks={sha: GREEN})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "pass")
        self.assertTrue(state.checks_passed(self.st(), sha))

    def test_a_docs_only_change_needs_fork_check_and_a_passed_check_before_it(self):
        old, sha = self.candidate("docs/more.md")
        self.assertEqual(gate.check_expected(self.wt, sha, old)[0], False)
        self.set_gh(checks={sha: [GREEN[1]], old: GREEN})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "pass")
        # no commit before it whose check passed: held
        self.set_gh(checks={sha: [GREEN[1]], "*": []})
        with self.assertRaises(state.Refused) as e:
            gate.main_checks(self.p, self.wt, sha, old)
        self.assertEqual(e.exception.fields["gate"], "main-checks")

    CANCELLED = [dict(GREEN[0], conclusion="cancelled"), GREEN[1]]
    RED = [dict(GREEN[0], conclusion="failure"), GREEN[1]]

    def test_a_cancelled_run_then_a_passed_one_passes(self):
        old, sha = self.candidate("bin/tool.py")
        _, newer = self.candidate("bin/other.py")        # its push cancelled the candidate's check
        self.set_gh(checks={sha: self.CANCELLED, newer: GREEN})
        result, got = gate.main_checks(self.p, self.wt, sha, old)
        self.assertEqual((result, got["check"]), ("pass", "success"))
        self.assertTrue(state.checks_passed(self.st(), sha))
        # the newest finished run decides: a newer one still running leaves an older finished one to decide
        _, newest = self.candidate("bin/third.py")
        self.set_gh(checks={sha: self.CANCELLED, newer: GREEN, newest: RUNNING})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "pass")

    def test_a_cancelled_run_then_a_failed_one_holds(self):
        old, sha = self.candidate("bin/tool.py")
        _, newer = self.candidate("bin/other.py")
        self.set_gh(checks={sha: self.CANCELLED, newer: self.RED})
        with self.assertRaises(state.Refused) as e:
            gate.main_checks(self.p, self.wt, sha, old)
        self.assertEqual((e.exception.fields["gate"], e.exception.fields["outcome"]), ("main-checks", "held"))
        self.assertIn(f"check failed: failure on {newer[:12]}", e.exception.why)
        self.assertNotIn("cancelled", e.exception.why)

    def test_a_cancelled_run_alone_waits_for_the_newer_run(self):
        old, sha = self.candidate("bin/tool.py")
        self.set_gh(checks={sha: self.CANCELLED})
        result, got = gate.main_checks(self.p, self.wt, sha, old)
        self.assertEqual((result, got["check"]), ("wait", "waiting for the newer run"))
        # a newer push whose run hasn't finished: still waiting for it
        _, newer = self.candidate("bin/other.py")
        self.set_gh(checks={sha: self.CANCELLED, newer: RUNNING})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old), ("wait", {"check": gate.NEWER,
                                                                                "fork-check": "success"}))
        # none finished within the gate's 30 minutes: held as today, in the same words
        with self.assertRaises(state.Refused) as e:
            gate.main_checks(self.p, self.wt, sha, old, now=lambda: time.time() + gate.CHECKS_WAIT_S + 1)
        self.assertEqual(e.exception.fields["gate"], "main-checks")
        self.assertIn("didn't end within 30 minutes (check waiting for the newer run, fork-check success)",
                      e.exception.why)
        self.assertNotIn("cancelled", e.exception.why)
        self.assertFalse(state.checks_passed(self.st(), sha))

    def test_a_rerun_after_a_cancel_counts(self):
        old, sha = self.candidate("bin/tool.py")
        self.set_gh(checks={sha: self.CANCELLED + [GREEN[0]]})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "pass")

    def test_a_docs_only_candidate_after_a_cancelled_run_is_covered_by_the_newer_one(self):
        # the held case: a code merge's check was cancelled, a docs-only merge on top runs no check, and the next
        # merge's run covers both
        _, code = self.candidate("bin/tool.py")
        old, sha = self.candidate("docs/more.md")
        self.assertEqual(gate.check_expected(self.wt, sha, old)[0], False)
        # nothing newer yet: it waits while its fork-check runs (a newer push may still land), then holds as today
        self.set_gh(checks={code: self.CANCELLED, sha: [RUNNING[0] | {"name": "fork-check"}], "*": []})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "wait")
        self.set_gh(checks={code: self.CANCELLED, sha: [GREEN[1]], "*": []})
        with self.assertRaises(state.Refused) as e:
            gate.main_checks(self.p, self.wt, sha, old)
        self.assertIn("no check run comes", e.exception.why)
        _, newer = self.candidate("bin/other.py")
        self.set_gh(checks={code: self.CANCELLED, sha: [GREEN[1]], newer: RUNNING, "*": []})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old), ("wait", {"check": gate.NEWER,
                                                                                "fork-check": "success"}))
        self.set_gh(checks={code: self.CANCELLED, sha: [GREEN[1]], newer: GREEN, "*": []})
        self.assertEqual(gate.main_checks(self.p, self.wt, sha, old)[0], "pass")
        self.set_gh(checks={code: self.CANCELLED, sha: [GREEN[1]], newer: self.RED, "*": []})
        with self.assertRaises(state.Refused) as e:
            gate.main_checks(self.p, self.wt, sha, old)
        self.assertIn(f"check failed: failure on {newer[:12]}", e.exception.why)

    def test_a_newer_failure_holds_and_a_newer_pass_never_clears_a_failure(self):
        old, sha = self.candidate("bin/tool.py")
        _, newer = self.candidate("bin/other.py")
        for own, after, words in ((GREEN, self.RED, f"check failed: failure on {newer[:12]}"),
                                  (self.RED, GREEN, "check failed: failure,"),
                                  ([GREEN[0], dict(GREEN[1], conclusion="cancelled")], GREEN,
                                   "fork-check failed: cancelled")):
            with self.subTest(words):
                self.set_gh(checks={sha: own, newer: after})
                with self.assertRaises(state.Refused) as e:
                    gate.main_checks(self.p, self.wt, sha, old)
                self.assertIn(words, e.exception.why)
        self.assertFalse(state.checks_passed(self.st(), sha))

    def test_a_sync_prs_cancelled_head_check_still_holds(self):
        # the PR gate reads the exact head: a newer push there is a new head, so a cancelled run alone stays a failure
        self.assertEqual(gate.runs_state(self.CANCELLED, gate.CHECKS)["check"], "failed: cancelled")

    def test_a_cancelled_run_with_a_newer_run_of_the_same_check_is_no_verdict(self):
        # #738: GitHub cancelled a PR head's check when a second run of it started on the same head; the newer run
        # decides, as main's `check` already does
        cancelled = dict(GREEN[0], conclusion="cancelled", id=1)
        passed, running, red = dict(GREEN[0], id=2), dict(RUNNING[0], id=2), dict(self.RED[0], id=2)
        for order in ([cancelled, passed], [passed, cancelled]):          # the API's order doesn't matter
            self.assertEqual(gate.runs_state([*order, GREEN[1]], gate.CHECKS),
                             {"check": "success", "fork-check": "success"})
        self.assertEqual(gate.runs_state([cancelled, running, GREEN[1]], gate.CHECKS)["check"], "running")
        self.assertEqual(gate.runs_state([cancelled, red, GREEN[1]], gate.CHECKS)["check"], "failed: failure")
        # two cancelled runs and nothing else: still no pass
        self.assertEqual(gate.runs_state([cancelled, dict(cancelled, id=2), GREEN[1]], gate.CHECKS)["check"],
                         "failed: cancelled")

    def test_a_cancelled_run_after_a_passed_one_still_holds(self):
        # #738 review: the newest run of the check was cancelled, and nothing followed it: an older pass masks nothing
        older, newer = dict(GREEN[0], id=1), dict(GREEN[0], conclusion="cancelled", id=2)
        for order in ([older, newer], [newer, older]):
            self.assertEqual(gate.runs_state([*order, GREEN[1]], gate.CHECKS)["check"], "failed: cancelled")
        # without ids, GitHub's start time orders them
        a = dict(GREEN[0], id=None, started_at="2026-11-30T10:00:00Z")
        b = dict(GREEN[0], conclusion="cancelled", id=None, started_at="2026-11-30T10:05:00Z")
        self.assertEqual(gate.runs_state([a, b, GREEN[1]], gate.CHECKS)["check"], "failed: cancelled")

    def test_a_queued_run_after_a_cancelled_one_waits(self):
        # #738 review: the replacement is still queued (GitHub gives it no started_at yet); its id says it is newer,
        # so the gate waits for it rather than failing on the cancelled one
        gone = dict(GREEN[0], conclusion="cancelled", id=100, started_at="2026-11-30T10:00:00Z")
        queued = dict(RUNNING[0], status="queued", id=101, started_at=None)
        for order in ([gone, queued], [queued, gone]):
            self.assertEqual(gate.runs_state([*order, GREEN[1]], gate.CHECKS)["check"], "running")
        # no ids at all: a run not started yet is still the later one
        self.assertEqual(gate.runs_state([dict(gone, id=None), dict(queued, id=None), GREEN[1]],
                                         gate.CHECKS)["check"], "running")


class Workflows(unittest.TestCase):
    """What the gates read from the workflows, pinned: a change upstream (or ours) breaks these first."""

    def read(self, name):
        with open(os.path.join(ROOT, ".github", "workflows", name)) as f:
            return f.read()

    def test_upstreams_push_trigger_and_job_name(self):
        text = self.read("check.yml")
        self.assertEqual(gate.push_paths_ignore(text), ["*.md", "docs/**", ".agents/**/*.md", ".claude/**/*.md", ".github/**/*.md", "test/**/*.md", "tools/**/*.md"])
        self.assertRegex(text, r"(?m)^  check:\n    name: check$")

    def test_our_fork_check_has_no_paths_ignore(self):
        text = self.read("fork-check.yml")
        self.assertEqual(gate.push_paths_ignore(text), [])
        self.assertRegex(text, r"(?m)^  fork-check:\n    name: fork-check$")

    def test_shapes_it_cant_read_expect_a_run(self):
        for text in ("on: push\n", "on:\n  pull_request:\n", "on:\n  push:\n    paths:\n      - 'x/**'\n",
                     "on:\n  push: {branches: [main]}\n", ""):
            with self.subTest(text):
                self.assertIsNone(gate.push_paths_ignore(text))
        self.assertEqual(gate.push_paths_ignore("on:\n  push:\n    paths-ignore: ['a/**', \"*.txt\"]\n"),
                         ["a/**", "*.txt"])

    def test_globs(self):
        pats = ["**/*.md", "docs/**"]
        for path, want in (("README.md", True), ("docs/specs/x.md", True), ("docs/a/b.py", True),
                           ("bin/shepherdr", False), ("docs.md", True), ("web/docs/x.ts", False), ("a.mdx", False)):
            with self.subTest(path):
                self.assertEqual(gate.ignored(path, pats), want)
        self.assertIsNone(gate.ignored("x", ["!docs/**"]))


if __name__ == "__main__":
    unittest.main()
