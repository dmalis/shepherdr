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


if __name__ == "__main__":
    unittest.main()
