"""The scripted "Install each merge" run (tools/sync/walk.py, tools/install-merged; dmalis/shepherdr#469): it calls
the upstream-sync skill's steps in the skill's order, never skips one (install, health, rollback, issues, the Feedback
page's two, finish), hands every judgement to the agent, and writes the told summary from the merged tasks' own
summaries. The steps' own gates are tools/pipeline's and tested there (test_install, test_merged, test_gate)."""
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
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import syncworld  # noqa: E402
from sync import state, walk  # noqa: E402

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
        step = argv[1] if name == "pipeline" else "found " + ("sweep" if argv[1].startswith("-") else argv[1])
        self.calls.append((step, argv[2:]))
        left = self.answers.get(step) or [dict(OK)]
        return dict(left.pop(0) if len(left) > 1 else left[0])

    healthy = None      # the state's healthy install of this run not yet told (healthy_untold), as a test sets it

    def pending_title(self):
        return "Fix the button"

    def healthy_untold(self):
        return self.healthy if self.healthy not in self.progress.get("told_for", []) else None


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

    def walk(self, answers, start=None, healthy=None, now=None):
        self.w = Scripted(answers, "SD-9", "/space", self.repo, tasks=self.tasks, **({"now": now} if now else {}))
        self.w.healthy = healthy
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
                                     "command": "shepherdr-task ready SD-9 --told x"}]})
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "install", "health", "issues",
                                        "found installed", "found sweep", "finish"])
        self.assertEqual(self.w.calls[0][1][:2], ["--pending", "Fix the button"])
        for step in ("install", "health", "issues", "found installed"):
            self.assertEqual(dict(self.w.calls)[step][0], cand, step)
        self.assertEqual((out["outcome"], out["command"]), ("done", "shepherdr-task ready SD-9 --told x"))
        self.assertEqual(self.finish_says(), "New on your Shepherdr: Radar follows the selected space. Not seen on a "
                                             "device yet: please check the phone's chat box.")

    def test_an_insiders_run_reports_nothing_to_stable(self):
        """dmalis/shepherdr#848: no "Live since" comment or Triage close (issues), no device-check words, no
        `found installed`, no sweep to Stable's Assistant: the install's own words still go to the person, labelled
        Insiders. Stable's run, above, does every one."""
        cand = self.merge("Radar follows the space", 432)
        self.tasks = {432: "Radar follows the selected space"}
        self.w = Scripted({"settle": [self.settled(cand)],
                           "issues": [{"ok": True, "device_checks": [{"issue": 7, "check": "the phone's chat box"}]}],
                           "finish": [{"ok": True, "outcome": "installed", "before": [],
                                       "command": "shepherdr-task ready SD-9 --told x"}]},
                          "SD-9", "/space", self.repo, tasks=self.tasks, channel="insiders")
        out = self.w.go()
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "install", "health", "finish"])
        for step, argv in self.w.calls:
            self.assertEqual(argv[argv.index("--channel") + 1] if "--channel" in argv else None, "insiders"
                             if step in ("preflight", "baseline", "settle", "install", "health", "finish") else None, step)
        self.assertEqual(out["outcome"], "done")
        self.assertEqual(self.finish_says(), "New on Shepherdr Insiders: Radar follows the selected space.")

    def test_an_insiders_run_that_ends_without_an_install_sweeps_nothing_either(self):
        self.w = Scripted({"settle": [{"ok": True, "path": "nothing"}],
                           "finish": [{"ok": True, "outcome": "nothing", "command": "ready --nothing"}]},
                          "SD-9", "/space", self.repo, tasks={}, channel="insiders")
        self.w.go()
        self.assertEqual(self.steps(), ["preflight", "baseline", "settle", "finish"])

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
        self.assertEqual(self.finish_says(), "New on your Shepherdr: “First-screen size headroom”: The app's first "
                                             "screen is lighter. “No CLI switch after quota”: A reviewer stopped by a "
                                             "usage limit asks you.")
        self.assertEqual(self.walk({}), out, "a call after the end gives the same line, never a second finish")
        self.assertEqual(self.steps(), [])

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
        self.assertEqual((out["outcome"], out["command"]), ("again", "tools/install-merged --run SD-9 --folder /space"))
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
        self.assertEqual(self.steps()[-1], "issues", "the issue step, the agent's part too, before the Feedback steps")
        self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told u"}]})
        self.assertEqual(self.steps(), ["found installed", "found sweep", "finish"])
        self.assertEqual(self.finish_says(), "New on your Shepherdr: “Fix flaky long-chat scroll”: A long chat no longer jumps.")

    def test_a_hold_comes_back_to_finish(self):
        cand = self.merge("Hooks", 455)
        out = self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "held", "gate": "hooks"}]})
        self.assertIn("--from finish", out["then"])
        self.walk({"finish": [{"ok": True, "outcome": "held", "command": "ready --told h"}]})
        self.assertEqual(self.steps(), ["found sweep", "finish"], "a call without --from goes on at finish too")

    def test_a_refused_issues_pass_runs_again_after_the_agent_and_keeps_its_device_checks(self):
        """Review, round 1: the retry's device checks are read, and no Feedback step runs before the issues pass."""
        cand = self.merge("Phone keyboard", 456)
        self.tasks = {456: "The phone keyboard no longer covers the box"}
        out = self.walk({"settle": [self.settled(cand)], "issues": [{"ok": False, "outcome": "stop", "why": "x"}]})
        self.assertEqual(self.steps()[-1], "issues")
        self.assertEqual((out["outcome"], out["at"]), ("agent", "7. Finish (issues)"))
        self.walk({"issues": [{"ok": True, "device_checks": [{"issue": 8, "check": "the phone's keyboard", "prs": [456]}]}],
                   "finish": [{"ok": True, "outcome": "installed", "command": "ready --told i"}]})
        self.assertEqual(self.steps(), ["issues", "found installed", "found sweep", "finish"])
        self.assertEqual(self.finish_says(), "New on your Shepherdr: “Phone keyboard” is in, not seen on a device yet: "
                                             "please check the phone's keyboard.")

    def test_a_fix_waiting_on_a_device_is_never_told_as_done(self):
        """Review, round 1: its summary's claim is left out; the device check stands in its place, said once."""
        one = self.merge("Phone keyboard", 456)
        self.merge("Radar", 457)
        self.tasks = {456: "The phone keyboard no longer covers the box", 457: "Radar follows the space"}
        self.walk({"settle": [self.settled(git(self.repo, "rev-parse", "HEAD"))],
                   "issues": [{"ok": True, "device_checks": [{"issue": 8, "check": "the keyboard", "prs": [456]},
                                                             {"issue": 9, "check": "the dock", "prs": []}]}]})
        says = self.finish_says()
        self.assertNotIn("no longer covers", says)
        self.assertEqual(says, "New on your Shepherdr: “Phone keyboard” is in, not seen on a device yet: please check "
                               "the keyboard. Radar follows the space. Not seen on a device yet: please check the dock.")
        self.assertTrue(one)

    def test_a_fix_waiting_on_a_device_with_code_in_its_title_keeps_its_check(self):
        """Review of 023607e147's fix: a device check's title with code in it is plain words too; the check stays."""
        self.merge("Fix shepherdr-task wait-for", 456)
        self.tasks = {456: "`hc wait` ends at turn 0"}
        self.walk({"settle": [self.settled(git(self.repo, "rev-parse", "HEAD"))],
                   "issues": [{"ok": True, "device_checks": [{"issue": 8, "check": "the wait on a phone", "prs": [456]}]}]})
        self.assertEqual(self.finish_says(), "New on your Shepherdr: A fix is in, not seen on a device yet: please check "
                                             "the wait on a phone.")

    def test_a_call_cut_off_after_health_still_runs_the_issues_and_feedback_steps(self):
        """Review, round 1: health passed and the call died; the next call (no saved step, a fresh worktree file)
        reads the state's healthy install of this run and goes through step 7.1, not straight to finish."""
        cand = self.merge("Notes", 458)
        self.walk({"settle": [self.settled(cand)], "health": [{"ok": True}], "issues": [{"ok": False, "outcome": "wait"}]})
        self.fresh()
        out = self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told n"}]}, healthy=cand)
        self.assertEqual(self.steps(), ["preflight", "issues", "found installed", "found sweep", "finish"])
        self.assertEqual(dict(self.w.calls)["issues"][0], cand)
        self.assertEqual(out["outcome"], "done")
        self.assertIn("Notes", self.finish_says())

    def test_health_saves_the_next_step_before_the_issues_pass(self):
        cand = self.merge("Notes", 459)

        class Cut(Exception):
            pass
        answers = {"settle": [self.settled(cand)]}
        self.w = Scripted(answers, "SD-9", "/space", self.repo, tasks=self.tasks)
        real = self.w.call

        def cut(argv, run_args=True):
            if os.path.basename(argv[0]) == "pipeline" and argv[1] == "issues":
                raise Cut()
            return real(argv, run_args)
        self.w.call = cut
        with self.assertRaises(Cut):
            self.w.go()
        out = self.walk({"finish": [{"ok": True, "outcome": "installed", "command": "ready --told n"}]})
        self.assertEqual(self.steps(), ["issues", "found installed", "found sweep", "finish"])
        self.assertEqual(out["command"], "ready --told n")

    def test_a_slow_call_stops_before_the_issues_step_and_carries_on_in_the_next(self):
        cand = self.merge("Notes", 460)
        clock = iter([0, 0] + [10 ** 4] * 50)     # the call's start, the look before health, then 7 minutes on
        out = self.walk({"settle": [self.settled(cand)]}, now=lambda: next(clock))
        self.assertEqual((out["outcome"], self.steps()[-1]), ("again", "health"))
        self.walk({})
        self.assertEqual(self.steps()[:3], ["issues", "found installed", "found sweep"])

    def test_many_merges_fit_ready_s_limit_with_every_device_check(self):
        """Review, round 1: 42 merges with long titles and summaries made 5,010 characters; ready takes 4,000."""
        for n in range(42):
            self.merge(f"A long merged task title that says a great deal about what it changed, number {n:02d} here",
                       600 + n)
        self.tasks = {600 + n: "A summary that runs on and on about what the person now sees, " * 3 for n in range(42)}
        cand = git(self.repo, "rev-parse", "HEAD")
        self.walk({"settle": [self.settled(cand)],
                   "issues": [{"ok": True, "device_checks": [{"issue": 9, "check": "the dock on a phone", "prs": []}]}]})
        says = self.finish_says()
        self.assertLessEqual(len(says), walk.SAYS_MAX)
        self.assertTrue(says.endswith("Not seen on a device yet: please check the dock on a phone."), says[-200:])
        self.assertRegex(says, r"and \d+ more\.")

    def test_an_unknown_outcome_finishes_with_finishs_alert(self):
        cand = self.merge("Notifications", 454)
        out = self.walk({"settle": [self.settled(cand)], "install": [{"ok": False, "outcome": "unknown"}],
                         "finish": [{"ok": True, "outcome": "unknown", "before": ["shepherdr-task alert x"],
                                     "command": "ready --told u"}]})
        self.assertEqual(self.steps()[-2:], ["found sweep", "finish"])
        self.assertEqual((out["before"], out["command"]), (["shepherdr-task alert x"], "ready --told u"))

    def test_a_resumed_install_carries_on_at_its_phase(self):
        for phase, first in (("installing", "install"), ("installed", "health"), ("rolling-back", "rollback")):
            with self.subTest(phase):
                self.fresh()
                self.walk({"preflight": [{"ok": True, "resume": phase,
                                          "resuming": {"path": "install-merged", "candidate": CAND}}]})
                self.assertEqual(self.steps()[:2], ["preflight", first])
                self.assertNotIn("baseline", self.steps())

    def test_every_merge_is_told_by_its_name_then_its_summary(self):
        """Feedback a60756cbfd, 7e15be8229, a8bf036837, d458e01496, faf572560b: every merged task is told in full while
        it fits, never only "Also: <title>" after three; each starts with its name, its task's title when it has one,
        else its pull request's title without its number or work label ("Layer 7: …"); a summary that already says
        its name isn't given it twice; a task with no summary is told by its name as a sentence."""
        self.merge("Layer 9: the developer's words never sit unsent", 978)
        self.merge("Layer 4: install health", 938)
        self.merge("Radar follows the space", 432)
        self.merge("Layer 7: a confirmed save syncs its own file, not the whole disk", 976)
        self.merge("Stall history", 940)
        cand = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {978: {"summary": "A message you send while the Assistant works is sent when it rests",
                            "title": "Layer 9: the developer's words never sit unsent in an Assistant's box"},
                      938: "The failing check was already fixed",
                      432: "Radar follows the selected space"}
        self.walk({"settle": [self.settled(cand)]})
        self.assertEqual(self.finish_says(),
                         "New on your Shepherdr: “The developer's words never sit unsent in an Assistant's box”: A "
                         "message you send while the Assistant works is sent when it rests. “Install health”: The "
                         "failing check was already fixed. Radar follows the selected space. A confirmed save syncs "
                         "its own file, not the whole disk. Stall history.")

    def test_a_bare_issue_number_in_a_summary_gets_its_title(self):
        """Feedback 0b1d5e6107: a summary ending "Follow-up in #663" names the issue by what it is; a title that can't
        be read, or that carries code, leaves the number as it was."""
        self.merge("Map view", 432)
        self.merge("Sorting", 433)
        cand = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {432: "Radar follows the space. Follow-up in #663", 433: "Notes keep their order (#12, #14)"}
        self.w = Scripted({"settle": [self.settled(cand)]}, "SD-9", "/space", self.repo, tasks=self.tasks,
                          issue_titles={663: "Radar on a phone", 12: "Run `make` first"})
        self.w.go()
        self.assertEqual(self.finish_says(), "New on your Shepherdr: “Map view”: Radar follows the space. Follow-up "
                                             "in “Radar on a phone” (#663). “Sorting”: Notes keep their order (#12, "
                                             "#14).")

    def test_a_task_or_issue_title_that_mustnt_go_public_is_left_out(self):
        """Review, round 1: a task's own title naming a private host made finish's public check refuse the words, and
        the healthy install's hand-in never came. Such a title, and such an issue title, are left out: the merge's
        own name and the issue's number stand in."""
        self.merge("Layer 4: the dock", 432)
        cand = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {432: {"summary": "It keeps its place now. See #7", "title": "Fix the dock on devbox.local"}}
        self.w = Scripted({"settle": [self.settled(cand)]}, "SD-9", "/space", self.repo, tasks=self.tasks,
                          issue_titles={7: "Seen on devbox.local"})
        self.w.go()
        self.assertEqual(self.finish_says(), "New on your Shepherdr: “The dock”: It keeps its place now. See #7.")

    def test_a_merges_name_drops_its_number_and_its_work_label(self):
        from sync import merged
        for title, name in (("Layer 7: a confirmed save syncs its own file (#976)", "A confirmed save syncs its own file"),
                            ("Layer 10d part 3: the rest of the sends", "The rest of the sends"),
                            ("UI 15: the review card says what happens", "The review card says what happens"),
                            ("Channels phase 2: Stable moves up by promote", "Stable moves up by promote"),
                            ("C0: reviewer socket split (#514)", "Reviewer socket split"),
                            ("Main is red: the machine card loads later", "Main is red: the machine card loads later"),
                            ("Review: risk line, final check", "Review: risk line, final check"),
                            ("Shepherdr 3.2.31", "Shepherdr 3.2.31"), ("v3.2.31", "v3.2.31"),
                            ("fix the dock (#5)", "fix the dock"), (None, None)):
            self.assertEqual(merged.name(title), name, title)

    def test_a_summary_with_code_is_told_by_its_name(self):
        """Feedback 023607e147: the words copied a merged task's summary that named a command. A summary with code in
        it is told by its name; one whose name has code too is plain words; a plain summary stays as it is."""
        self.merge("Typed asks", 601)
        self.merge("Fix shepherdr-task wait-for", 602)
        self.merge("Copy the order", 603)
        self.merge("Stalls: retry_after", 604)
        self.merge("Feedback page", 605)
        cand = git(self.repo, "rev-parse", "HEAD")
        self.tasks = {601: "shepherdr-task answer takes --wait <id> from the news",
                      602: "`hc wait` ends at turn 0",
                      603: "Copy the order ID from the card",
                      605: "Uses tools/sync/walk.py for its words"}
        self.walk({"settle": [self.settled(cand)]})
        self.assertEqual(self.finish_says(), "New on your Shepherdr: Typed asks. One more fix is in. Copy the order "
                                             "ID from the card. One more fix is in. Feedback page.")

    def test_plain_words(self):
        for text in ("Copy the order ID from the card", "The lease is let go sooner", "Light/dark switch works",
                     "Radar follows the space (v3.2.25)", "A reviewer stopped by a usage limit asks you",
                     "Install each merge waits for a failed check"):
            self.assertTrue(walk.plain(text), text)
        for text in ("Run `make`", "Pass --wait to it", "Answer with <the answer>", "Edit walk.py",
                     "In tools/sync/walk the words", "retry_after is kept", "shepherdr-task answer takes it",
                     "hc wait ends sooner", "Fixed in 4fd69690", "~/.config/shepherdr/settings is read"):
            self.assertFalse(walk.plain(text), text)


class StablesStoreStaysAsItIs(unittest.TestCase):
    """dmalis/shepherdr#848: an Insiders run tells what the install brought from the merged tasks' own summaries, kept
    in Stable's task list. `shepherdr-task list` saves session notes into the list it reads, so the walk reads that
    file itself, opened read only: Stable's store is byte for byte the same after the summary."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fork-walk-home-")
        self.repo = tempfile.mkdtemp(prefix="fork-walk-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty",
            "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty",
            "-m", "Radar follows the space (#432)")
        self.cand = git(self.repo, "rev-parse", "HEAD")
        self.space = os.path.realpath(os.path.join(self.home, "space"))
        os.makedirs(self.space)
        # Stable's task lists on a scratch home that never moved to the new folders: <home>/.herdr/tasks
        self.store = os.path.join(self.home, ".herdr", "tasks")
        os.makedirs(self.store)
        state.layout()
        from shepherdr_task.store import slug_of
        self.list_file = slug_of(self.space) + ".json"     # how Stable names a folder's list
        self.write(self.list_file, {"folder": self.space, "tasks": [
            {"id": 1, "state": "done", "merged": True, "pr": {"number": 432}, "summary": "Radar follows the space."},
            {"id": 2, "state": "running", "pr": {"number": 433}, "summary": "Not merged yet."}]})
        self.write("other.json", {"folder": os.path.join(self.home, "other"), "tasks": [
            {"id": 1, "state": "done", "merged": True, "pr": {"number": 432}, "summary": "Another space's words."}]})
        # a `shepherdr-task` that does what `list` does to a list: it saves into it
        self.bin = tempfile.mkdtemp(prefix="fork-walk-bin-")
        self.addCleanup(shutil.rmtree, self.bin, True)
        fake = os.path.join(self.bin, "shepherdr-task")
        with open(fake, "w") as f:
            f.write(f"#!/bin/sh\necho saved >> '{os.path.join(self.store, self.list_file)}'\necho '{{\"tasks\": []}}'\n")
        os.chmod(fake, 0o755)
        patch = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ.get("PATH", "")})
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name, data):
        with open(os.path.join(self.store, name), "w") as f:
            json.dump(data, f)

    def snapshot(self):
        out = {}
        for name in sorted(os.listdir(self.store)):
            p = os.path.join(self.store, name)
            with open(p, "rb") as f:
                out[name] = (f.read(), os.stat(p).st_mtime_ns)
        return out

    def walk(self, channel):
        return walk.Walk("SD-9", self.space, self.repo, root=self.home, env={}, channel=channel)

    def test_an_insiders_summary_leaves_stables_store_untouched(self):
        before = self.snapshot()
        items = self.walk("insiders").items_for(self.base, self.cand)
        self.assertEqual(items, [{"pr": 432, "title": "Radar follows the space",
                                  "summary": "Radar follows the space."}])
        self.assertEqual(self.snapshot(), before, "Stable's task lists: bytes and times as they were")

    def test_the_summaries_are_this_spaces_merged_tasks_only(self):
        self.assertEqual(self.walk("insiders").summaries(), {432: {"summary": "Radar follows the space.", "title": None}})

    def test_a_channels_lease_lookups_read_stables_store_read_only(self):
        """The existing-lease paths too (precheck, the lease and the 24-hour question): the lease's owner is looked up
        in Stable's list, never with `shepherdr-task show`, which saves into it."""
        from sync import precheck
        self.write(self.list_file, {"folder": self.space, "tasks": [
            {"id": 1, "state": "running"}, {"id": 2, "state": "done"},
            {"id": 4, "state": "running", "stopped_by": "you"}, {"id": 5, "state": "running", "archived": True}]})
        before = self.snapshot()
        owner = state.owner_for(state.Paths(self.home, channel="insiders"))
        self.assertEqual([owner("SD-1", self.space), owner("SD-2", self.space), owner("SD-3", self.space)],
                         ["open", "done", "missing"])
        # #848 phase 2: the person's Stop, or an archived task, gave the lease up there too (state.GONE)
        self.assertEqual([owner("SD-4", self.space), owner("SD-5", self.space)], ["stopped", "archived"])
        self.assertEqual(owner("SD-1", os.path.join(self.home, "nowhere")), "unknown", "no list: never a guess")
        self.assertEqual(self.snapshot(), before)
        p = state.Paths(self.home, channel="insiders")
        with state.locked(p) as st:
            st["baseline"] = {"sha": self.base}
            st["lease"] = {"run": "SD-1", "folder": self.space, "at": state.stamp()}
        code, lines = precheck.check(p, self.repo)
        self.assertIn("holds the install's lease", " ".join(lines))
        self.assertEqual(self.snapshot(), before, "Stable's task lists: bytes and times as they were")

    def test_taking_a_channels_lease_from_a_done_run_reads_stables_store_read_only(self):
        """Feedback 9082dca92e: lease acquisition gets its own store snapshot. A channel's preflight finds another
        run's lease, reads that run's state in Stable's list (done) and takes it over, as `tools/pipeline preflight`
        calls it: Stable's store as it was."""
        self.write(self.list_file, {"folder": self.space, "tasks": [{"id": 2, "state": "done"}]})
        p = state.Paths(self.home, channel="insiders")
        with state.locked(p) as st:
            st["lease"] = {"run": "SD-2", "folder": self.space, "at": state.stamp()}
        before = self.snapshot()
        with state.locked(p) as st:
            took = state.take_lease(st, "SD-9", self.space, owner=state.owner_for(p))
        self.assertEqual(took, {"run": "SD-2", "was": "done"})
        with state.locked(p) as st:
            self.assertEqual(st["lease"]["run"], "SD-9")
        self.assertEqual(self.snapshot(), before, "Stable's task lists: bytes and times as they were")

    def test_the_24_hour_question_reads_stables_store_read_only(self):
        """Feedback 9082dca92e: the 24-hour question gets its own store snapshot. `held` (is it due?) and `hold
        --asked` (a run asks it once more after the asker ended), as `tools/pipeline` calls them, read the asking
        run's state in Stable's list only."""
        self.write(self.list_file, {"folder": self.space, "tasks": [{"id": 1, "state": "done"}]})
        p = state.Paths(self.home, channel="insiders")
        with state.locked(p) as st:
            rec, _ = state.hold(st, "v3.2.31", "a" * 40, "gate", "health", line="held", now=0)
            rec["question"] = {"asked_at": state.stamp(0), "run": "SD-1", "folder": self.space, "answer": None,
                               "asks": 1}
        before = self.snapshot()
        with state.locked(p) as st:
            due = state.question_due(state.held_record(st, "health"), owner=state.owner_for(p))
            rec = state.ask(st, "health", "SD-9", self.space, owner=state.owner_for(p))
        self.assertTrue(due, "the run that asked is done: once more")
        self.assertEqual((rec["question"]["run"], rec["question"]["asks"]), ("SD-9", 2))
        self.assertEqual(self.snapshot(), before, "Stable's task lists: bytes and times as they were")

    def test_a_channel_has_no_watchdog_to_read_stables_run_with_show(self):
        """`pipeline watchdog --channel insiders` on a stale lease: refused before any `shepherdr-task show` (which saves
        into Stable's list); Stable's own look is as it was."""
        from sync import watchdog
        p = state.Paths(self.home, channel="insiders")
        before = self.snapshot()
        with state.locked(p) as st:
            st["phase"], st["phase_at"] = "installing", state.stamp(0)
            st["lease"] = {"run": "SD-1", "folder": self.space, "at": state.stamp(0)}
        with self.assertRaises(state.Refused) as e:
            watchdog.watchdog(p, self.repo, live=False)
        self.assertEqual(e.exception.fields.get("outcome"), "nothing")
        self.assertEqual(self.snapshot(), before, "Stable's task lists: bytes and times as they were")

    def test_the_summary_follows_the_task_store_the_environment_names(self):
        """Stable's own code keeps its lists where SHEPHERDR_TASK_STORE says (a scratch run, a moved store)."""
        moved = os.path.join(self.home, "moved")
        os.makedirs(moved)
        os.rename(os.path.join(self.store, self.list_file), os.path.join(moved, self.list_file))
        w = walk.Walk("SD-9", self.space, self.repo, root=self.home, env={"SHEPHERDR_TASK_STORE": moved},
                      channel="insiders")
        self.assertEqual(w.summaries(), {432: {"summary": "Radar follows the space.", "title": None}})

    def test_stables_own_lease_lookup_stays_as_it_was(self):
        self.assertIs(state.owner_for(state.Paths(self.home)), state.task_state)

    def test_no_list_for_the_space_says_nothing_and_writes_nothing(self):
        os.remove(os.path.join(self.store, self.list_file))
        before = self.snapshot()
        self.assertEqual(self.walk("insiders").summaries(), {})
        self.assertEqual(self.snapshot(), before)


class TheCommand(syncworld.World):
    """tools/install-merged as a run calls it, the real tools/pipeline under it on the sync world. The world's
    origin URL is rewritten, so the real preflight's repo check holds it (test_merged stands that check in): a real
    refusal, which must reach the agent with nothing run after it."""

    def test_a_real_refusal_reaches_the_agent_and_nothing_runs_after_it(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "install-merged"), "--run", self.RUN,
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
