"""dmalis/shepherdr#530: shepherdr-task's detached `_track` (automations.cmd_track) ends with its herdr-core or its task lists.

It asked `hc get` every 5 s while its agent ran. A test's fake hc, once removed, left the next lookup to PATH, which
found the real hc: that started a real herdr-core for the test's throwaway session (12 to 14 per flow check). Now it
runs only the hc it found when it started, asks hc only while a core listens on its socket (any hc call starts a core),
gives a core that doesn't answer or a lookup that fails a grace before the agent counts as ended, and ends without
writing when its task lists are gone.
"""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import shutil
import socket
import sys
import tempfile
import types
import unittest
from unittest import mock

import throwaway

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
import shepherdr_task.automations as au  # noqa: E402
import shepherdr_task.base as base  # noqa: E402


class Clock:
    """time for cmd_track: each sleep moves it on and runs what the test planned for that sleep."""

    def __init__(self, plan):
        self.t, self.n, self.plan = 1000.0, 0, plan

    def time(self):
        return self.t

    def sleep(self, s):
        self.n += 1
        self.t += s
        self.plan(self.n)
        if self.n > 200:
            raise AssertionError("_track never ended")


class Track(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="shep-track-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = os.path.join(self.tmp, "store")
        self.fake = os.path.join(self.tmp, "bin", "hc")
        self.sock = os.path.join(self.tmp, "run", "herdr-core", "th1.sock")
        os.makedirs(os.path.dirname(self.fake))
        open(self.fake, "w").close()
        os.makedirs(self.store)
        self.calls, self.ended = [], []
        self.up = True              # a core listens on its socket
        self.answers = lambda n: {"state": "live", "foreground": {}}
        test = self

        class FakeStore:
            def __init__(self, loc):
                pass

            def __enter__(self):
                os.makedirs(au.STORE, exist_ok=True)   # what the real Store does
                return types.SimpleNamespace(find=lambda i: {"agents": [test.agent]}, dirty=False)

            def __exit__(self, *e):
                test.ended.append(test.agent.get("ended"))

        self.agent = {"address": "t1"}
        for target, name, value in ((au, "STORE", self.store), (au, "Store", FakeStore),
                                    (au, "locate", lambda f: {"folder": f}), (au, "core_socket", lambda: self.sock),
                                    (au, "core_listening", lambda s: s == self.sock and self.up),
                                    (au, "agent_running", lambda k: True), (au, "session_of", lambda pid: (None, None)),
                                    (shutil, "which", lambda name: self.fake)):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def hc_json(self, *args, hc="hc"):
        self.calls.append((self.clock.n, hc))
        return self.answers(self.clock.n)

    def run_track(self, plan):
        self.clock = Clock(plan)
        with mock.patch.object(au, "time", self.clock), mock.patch.object(au, "hc_json", self.hc_json):
            au.cmd_track(types.SimpleNamespace(id=1, address="t1", folder=self.tmp))

    def asked(self):
        return sorted({n for n, _ in self.calls})

    def test_it_never_runs_an_hc_found_later(self):
        self.run_track(lambda n: n == 2 and os.remove(self.fake))
        self.assertEqual({hc for _, hc in self.calls}, {self.fake}, "only the hc it found at its start")
        self.assertEqual(max(n for n, _ in self.calls), 1, "nothing asked once that hc was gone")
        self.assertEqual(len(self.ended), 1, "the agent is recorded as ended")

    def test_a_core_that_stopped_is_never_asked_again(self):
        def plan(n):
            if n == 2:
                self.up = False
        self.run_track(plan)
        self.assertEqual(max(n for n, _ in self.calls), 1, "no hc call once no core listened: it would start a core")
        self.assertEqual(self.ended, [int(1010 * 1000)], "ended when the core went, after the grace")
        self.assertGreaterEqual(self.clock.t - 1010, au.CORE_GONE_GRACE)

    def test_a_core_gone_before_it_started_is_never_asked(self):
        self.up = False
        self.run_track(lambda n: None)
        self.assertEqual(self.calls, [], "never asked: hc would start the core")
        self.assertEqual(self.ended, [1000 * 1000])

    def test_a_restart_within_the_grace_keeps_it_tracking(self):
        def plan(n):
            if n in (2, 4):
                self.up = n == 4
            elif n == 6:
                shutil.rmtree(self.store)
        self.run_track(plan)
        self.assertEqual(self.asked(), [0, 1, 4, 5], "asked again once its core was back")
        self.assertEqual(self.ended, [], "never counted as ended")

    def test_a_lookup_that_fails_mid_restart_keeps_it_tracking(self):
        """A restart can cut an `hc get` short (no answer) while the terminal lives on: only the core's own answer
        ends the agent at once."""
        self.answers = lambda n: None if n in (1, 2) else {"state": "live", "foreground": {}}
        self.run_track(lambda n: n == 5 and shutil.rmtree(self.store))
        self.assertEqual(self.asked(), [0, 1, 2, 3, 4])
        self.assertEqual(self.ended, [], "never counted as ended")

    def test_lookups_that_keep_failing_end_it_from_the_first(self):
        self.answers = lambda n: None if n >= 1 else {"state": "live", "foreground": {}}
        self.run_track(lambda n: None)
        self.assertEqual(self.ended, [int(1005 * 1000)], "ended at the first failed lookup, after the grace")

    def test_the_core_saying_it_ended_ends_it_at_once(self):
        self.answers = lambda n: {"state": "exited"} if n >= 1 else {"state": "live", "foreground": {}}
        self.run_track(lambda n: None)
        self.assertEqual(self.asked(), [0, 1])
        self.assertEqual(len(self.ended), 1)

    def test_gone_task_lists_end_it_and_stay_gone(self):
        self.run_track(lambda n: n == 2 and shutil.rmtree(self.store))
        self.assertEqual(self.ended, [], "nothing written")
        self.assertFalse(os.path.exists(self.store), "no task list folder made anew")

    def test_no_hc_at_all(self):
        with mock.patch.object(shutil, "which", lambda name: None):
            self.run_track(lambda n: None)
        self.assertEqual(self.calls, [])


class CoreSocket(unittest.TestCase):
    """Where this session's core listens, told without asking hc, and whether one does."""

    def env(self, **e):
        p = mock.patch.dict(os.environ, e, clear=False)
        p.start()
        self.addCleanup(p.stop)
        for k in ("HC_SOCKET", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME"):
            if k not in e:
                os.environ.pop(k, None)

    def test_its_runtime_folder(self):
        self.env(XDG_RUNTIME_DIR="/run/x", HC_SESSION="th1")
        self.assertEqual(base.core_socket(), "/run/x/herdr-core/th1.sock")

    def test_hc_socket_wins(self):
        self.env(XDG_RUNTIME_DIR="/run/x", HC_SESSION="th1", HC_SOCKET="/s/one.sock")
        self.assertEqual(base.core_socket(), "/s/one.sock")

    def test_linux_without_a_runtime_folder(self):
        """herdr-core's own default then: /run/user/<uid> (seen on a throwaway core)."""
        self.env(HC_SESSION="th1")
        with mock.patch.object(base.sys, "platform", "linux"), mock.patch.object(base.os.path, "isdir", lambda p: True):
            self.assertEqual(base.core_socket(), f"/run/user/{os.getuid()}/herdr-core/th1.sock")

    def test_unknown_on_macos_without_a_runtime_folder(self):
        self.env(HC_SESSION="th1")
        with mock.patch.object(base.sys, "platform", "darwin"):
            self.assertIsNone(base.core_socket())

    def test_listening(self):
        d = throwaway.short_dir("trk", room=8)
        self.addCleanup(shutil.rmtree, d, True)
        live, stale = os.path.join(d, "a.sock"), os.path.join(d, "b.sock")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(live)
        s.listen(1)
        self.assertTrue(base.core_listening(live))
        s.close()
        self.assertFalse(base.core_listening(live), "a socket file left after its core ended")
        open(stale, "w").close()
        self.assertFalse(base.core_listening(stale), "a plain file")
        self.assertFalse(base.core_listening(os.path.join(d, "none.sock")), "no socket at all")


if __name__ == "__main__":
    unittest.main()
