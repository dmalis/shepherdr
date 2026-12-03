"""The install step's health check (tools/sync/health.py; docs/specs/layers/4-install-health.md): one ordered list of
named checks, a deadline instead of one try, each failing check's words fixed and public. The runner is tested through
`health.health` with a fake clock; the two real lists (Stable's, a channel's) through their names and order."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import re  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
from sync import health  # noqa: E402
from sync.health import Check, Pending  # noqa: E402


class Time:
    """A clock and a sleep that moves it: the deadline's seconds, with no waiting."""

    def __init__(self):
        self.t = 0.0

    def clock(self):
        return self.t

    def sleep(self, d):
        self.t += d


def after(clock, seconds, answers):
    """A probe that answers `answers[0]` until `seconds` have passed on the clock, then `answers[1]`."""
    asked = []

    def probe():
        asked.append(clock.t)
        return answers[0] if clock.t < seconds else answers[1]
    probe.asked = asked
    return probe


class Runner(unittest.TestCase):
    def setUp(self):
        self.time = Time()

    def run_checks(self, checks):
        return health.health(checks, sleep=self.time.sleep, clock=self.time.clock)

    def test_the_lines_are_the_checks_in_their_order_and_all_hold(self):
        out = self.run_checks([Check("one", lambda: None, None), Check("two", lambda: None, None)])
        self.assertTrue(out.ok)
        self.assertIsNone(out.failed)
        self.assertEqual(out.lines, [("one", True, None), ("two", True, None)])
        self.assertEqual(out.record, [{"line": "one", "ok": True}, {"line": "two", "ok": True}])

    def test_the_first_failure_ends_the_run_and_later_checks_never_run(self):
        later = []
        out = self.run_checks([Check("one", lambda: "one is wrong", None),
                               Check("doctor", lambda: later.append(1), None)])
        self.assertFalse(out.ok)
        self.assertEqual(out.failed, ("one", "one is wrong"))
        self.assertEqual(out.lines, [("one", False, "one is wrong")])
        self.assertEqual(out.record, [{"line": "one", "ok": False, "why": "one is wrong"}])
        self.assertEqual(later, [])

    def test_a_not_yet_is_asked_again_and_a_slow_start_passes(self):
        probe = after(self.time, 6, (Pending("the service isn't up"), None))
        out = self.run_checks([Check("web", probe, lambda: 30)])
        self.assertTrue(out.ok)
        self.assertGreaterEqual(self.time.t, 6)
        self.assertLess(self.time.t, 10)
        self.assertGreater(len(probe.asked), 1)

    def test_a_not_yet_that_never_ends_fails_at_the_deadline_never_past_it(self):
        out = self.run_checks([Check("web", lambda: Pending("the service isn't up"), lambda: 30)])
        self.assertFalse(out.ok)
        name, words = out.failed
        self.assertEqual(name, "web")
        self.assertRegex(words, r"^the service isn't up, after 30 s \(\d+ tries\)$")
        self.assertGreaterEqual(self.time.t, 30)
        self.assertLess(self.time.t, 32.1)

    def test_a_real_failure_fails_at_once_without_waiting(self):
        probe = after(self.time, 1000, ("another app answers on port 1", None))
        out = self.run_checks([Check("web", probe, lambda: 30)])
        self.assertEqual(out.failed, ("web", "another app answers on port 1"))
        self.assertEqual(self.time.t, 0)
        self.assertEqual(len(probe.asked), 1)

    def test_a_check_with_no_wait_is_asked_once_even_when_it_says_not_yet(self):
        """The scheduler line waits inside its own probe: the runner takes its answer as final."""
        asked = []
        out = self.run_checks([Check("scheduler", lambda: asked.append(1) or Pending("still on the old code"), None)])
        self.assertEqual(out.failed, ("scheduler", "still on the old code"))
        self.assertEqual(asked, [1])
        self.assertEqual(self.time.t, 0)

    def test_each_check_has_its_own_deadline_from_when_it_was_first_asked(self):
        """The web line's 30 s used up doesn't shorten the next check's own."""
        web = after(self.time, 25, (Pending("not up"), None))
        doctor = after(self.time, 50, (Pending("doctor didn't pass"), None))
        out = self.run_checks([Check("web", web, lambda: 30), Check("doctor", doctor, lambda: 30)])
        self.assertTrue(out.ok)
        self.assertGreaterEqual(self.time.t, 50)

    def test_a_probe_that_raises_is_a_failure_in_fixed_words_never_an_escape(self):
        def boom():
            raise OSError("/home/someone/private: boom")
        out = self.run_checks([Check("files", boom, None)])
        self.assertEqual(out.failed, ("files", "it couldn't be checked (OSError)"))
        self.assertNotIn("/home", out.failed[1])

    def test_the_time_left_is_given_to_a_probe_that_asks_for_it(self):
        """A request inside a check is cut to the time left: its probe may take the seconds left as an argument."""
        left = []

        def probe(seconds_left):
            left.append(seconds_left)
            return Pending("not up")
        self.run_checks([Check("web", probe, lambda: 30, takes_left=True)])
        self.assertAlmostEqual(left[0], 30, delta=0.01)
        self.assertLess(left[-1], 5)
        self.assertTrue(all(b < a for a, b in zip(left, left[1:])))


class Deadline(unittest.TestCase):
    """Review of 46563a1: the check's wait bounds the whole check, not each try: a slow probe given the time left,
    a nap never longer than what is left, and no ask starts once the deadline has passed."""

    def test_slow_probes_and_naps_never_carry_a_check_past_its_deadline(self):
        t = Time()
        started = []

        def probe(left):
            started.append(t.t)
            t.t += min(25.0, left)       # a request that takes as long as it is allowed to
            return Pending("it didn't answer")
        out = health.health([Check("tasks", probe, lambda: 30, takes_left=True)], sleep=t.sleep, clock=t.clock)
        self.assertEqual(out.failed[0], "tasks")
        self.assertLessEqual(t.t, 30.0 + 1e-9, "the whole check ends by its deadline")
        self.assertTrue(all(at < 30 for at in started), started)
        self.assertRegex(out.failed[1], r"^it didn't answer, after 30 s \(\d+ tries\)$")

    def test_a_nap_is_cut_to_the_time_left(self):
        t, naps = Time(), []
        health.health([Check("web", lambda: Pending("x"), lambda: 31)], sleep=lambda d: (naps.append(d), t.sleep(d)),
                      clock=t.clock)
        self.assertLessEqual(t.t, 31.0 + 1e-9)
        self.assertLessEqual(max(naps), 2.0)


    def test_the_one_ask_of_a_short_wait_still_has_time_to_run(self):
        """GitHub's run of #938: with a wait of 0 the one ask was cut to 0.1 s, too little to start a program, so a
        slower machine read an Assistant as not listed. The first ask always gets a few seconds; later asks only what is
        left of the wait."""
        for wait in (0, 1):
            with self.subTest(wait=wait):
                t, given = Time(), []
                health.health([Check("assistants", lambda left: given.append(left), lambda: wait, takes_left=True)],
                              sleep=t.sleep, clock=t.clock)
                self.assertEqual(given, [health.FIRST_ASK_S])
        t, given = Time(), []
        health.health([Check("web", lambda left: given.append(left) or Pending("x"), lambda: 30, takes_left=True)],
                      sleep=t.sleep, clock=t.clock)
        self.assertEqual(given[:2], [30, 28])


class Words(unittest.TestCase):
    """#846's must-keep 4, for the install's own words: no home path, no socket path, no host."""
    PRIVATE = re.compile(r"/home/|/Users/|\.sock|/run/user")

    def test_the_runner_adds_only_numbers_to_a_checks_words(self):
        t = Time()
        out = health.health([Check("doctor", lambda: Pending("shepherdr doctor didn't pass"), lambda: 30)],
                            sleep=t.sleep, clock=t.clock)
        self.assertEqual(out.failed[1], "shepherdr doctor didn't pass, after 30 s (15 tries)")
        self.assertIsNone(self.PRIVATE.search(out.failed[1]))


if __name__ == "__main__":
    unittest.main()
