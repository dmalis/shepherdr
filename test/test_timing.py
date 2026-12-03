"""The core rebuild's baseline harness (test/timing.py, test/timing_store.py, test/timing_bridge.ts;
docs/specs/communication.md, Build order row 1): what a later row gets when it reruns it.

- its figures: p50 and p95 by nearest rank, the verdict of the bridge rule at 250 ms;
- the scratch conversation store: one commit is one change a reader finds once, as it is now, after its cursor;
- the bridge measurement end to end, on a real headless Chrome (skipped without one): every run has its commit, wake,
  read, patch and render, in that order."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import timing
import timing_store
import timing_agent
import timing_tasks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Figures(unittest.TestCase):
    def test_nearest_rank_percentiles(self):
        values = list(range(1, 101))          # 1..100
        self.assertEqual(timing.percentile(values, 50), 50)
        self.assertEqual(timing.percentile(values, 95), 95)
        self.assertEqual(timing.percentile([7], 95), 7)
        self.assertEqual(timing.percentile([30, 10, 20], 50), 20)
        self.assertIsNone(timing.percentile([], 50))

    def test_the_bridge_rule(self):
        self.assertEqual(timing.bridge_verdict(250), "the bridge stays")
        self.assertEqual(timing.bridge_verdict(251), "the service reads directly with bun:sqlite")

    def test_an_idle_count_per_hour(self):
        idle = {"seconds": 60, "bytes": 1000, "turns": 0, "programs": {"ps": 3, "git status": 1},
                "from": {"ps": {"python3 shepherdr-task": 2, "bun": 1}, "git status": {"bun": 1}}}
        self.assertEqual(timing.per_hour(idle), {"programs": 240, "bytes": 60000, "turns": 0, "most": [
            ("ps", 180, "mostly from python3 shepherdr-task"), ("git status", 60, "mostly from bun")]})

    def test_a_flows_samples_summed_up(self):
        samples = [{"seen": 100, "received": None, "current": False, "turns": 1, "load": 4.0},
                   {"seen": 300, "received": 50, "current": True, "turns": 2, "load": 21.5}]
        f = timing.figures(samples, ["failed: one"], limit_ms=150_000)
        self.assertEqual(f["seen"], {"n": 2, "p50": 100, "p95": 300, "max": 300, "never": 0})
        # the attempt that never came is the slowest: p95 lands on it, so it's "over the limit", not the 50 ms
        self.assertEqual(f["received"], {"n": 2, "p50": 50, "p95": ">150000", "max": ">150000", "never": 1})
        self.assertEqual(f["current"], {"yes": 1, "of": 2})
        self.assertEqual(f["turns"], {"total": 3, "per run": 1.5})
        self.assertEqual(f["load"], {"min": 4.0, "max": 21.5})
        self.assertEqual(f["failed"], ["failed: one"])

    def test_nine_deliveries_and_one_timeout_put_p95_over_the_limit(self):
        samples = [{"received": 1000.0 * (i + 1)} for i in range(9)] + [{"received": None}]
        f = timing.figures(samples, [], limit_ms=150_000)
        self.assertEqual(f["received"]["p50"], 5000)
        self.assertEqual(f["received"]["p95"], ">150000")
        self.assertEqual(f["received"]["never"], 1)

    def test_a_figure_that_never_came_is_a_timing_not_a_count(self):
        f = timing.figures([{"received": None, "current": True}, {"received": None, "current": None}], [], limit_ms=60_000)
        self.assertEqual(f["received"], {"n": 2, "p50": ">60000", "p95": ">60000", "max": ">60000", "never": 2})
        self.assertEqual(f["current"], {"yes": 1, "of": 2, "never": 1})


class Report(unittest.TestCase):
    def test_a_report_with_a_size_a_count_and_a_timeout_prints(self):
        import contextlib
        import io
        samples = [{"seen": 10.0, "prompt chars": 3005, "current": True, "turns": 2, "load": 1.0},
                   {"seen": None, "prompt chars": None, "current": False, "turns": 1, "load": 1.2}]
        rep = {"runs": 2, "cores": 4, "flows": {"review": timing.figures(samples, ["failed: x"], 1000)}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            timing.print_flows(rep)
        self.assertIn("prompt chars", out.getvalue())
        self.assertIn(">1000", out.getvalue())


class StandInAgent(unittest.TestCase):
    """What the stand-in counts as one agent turn: one message typed in, as hc send types it."""

    def test_a_pasted_message_of_many_lines_is_one_message(self):
        typed = b"\x1b[200~<shepherdr-setting>\r- Review: off\r- Merge: ask\x1b[201~\r"
        self.assertEqual(timing_agent.message(typed), ("<shepherdr-setting>\n- Review: off\n- Merge: ask", b""))

    def test_a_paste_not_yet_ended_is_no_message(self):
        typed = b"\x1b[200~first line\rsecond"
        self.assertEqual(timing_agent.message(typed), (None, typed))

    def test_its_answer_is_read_as_a_reviewers_own(self):
        """Shepherdr's reader of a reviewer's log (review_log.first_answer) takes the stand-in's answer, whole."""
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        from shepherdr_task import review_log
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": d}):
            s = timing_agent.Session()
        s.user("Review round 1 (launch r-1a2b): read the diff")
        verdict = "Must fix:\n- **Blocker.** timing mark 7\n\nVerdict: must fix"
        s.answer(verdict)
        with open(os.path.join(d, "sessions", f"{os.getpid()}.json")) as f:
            self.assertEqual(json.load(f)["sessionId"], s.sid)
        self.assertEqual(review_log.first_answer(s.path, "r-1a2b"), (verdict, None))
        self.assertEqual(review_log.first_answer(s.path, "r-other"), (None, "not this launch"))

    def test_two_messages_come_one_at_a_time(self):
        msg, rest = timing_agent.message(b"Hello\r\x1b[200~News\x1b[201~\r")
        self.assertEqual(msg, "Hello")
        self.assertEqual(timing_agent.message(rest), ("News", b""))


class AgentTurns(unittest.TestCase):
    """What counts as an agent turn: a start with a brief (its first turn), and each message typed in. A look at the
    agent program outside a terminal (`claude --help`) and a start with no brief are none."""

    def test_a_brief_and_each_message_are_turns(self):
        import timing_flows
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        events = [{"ev": "start", "at": 10, "term": "w1", "argv": ["--model", "x", "Your task: one"]},
                  {"ev": "start", "at": 11, "term": "pid42", "argv": ["--help"]},
                  {"ev": "start", "at": 12, "term": "a1", "argv": []},
                  {"ev": "input", "at": 20, "term": "a1", "text": "news"},
                  {"ev": "input", "at": 99, "term": "w1", "text": "later"}]
        with open(os.path.join(d, "w1.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)
        rig = timing_flows.Rig.__new__(timing_flows.Rig)
        rig.logs = d
        self.assertEqual(rig.turns(0, 50), 2)

    def test_a_late_turn_goes_once_to_the_flow_that_caused_it(self):
        """Flow A (task T-1) and then flow B (task T-12): A's news comes late, while B runs; B's own comes after its
        end. Each counts its own, once, whatever the time."""
        from timing_flows import turns_of
        log = [{"ev": "start", "at": 10, "term": "w1", "argv": ["Your task T-1: one"]},
               {"ev": "start", "at": 100, "term": "w2", "argv": ["Your task T-12: two"]},
               {"ev": "input", "at": 120, "term": "a1", "text": "<news> T-12 started"},
               {"ev": "input", "at": 150, "term": "a1", "text": "<news> T-1 asks: which colour?"},   # A's, late
               {"ev": "input", "at": 160, "term": "w1", "text": "an answer"},                       # A's worker
               {"ev": "start", "at": 170, "term": "r2", "argv": ["Review round 1 of T-12"]},      # B's reviewer
               {"ev": "input", "at": 900, "term": "a1", "text": "<news> T-12's reviewer ended"}]  # B's, after it ended
        a = {"after": 10, "about": ["T-1", "One"], "terms": ["w1"], "quiet": 100}
        b = {"after": 100, "about": ["T-12", "Two"], "terms": ["w2"], "quiet": 200}
        self.assertEqual(turns_of(log, a), 3)   # its brief, its late news, its worker's message
        self.assertEqual(turns_of(log, b), 4)   # its brief, its news, its reviewer's brief, its late news

    def test_a_flow_with_no_task_counts_its_own_window(self):
        from timing_flows import turns_of
        log = [{"ev": "input", "at": 5, "term": "a1", "text": "before"},
               {"ev": "input", "at": 20, "term": "a1", "text": "a restart's news"},
               {"ev": "input", "at": 60, "term": "a1", "text": "after it went quiet"}]
        self.assertEqual(turns_of(log, {"after": 10, "about": [], "terms": [], "quiet": 50}), 1)


    def test_each_settings_notice_counts_once_for_the_change_it_tells(self):
        """Proof off, on, off: each change is told once (the notice names its value), and a notice is counted for one
        change only, the latest one it can belong to."""
        from timing_flows import turns_each
        told = lambda at, v: {"ev": "input", "at": at, "term": "a1",  # noqa: E731
                              "text": f'<shepherdr-setting name="proof" value="{v}" scope="everywhere">Proof is now {v}'}
        log = [told(20, "off"), told(120, "on"), told(220, "off")]
        flows = [{"after": a, "about": [f'name="proof" value="{v}"'], "terms": [], "quiet": a + 50}
                 for a, v in ((10, "off"), (100, "on"), (200, "off"))]
        self.assertEqual(turns_each(log, flows), [1, 1, 1])

    def test_a_notice_counts_only_in_the_terminal_it_was_sent_to(self):
        """A settings notice goes to the Assistant: the same words typed in another agent are not that change's turn."""
        from timing_flows import turns_of
        log = [{"ev": "input", "at": 20, "term": "a1", "text": '<shepherdr-setting name="proof" value="off">'},
               {"ev": "input", "at": 30, "term": "w9", "text": 'quoting name="proof" value="off"'}]
        flow = {"after": 10, "about": ['name="proof" value="off"'], "terms": [], "to": ["a1"], "quiet": 60}
        self.assertEqual(turns_of(log, flow), 1)

    def test_a_turn_two_flows_could_claim_goes_to_the_later_one(self):
        from timing_flows import turns_each
        log = [{"ev": "input", "at": 20, "term": "a1", "text": "Proof changed"},
               {"ev": "input", "at": 220, "term": "a1", "text": "Proof changed"}]
        flows = [{"after": a, "about": ["Proof"], "terms": [], "quiet": a + 50} for a in (10, 200)]
        self.assertEqual(turns_each(log, flows), [1, 1])


class Corrections(unittest.TestCase):
    """The first part's numbers, corrected (the second part's)."""

    def test_a_later_proof_off_notice_is_not_an_earlier_changes_turn(self):
        """Proof off at 10, told at 20; a later change (another flow's setup) tells Proof off again at 900, long after
        the first one's wait ended: that notice is not the first change's turn."""
        from timing_flows import turns_each
        told = lambda at: {"ev": "input", "at": at, "term": "a1",  # noqa: E731
                           "text": '<shepherdr-setting name="proof" value="off" scope="everywhere">Proof is now off'}
        log = [told(20), told(900)]
        flow = {"after": 10, "about": ['name="proof" value="off"'], "terms": [], "to": ["a1"], "quiet": 60, "within": 60}
        self.assertEqual(turns_each(log, [flow]), [1])
        self.assertEqual(turns_each(log, [{k: v for k, v in flow.items() if k != "within"}]), [2])   # the old count

    def test_a_settings_flow_counts_only_its_own_window(self):
        import timing_flows
        rig = timing_flows.Rig.__new__(timing_flows.Rig)
        rig.log = lambda term=None: []
        got = rig.settle(timing_flows.now() - 100_000, ["x"], [], to=["a1"], within=True)
        self.assertEqual(got["within"], got["quiet"])
        self.assertNotIn("within", rig.settle(timing_flows.now() - 100_000, ["x"], []))

    def test_a_browser_that_failed_leaves_the_workers_figures(self):
        """Chrome is gone after the change: the screen's figure is unmeasured, never "never", and the page's and the
        worker's figures stay."""
        import timing_flows as tf
        rig = tf.Rig.__new__(tf.Rig)
        rig.page = mock.Mock(wait=lambda test, after, timeout: 1120.0)
        rig.screen = mock.Mock(dead=lambda: True, drawn=lambda look, timeout: None)
        got = rig.seen(lambda s: True, 1000.0, "look1")
        self.assertEqual(got["seen"], tf.UNMEASURED)
        self.assertEqual(got["screen after socket"], tf.UNMEASURED)
        self.assertEqual(got["on the socket"], 120.0)
        self.assertIn("Chrome ended", got["screen error"])
        rig.screen = mock.Mock(dead=lambda: False, drawn=mock.Mock(side_effect=RuntimeError("socket closed")))
        self.assertIn("socket closed", rig.seen(lambda s: True, 1000.0, "look1")["screen error"])

    def test_a_look_that_held_before_the_change_is_no_reason_to_drop_the_workers_timings(self):
        import timing_flows as tf
        rig = tf.Rig.__new__(tf.Rig)
        rig.page = mock.Mock(wait=lambda test, after, timeout: 1120.0)
        rig.screen = mock.Mock(dead=lambda: False, drawn=lambda look, timeout: 900.0)
        got = rig.seen(lambda s: True, 1000.0, "look1")
        self.assertEqual((got["seen"], got["on the socket"]), (tf.UNMEASURED, 120.0))
        self.assertIn("before the change", got["screen error"])

    def test_unmeasured_figures_are_left_out_and_counted_apart(self):
        samples = [{"seen": 100.0, "received": 5.0}, {"seen": "unmeasured", "received": 6.0},
                   {"seen": 300.0, "received": 7.0}]
        f = timing.figures(samples, [], limit_ms=1000)
        self.assertEqual(f["seen"], {"n": 2, "p50": 100.0, "p95": 300.0, "max": 300.0, "never": 0, "unmeasured": 1})
        self.assertEqual(f["received"]["n"], 3)
        every = timing.figures([{"seen": "unmeasured"}, {"seen": "unmeasured"}], [], limit_ms=1000)
        self.assertTrue(every["seen"]["no sample"])
        self.assertIn("unmeasured=1", timing.line(f["seen"]))

    def test_a_metric_every_attempt_failed_in_setup_says_no_sample(self):
        f = timing.figures([], ["setup failed: x", "setup failed: y"], 1000, None, ("seen", "turns"))
        self.assertEqual(f["seen"], {"n": 0, "no sample": True})
        self.assertEqual(f["turns"], {"n": 0, "no sample": True})
        self.assertEqual(f["setup failed"], 2)
        import io
        import contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            timing.print_flows({"runs": 2, "cores": 4, "flows": {"review": f}})
        self.assertIn("no sample", out.getvalue())

    def test_every_flows_figures_are_named_for_the_report(self):
        import timing_flows as tf
        self.assertEqual(set(tf.FIGURES), set(tf.FLOWS))

    def test_the_gap_comes_from_each_samples_own_pair(self):
        """Socket: 400 nine times and 100 once; screen: 500 nine times and 1000 once. The p95s are 400 and 1000 (a gap
        of 600 by subtraction) but no attempt's gap is above 900 (once) and the typical one is 100."""
        import timing_flows as tf
        pairs = [(400.0, 500.0)] * 8 + [(100.0, 1000.0), (400.0, 500.0)]
        gaps = [tf.gap(a, b) for a, b in pairs]
        self.assertEqual(timing.percentile(gaps, 50), 100.0)
        self.assertEqual(timing.percentile(gaps, 95), 900.0)
        self.assertEqual(timing.percentile([b for _, b in pairs], 95) - timing.percentile([a for a, _ in pairs], 95), 600.0)
        # a pair that is not whole has no gap: counted apart, never the slowest (the figure that never came shows in its own row)
        for pair in ((400.0, None), (None, 480.0), (400.0, tf.UNMEASURED)):
            self.assertEqual(tf.gap(*pair), tf.UNMEASURED)
        f = timing.figures([{"screen after socket": tf.gap(None, 480.0)}, {"screen after socket": tf.gap(400.0, 520.0)}], [], 150_000)
        self.assertEqual(f["screen after socket"], {"n": 1, "p50": 120.0, "p95": 120.0, "max": 120.0, "never": 0, "unmeasured": 1})

    def test_a_screen_that_timed_out_on_a_live_browser_keeps_the_workers_figures(self):
        import timing_flows as tf
        rig = tf.Rig.__new__(tf.Rig)
        rig.page = mock.Mock(wait=lambda test, after, timeout: 1120.0)
        rig.screen = mock.Mock(dead=lambda: False, drawn=lambda look, timeout: None, eval=lambda expr: ["a row"])
        got = rig.seen(lambda s: True, 1000.0, "look1")
        self.assertEqual((got["seen"], got["on the socket"]), (None, 120.0))      # never drawn: the slowest
        self.assertEqual(got["screen after socket"], tf.UNMEASURED)               # but no pair, so no gap

    def test_a_review_that_ends_early_has_no_gap_never_the_slowest(self):
        import timing_flows as tf

        def flow(rig, n):
            if n == 9:
                raise tf.FlowFailed("the reviewer never started", {"seen": 500.0, "on the socket": 380.0})
            return {"seen": 500.0, "on the socket": 380.0, "screen after socket": 120.0}
        samples, failed = timing.run_flow(flow, None, 10, 0, lambda n, got: None)
        f = timing.figures(samples, failed, 150_000)
        self.assertEqual(f["screen after socket"], {"n": 9, "p50": 120.0, "p95": 120.0, "max": 120.0, "never": 0, "unmeasured": 1})
        self.assertEqual(f["seen"]["never"], 0)

    def test_the_review_that_ends_early_leaves_its_reviewer_done_gap_unmeasured(self):
        import timing_flows as tf
        rig = mock.Mock(logs=os.path.join(tempfile.mkdtemp(), "agents"))
        os.makedirs(rig.logs)
        rig.log.return_value = []
        rig.settle.return_value = 0
        rig.in_agent.return_value = lambda *a, **k: {"out": "", "err": "", "code": 1}      # no reviewer: no wait-for name
        rig.event.return_value = None
        rig.seen.return_value = {"seen": 500.0, "on the socket": 380.0, "screen after socket": 120.0}
        with mock.patch.object(tf, "started", return_value=("T-1", "w")), mock.patch.object(tf, "commit_in"), \
                mock.patch.object(tf, "open_task"), mock.patch.object(tf, "close_task"):
            with self.assertRaises(tf.FlowFailed) as raised:
                tf.review(rig, 1)
        got = raised.exception.got
        self.assertEqual(got["reviewer done screen after socket"], tf.UNMEASURED)
        f = timing.figures([got], [], 150_000, None, tf.FIGURES["review"])
        self.assertEqual(f["reviewer done screen after socket"], {"n": 0, "no sample": True, "unmeasured": 1})

    def test_one_marker_for_unmeasured(self):
        import timing_flows as tf
        self.assertIs(tf.UNMEASURED, timing.UNMEASURED)

    def test_a_browser_that_breaks_while_watching_or_diagnosing_keeps_the_workers_figures(self):
        import timing_flows as tf
        rig = tf.Rig.__new__(tf.Rig)
        rig.screen = mock.Mock(look=mock.Mock(side_effect=BrokenPipeError()))
        self.assertIsNone(rig.watch("1"))
        rig.page = mock.Mock(wait=lambda test, after, timeout: 1120.0)
        got = rig.seen(lambda s: True, 1000.0, None)         # its look was never started
        self.assertEqual((got["seen"], got["on the socket"]), (tf.UNMEASURED, 120.0))
        # the diagnostic read after a look that never came breaks the pipe
        rig.screen = mock.Mock(dead=lambda: False, drawn=lambda look, timeout: None,
                               eval=mock.Mock(side_effect=BrokenPipeError()))
        got = rig.seen(lambda s: True, 1000.0, "look1")
        self.assertEqual((got["seen"], got["on the socket"]), (tf.UNMEASURED, 120.0))
        self.assertIn("browser failed", got["screen error"])

    def test_seen_gives_the_gap_of_its_own_change(self):
        import timing_flows as tf
        rig = tf.Rig.__new__(tf.Rig)
        rig.page = mock.Mock(wait=lambda test, after, timeout: 1400.0)
        rig.screen = mock.Mock(dead=lambda: False, drawn=lambda look, timeout: 1530.0)
        got = rig.seen(lambda s: True, 1000.0, "look1")
        self.assertEqual(got, {"seen": 530.0, "on the socket": 400.0, "screen after socket": 130.0})


class FailedAttempts(unittest.TestCase):
    """A flow that raises keeps its attempt: what it measured, the rest never came, the slowest in each percentile."""

    def test_nine_deliveries_and_one_raised_failure_put_p95_over_the_limit(self):
        import timing_flows

        def flow(rig, n):
            if n == 9:
                raise timing_flows.FlowFailed("the verdict never came", {"seen": 50.0, "received": None})
            return {"seen": 40.0 + n, "received": 100.0 + n, "turns": 1}
        samples, failed = timing.run_flow(flow, None, 10, 0, lambda n, got: None)
        f = timing.figures(samples, failed, limit_ms=150_000)
        self.assertEqual(len(failed), 1)
        self.assertEqual(f["received"], {"n": 10, "p50": 104, "p95": ">150000", "max": ">150000", "never": 1})
        self.assertEqual(f["seen"]["n"], 10)
        self.assertEqual(f["seen"]["never"], 0)       # what it had measured stays

    def test_a_flow_that_fails_after_its_change_is_never_for_every_figure(self):
        import timing_flows

        def flow(rig, n):
            if n == 0:
                raise timing_flows.FlowFailed("the config action failed", {})
            return {"seen": 10.0, "current": True}
        samples, failed = timing.run_flow(flow, None, 2, 0, lambda n, got: None)
        f = timing.figures(samples, failed, limit_ms=1000)
        self.assertEqual(f["seen"], {"n": 2, "p50": 10.0, "p95": ">1000", "max": ">1000", "never": 1})
        self.assertEqual(f["current"], {"yes": 1, "of": 2, "never": 1})

    def test_a_setup_failure_is_counted_apart_never_as_a_timeout(self):
        def flow(rig, n):
            if n == 0:
                raise RuntimeError("the rig broke before the change")
            return {"seen": 10.0}
        samples, failed = timing.run_flow(flow, None, 2, 0, lambda n, got: None)
        f = timing.figures(samples, failed, limit_ms=1000)
        self.assertEqual(f["seen"], {"n": 1, "p50": 10.0, "p95": 10.0, "max": 10.0, "never": 0})
        self.assertEqual(f["setup failed"], 1)

    def test_a_figure_that_was_watched_for_less_shows_its_own_deadline(self):
        samples = [{"result woken": 20.0, "seen": 5.0}, {"result woken": None, "seen": None}]
        f = timing.figures(samples, [], limit_ms=150_000, limits={"result woken": 90_000})
        self.assertEqual(f["result woken"]["p95"], ">90000")
        self.assertEqual(f["seen"]["p95"], ">150000")


class NoSample(unittest.TestCase):
    def test_a_figure_no_attempt_measured_says_no_sample(self):
        f = timing.figures([], ["setup failed: x", "setup failed: y"], limit_ms=1000)
        self.assertEqual(f, {"samples": [], "failed": ["setup failed: x", "setup failed: y"], "setup failed": 2})
        self.assertEqual(timing.timed([], 1000), {"n": 0, "no sample": True})
        self.assertEqual(timing.figures([{"prompt chars": None}], [])["prompt chars"], {"n": 0, "no sample": True})
        self.assertIn("no sample", timing.line({"n": 0, "no sample": True}))


class ScratchStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "day.db")
        self.counts = timing_store.make(self.db, tasks=5)

    def tearDown(self):
        shutil.rmtree(self.dir, True)

    def test_a_day_of_records_and_a_week_of_log(self):
        self.assertEqual(self.counts["conversations"], 5 * timing_store.CONVERSATIONS_PER_TASK)
        self.assertEqual(self.counts["envelopes"], 5 * timing_store.CONVERSATIONS_PER_TASK * timing_store.MESSAGES_PER_CONVERSATION)
        self.assertGreater(self.counts["changes"], timing_store.LOG_DAYS * self.counts["envelopes"])

    def test_one_commit_is_read_once_after_the_cursor(self):
        cursor = timing_store.last_seq(self.db)
        w = timing_store.connect(self.db)
        conv = timing_store.commit(w, 0)
        r = timing_store.connect(self.db, readonly=True)
        got = timing_store.read(r, cursor)
        self.assertEqual([c["id"] for c in got["conversations"]], [conv])
        self.assertEqual(got["conversations"][0]["revision"], 2)
        answer = got["conversations"][0]["envelopes"][-1]
        self.assertEqual((answer["kind"], answer["marks"]), ("answer", [{"recipient": "worker", "state": "pending"}]))
        self.assertEqual(timing_store.read(r, got["seq"]), {"seq": got["seq"], "conversations": []})

    def test_a_burst_on_one_conversation_is_one_reread(self):
        cursor = timing_store.last_seq(self.db)
        w = timing_store.connect(self.db)
        convs = {timing_store.commit(w, 0) for _ in range(3)}   # the same open conversation three times
        got = timing_store.read(timing_store.connect(self.db, readonly=True), cursor)
        self.assertEqual(len(convs), 1)
        self.assertEqual(len(got["conversations"]), 1)
        self.assertEqual(got["conversations"][0]["revision"], 4)

    def test_the_bridges_package_has_bytecode_only_when_compiled(self):
        def pyc(folder):
            return [f for _, _, fs in os.walk(folder) for f in fs if f.endswith(".pyc")]
        as_installed = timing.package_copy(os.path.join(self.dir, "a"), compiled=False)
        compiled = timing.package_copy(os.path.join(self.dir, "b"), compiled=True)
        self.assertTrue(os.path.isfile(os.path.join(as_installed, "shepherdr_task", "cli.py")))
        self.assertEqual(pyc(as_installed), [])
        self.assertIn("cli", " ".join(pyc(compiled)))

    def test_the_bridge_command_reads_as_a_fresh_shepherdr_task(self):
        cursor = timing_store.last_seq(self.db)
        conv = timing_store.commit(timing_store.connect(self.db), 1)
        out = subprocess.run(["python3", os.path.join(ROOT, "test", "timing_store.py"), "read", self.db, str(cursor), "--as-task"],
                             capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([c["id"] for c in json.loads(out.stdout)["conversations"]], [conv])


@unittest.skipUnless(timing.chrome(), "no headless Chrome here (SHEPHERDR_TEST_CHROME)")
class BridgeEndToEnd(unittest.TestCase):
    def test_every_run_has_each_step_in_order(self):
        for way in ("direct", "bridge"):
            with self.subTest(way=way):
                runs = timing.bridge(way, runs=3, tasks=5)
                self.assertEqual(len(runs), 3)
                for r in runs:
                    self.assertLessEqual(r["committed"], r["woken"] + 1)   # the clocks are ms apart: Python's and Bun's
                    self.assertLessEqual(r["woken"], r["read"])
                    self.assertLessEqual(r["read"], r["sent"])
                    self.assertLess(r["sent"], r["rendered"])


class StandInInterrupt(unittest.TestCase):
    """The person's Stop reaches a stand-in as a lone Escape (hc interrupt): it notes an interrupt and rests."""

    def test_a_lone_escape_is_an_interrupt_and_no_message(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        master, slave = __import__("pty").openpty()
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "test", "timing_agent.py"), d], stdin=slave,
                             stdout=slave, stderr=subprocess.DEVNULL, env={**os.environ, "HC_TERMINAL_ID": "t9"})
        self.addCleanup(p.kill)
        log = os.path.join(d, "t9.jsonl")
        deadline = time.time() + 20
        while not os.path.exists(log) and time.time() < deadline:
            time.sleep(0.05)
        os.write(master, b"\x1b")
        events = []
        while time.time() < deadline and "interrupt" not in [e["ev"] for e in events]:
            time.sleep(0.05)
            with open(log) as f:
                events = [json.loads(x) for x in f if x.strip()]
        self.assertEqual([e["ev"] for e in events], ["start", "interrupt"])    # no "input": Escape is not a message


class StoreFixtures(unittest.TestCase):
    def test_a_list_is_made_as_big_as_asked_and_stays_a_list(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "list.json")
        with open(path, "w") as f:
            json.dump({"tasks": [{"id": 1, "title": "One", "state": "todo", "created": 5}], "next": 2}, f)
        size = timing_tasks.inflate(path, 50, 200_000)
        with open(path) as f:
            got = json.load(f)
        self.assertEqual(len(got["tasks"]), 51)                 # the task it had, and 50 done ones after it
        self.assertEqual((got["tasks"][0]["id"], got["tasks"][0]["state"]), (1, "todo"))
        self.assertEqual(got["next"], 52)
        self.assertEqual({t["state"] for t in got["tasks"][1:]}, {"done"})
        for t in got["tasks"][1:]:          # settled, with a history of their own: nothing for the scheduler to end or tidy
            self.assertTrue(t["ended_at"] > t["done_at"] > t["created"])
            self.assertNotIn("worktree", t)
            self.assertNotIn("agents", t)
        self.assertEqual([t["id"] for t in got["tasks"]], list(range(1, 52)))
        self.assertTrue(190_000 < size < 210_000, size)      # about what was asked
        self.assertEqual(os.path.getsize(path), size)

    def test_a_summary_is_nearest_rank_and_a_command_that_failed_is_no_fast_one(self):
        self.assertEqual(timing_tasks.summary([10, 30, 20, None]),
                         {"n": 3, "p50": 20, "p95": 30, "max": 30, "samples": [[10, None], [30, None], [20, None]]})
        self.assertEqual(timing_tasks.summary([]), {"n": 0, "no sample": True})
        self.assertEqual(timing_tasks.summary([None]), {"n": 0, "no sample": True})
        with mock.patch("os.getloadavg", return_value=(2.5, 0, 0)):
            vals, failed, loads, tries = timing_tasks.timed_each(3, mock.Mock(side_effect=[5.0, RuntimeError("no"), 7.0]))
        self.assertEqual((vals, failed, loads), ([5.0, 7.0], 1, [2.5, 2.5]))
        self.assertEqual(tries, [[5.0, "ok", 2.5], [None, "RuntimeError: no", 2.5], [7.0, "ok", 2.5]])   # each attempt

    @unittest.skipUnless(shutil.which("bun"), "bun runs the service's own reader out of core/tasklists.js")
    def test_the_service_reads_a_list_in_a_marker_when_nothing_changed_and_the_request_is_counted_too(self):
        home = timing_tasks.Home()
        self.addCleanup(home.close)
        home.make(30, 150_000)
        got = timing_tasks.transfer(home)
        self.assertNotIn("no sample", got, got.get("why"))                 # the reader's own words when it failed
        self.assertGreater(got["first read"]["response"], 100_000)        # the whole list, once
        self.assertLess(got["nothing changed"]["response"], 1000)          # a marker
        self.assertLess(got["one task changed"]["response"], 20_000)       # the changed task, the rest by their hashes
        # a poll carries the script and the tasks it has, whatever came back: the request is the bigger side
        self.assertGreater(got["nothing changed"]["request"], 10 * got["nothing changed"]["response"])
        for step in got.values():
            self.assertEqual(step["request"], sum(c["request"] for c in step["calls"]))      # every call counted

    def test_a_summary_is_nearest_rank_and_a_command_that_failed_is_no_fast_one(self):
        self.assertEqual(timing_tasks.summary([10, 30, 20, None]),
                         {"n": 3, "p50": 20, "p95": 30, "max": 30, "samples": [[10, None], [30, None], [20, None]]})
        self.assertEqual(timing_tasks.summary([]), {"n": 0, "no sample": True})
        self.assertEqual(timing_tasks.summary([None]), {"n": 0, "no sample": True})
        with mock.patch("os.getloadavg", return_value=(2.5, 0, 0)):
            vals, failed, loads, tries = timing_tasks.timed_each(3, mock.Mock(side_effect=[5.0, RuntimeError("no"), 7.0]))
        self.assertEqual((vals, failed, loads), ([5.0, 7.0], 1, [2.5, 2.5]))
        self.assertEqual(tries, [[5.0, "ok", 2.5], [None, "RuntimeError: no", 2.5], [7.0, "ok", 2.5]])   # each attempt

    def test_every_run_keeps_its_figure_and_the_load_it_ended_in(self):
        got = timing_tasks.summary([10.0, 30.0], [1.5, 9.0])
        self.assertEqual(got["samples"], [[10.0, 1.5], [30.0, 9.0]])

    def test_the_lock_watch_sees_a_held_lock_and_a_free_one(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        lock = os.path.join(d, ".l.lock")
        with timing_tasks.LockWatch(lock) as free:
            time.sleep(0.3)
        self.assertEqual(free.share(), 0.0)
        import fcntl
        with open(lock, "a") as held_by:
            # held before the watch starts and until it has ended, so its first poll cannot land on a free lock
            fcntl.flock(held_by, fcntl.LOCK_EX)
            with timing_tasks.LockWatch(lock) as held:
                time.sleep(0.3)
        self.assertEqual(held.share(), 100.0)


class StoreWatching(unittest.TestCase):
    def _watch(self):
        import timing_flows as tf
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        watch = tf.StoreWatch(d)
        self.addCleanup(setattr, watch, "stop", True)
        return tf, d, watch

    def _write(self, d, name, data):
        tmp = os.path.join(d, name + ".1.tmp")
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, os.path.join(d, name))

    def test_a_task_list_opened_and_one_moved_into_place_are_a_read_and_a_save_never_a_lock_or_a_copy(self):
        tf, d, watch = self._watch()
        a = tf.now()
        self._write(d, "list.json", {"folder": d, "tasks": []})     # made: a save
        with open(os.path.join(d, ".list.json.lock"), "a"):
            pass
        with open(os.path.join(d, "list.json")) as f:
            size = len(f.read())
        time.sleep(0.6)
        self.assertEqual(watch.between(a, tf.now() + 1), {"reads": 1, "read bytes": size, "saves": 1})

    def test_the_store_says_what_a_task_list_is_so_a_dotted_list_counts_and_a_dotted_helper_file_does_not(self):
        tf, d, watch = self._watch()
        a = tf.now()
        self._write(d, ".config-x.json", {"folder": d, "tasks": []})     # a real list: its slug starts with a dot
        self._write(d, ".seen.json", {"_heard": {}})                     # the scheduler's own file
        self._write(d, ".scheduler.json", {"pid": 1})
        for n in (".config-x.json", ".seen.json", ".scheduler.json"):
            with open(os.path.join(d, n)) as f:
                f.read()
        time.sleep(0.6)
        got = watch.between(a, tf.now() + 1)
        self.assertEqual((got["reads"], got["saves"]), (1, 1))


class WireCount(unittest.TestCase):
    """timing_tap.py counts the service's list-read polls as they go over its link to herdr-core (whole frames, both ways)."""

    def frame(self, obj, kind=0, channel=0):
        import timing_tap
        b = json.dumps(obj).encode()
        return timing_tap.HEADER.pack(channel, kind, len(b)) + b

    def tap(self):
        import timing_tap
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        log = os.path.join(d, "tap.jsonl")
        t = timing_tap.Tap(log)
        t.feed("up", b'{"id":1,"method":"hello","params":{}}\n')
        t.feed("down", b'{"id":1,"result":{"framed":true}}\n')
        return t, log

    def lines(self, log):
        return [json.loads(x) for x in open(log).read().splitlines()] if os.path.exists(log) else []

    def test_a_poll_is_counted_with_its_whole_request_and_its_whole_answer_even_when_cut_across_reads(self):
        t, log = self.tap()
        poll = self.frame({"id": 7, "method": "machine.exec", "params": {"argv": ["sh", "-c", "import hashlib"], "on": "m1"}})
        other = self.frame({"id": 8, "method": "terminal.list"})
        answer = self.frame({"id": 7, "result": {"code": 0, "stdout": "PQ=="}})
        t.feed("up", other + poll[:5])
        t.feed("up", poll[5:])
        t.feed("down", answer[:11])
        t.feed("down", answer[11:] + self.frame({"id": 8, "result": {}}))
        got = self.lines(log)
        self.assertEqual(len(got), 1)                         # the other call is no poll
        self.assertEqual((got[0]["on"], got[0]["request"], got[0]["response"]), ("m1", len(poll), len(answer)))

    def test_a_poll_here_has_no_machine_name_and_an_unanswered_poll_is_not_logged(self):
        t, log = self.tap()
        t.feed("up", self.frame({"id": 3, "method": "machine.exec", "params": {"argv": ["sh", "-c", "import hashlib"]}}))
        self.assertEqual(self.lines(log), [])
        t.feed("down", self.frame({"id": 3, "result": {}}))
        self.assertEqual(self.lines(log)[0]["on"], "local")

    def test_every_other_call_runs_the_real_hc_as_it_is(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        real = os.path.join(d, "hc")
        with open(real, "w") as f:
            f.write('#!/bin/sh\necho "real hc: $*"\n')
        os.chmod(real, 0o755)
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "timing_tap.py"), "label", "t1", "a=b"],
                           env={"PATH": "/usr/bin:/bin", "HOME": d, "TIMING_REAL_HC": real, "TIMING_TAP_LOG": os.path.join(d, "x")},
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "real hc: label t1 a=b")

    def test_a_window_sums_its_polls_in_both_directions_by_machine(self):
        import timing_flows as tf
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        log = os.path.join(d, "tap.jsonl")
        with open(log, "w") as f:
            for at, on, req, res in ((100, "local", 8000, 106), (200, "local", 8000, 5193), (250, "mac", 5000, 100), (900, "local", 8000, 106)):
                f.write(json.dumps({"at": at, "on": on, "request": req, "response": res}) + "\n")
        got = tf.wire_between(log, 150, 300)
        self.assertEqual((got["polls"], got["request bytes"], got["response bytes"]), (2, 13000, 5293))
        self.assertEqual(got["by machine"]["mac"], {"polls": 1, "request bytes": 5000, "response bytes": 100})
        self.assertEqual(tf.wire_between(os.path.join(d, "none"), 0, 1000)["polls"], 0)

    def test_a_rig_without_a_tap_has_no_sample_and_the_hour_scales_the_measured_window(self):
        import timing
        import timing_flows as tf
        self.assertTrue(tf.Rig.wire(types.SimpleNamespace(tap=False), 0, 1)["no sample"])
        w = {"polls": 10, "request bytes": 80_000, "response bytes": 1_060, "by machine": {"local": {"polls": 10, "request bytes": 80_000, "response bytes": 1_060}}}
        ph = timing.per_hour({"seconds": 600, "programs": {}, "bytes": 0, "turns": 0, "wire": w})["wire"]
        self.assertEqual(ph["per hour"], {"polls": 60, "request bytes": 480_000, "response bytes": 6_360})
        self.assertEqual(ph["window seconds"], 600)


class NewFlows(unittest.TestCase):
    def test_a_frame_past_the_deadline_counts_as_never_whether_the_page_sent_an_integer_or_a_float(self):
        import timing_flows as tf
        t0 = 1_700_000_000_000
        for late in (t0 + 90_001, float(t0 + 90_001), t0 + 90_500.5, t0 + 600_000):
            self.assertIsNone(tf.within(late, t0, 90), late)
        for early in (t0 + 90_000, float(t0 + 1200), t0 + 5):
            self.assertEqual(tf.within(early, t0, 90), early, early)
        # no time, a failure of the browser and a bool are not times: kept as they are
        self.assertIsNone(tf.within(None, t0, 90))
        self.assertEqual(tf.within(tf.UNMEASURED, t0, 90), tf.UNMEASURED)

    def test_every_new_flow_has_its_figures_and_the_fresh_install_adds_its_own(self):
        import timing_flows as tf
        for name in ("task completes", "pause everything", "review rounds"):
            self.assertIn(name, tf.FLOWS)
            self.assertIn("turns", tf.FIGURES[name])
        self.assertEqual(tf.FRESH[:3], ("install", "service up", "reached done"))
        self.assertIn("rows show stopped", tf.FIGURES["pause everything"])
        self.assertEqual(set(tf.FIGURES["review rounds"]) - {"turns"},
                         {f"round {k} {w}" for k in (1, 2, 3) for w in ("received", "prompt chars", "result received")})

    def test_a_prompt_size_per_round_is_a_size_and_a_round_never_reached_says_no_sample(self):
        import timing_flows as tf
        got = {"round 1 received": 900.0, "round 1 prompt chars": 3005, "round 1 result received": 800.0,
               "round 2 received": None, "round 2 prompt chars": None, "round 2 result received": None, "turns": 3}
        f = timing.figures([got], ["failed: round 2"], 150_000, None, tf.FIGURES["review rounds"])
        self.assertEqual(f["round 1 prompt chars"], {"n": 1, "p50": 3005, "p95": 3005})
        self.assertEqual(f["round 2 prompt chars"], {"n": 0, "no sample": True})
        self.assertEqual(f["round 3 prompt chars"], {"n": 0, "no sample": True})      # never attempted
        self.assertEqual(f["round 2 received"]["never"], 1)

    def test_an_install_whose_commit_fails_keeps_every_stage_it_got_through(self):
        import timing_flows as tf

        class FakePage:
            def wait(self, test, after, timeout=0):
                return tf.now()

        class FakeRig:
            def __init__(self, tree=None):
                self.page, self.workers = FakePage(), {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def settings(self, tasks):
                pass

            def log(self):
                return ""

            def add(self, title):
                return "TIMI-1"

            def start(self, ref):
                self.workers[ref] = "t9"
                return tf.now(), {"at": tf.now()}

            def settle(self, *a):
                return {"after": 0, "about": [], "terms": ["t9"], "to": [], "quiet": 0}

        def no_commit(rig, w, n):
            raise RuntimeError("commit: nothing to commit")

        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(tf.subprocess, "run", return_value=done), mock.patch.object(tf, "Rig", FakeRig), \
                mock.patch.object(tf, "commit_in", no_commit), mock.patch.object(tf, "SETTLE_S", 0):
            samples, failed = tf.fresh_install(1, lambda *_: None)
        self.assertEqual((len(samples), len(failed)), (1, 1))
        self.assertIn("commit: nothing to commit", failed[0])
        got = samples[0]
        for stage in ("install", "service up", "added on the socket", "worker received"):
            self.assertIsNotNone(got[stage], stage)             # what it measured before the commit stays
        self.assertIsNotNone(got["turns"])                        # and so do the turns it cost
        self.assertIsNone(got["ready command"])
        self.assertFalse(got["reached done"])
        f = timing.figures(samples, failed, 150_000, None, tf.FRESH)
        self.assertEqual(f["reached done"], {"yes": 0, "of": 1})
        self.assertEqual(f["total"]["never"], 1)        # the figure it never reached counts as the slowest
        self.assertEqual(f["install"]["never"], 0)

    def test_an_idle_hour_has_the_lists_read_and_the_load_beside_the_programs(self):
        idle = {"seconds": 60, "bytes": 0, "turns": 0, "programs": {}, "from": {},
                "store": {"reads": 4, "read bytes": 400, "saves": 1}, "service list reads": 2, "load": [3.0, 5.5]}
        got = timing.per_hour(idle)
        self.assertEqual(got["store"], {"reads": 240, "read bytes": 24_000, "saves": 60})
        self.assertEqual(got["service list reads"], 120)
        self.assertEqual(got["load"], [3.0, 5.5])


@unittest.skipUnless(os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real throwaway core and service: SHEPHERDR_REAL_CORE=1")
class FlowsOnARealService(unittest.TestCase):
    """The rig end to end, once: a task started from the page's action reaches its stand-in worker and the page;
    a dropped page that opens again gets a snapshot."""

    def test_a_task_start_and_a_reconnect_are_timed(self):
        import timing_flows
        timing_flows.SETTLE_S = 1
        with timing_flows.Rig() as rig:
            got = timing_flows.task_start(rig, 0)
            self.assertGreater(got["received"], 0)
            self.assertGreaterEqual(got["seen"], got["on the socket"])   # drawn after it came
            self.assertGreaterEqual(got["turns"], 1)                     # the worker's brief is a turn
            again = timing_flows.reconnect(rig, 0)
            self.assertIsNotNone(again["on the socket"])
            self.assertIsNotNone(again["current on the socket"])


if __name__ == "__main__":
    unittest.main()
