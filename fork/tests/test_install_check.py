"""The "Install each merge" schedule's check (fork/sync/precheck.py, fork/bin/install-check; dmalis/shepherdr#469):
no agent starts when a run would have nothing to do, and it never says "nothing" where settle would install."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import subprocess  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import syncworld  # noqa: E402
from sync import merged, precheck, state  # noqa: E402

CHECK = os.path.join(ROOT, "fork", "bin", "install-check")


class InstallCheck(syncworld.World):
    """The sync world: the fork's main is v3.2.21 plus our patch (a shipped file); the baseline is v3.2.21."""

    def setUp(self):
        super().setUp()
        self.edit(lease=None)       # no run holds the install: the usual state between runs
        self.glanced = []

    def check(self, owner=lambda run, folder: "done", due=0):
        return precheck.check(self.p, self.space, owner=owner, glance=lambda p, repo: self.glanced.append(repo),
                              due=lambda p, repo: due)

    def test_the_lease_let_go_while_the_check_read_it_is_work(self):
        """The owner's finish lets go of the lease between the check's read and its pending write (review, round 1):
        the merge would wait for a run that is over, so the check starts one."""
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()})
        self.our_merge("web/src/app.tsx", "app\n")

        def owner(run, folder):
            self.edit(lease=None)       # SYNC-7's finish, just now
            return "open"
        code, lines = self.check(owner=owner)
        self.assertEqual(code, 0, lines)
        self.assertIn("lease changed", lines[0])
        self.assertFalse(self.st().get("pending"), "nothing recorded for a run that is gone")
        with state.locked(self.p) as st:
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
        self.assertEqual(merged.settle(self.p, self.RUN, self.space, self.wt)["path"], "install-merged")

    def test_a_feedback_post_waiting_for_its_handoff_is_work(self):
        """Every run hands new Feedback posts to the Assistant (step 7.2): a merge that installs nothing still starts
        one while a post waits (review, round 1)."""
        self.edit(baseline={"sha": self.main0})
        code, lines = self.check(due=2)
        self.assertEqual(code, 0)
        self.assertIn("2 Feedback post(s) wait", lines[0])
        self.assertEqual(self.check(due=None)[0], 1, "unreadable: the next run or the release sync sends them")

    def test_a_shipped_change_is_work_naming_what_merged(self):
        code, lines = self.check()
        self.assertEqual(code, 0)
        self.assertIn(f"main's tip {self.main0[:12]} isn't installed yet", lines[0])
        self.assertIn("- our patch", lines)
        self.assertEqual(self.glanced, [], "work: the run reads CI itself")

    def test_main_installed_is_nothing(self):
        self.edit(baseline={"sha": self.main0})
        self.assertEqual(self.check(), (1, ["Nothing to install: main is installed."]))
        self.assertEqual(self.glanced, [self.space], "CI after the last installs is still read, once")

    def test_only_files_that_install_nothing_is_nothing(self):
        self.edit(baseline={"sha": self.main0})
        self.our_merge("docs/more.md")
        self.our_merge("fork/specs/more.md")
        code, lines = self.check()
        self.assertEqual((code, lines), (1, ["Nothing to install: every path changed since the install installs "
                                             "nothing."]))

    def test_a_shipped_file_after_docs_is_work(self):
        self.edit(baseline={"sha": self.main0})
        self.our_merge("docs/more.md")
        self.our_merge("web/src/app.tsx", "app\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_quarantined_tip_is_nothing(self):
        self.edit(quarantine=[{"sha": self.main0, "step": "health", "at": state.stamp()}])
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("quarantined", lines[0])

    def test_a_held_tip_is_nothing(self):
        self.edit(held=[{"blocker": "main-hooks", "kind": "hooks", "head": self.main0}])
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("held already (main-hooks)", lines[0])

    def test_held_for_the_update_permission_is_work(self):
        """The permission may be on now: a run tries again (settle's held_at leaves it out the same way)."""
        self.edit(held=[{"blocker": "main-permission", "kind": "permission", "head": self.main0}])
        self.assertEqual(self.check()[0], 0)

    def test_an_open_lease_owner_gets_the_merge_and_no_agent_starts(self):
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()})
        self.our_merge("web/src/app.tsx", "app\n")
        code, lines = self.check(owner=lambda run, folder: "open")
        self.assertEqual(code, 1)
        self.assertIn("run SYNC-7 holds the install's lease", lines[0])
        self.assertEqual(self.st()["pending"]["titles"], ["another patch"], "its finish says again and installs it")
        self.assertEqual(self.st()["lease"]["run"], "SYNC-7", "never taken")

    def test_a_queued_merge_survives_a_dead_worker(self):
        """#739's major: the install's run got a second merge (pending) and its worker died; the watchdog made the
        install healthy and kept the lease for that merge. The next check reads the run gone (`shepherdr-task
        show`, a fake here): work, the merge still recorded; the next run takes the lease over and settle installs
        main's tip, clearing it."""
        fakes = mock.patch.dict(os.environ, self.env())        # the fake shepherdr-task first on PATH, in-process
        fakes.start()
        self.addCleanup(fakes.stop)
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()}, phase="healthy",
                  baseline={"sha": self.main0})
        self.our_merge("web/src/app.tsx", "app\n")
        self.set_ht({"SYNC-7": {"state": "running", "alive": True, "status": "working"}})
        self.assertEqual(self.check(owner=state.task_state)[0], 1, "its run still at work installs it")
        self.assertEqual(self.st()["pending"]["titles"], ["another patch"])
        dead = {"state": "running", "alive": False, "status": "needs", "needs": "stopped", "stopped_by": "error",
                "stopped_why": "Its agent is no longer running.", "automation_ref": "SD-A2"}
        held = {"paused": True, "last_error": {"kind": "provider", "message": "Paused after the provider stopped a run."}}
        self.set_ht({"SYNC-7": dead, "autos": {"SD-A2": held}})
        self.assertEqual(self.check(owner=state.task_state)[0], 1, "a provider's stop holds: no other run carries on")
        self.set_ht({"SYNC-7": dead, "autos": {"SD-A2": {"paused": False, "last_error": None}}})
        code, lines = self.check(owner=state.task_state)
        self.assertEqual(code, 0, lines)
        self.assertIn("isn't installed yet", lines[0])
        self.assertEqual(self.st()["pending"]["titles"], ["another patch"], "kept for the run that takes it")
        with state.locked(self.p) as st:
            took = state.take_lease(st, self.RUN, self.space)
        self.assertEqual(took, {"run": "SYNC-7", "was": "gone"})
        out = merged.settle(self.p, self.RUN, self.space, self.wt)
        self.assertEqual(out["path"], "install-merged")
        self.assertFalse(self.st().get("pending"), "main held it when settle pinned the tip")

    def test_a_gone_owner_whose_schedule_read_fails_once_still_gets_a_run(self):
        """Final check: the fold reaches this check for a dead run, and its schedule read (`auto show`) fails once.
        "Nothing" would drop the folded trigger for good; so the merge is recorded and the check is work. The run
        it starts reads again: a paused schedule (the person's pause, no provider mark) holds; resumed, the run
        takes the lease over and settle installs main's tip."""
        fakes = mock.patch.dict(os.environ, self.env())
        fakes.start()
        self.addCleanup(fakes.stop)
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()}, phase="healthy",
                  baseline={"sha": self.main0})
        self.our_merge("web/src/app.tsx", "app\n")
        dead = {"state": "running", "alive": False, "status": "needs", "needs": "stopped", "stopped_by": "error",
                "stopped_why": "Its agent is no longer running.", "automation_ref": "SD-A2"}
        self.set_ht({"SYNC-7": dead, "autos": {}})                              # `auto show` fails
        code, lines = self.check(owner=state.task_state)
        self.assertEqual(code, 0, lines)
        self.assertIn("can't be read just now: this run reads it again", lines[0])
        self.assertEqual(self.st()["pending"]["titles"], ["another patch"], "recorded all the same")
        with state.locked(self.p) as st, self.assertRaises(state.Refused):
            state.take_lease(st, self.RUN, self.space)                          # still unreadable: never taken
        self.set_ht({"SYNC-7": dead, "autos": {"SD-A2": {"paused": True, "last_error": None}}})
        self.assertEqual(self.check(owner=state.task_state)[0], 1, "paused, even with no provider mark: it holds")
        with state.locked(self.p) as st, self.assertRaises(state.Refused):
            state.take_lease(st, self.RUN, self.space)
        self.set_ht({"SYNC-7": dead, "autos": {"SD-A2": {"paused": False, "last_error": None}}})
        with state.locked(self.p) as st:
            self.assertEqual(state.take_lease(st, self.RUN, self.space), {"run": "SYNC-7", "was": "gone"})
        out = merged.settle(self.p, self.RUN, self.space, self.wt)
        self.assertEqual(out["path"], "install-merged")
        self.assertFalse(self.st().get("pending"), "main held it when settle pinned the tip")

    def test_an_unreadable_owner_counts_as_open(self):
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()})
        self.assertEqual(self.check(owner=lambda run, folder: "unknown")[0], 1)
        self.assertTrue(self.st()["pending"])

    def test_a_stopped_run_is_work_to_resume(self):
        self.edit(lease={"run": "SYNC-7", "folder": self.space, "at": state.stamp()}, phase="installing",
                  baseline={"sha": self.main0})
        code, lines = self.check(owner=lambda run, folder: "done")
        self.assertEqual(code, 0)
        self.assertIn("stopped at phase installing", lines[0])

    def test_broken_records_the_merge_and_starts_nothing(self):
        self.edit(phase="broken")
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("phase broken", lines[0])
        self.assertTrue(self.st()["pending"])

    def test_no_baseline_is_work(self):
        self.edit(baseline=None)
        self.assertEqual(self.check()[0], 0)

    def test_an_untold_red_ci_with_nothing_to_install_is_work(self):
        """A red CI verdict nobody heard of yet goes in a run's --told: so that run starts, though nothing installs."""
        self.edit(baseline={"sha": self.main0}, ci={self.main0: {
            "verdict": "red", "told": False, "installed": state.stamp(), "titles": ["our patch"],
            "names": {"check": {"state": "red", "by": self.main0, "title": "our patch"}}}})
        code, lines = self.check()
        self.assertEqual(code, 0)
        self.assertIn("CI on main has a result nobody was told of yet", lines[0])
        self.assertIn("Main has been red since “our patch” merged; installs go on.", lines[1])
        self.assertFalse(self.st()["ci"][self.main0]["told"], "the run tells it, not the check")

    def test_it_says_nothing_exactly_where_settle_does(self):
        """For each state, the check's nothing is settle's nothing or skip, and its work is settle's install."""
        cases = [dict(baseline={"sha": self.main0}), dict(), dict(quarantine=[{"sha": self.main0, "step": "health"}])]
        for i, case in enumerate(cases):
            with self.subTest(case=i):
                self.edit(**{"lease": None, "phase": None, "quarantine": [], "baseline": {"sha": self.v21}, **case})
                code, _ = self.check()
                self.edit(lease=None)
                with state.locked(self.p) as st:
                    state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
                path = merged.settle(self.p, self.RUN, self.space, self.wt)["path"]
                self.edit(lease=None)
                self.assertEqual(code == 1, path in ("nothing", "skip"), (case, path))
                self.edit(phase=None, candidate=None, run=None)


class TheCommand(syncworld.World):
    def run_check(self, cwd):
        return subprocess.run([sys.executable, CHECK, "--root", self.root], capture_output=True, text=True,
                              env=self.env(), cwd=cwd, timeout=120)

    def test_exit_codes_as_the_schedule_gate_reads_them(self):
        self.edit(lease=None)
        r = self.run_check(self.space)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("isn't installed yet", r.stdout)
        self.edit(baseline={"sha": self.main0})
        r = self.run_check(self.space)
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "Nothing to install: main is installed."))

    def test_an_error_starts_the_run_never_nothing(self):
        """Work, not a failed check: the gate starts a run for a check's first failure only, so a second failing
        merge would wait unseen (review, round 1)."""
        self.edit(lease=None)
        syncworld.git(self.space, "remote", "set-url", "origin", "https://example.invalid/someone/else.git")
        for _ in range(2):
            r = self.run_check(self.space)
            self.assertEqual(r.returncode, 0)
            self.assertIn("origin isn't dmalis/shepherdr", r.stderr)
            self.assertIn("The check couldn't decide (origin isn't dmalis/shepherdr)", r.stdout)


if __name__ == "__main__":
    unittest.main()
