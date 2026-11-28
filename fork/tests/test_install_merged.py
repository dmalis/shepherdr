"""The scripted "Install each merge" run (fork/sync/walk.py, fork/bin/install-merged; dmalis/shepherdr#469): it calls
the upstream-sync skill's steps in the skill's order, never skips one (install, health, rollback, issues, the Feedback
page's two, finish), hands every judgement to the agent, and writes the told summary from the merged tasks' own
summaries. The steps' own gates are fork/bin/sync's and tested there (test_install, test_merged, test_gate)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import syncworld  # noqa: E402
from sync import walk  # noqa: E402

CAND, CAND2 = "c" * 40, "d" * 40
OK = {"ok": True}


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True, text=True).stdout.strip()


class Scripted(walk.Walk):
    """A walk whose steps answer from a script: {step: [answers, in order]} (the last one repeats)."""

    def __init__(self, answers, *a, **kw):
        self.answers, self.calls = {k: list(v) for k, v in answers.items()}, []
        super().__init__(*a, **kw)

    def call(self, argv, run_args=True):
        name = os.path.basename(argv[0])
        step = argv[1] if name == "sync" else "found " + ("sweep" if argv[1].startswith("-") else argv[1])
        self.calls.append((step, argv[2:]))
        left = self.answers.get(step) or [dict(OK)]
        return dict(left.pop(0) if len(left) > 1 else left[0])

    def pending_title(self):
        return "Fix the button"


class Walk(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="fork-walk-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty",
            "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {}

    def merge(self, title, pr):
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty",
            "-m", f"{title} (#{pr})")
        return git(self.repo, "rev-parse", "HEAD")

    def walk(self, answers, start=None):
        self.w = Scripted(answers, "SD-9", "/space", self.repo, tasks=self.tasks)
        return self.w.go(start)

    def fresh(self):
        """A new run: what an earlier one kept in the worktree's git dir is gone (a run's key is its own)."""
        p = os.path.join(git(self.repo, "rev-parse", "--absolute-git-dir"), walk.PROGRESS)
        if os.path.exists(p):
            os.remove(p)

    def steps(self):
        return [s for s, _ in self.w.calls]

    def settled(self, cand, **kw):
        return {"ok": True, "path": "install-merged", "candidate": cand, "baseline": self.base, "rehearse": False, **kw}

    def finish_says(self):
        args = [a for s, a in self.w.calls if s == "finish"][-1]
        return args[args.index("--says") + 1] if "--says" in args else None

    def test_a_routine_install_walks_every_step_in_order(self):
        cand = self.merge("Radar follows the space", 432)
        self.tasks = {432: "Radar follows the selected space"}
        out = self.walk({"settle": [self.settled(cand)],
                         "issues": [{"ok": True, "device_checks": [{"issue": 7, "check": "the phone's chat box"}]}],
                         "finish": [{"ok": True, "outcome": "installed", "before": [],
                                     "command": "herdr-task ready SD-9 --told x"}]})
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "install", "health", "issues",
                                        "found installed", "found sweep", "finish"])
        self.assertEqual(self.w.calls[0][1][:2], ["--pending", "Fix the button"])
        for step in ("install", "health", "issues", "found installed"):
            self.assertEqual(dict(self.w.calls)[step][0], cand, step)
        self.assertEqual((out["outcome"], out["command"]), ("done", "herdr-task ready SD-9 --told x"))
        self.assertEqual(self.finish_says(), "New on your Shepherdr: Radar follows the selected space. Not seen on a "
                                             "device yet: please check the phone's chat box.")

    def test_nothing_to_install_still_sweeps_and_finishes(self):
        for path in ("nothing", "skip"):
            with self.subTest(path=path):
                self.fresh()
                out = self.walk({"settle": [{"ok": True, "path": path}],
                                 "finish": [{"ok": True, "outcome": "nothing", "command": "ready --nothing"}]})
                self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "found sweep", "finish"])
                self.assertIsNone(self.finish_says())
                self.assertEqual(out["outcome"], "done")

    def test_a_taken_lease_ends_quietly_with_the_merge_pending(self):
        out = self.walk({"preflight": [{"ok": False, "outcome": "nothing", "pending": True}],
                         "finish": [{"ok": True, "outcome": "nothing", "command": "ready --nothing"}]})
        self.assertEqual(self.steps(), ["preflight", "found sweep", "finish"])
        self.assertEqual(out["command"], "ready --nothing")

    def test_merges_during_the_install_go_in_the_same_run_and_both_are_told(self):
        one = self.merge("First-screen size headroom", 435)
        two = self.merge("No CLI switch after quota", 436)
        self.tasks = {435: "The app's first screen is lighter", 436: "A reviewer stopped by a usage limit asks you"}
        out = self.walk({"settle": [self.settled(one), self.settled(two, baseline=one)],
                         "finish": [{"ok": False, "outcome": "again"},
                                    {"ok": True, "outcome": "installed", "command": "ready --told y"}]})
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "install", "health", "issues",
                                        "found installed", "found sweep", "finish", "settle", "install", "health",
                                        "issues", "found installed", "found sweep", "finish"])
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(self.finish_says(), "New on your Shepherdr, in this run's installs: The app's first screen is "
                                             "lighter. A reviewer stopped by a usage limit asks you.")

    def test_a_failed_health_check_rolls_back_and_hands_the_pipeline_issue_to_the_agent(self):
        cand = self.merge("Phone box", 450)
        out = self.walk({"settle": [self.settled(cand)], "health": [{"ok": False, "outcome": "rollback"}],
                         "rollback": [{"ok": True, "outcome": "rolled-back", "report": "health (web) failed"}]})
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "install", "health", "rollback"])
        self.assertEqual((out["outcome"], out["at"]), ("agent", "6. Install (rolled back)"))
        self.assertIn("pipeline", out["do"])
        self.assertIn("--from finish", out["then"])
        out = self.walk({"finish": [{"ok": True, "outcome": "rolled-back", "command": "ready --told r"}]},
                        start={"step": "finish"})
        self.assertEqual(self.steps(), ["found sweep", "finish"])
        self.assertIsNone(self.finish_says(), "a rollback tells no new things: finish's own words say it")
        self.assertEqual(out["command"], "ready --told r")

    def test_a_failed_update_goes_to_health_then_rollback(self):
        cand = self.merge("Chat box", 451)
        self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "failed", "next": "health"}],
                   "health": [{"ok": False, "outcome": "rollback"}], "rollback": [{"ok": True}]})
        self.assertEqual(self.steps()[3:], ["install", "health", "rollback"])

    def test_a_wait_ends_the_call_and_the_next_one_carries_on_there(self):
        cand = self.merge("Phone + sheet", 452)
        out = self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "wait", "why": "w"}]})
        self.assertEqual((out["outcome"], out["command"]), ("again", "fork/bin/install-merged --run SD-9 --folder /space"))
        out = self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told z"}]})
        self.assertEqual(self.steps(), ["install", "health", "issues", "found installed", "found sweep", "finish"])
        self.assertEqual(dict(self.w.calls)["install"][0], cand)
        self.assertIn("Phone + sheet", self.finish_says(), "the words come from the base settle saw")

    def test_judgement_goes_to_the_agent_and_nothing_installs_after_it(self):
        cand = self.merge("Triage", 453)
        cases = {
            "held": ({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "held", "gate": "hooks"}]},
                     "6. Install"),
            "rehearse": ({"settle": [self.settled(cand, rehearse=True)]}, "Install merged, step 4 (rehearse)"),
            "a release sync to resume": ({"preflight": [{"ok": True, "resume": "tried", "resuming": {"path": "take"}}]},
                                         "1. Preflight"),
            "a refused step": ({"baseline": [{"ok": False, "outcome": "held", "kind": "pipeline"}]},
                               "2. Decide (baseline)"),
        }
        for name, (answers, at) in cases.items():
            with self.subTest(name):
                self.fresh()
                out = self.walk(answers)
                self.assertEqual((out["outcome"], out["at"]), ("agent", at))
                self.assertNotIn("finish", self.steps())
                if name != "held":
                    self.assertNotIn("install", self.steps())

    def test_an_unlinked_pull_request_is_the_agents_then_finish_keeps_the_words(self):
        cand = self.merge("Fix flaky long-chat scroll", 445)
        self.tasks = {445: "A long chat no longer jumps"}
        out = self.walk({"settle": [self.settled(cand)], "issues": [{"ok": True, "unlinked": [445]}]})
        self.assertEqual((out["outcome"], out["at"]), ("agent", "7. Finish (issues: unlinked)"))
        self.assertNotIn("finish", self.steps())
        self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told u"}]})
        self.assertEqual(self.steps(), ["finish"], "swept already in this run")
        self.assertEqual(self.finish_says(), "New on your Shepherdr: A long chat no longer jumps.")

    def test_a_hold_comes_back_to_finish(self):
        cand = self.merge("Hooks", 455)
        out = self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "held", "gate": "hooks"}]})
        self.assertIn("--from finish", out["then"])
        self.walk({"finish": [{"ok": True, "outcome": "held", "command": "ready --told h"}]})
        self.assertEqual(self.steps(), ["found sweep", "finish"], "a call without --from goes on at finish too")

    def test_a_refused_issues_pass_keeps_the_feedback_steps_and_the_words(self):
        cand = self.merge("Phone keyboard", 456)
        self.tasks = {456: "The phone keyboard no longer covers the box"}
        out = self.walk({"settle": [self.settled(cand)], "issues": [{"ok": False, "outcome": "stop", "why": "x"}]})
        self.assertEqual(self.steps()[-3:], ["issues", "found installed", "found sweep"])
        self.assertEqual((out["outcome"], out["at"]), ("agent", "7. Finish (issues)"))
        self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told i"}]},
                  start={"step": "finish"})
        self.assertEqual(self.finish_says(), "New on your Shepherdr: The phone keyboard no longer covers the box.")

    def test_an_unknown_outcome_finishes_with_finishs_alert(self):
        cand = self.merge("Notifications", 454)
        out = self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "unknown"}],
                         "finish": [{"ok": True, "outcome": "unknown", "before": ["herdr-task alert x"],
                                     "command": "ready --told u"}]})
        self.assertEqual(self.steps()[-2:], ["found sweep", "finish"])
        self.assertEqual((out["before"], out["command"]), (["herdr-task alert x"], "ready --told u"))

    def test_a_resumed_install_carries_on_at_its_phase(self):
        for phase, first in (("installing", "install"), ("installed", "health"), ("rolling-back", "rollback")):
            with self.subTest(phase):
                self.fresh()
                self.walk({"preflight": [{"ok": True, "resume": phase,
                                          "resuming": {"path": "install-merged", "candidate": CAND}}]})
                self.assertEqual(self.steps()[:2], ["preflight", first])
                self.assertNotIn("baseline", self.steps())

    def test_the_words_name_three_in_full_and_the_rest_by_title(self):
        for n in range(5):
            self.merge(f"Fix {n}", 500 + n)
        cand = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {500: "One is fixed", 501: "Two is fixed", 503: "Four is fixed"}
        self.walk({"settle": [self.settled(cand)]})
        self.assertEqual(self.finish_says(), "New on your Shepherdr: One is fixed. Two is fixed. Fix 2. Also: “Fix 3”, "
                                             "“Fix 4”.")


class TheCommand(syncworld.World):
    """fork/bin/install-merged as a run calls it, the real fork/bin/sync under it on the sync world. The world's
    origin URL is rewritten, so the real preflight's repo check holds it (test_merged stands that check in): a real
    refusal, which must reach the agent with nothing run after it."""

    def test_a_real_refusal_reaches_the_agent_and_nothing_runs_after_it(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "fork", "bin", "install-merged"), "--run", self.RUN,
                            "--folder", self.space, "--root", self.root], capture_output=True, text=True,
                           env=self.env(), cwd=self.wt, timeout=300)
        lines = r.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, r.stdout + r.stderr)
        out = json.loads(lines[0])
        self.assertEqual(r.returncode, 1, out)
        self.assertEqual(out["steps"], [["preflight", False, "held"]])
        self.assertEqual((out["outcome"], out["at"]), ("agent", "1. Preflight"))
        self.assertEqual(out["line"]["kind"], "pipeline", "the step's own line, as it said it")
        self.assertEqual(self.st()["lease"]["run"], self.RUN, "nothing written")


if __name__ == "__main__":
    unittest.main()
