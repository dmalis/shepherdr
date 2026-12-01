"""The core rebuild's baseline harness (test/timing.py, test/timing_store.py, test/timing_bridge.ts;
fork/specs/communication.md, Build order row 1): what a later row gets when it reruns it.

- its figures: p50 and p95 by nearest rank, the verdict of the bridge rule at 250 ms;
- the scratch conversation store: one commit is one change a reader finds once, as it is now, after its cursor;
- the bridge measurement end to end, on a real headless Chrome (skipped without one): every run has its commit, wake,
  read, patch and render, in that order."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json
import os
import shutil
import subprocess
import tempfile
import unittest

import timing
import timing_store
import timing_agent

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
        f = timing.figures(samples, ["failed: one"])
        self.assertEqual(f["seen"], {"n": 2, "p50": 100, "p95": 300, "max": 300, "never": 0})
        self.assertEqual(f["received"], {"n": 1, "p50": 50, "p95": 50, "max": 50, "never": 1})
        self.assertEqual(f["current"], {"yes": 1, "of": 2})
        self.assertEqual(f["turns"], {"total": 3, "per run": 1.5})
        self.assertEqual(f["load"], {"min": 4.0, "max": 21.5})
        self.assertEqual(f["failed"], ["failed: one"])


class StandInAgent(unittest.TestCase):
    """What the stand-in counts as one agent turn: one message typed in, as hc send types it."""

    def test_a_pasted_message_of_many_lines_is_one_message(self):
        typed = b"\x1b[200~<shepherdr-setting>\r- Review: off\r- Merge: ask\x1b[201~\r"
        self.assertEqual(timing_agent.message(typed), ("<shepherdr-setting>\n- Review: off\n- Merge: ask", b""))

    def test_a_paste_not_yet_ended_is_no_message(self):
        typed = b"\x1b[200~first line\rsecond"
        self.assertEqual(timing_agent.message(typed), (None, typed))

    def test_two_messages_come_one_at_a_time(self):
        msg, rest = timing_agent.message(b"Hello\r\x1b[200~News\x1b[201~\r")
        self.assertEqual(msg, "Hello")
        self.assertEqual(timing_agent.message(rest), ("News", b""))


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
            self.assertGreater(got["seen"], 0)
            again = timing_flows.reconnect(rig, 0)
            self.assertIsNotNone(again["seen"])
            self.assertIsNotNone(again["seen current"])


if __name__ == "__main__":
    unittest.main()
