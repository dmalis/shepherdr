"""An install run that found another run holding the install's lease (#848 phase 2, feedback 0a215ad457 and
469506a1a0), through tools/install-merged's walk with the real tools/pipeline steps under it (test_promote's
InProcessWalk): the run that ends `nothing` says which run holds the lease and why, a call after that run let go
starts it fresh, and a run the person stopped or archived gives the lease up."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "test", "tools"))
import syncworld  # noqa: E402
from sync import merged, precheck, promote, state, walk  # noqa: E402
from test_promote import InProcessWalk  # noqa: E402

git = syncworld.git
OTHER = "SYNC-2"
OPEN = {"state": "running", "status": "working"}
# `shepherdr-task show --json` of a run the person stopped (stopped_by: you, Needs you) and then archived
STOPPED = {"state": "running", "status": "needs", "needs": "stopped", "stopped_by": "you"}
ARCHIVED = {"state": "running", "status": "needs", "needs": "stopped", "archived": True}


class LeaseWait(syncworld.World):
    """The world's run (SYNC-1) owns the install's lease; another run (SYNC-2) is called in its own worktree."""

    def setUp(self):
        super().setUp()
        self.wt2 = os.path.join(self.tmp, "wt2")
        git(self.space, "worktree", "add", "-q", "-b", "task/sync-2", self.wt2, "main")

    def other(self, start=None, **kw):
        w = InProcessWalk(OTHER, self.space, self.wt2, root=self.root, env=self.env(), title="Move Stable up to main",
                          **kw)
        return w.go({"step": start} if start else None)

    def holder(self, **task):
        self.set_ht({self.RUN: task, OTHER: dict(OPEN)})

    def progress(self):
        with open(os.path.join(git(self.wt2, "rev-parse", "--absolute-git-dir"), walk.PROGRESS)) as f:
            return json.load(f)

    # --- feedback 469506a1a0: a nothing end says why, and starts again once the lease frees ---
    def test_a_run_that_waited_on_the_lease_says_which_run_and_why(self):
        self.holder(**OPEN)
        out = self.other()
        self.assertEqual(out["outcome"], "done", out)
        self.assertEqual(out["steps"][0], ["preflight", False, "nothing"])
        self.assertIn("ready", out["command"])
        self.assertIn("--nothing", out["command"])
        self.assertIn(self.RUN, out["why"], "names the run that holds the lease")
        self.assertIn("still open", out["why"], "and why it still holds it")
        self.assertIn("again", out["why"], "and that a call after it ends starts this run again")
        self.assertEqual(self.st()["lease"]["run"], self.RUN, "the lease stays the open run's")

    def test_a_run_that_waited_on_the_lease_starts_fresh_once_it_frees(self):
        self.holder(**OPEN)
        first = self.other()
        self.assertEqual(self.other(), first, "while the lease is held: the same line again")
        self.holder(state="done")
        out = self.other()
        self.assertEqual(out["steps"][0][:2], ["preflight", True], out)
        self.assertNotEqual(out, first, "never the saved nothing end again")
        self.assertEqual(self.st()["lease"]["run"], OTHER, "the run took the freed lease")

    def test_from_finish_still_gives_the_saved_line(self):
        self.holder(**OPEN)
        first = self.other()
        self.holder(state="done")
        self.assertEqual(self.other(start="finish"), first, "--from finish never begins again")
        self.assertEqual(self.st()["lease"]["run"], self.RUN)

    def test_a_nothing_end_saved_by_the_old_code_starts_again(self):
        """The record the old code saved (no `waited`): its preflight's own step says it waited on the lease."""
        self.holder(**OPEN)
        first = self.other()
        rec = self.progress()
        rec.pop("waited", None)
        rec["done"].pop("why", None)
        with open(os.path.join(git(self.wt2, "rev-parse", "--absolute-git-dir"), walk.PROGRESS), "w") as f:
            json.dump(rec, f)
        self.holder(state="done")
        out = self.other()
        self.assertEqual(out["steps"][0][:2], ["preflight", True], (first, out))
        self.assertEqual(self.st()["lease"]["run"], OTHER)

    def test_a_nothing_end_of_its_own_is_never_begun_again(self):
        """Ended nothing with the lease its own (nothing to install): a call after it gives the same line."""
        self.edit(baseline={"sha": git(self.wt2, "rev-parse", "origin/main")})
        self.set_ht({self.RUN: {"state": "done"}, OTHER: dict(OPEN)})
        first = self.other()
        self.assertEqual(first["outcome"], "done", first)
        self.assertNotIn(["preflight", False, "nothing"], first["steps"])
        again = self.other()
        self.assertEqual(again, first)

    # --- feedback 0a215ad457: a stopped or archived run gives the lease up ---
    def gives_up(self, task):
        self.holder(**task)
        out = self.other()
        self.assertEqual(out["steps"][0][:2], ["preflight", True], out)
        self.assertEqual(self.st()["lease"]["run"], OTHER)

    def test_a_run_the_person_stopped_gives_the_lease_up(self):
        self.gives_up(STOPPED)

    def test_an_archived_run_gives_the_lease_up(self):
        self.gives_up(ARCHIVED)

    def test_a_run_stopped_and_archived_gives_the_lease_up(self):
        """Feedback 0a215ad457's run: the person stopped it, then archived it; it stayed open (Needs you)."""
        self.gives_up(dict(STOPPED, archived=True))

    def test_a_stopped_runs_healthy_install_is_still_reported_by_the_run_that_takes_over(self):
        """Review round 1: the person stopped the run after its install's health passed, before its issues and
        Feedback steps (its finish never ran). The run that takes the lease over reports that install, never drops
        it: it adopts the run's record and its walk goes on at the issues step with that candidate."""
        self.edit(phase="healthy", candidate=self.main0,
                  run={"key": self.RUN, "folder": self.space, "path": "install-merged", "at": state.stamp()},
                  installs=[{"sha": self.v21, "at": state.stamp()}, {"sha": self.main0, "at": state.stamp()}])
        self.holder(**dict(STOPPED, archived=True))
        out = self.other()
        steps = [s[0] for s in out["steps"]]
        self.assertEqual(steps[:2], ["preflight", "issues"], out)
        self.assertNotIn("settle", steps, "the healthy install is told before anything new settles")
        run = self.st()["run"]
        self.assertEqual((run["key"], run["took_from"]), (OTHER, self.RUN))

    def test_the_adopted_paths_are_the_walks_own(self):
        self.assertEqual(set(state.UNTOLD_PATHS), {merged.PATH, promote.PATH})

    def test_a_finished_runs_healthy_install_is_not_told_again(self):
        self.edit(phase="healthy", candidate=self.main0, lease={"run": self.RUN, "folder": self.space,
                                                               "at": state.stamp()},
                  run={"key": self.RUN, "folder": self.space, "path": "install-merged", "finished": "installed"})
        self.holder(**STOPPED)
        out = self.other()
        self.assertNotIn("issues", [s[0] for s in out["steps"]], out)
        self.assertEqual(self.st()["run"].get("took_from"), None, "nothing of that run is adopted")

    def test_an_archived_run_whose_agent_is_still_at_work_keeps_the_lease(self):
        self.holder(**dict(OPEN, archived=True))
        out = self.other()
        self.assertEqual(out["steps"][0], ["preflight", False, "nothing"], out)
        self.assertIn(self.RUN, out["why"])
        self.assertEqual(self.st()["lease"]["run"], self.RUN)

    def test_the_schedules_check_agrees_with_the_preflight(self):
        """precheck (the schedule's check) and the preflight read the same rule: a stopped owner holds nothing."""
        with mock.patch.dict(os.environ, self.env()):       # the fake shepherdr-task first on PATH
            self.holder(**STOPPED)
            _code, lines = precheck.check(self.p, self.wt2)
            self.assertNotIn("holds the install's lease", " ".join(lines))
            self.holder(**OPEN)
            _code, lines = precheck.check(self.p, self.wt2)
            self.assertIn("holds the install's lease", " ".join(lines))


if __name__ == "__main__":
    unittest.main()
