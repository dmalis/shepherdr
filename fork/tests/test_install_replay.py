"""The install's health and CI reports, replayed run after run through the real fork/bin/sync steps (settle, finish)
on the sync world: skipped runs, one CI failure across several installs, and a rollback followed by a healthy
install. Each case is a reported run (dmalis/shepherdr#369, #363, #362, #307), replayed as it happened, several runs
in a row, so a fix that holds for one call but breaks the next run's words shows here. The fourth replay, a schedule
check that fails twice in a row (feedback b0a66147cb), is herdr-task's: test/test_herdr_task.py's ScheduleCheck and
test/test_flow.py's "install-check" case. gh is a fake (syncworld): nothing here reaches GitHub."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)
import shlex  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402

import syncworld  # noqa: E402
from sync import gate, merged, state  # noqa: E402

GREEN = syncworld.GREEN
RUNNING = [{"name": "check", "status": "in_progress", "conclusion": None},
           {"name": "fork-check", "status": "in_progress", "conclusion": None}]
CANCELLED = [{"name": "check", "status": "completed", "conclusion": "cancelled"},
             {"name": "fork-check", "status": "completed", "conclusion": "cancelled"}]
FORK_RED = [{"name": "check", "status": "completed", "conclusion": "success"},
            {"name": "fork-check", "status": "completed", "conclusion": "failure"}]
CHECK_RED = [{"name": "check", "status": "completed", "conclusion": "failure"},
             {"name": "fork-check", "status": "completed", "conclusion": "success"}]


class Replay(syncworld.World):
    """Runs one after another, each with the lease, its settle and its finish, as Install each merge calls them."""

    def merge(self, path, title):
        syncworld.git(self.ours, "pull", "-q", "--no-rebase", "origin", "main")
        self.write(self.ours, path, title + "\n")
        sha = self.commit(self.ours, title)
        syncworld.git(self.ours, "push", "-q", "origin", "main")
        return sha

    def installed(self, sha, run, ago_s, tag):
        """`run`'s healthy install of `sha`, `ago_s` seconds ago, as install and health leave it."""
        syncworld.git(self.wt, "fetch", "-q", "origin")
        with state.locked(self.p) as st:
            before = (st.get("baseline") or {}).get("sha")
            st["phase"] = "healthy"
            st["baseline"] = {"sha": sha, "version": "3.2.21", "tag": tag}
            st["installs"] = (st.get("installs") or []) + [
                {"sha": sha, "version": "3.2.21", "at": state.stamp(time.time() - ago_s), "tag": tag, "run": run,
                 "path": merged.PATH}]
            merged.track(st, sha, "3.2.21", tag, run, merged.install_titles(self.wt, sha, before))
            st["ci"][sha]["installed"] = state.stamp(time.time() - ago_s)

    def lease(self, run):
        self.set_ht({run: {"state": "running"}})
        with state.locked(self.p) as st:
            st["lease"] = None
            state.take_lease(st, run, self.space, owner=lambda *a: "done")

    def a_run(self, run, says=None):
        """One run whose tip installs nothing: the lease, settle, finish. (settle's line, finish's line)."""
        self.lease(run)
        code, settled = self.sync("settle", run=run, paths_ok=True)
        self.assertEqual(code, 0, settled)
        code, done = self.sync("finish", *(["--says", says] if says else []), run=run, paths_ok=True)
        self.assertEqual(code, 0, done)
        self.assertNotIn("next", done, "no run waits on CI: finish gives the command itself (#369)")
        self.assertIsNone(self.st()["lease"], "the lease is let go")
        return settled, done

    def told(self, done):
        argv = shlex.split(done["command"])
        return argv[argv.index("--told") + 1] if "--told" in argv else None

    def no_hash(self, words, *shas):
        for sha in shas:
            self.assertNotIn(sha[:7], words or "", "no commit's hash in the person's words")

    def test_skipped_runs_end_with_the_command_and_tell_a_later_red_once(self):
        """#369: a run that installs nothing (its tip changed only docs) ended with `next: ci` and no command. Each
        skipped run ends with its own `ready --nothing`, while an earlier install's CI still runs; the run after CI
        went red tells it, once, by the merge's title; the run after that tells nothing."""
        self.installed(self.main0, "SYNC-0", 600, "ours-3.2.21-1")
        self.set_gh(checks={self.main0: RUNNING})
        self.merge("docs/notes.md", "Notes on the install")
        settled, done = self.a_run("SYNC-1")
        self.assertEqual((settled["path"], done["outcome"]), ("skip", "nothing"), (settled, done))
        self.assertEqual(done["command"], gate.ready_cmd("SYNC-1", self.space))
        self.assertTrue(done["command"].endswith("--nothing"))

        self.set_gh(checks={self.main0: CHECK_RED})
        self.merge("docs/more.md", "More notes")
        settled, done = self.a_run("SYNC-2")
        self.assertEqual((settled["path"], done["outcome"]), ("skip", "reported"), (settled, done))
        words = self.told(done)
        self.assertEqual(words, "CI on main failed after the install of “our patch”: GitHub's Check failed on “our "
                                "patch”. Nothing was rolled back: open a task to fix it.")
        self.no_hash(words, self.main0)

        self.merge("docs/last.md", "Last notes")
        settled, done = self.a_run("SYNC-3")
        self.assertEqual((settled["path"], done["outcome"]), ("skip", "nothing"), "told once: the next run is quiet")
        self.assertTrue(done["command"].endswith("--nothing"))

    def test_one_failure_across_several_installs_is_told_once(self):
        """#363: five identical "CI on main failed …" sentences, one per pending install, all for the same failed run
        on a later merge, and several runs may each tell it. Three runs install three merges, their own runs
        cancelled as main moved; a later merge's fork check fails: the next run says it in one sentence naming the
        merge it failed on by title, and the run after it says nothing."""
        self.edit(baseline={"sha": self.main0})
        shas = []
        for i in range(3):
            shas.append(self.merge("b.txt", f"Fix {i}: a plain title (#{100 + i})"))
            self.installed(shas[-1], f"SYNC-{i}", 900 - 200 * i, f"ours-3.2.21-{i + 1}")
        later = self.merge("fork/more.py", "The fork check's new rule (#110)")
        self.set_gh(checks={**{s: CANCELLED for s in shas}, later: FORK_RED})
        settled, done = self.a_run("SYNC-5")
        self.assertEqual((settled["path"], done["outcome"]), ("skip", "reported"), (settled, done))
        words = self.told(done)
        self.assertEqual(words.count("CI on main failed"), 1, words)
        self.assertEqual(words, "CI on main failed after the install of “Fix 0: a plain title”, “Fix 1: a plain "
                                "title”, “Fix 2: a plain title”: the fork check failed on “The fork check's new "
                                "rule”. Nothing was rolled back: open a task to fix it.")
        self.no_hash(words, *shas, later)
        self.assertEqual({s: self.st()["ci"][s]["verdict"] for s in shas}, dict.fromkeys(shas, "red"))

        self.merge("docs/notes.md", "Notes")
        settled, done = self.a_run("SYNC-6")
        self.assertEqual(done["outcome"], "nothing", "the same failure is never told by another run")

    def test_the_ci_step_waits_itself_before_it_hands_back(self):
        """#309: each call of the CI step returned "call ci again" at once, so its agent watched GitHub by hand. A
        call waits its whole call time, reading main's runs gently itself, before it hands back."""
        self.installed(self.main0, self.RUN, 60, "ours-3.2.21-1")
        self.set_gh(checks={self.main0: RUNNING})
        code, out = self.sync("finish", "--wait-ci", "--says", "The button works.", paths_ok=True)
        self.assertEqual((code, out.get("next")), (0, "ci"), out)
        n = len(self.gh_calls())
        began = time.monotonic()
        code, out = self.sync("ci", paths_ok=True, env={"FORK_SYNC_CALL_WAIT_S": "2", "FORK_SYNC_CI_POLL_S": "0.5"})
        self.assertEqual((code, out["outcome"]), (1, "wait"), out)
        self.assertGreaterEqual(time.monotonic() - began, 2, "it waited its call time")
        self.assertGreater(len([c for c in self.gh_calls()[n:] if c[:1] == ["api"]]), 1, "and read more than once")
        self.assertIn("never read or watch GitHub's runs yourself", out["why"])

    def test_a_rollback_then_a_healthy_install_ends_on_the_healthy_one(self):
        """#362 and #307: the first install failed health and rolled back, finish said again (a merge came in), the
        next tip installed healthy and its CI went green. The run's words end on the healthy install, never "back on
        <the old version>"; the next run's glance makes that install the recovery point, and nothing names an older
        build as the last CI pass."""
        self.installed(self.main0, "SYNC-0", 7200, "ours-3.2.21-1")
        with state.locked(self.p) as st:
            st["ci"][self.main0]["verdict"] = "green"
            st["recovery"] = merged.recovery(st)
        bad = self.merge("b.txt", "Radar follows the space (#201)")
        self.lease("SYNC-1")
        code, settled = self.sync("settle", run="SYNC-1", paths_ok=True)
        self.assertEqual((code, settled["path"], settled["candidate"]), (0, merged.PATH, bad), settled)
        # install, then health failed on the scheduler and the rollback put the baseline back
        with state.locked(self.p) as st:
            st["phase"] = "rolled-back"
            st["quarantine"] = [{"sha": bad, "step": "health (scheduler: still on the old code)", "at": state.stamp()}]
        # the fix merged while this run owned the lease: recorded for it
        good = self.merge("b.txt", "Radar follows the space, again (#202)")
        time.sleep(0.01)
        with state.locked(self.p) as st:
            merged.record_pending(st, "Radar follows the space, again")     # preflight --pending's record
        code, again = self.sync("finish", run="SYNC-1", paths_ok=True)
        self.assertEqual((code, again["outcome"]), (1, "again"), again)
        code, settled = self.sync("settle", run="SYNC-1", paths_ok=True)
        self.assertEqual((code, settled["path"], settled["candidate"]), (0, merged.PATH, good), settled)
        self.installed(good, "SYNC-1", 60, "ours-3.2.21-2")
        code, done = self.sync("finish", "--says", "New on your Shepherdr: Radar follows the selected space.",
                               run="SYNC-1", paths_ok=True)
        self.assertEqual((code, done["outcome"]), (0, "installed"), done)
        words = self.told(done)
        self.assertEqual(words, "New on your Shepherdr: Radar follows the selected space. " + gate.EARLIER_ROLLBACK)
        self.assertNotIn("back on", words)
        self.assertIsNone(self.st()["lease"])

        self.set_gh(checks={good: GREEN})
        self.merge("docs/notes.md", "Notes")
        settled, done = self.a_run("SYNC-2")
        self.assertEqual(done["outcome"], "nothing", done)
        st = self.st()
        self.assertEqual((st["ci"][good]["verdict"], st["recovery"]["tag"]), ("green", "ours-3.2.21-2"))


if __name__ == "__main__":
    unittest.main()
