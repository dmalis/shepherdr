"""The test harness itself (test/harness.py; docs/develop.md, "The test harness").

- herdr-task's throwaway switch (base.not_real, HERDR_TASK_THROWAWAY; dmalis/shepherdr#479): hc goes through on a
  throwaway HOME only when every other sign says the core is a throwaway one;
- a throwaway Shepherdr runs herdr-task's real add and start, nothing patched, only hc faked (#410);
- its folders are short enough for sockets (#330) and gone when it closes; as_person and unguarded;
- RealCore (opt-in: SHEPHERDR_REAL_CORE=1): a real throwaway herdr-core stops and stays stopped (#276)."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)
import harness

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from herdr_task import base  # noqa: E402


class TheSwitch(unittest.TestCase):
    """base.not_real with HERDR_TASK_THROWAWAY=1, on this run's throwaway HOME."""

    def env(self, session="th-x", **more):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "HERDR_GUARD_", "HERDR_TASK_THROWAWAY"))}
        e.update({"HC_SESSION": session, "HERDR_TASK_THROWAWAY": "1", **more})
        return mock.patch.dict(os.environ, e, clear=True)

    def why(self, name="hc", session="th-x", **more):
        """herdr-task's guard on running `name`: its refusal's words, or None when it would run it."""
        with self.env(session, **more), mock.patch.object(base, "SESSION", session):
            try:
                base.guard([name, "ls"])
            except base.Fail as e:
                return str(e)
            return None

    def test_without_it_a_throwaway_home_is_refused(self):
        with self.env(), mock.patch.object(base, "SESSION", "th-x"):
            os.environ.pop("HERDR_TASK_THROWAWAY")
            self.assertIn("HOME is", base.not_real())

    def test_a_throwaway_session_goes_through(self):
        self.assertIsNone(self.why("hc"))
        self.assertIsNone(self.why("herdr-core"))
        self.assertIsNone(self.why("hc", HC_SOCKET=os.path.join(harness.short_dir("sw"), "th-x.sock")))

    def test_never_the_live_ones(self):
        for s in ("shepherdr", "default"):
            with self.subTest(s):
                self.assertIn("names the live session", self.why("hc", session=s))
        # the session the agent runs in (a task's, an Assistant's), whatever it is called
        self.assertIn("names the live session", self.why("hc", HERDR_GUARD_SESSION="th-x"))
        self.assertIn("names the live session", self.why("hc", HERDR_GUARD_LIVE="th-x"))

    def test_another_core_than_its_own(self):
        with self.env(HC_SESSION="th-other"), mock.patch.object(base, "SESSION", "th-x"):
            self.assertIn("HC_SESSION is th-other", base.not_real())
        self.assertIn("HC_SOCKET is", self.why("hc", HC_SOCKET="/run/user/1/herdr-core/shepherdr.sock"))

    def test_a_config_that_pins_one_socket_for_every_session(self):
        """Then every session's core is the one listening there, the live one too."""
        cfg = os.path.join(os.environ["HOME"], ".config", "herdr-core", "config.toml")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        self.addCleanup(os.remove, cfg)
        with open(cfg, "w") as f:
            f.write('socket = "/run/user/1/herdr-core/shepherdr.sock"\n')
        self.assertIn("pins one socket for every session", self.why("hc"))

    def test_herdr_app_stays_refused(self):
        self.assertIn("HOME is", self.why("herdr-app"))
        self.assertIsNone(self.why("git"), "only hc, herdr-core and herdr-app are guarded at all")


class RealAddAndStart(unittest.TestCase):
    """#410: the real add and start, as an Assistant runs them, in a throwaway Shepherdr: no helper patched, only
    herdr-core's CLI is the harness's fake, which records the worker it would start."""

    def test_an_assistant_adds_and_starts_a_task(self):
        with harness.Throwaway(name="add") as th:
            repo = th.repo()
            a = th.add_assistant("sp1", cwd=repo)
            r = th.ht("add", "Fix the login", "--space", "sp1", "--prompt", "Make it say fixed.", "--here", cwd=repo, terminal=a)
            self.assertEqual(r["code"], 0, r["err"] + r["out"])
            r = th.ht("start", "1", cwd=repo, terminal=a)
            self.assertEqual(r["code"], 0, r["err"] + r["out"])
            [task] = th.tasks()
            self.assertEqual((task["title"], task["state"]), ("Fix the login", "running"))
            # the worker it started (the fake hc keeps each `hc run`): its task's labels, the Assistant its parent, the
            # brief its first message, its agent this throwaway's stand-in
            [worker] = [s for s in th.sends() if (s.get("labels") or {}).get("herdr.task")]
            self.assertTrue(worker["labels"]["herdr.task"].endswith("#1"), worker["labels"])
            self.assertEqual((worker["labels"].get("herdr.agent"), worker["parent"], worker["name"]),
                             ("claude", a, "shop-1-fix-the-login"))
            self.assertIn('Your task, "Fix the login":\nMake it say fixed.', worker["argv"][-1])
            self.assertIn(th.session, worker["argv"], "guarded for its own throwaway session")
            self.assertTrue(os.path.isdir(th.root))
        self.assertFalse(os.path.exists(th.root), "closed: its folders are gone")
        self.assertFalse(os.path.exists(th.run_dir))


class Folders(unittest.TestCase):
    def test_short_dir_holds_a_core_socket(self):
        long = os.path.join(tempfile.gettempdir(), "x" * 80)
        os.makedirs(long, exist_ok=True)
        self.addCleanup(shutil.rmtree, long, True)
        with mock.patch.object(home_guard, "SHARED_TMP", long), mock.patch.object(tempfile, "tempdir", long):
            d = harness.short_dir("t")
        self.addCleanup(shutil.rmtree, d, True)
        sock = os.path.join(d, "herdr-core", f"{'s' * 20}.holder.12345678.sock")
        self.assertLessEqual(len(sock), harness.SOCKET_MAX, sock)
        self.assertIn(d, harness._made, "removed at the run's end if the test doesn't")

    def test_a_throwaway_is_never_a_live_session(self):
        for s in harness.LIVE_SESSIONS:
            with self.subTest(s), self.assertRaises(AssertionError):
                harness.Throwaway(name="x", session=s)

    def test_its_env_names_only_its_own(self):
        with harness.Throwaway(name="env") as th:
            e = th.env()
            self.assertEqual((e["HC_SESSION"], e["SHEPHERDR_SESSION"]), (th.session, th.session))
            self.assertTrue(e["PATH"].startswith(th.bin + ":"))
            for k in ("HERDR_TASK_STORE", "HERDR_TASK_SETTINGS", "SHEPHERDR_DATA", "TMPDIR", "XDG_STATE_HOME"):
                self.assertTrue(e[k].startswith(th.root), k)
            self.assertEqual(e["XDG_RUNTIME_DIR"], th.run_dir)
            with open(th.settings) as f:
                self.assertEqual(json.load(f)["everywhere"]["machine"], dict.fromkeys(harness.START_LIMITS))
            self.assertFalse(th.running(), "no real core: nothing listens")

    def test_as_person_drops_an_agents_marks_only_inside(self):
        with mock.patch.dict(os.environ, {"HERDR_GUARD_SESSION": "shepherdr", "HERDR_GUARD_LIVE": "x"}):
            with harness.as_person():
                self.assertFalse(any(k in os.environ for k in harness.AGENT_MARKS))
            self.assertEqual(os.environ["HERDR_GUARD_SESSION"], "shepherdr")

    def test_unguarded(self):
        self.assertEqual(harness.unguarded("/a/.guard/bin:/usr/bin:/s/.guard/bin/:/bin"), "/usr/bin:/bin")


HC = shutil.which("hc", path=harness.unguarded(os.environ.get("PATH", "")))


@unittest.skipUnless(HC and os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real herdr-core: SHEPHERDR_REAL_CORE=1")
class RealCore(unittest.TestCase):
    """#276: `hc server status` starts a stopped core, so a harness never asks it: close() looks at the socket, stops
    the core only while it runs, and leaves it stopped."""

    def test_a_real_throwaway_core_stops_and_stays_stopped(self):
        th = harness.Throwaway(name="core", real_core=True)
        try:
            r = th.hc("server", "start")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(th.running())
            sock = th.socket()
        finally:
            th.close()
        self.assertFalse(harness.socket_up(sock), "stopped")
        self.assertFalse(os.path.exists(th.run_dir))


if __name__ == "__main__":
    unittest.main()
