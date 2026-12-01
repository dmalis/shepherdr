"""The install's watchdog (fork/sync/watchdog.py, dmalis/shepherdr#738): the install step sets a user timer when the
phase opens; the timer's look finishes an install a run left open past 20 minutes with the install step's own
outcome, health and rollback, never starting one; no install open removes the timer; a second look stops at the
flock. On installworld's throwaway root, with fake systemctl, launchctl and hc first on PATH (FORK_SYNC_SCRATCH_TIMER=1
lets a scratch root reach them, never the real user manager)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import fcntl  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from installworld import SYNC, World, fake_update  # noqa: E402
from sync import install, state, watchdog  # noqa: E402
from sync.state import Refused  # noqa: E402

# systemctl, launchctl and hc: each logs its argv to the world's log and succeeds
FAKE_TOOL = """import json, os, sys
cfg = json.load(open(os.environ["FAKE_IW"]))
with open(cfg["log"], "a") as f:
    f.write(json.dumps([os.path.basename(sys.argv[0])] + sys.argv[1:]) + "\\n")
"""

LATER = 21 * 60                      # past the watchdog's 20 minutes
LET_GO = "let go of the run's lease, so the next run can start"


class Watchdog(World):
    def setUp(self):
        super().setUp()
        for name in ("systemctl", "launchctl", "hc"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write("#!" + sys.executable + "\n" + FAKE_TOOL)
            os.chmod(path, 0o755)
        env = mock.patch.dict(os.environ, {"FORK_SYNC_SCRATCH_TIMER": "1"})
        env.start()
        self.addCleanup(env.stop)
        linux = mock.patch.object(watchdog, "macos", return_value=False)    # systemd's path, on a Mac too
        linux.start()
        self.addCleanup(linux.stop)
        self.ready_to_install()

    # --- helpers ---
    def unit(self):
        return os.path.join(self.root, ".config", "systemd", "user", "fork-sync-watchdog.service")

    def timer_files(self):
        return [f for f in watchdog.files(self.p) if os.path.exists(f)]

    def look(self, after=LATER, live=True, **kw):
        """One look of the timer, `after` seconds past the phase's stamp."""
        at = state.parse_stamp(self.st()["phase_at"]) if self.st()["phase_at"] else time.time()
        return watchdog.watchdog(self.p, self.wt, live=live, now=lambda: at + after, sleep=lambda s: None, **kw)

    def alerts(self):
        return [c for c in self.calls("hc", "run") if "alert" in c]

    def died_after_its_ask(self, plan="ok"):
        """The run asked for the update, then died before reading it: the phase stays installing."""
        self.set(plan=[plan])
        with mock.patch.object(install, "outcome", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        self.assertEqual(self.st()["phase"], "installing")

    # --- the timer ---
    def test_the_install_sets_the_timer_with_a_copy_of_the_pipeline(self):
        self.set(plan=["ok"])
        self.install()
        st = self.st()
        self.assertEqual(st["timer"]["set"], "set")
        self.assertEqual(len(self.timer_files()), 2)
        self.assertIn(["systemctl", "--user", "enable", "--now", "fork-sync-watchdog.timer"], self.calls("systemctl"))
        with open(self.unit()) as f:
            text = f.read()
        copy = os.path.join(self.p.dir, "watchdog", "fork", "bin", "sync")
        self.assertTrue(os.path.isfile(copy) and os.path.isfile(os.path.join(self.p.dir, "watchdog", "fork", "sync",
                                                                              "install.py")))
        self.assertIn(f'"{copy}" "watchdog" "--repo" "{self.wt}" "--root" "{self.root}"', text)
        self.assertIn("\nKillMode=process\n", text, "the update a rollback asks for outlives the look")
        self.assertNotIn("SHEPHERDR_BROWSER_TASK", text, "the timer carries no task key: it sets the run's own")
        self.assertNotIn("shepherdr", os.path.basename(self.unit()).lower(), "named apart from the live units")

    def test_a_scratch_root_sets_no_timer_without_its_tests_say_so(self):
        with mock.patch.dict(os.environ, {"FORK_SYNC_SCRATCH_TIMER": ""}):
            self.set(plan=["ok"])
            self.install()
        self.assertEqual(self.st()["timer"]["set"], "not here")
        self.assertEqual((self.timer_files(), self.calls("systemctl")), ([], []))

    def test_macos_uses_a_launch_agent(self):
        with mock.patch.object(watchdog, "macos", return_value=True):
            self.set(plan=["ok"])
            self.install()
            plist = os.path.join(self.root, "Library", "LaunchAgents", "local.fork-sync-watchdog.plist")
            self.assertTrue(os.path.isfile(plist))
            boot = [c for c in self.calls("launchctl") if c[1] == "bootstrap"]
            self.assertEqual(boot, [["launchctl", "bootstrap", f"gui/{os.getuid()}", plist]])
            with open(plist) as f:
                self.assertIn("<key>AbandonProcessGroup</key><true/>", f.read(), "the update outlives the look")
            with state.locked(self.p) as st:
                state.set_phase(st, "healthy")
            self.assertEqual(self.look()["timer"], "removed")
            self.assertFalse(os.path.exists(plist))
            self.assertIn(["launchctl", "bootout", f"gui/{os.getuid()}/local.fork-sync-watchdog"],
                          self.calls("launchctl"))

    # --- left alone ---
    def test_no_open_install_is_left_alone_and_removes_the_timer(self):
        self.set(plan=["ok"])
        self.install()
        self.health()
        self.assertEqual(self.st()["phase"], "healthy")
        before = len(self.calls("shepherdr-task"))
        out = self.look()
        self.assertEqual((out["acted"], out["phase"], out["timer"]), (False, "healthy", "removed"))
        self.assertEqual(self.timer_files(), [])
        self.assertIn(["systemctl", "--user", "disable", "--now", "fork-sync-watchdog.timer"], self.calls("systemctl"))
        self.assertEqual(len(self.calls("shepherdr-task")), before, "it read nothing of the run")
        self.assertEqual(self.alerts(), [])

    def test_a_selected_phase_is_left_alone(self):
        with state.locked(self.p) as st:
            state.set_phase(st, "selected")
        snap = json.dumps(self.st(), sort_keys=True)
        out = self.look(after=10 * 3600)
        self.assertEqual((out["acted"], out["phase"]), (False, "selected"))
        self.assertEqual(json.dumps(self.st(), sort_keys=True), snap, "the state untouched")
        self.assertEqual((self.asks(), self.alerts()), ([], []))

    def test_under_twenty_minutes_the_run_may_still_finish_it(self):
        self.died_after_its_ask()
        out = self.look(after=19 * 60)
        self.assertEqual((out["acted"], self.st()["phase"]), (False, "installing"))
        self.assertEqual((len(self.timer_files()), self.alerts()), (2, []), "the timer stays")

    def test_a_run_no_longer_open_is_left_to_the_next_run(self):
        self.died_after_its_ask()
        self.set(tasks={self.RUN: {"state": "done", "automation": 7}})
        out = self.look()
        self.assertEqual((out["acted"], self.st()["phase"]), (False, "installing"))
        self.assertIn("isn't open", out["why"])

    def test_a_run_whose_worker_is_gone_is_still_finished(self):
        """#739: gone (open, its worker dead) is the stalled run the watchdog is for: it finishes the install as
        that run, as for one still open."""
        self.died_after_its_ask()
        out = self.look(owner=lambda run, folder: "gone")
        self.assertEqual((out["acted"], out["phase"]), (True, "healthy"))

    def test_a_schedule_that_may_no_longer_update_is_left_alone(self):
        self.died_after_its_ask()
        self.set(autos={"7": {"may_update": False}})
        out = self.look()
        self.assertEqual((out["acted"], self.st()["phase"]), (False, "installing"))
        self.assertIn("may not update", out["why"])

    # --- finished ---
    def test_an_install_left_at_installing_is_finished_as_its_run(self):
        """The run died after its ask: the look reads the outcome, runs health, makes it healthy and tells the
        person; it acts as the run (its key set for update-shepherdr's check), with no key of its own."""
        self.died_after_its_ask()
        with mock.patch.dict(os.environ):
            os.environ.pop("SHEPHERDR_BROWSER_TASK")
            out = self.look()
            self.assertNotIn("SHEPHERDR_BROWSER_TASK", os.environ, "the run's key is put back as it was")
        self.assertEqual((out["acted"], out["phase"], out["outcome"]), (True, "healthy", "healthy"))
        self.assertEqual(out["did"], "read the update's outcome, then ran health, then " + LET_GO)
        self.assertEqual(len(self.asks()), 1, "never a second ask")
        self.assertIsNone(self.st()["lease"], "the stalled run's lease let go: the next run can start")
        self.assertEqual(out["timer"], "removed")
        rec = self.st()["watchdog"]
        self.assertEqual((rec["run"], rec["outcome"], rec["told"]), (self.RUN, "healthy", True))
        [alert] = self.alerts()
        # kept after its command ends (no --rm): the alert is a label on that terminal, there when the service is back
        self.assertEqual(alert[1:alert.index("--") + 1],
                         ["run", "--bg", "--no-parent", "--no-notify", "--name", "fork-sync-watchdog", "--"])
        self.assertIn("watchdog", alert[alert.index("alert") + 1])
        hc = self.calls("hc")
        self.assertEqual(hc[hc.index(alert) - 1], ["hc", "kill", "fork-sync-watchdog"], "the previous alert first")

    def test_a_running_update_is_waited_for_quietly(self):
        self.set(plan=["running"])
        with self.assertRaises(Refused):
            self.install()
        out = self.look()
        self.assertEqual((out["acted"], self.st()["phase"]), (False, "installing"))
        self.assertEqual((len(self.asks()), self.alerts()), (1, []))
        # it ends; the next look finishes it
        self.load_cfg()
        u = self.cfg["updates"][self.RUN]
        fake_update(self.cfg)
        u.update(state="ok", done_at=u["at"] + 1)
        self.save_cfg()
        self.assertEqual(self.look()["phase"], "healthy")

    def test_an_installed_phase_failing_health_is_rolled_back(self):
        self.set(plan=["ok", "ok"])
        self.install()
        self.put_share("service/main.ts", "// spoiled\n")       # health fails at files
        out = self.look()
        self.assertEqual((out["acted"], out["phase"]), (True, "rolled-back"))
        self.assertEqual(out["did"], "ran health, then rolled back, then " + LET_GO)
        self.assertEqual(self.head(), self.B)
        self.assertEqual(len(self.asks()), 2, "the rollback's own ask, for the baseline")
        self.assertEqual(len(self.alerts()), 1)

    def died_after_it_moved(self):
        """The run moved the folder to the candidate, then died before its ask."""
        self.set(plan=["ok"])
        real = install.checkout

        def moved_then_died(s, sha):
            real(s, sha)
            raise KeyboardInterrupt
        with mock.patch.object(install, "checkout", side_effect=moved_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        self.assertEqual((self.st()["phase"], self.head()), ("installing", self.C))

    def test_installing_before_any_ask_is_rolled_back_never_asked(self):
        """The run moved the folder and died before its ask: the watchdog never asks for the candidate; rollback
        takes the folder back to the baseline and finishes with health on it."""
        self.died_after_it_moved()
        out = self.look()
        self.assertEqual((out["acted"], out["phase"]), (True, "rolled-back"))
        self.assertEqual(self.head(), self.B)
        heads = [a["head"] for a in self.load_cfg().get("asked_with", [])]
        self.assertNotIn(self.C, heads, "the candidate's update was never asked for")

    def test_its_rollback_never_has_an_agents_hook_file_written(self):
        """#738 review: the baseline's installer would write a hook file: the watchdog holds the rollback for the
        person, nothing moved, and says so; the run's own rollback is as before."""
        self.set(plan=["ok", "ok"])
        self.install()
        self.put_share("service/main.ts", "// spoiled\n")       # health fails at files
        with mock.patch.object(install, "hooks_would_change", return_value=[".claude/settings.json"]) as sim:
            out = self.look()
        self.assertEqual(sim.call_args.args[1:], (self.folder, self.B), "the baseline's own rule, in the folder")
        self.assertEqual((out["acted"], out["outcome"], out["did"]), (True, "held", "ran health, then tried to roll back"))
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("installed", self.C, 1),
                         "nothing moved, no second ask")
        self.assertIn("Claude Code's settings", self.st()["watchdog"]["why"])
        self.assertEqual(len(self.alerts()), 1)

    def test_its_rollback_holds_when_the_baseline_rule_cant_be_run(self):
        self.died_after_it_moved()
        with mock.patch.object(install, "hooks_would_change", side_effect=Refused("bin/shepherdr can't be read")):
            out = self.look()
        self.assertEqual((out["outcome"], self.st()["phase"], self.asks()), ("held", "installing", []))

    def test_the_same_news_is_said_once(self):
        """#738 review: a held rollback is looked at again every five minutes; the person hears it once."""
        self.set(plan=["ok", "ok"])
        self.install()
        self.put_share("service/main.ts", "// spoiled\n")
        with mock.patch.object(install, "hooks_would_change", return_value=[".claude/settings.json"]):
            first, again = self.look(), self.look()
        self.assertEqual((first["outcome"], again["outcome"]), ("held", "held"))
        self.assertEqual(len(self.alerts()), 1)

    # --- second review: an install that never moved, a resumed one, a lost worktree, a tag that won't land ---
    def died_before_it_moved(self):
        """The run died after the phase opened, before the folder moved: installed.json is still the baseline's, as
        install's before-picture saw it (the world's is written in this same second, as the review's case)."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()

    def test_a_record_rewritten_in_the_same_second_is_never_untouched(self):
        """Final review: the baseline's update rewrote installed.json in the second the install began (same version,
        same source): the stand-down's check is the record as install pictured it, not its seconds-wide stamp."""
        self.died_before_it_moved()
        path = os.path.join(self.share, "installed.json")
        with open(path) as f:
            rec = json.load(f)
        rec["at"] = time.strftime("%Y%m%d-%H%M%S", time.localtime(state.parse_stamp(self.st()["install"]["at"]) - 1))
        rec["rewritten"] = True
        with open(path, "w") as f:
            json.dump(rec, f)
        out = self.look()
        self.assertFalse(out["did"].startswith("found the install stopped before anything moved"), out["did"])
        self.assertIn("rolled back", out["did"])

    def test_an_install_that_never_moved_restarts_and_quarantines_nothing(self):
        self.died_before_it_moved()
        doctors = len(self.calls("doctor"))
        out = self.look()
        self.assertEqual((out["acted"], out["phase"], out["outcome"]), (True, "rolled-back", "rolled-back"))
        self.assertTrue(out["did"].startswith("found the install stopped before anything moved and checked the "
                                              "baseline healthy"), out["did"])
        st = self.st()
        self.assertEqual((self.asks(), self.head()), ([], self.B), "no update asked: nothing restarted")
        self.assertFalse(state.quarantined(st, self.C), "never tried: the next run may install it")
        self.assertTrue(st["rollback"]["untouched"])
        self.assertEqual(len(self.calls("doctor")), doctors + 1, "health's doctor let go of the sync hold")
        self.assertEqual((st["lease"], out["timer"], len(self.alerts())), (None, "removed", 1))

    def test_an_install_that_never_moved_on_a_failing_baseline_waits_for_the_person(self):
        self.died_before_it_moved()
        self.put_share("service/main.ts", "// spoiled\n")
        out = self.look()
        self.assertEqual((out["outcome"], self.st()["phase"], self.asks(), self.head()),
                         ("unknown", "installing", [], self.B), "nothing moved, nothing asked")
        self.assertIn("tried to check the baseline", out["did"])
        self.assertEqual((out["timer"], len(self.alerts())), ("kept", 1))
        self.look()
        self.assertEqual(len(self.alerts()), 1, "said once")

    def test_a_resumed_install_sets_the_timer(self):
        """The run died after the phase opened, before it set the timer: the run's next install call sets it."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "arm_watchdog", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        self.assertEqual((self.st()["phase"], self.timer_files()), ("installing", []))
        self.install()
        self.assertEqual((self.st()["phase"], len(self.timer_files())), ("installed", 2))
        self.assertEqual(self.st()["timer"]["set"], "set")

    def fork_space(self):
        """The lease's space as a checkout of the fork (its origin ends in the fork's name), without the commits."""
        bare = os.path.join(self.tmp, "gh", state.REPO + ".git")
        subprocess.run(["git", "clone", "-q", "--bare", self.origin, bare], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.space], check=True)
        subprocess.run(["git", "-C", self.space, "remote", "add", "origin", bare], check=True)
        return bare

    def test_a_removed_worktree_is_read_from_the_space(self):
        """#738 review: a stalled run's worktree can be removed; health and the tag use the space it came from."""
        bare = self.fork_space()
        self.died_after_its_ask()
        subprocess.run(["rm", "-rf", self.wt], check=True)
        out = self.look()
        self.assertEqual((out["phase"], out["outcome"]), ("healthy", "healthy"))
        tags = subprocess.run(["git", "-C", bare, "tag", "--points-at", self.C], capture_output=True, text=True).stdout
        self.assertEqual(tags.split(), ["ours-3.2.22-1"])

    def test_durable_repo(self):
        self.fork_space()
        gone = os.path.join(self.tmp, "gone")
        self.assertEqual(watchdog.durable_repo(self.wt, self.space, self.C), self.wt, "the worktree while it's there")
        self.assertEqual(watchdog.durable_repo(gone, self.space, self.C), self.space, "fetched once, then read")
        self.assertEqual(watchdog.durable_repo(gone, self.space, "0" * 40), gone, "a commit it can't find")
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "clone", "-q", self.origin, other], check=True)
        self.assertEqual(watchdog.durable_repo(gone, other, self.C), gone, "only a checkout of the fork")

    def test_a_tag_that_wont_land_is_said_after_three_looks(self):
        self.died_after_its_ask()
        with mock.patch.object(install, "push_tag", return_value=None):
            outs = [self.look() for _ in range(4)]
        self.assertEqual([o["acted"] for o in outs], [False, False, True, False])
        self.assertEqual((outs[2]["outcome"], outs[2]["timer"], self.st()["phase"]), ("waiting", "kept", "installed"))
        self.assertIn("couldn't push the install's tag", outs[2]["did"])
        self.assertEqual(len(self.alerts()), 1, "once")

    def test_a_tag_alert_that_failed_is_tried_again(self):
        """Final review: a tag alert that couldn't go out is never taken as said: the next look tries it again."""
        self.died_after_its_ask()
        hc = os.path.join(self.bin, "hc")
        good = open(hc).read()
        with mock.patch.object(install, "push_tag", return_value=None):
            outs = [self.look() for _ in range(2)]
            with open(hc, "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            outs.append(self.look())
            with open(hc, "w") as f:
                f.write(good)
            outs += [self.look() for _ in range(2)]
        self.assertEqual([o["acted"] for o in outs], [False, False, True, True, False])
        self.assertEqual([o.get("told") for o in outs[2:4]], [False, True])
        self.assertEqual(len(self.alerts()), 1, "said once it went out, then never again")

    def test_merges_that_came_in_keep_the_runs_lease(self):
        """Final review: a merge recorded while the run held the lease (precheck's pending) is the run's to settle,
        as finish keeps the lease for it: the look finishes the install and keeps the lease, never stranding it."""
        self.died_after_its_ask()
        from sync import merged
        with state.locked(self.p) as st:
            merged.record_pending(st, "A merged task")
        out = self.look()
        self.assertEqual((out["acted"], out["phase"]), (True, "healthy"))
        self.assertIn("kept the run's lease: merges came in meanwhile", out["did"])
        self.assertNotIn(LET_GO, out["did"])
        self.assertEqual(self.st()["lease"]["run"], self.RUN, "the run settles them when it comes back")
        self.assertTrue(self.st()["pending"])

    def test_one_failed_read_of_a_running_rollback_keeps_the_timer(self):
        """#739's blocker: the rollback died after its ask, its update running. The look's never_sent finds it
        running and the next read fails: the look waits, the phase stays rolling-back and the timer stays; the next
        look, the update over, finishes it."""
        self.set(plan=["failed", "running"])
        with self.assertRaises(Refused):
            self.install()
        real_ask = install.ask_update

        def made_then_died(*a):
            real_ask(*a)
            raise KeyboardInterrupt
        with mock.patch.object(install, "ask_update", side_effect=made_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.rollback()
        real, calls = install.update_status, []

        def second_read_fails(*a, **kw):
            calls.append(a)
            return None if len(calls) == 2 else real(*a, **kw)
        with mock.patch.object(install, "update_status", side_effect=second_read_fails):
            out = self.look()
        self.assertEqual((out["acted"], self.st()["phase"]), (False, "rolling-back"))
        self.assertEqual((len(self.timer_files()), self.st()["quarantine"]), (2, []), "the timer stays, nothing broken")
        self.load_cfg()
        u = self.cfg["updates"][self.RUN]
        fake_update(self.cfg)
        u.update(state="ok", done_at=u["at"] + 1)
        self.save_cfg()
        out = self.look()
        self.assertEqual((out["phase"], out["timer"], len(self.asks())), ("rolled-back", "removed", 2))

    def test_a_look_cut_short_before_it_let_go_is_finished_by_the_next(self):
        """Final review: a look that made the install healthy and died before letting go of the lease: the next
        look (the phase final) lets go of it, then removes the timer."""
        self.died_after_its_ask()
        real = watchdog.finish_it

        def finished_then_died(*a, **kw):
            real(*a, **kw)
            raise KeyboardInterrupt
        with mock.patch.object(watchdog, "finish_it", side_effect=finished_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.look()
        self.assertEqual(self.st()["phase"], "healthy")
        out = self.look()
        self.assertEqual((out["acted"], out["timer"], out.get("did")), (False, "removed", [LET_GO]))
        self.assertIsNone(self.st()["lease"])

    def test_a_run_that_finishes_its_own_install_keeps_its_lease(self):
        """A look that found the update still running, then the run came back and made it healthy: the run's own
        finish lets go of its lease, never the next look."""
        self.died_after_its_ask()
        with mock.patch.object(watchdog, "finish_it", return_value=([], "wait", "still running")):
            self.assertFalse(self.look()["acted"])
        self.install()
        self.health()
        self.assertEqual(self.st()["phase"], "healthy")
        out = self.look()
        self.assertNotIn("did", out)
        self.assertEqual(self.st()["lease"]["run"], self.RUN)

    def test_a_timer_that_cant_be_set_is_said_in_the_installs_line(self):
        path = os.path.join(self.bin, "systemctl")
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho 'Failed to connect to bus' >&2\nexit 1\n")
        self.set(plan=["ok"])
        out = self.install()
        self.assertEqual(out["timer"], "failed: Failed to connect to bus")
        self.assertEqual(self.st()["phase"], "installed", "never a reason to stop the install")

    def test_the_copy_carries_what_rollback_imports(self):
        """#738 review: the timer runs the copy; rollback and health import the task CLI's package beside fork/
        (gate.TASKS_BIN), so the copy has it in the same layout."""
        self.set(plan=["ok"])
        self.install()
        script = os.path.join(self.tmp, "imports.py")
        with open(script, "w") as f:
            f.write("import importlib, sys\nsys.path.insert(0, sys.argv[1])\nfrom sync import gate, names\n"
                    "sys.path.insert(0, gate.TASKS_BIN)\n"             # as install.py does before these imports
                    "for m in ('layout', 'rename'):\n"
                    "    print(importlib.import_module(names.package(gate.TASKS_BIN) + '.' + m).__file__)\n")
        fork = os.path.join(self.p.dir, "watchdog", "fork")
        r = subprocess.run([sys.executable, "-I", script, fork], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in r.stdout.split():
            self.assertTrue(f.startswith(os.path.join(self.p.dir, "watchdog", "mods", "tasks", "bin") + os.sep), f)

    # --- one at a time ---
    def hold_steps(self):
        os.makedirs(self.p.dir, exist_ok=True)
        fd = os.open(os.path.join(self.p.dir, "steps.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def test_a_step_under_way_stops_the_watchdog(self):
        """The install steps' flock: a run's step (or a second look) holds it, and the look does nothing."""
        self.died_after_its_ask()
        fd = self.hold_steps()
        with self.assertRaises(Refused) as e:
            self.look()
        self.assertEqual(e.exception.fields["outcome"], "nothing")
        self.assertEqual(self.st()["phase"], "installing")
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertTrue(self.look()["acted"])

    def test_the_runs_steps_wait_while_the_watchdog_acts(self):
        """#738 review: the run's own install, health, rollback and recover take the same flock, so a run that
        comes back never undoes what the watchdog is doing: refused with wait, nothing done."""
        self.set(plan=["ok"])
        self.install()
        self.hold_steps()
        for step in (["install", self.C], ["health", self.C], ["rollback"], ["recover"]):
            code, out = self.sync(*step)
            self.assertEqual((code, out["outcome"]), (1, "wait"), step)
            self.assertIn("call this step again", out["why"])
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("installed", self.C, 1))

    def test_the_timers_command(self):
        """What the timer runs: fork/bin/sync watchdog, one JSON line; no install open, it removes the timer."""
        self.set(plan=["ok"])
        self.install()
        self.health()
        r = subprocess.run([sys.executable, SYNC, "watchdog", "--repo", self.wt, "--root", self.root],
                           capture_output=True, text=True, env=dict(os.environ), timeout=120)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((r.returncode, out["step"], out["acted"], out["timer"]), (0, "watchdog", False, "removed"))
        self.assertEqual(self.timer_files(), [])


if __name__ == "__main__":
    unittest.main()
