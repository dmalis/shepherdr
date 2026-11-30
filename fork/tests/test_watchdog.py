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
        copy = os.path.join(self.p.dir, "watchdog", "bin", "sync")
        self.assertTrue(os.path.isfile(copy) and os.path.isfile(os.path.join(self.p.dir, "watchdog", "sync",
                                                                              "install.py")))
        self.assertIn(f'"{copy}" "watchdog" "--repo" "{self.wt}" "--root" "{self.root}"', text)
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
        self.assertEqual(out["did"], "read the update's outcome, then ran health")
        self.assertEqual(len(self.asks()), 1, "never a second ask")
        self.assertEqual(out["timer"], "removed")
        rec = self.st()["watchdog"]
        self.assertEqual((rec["run"], rec["outcome"], rec["told"]), (self.RUN, "healthy", True))
        [alert] = self.alerts()
        self.assertEqual(alert[1:alert.index("--") + 1],
                         ["run", "--bg", "--no-parent", "--no-notify", "--rm", "--name", "fork-sync-watchdog", "--"])
        self.assertIn("watchdog", alert[alert.index("alert") + 1])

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
        self.assertEqual(out["did"], "ran health, then rolled back")
        self.assertEqual(self.head(), self.B)
        self.assertEqual(len(self.asks()), 2, "the rollback's own ask, for the baseline")
        self.assertEqual(len(self.alerts()), 1)

    def test_installing_before_any_ask_is_rolled_back_never_asked(self):
        """The run died before its ask: the watchdog never asks for the candidate; rollback's checks see the folder
        at the baseline and finish with health on it."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        out = self.look()
        self.assertEqual((out["acted"], out["phase"]), (True, "rolled-back"))
        self.assertEqual(self.head(), self.B)
        heads = [a["head"] for a in self.load_cfg().get("asked_with", [])]
        self.assertNotIn(self.C, heads, "the candidate's update was never asked for")

    # --- one at a time ---
    def test_the_flock_stops_a_second_watchdog(self):
        self.died_after_its_ask()
        os.makedirs(self.p.dir, exist_ok=True)
        fd = os.open(os.path.join(self.p.dir, "watchdog.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(Refused) as e:
            self.look()
        self.assertEqual(e.exception.fields["outcome"], "nothing")
        self.assertEqual(self.st()["phase"], "installing")
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertTrue(self.look()["acted"])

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
