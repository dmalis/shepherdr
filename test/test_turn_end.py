"""How an agent's last turn ended (docs/specs/layers/6-agent-state.md, "Part 6c, as built"): shepherdr_task/turn_end.py
over the table test/turn-end-cases.json, and agent_word.stall(), the stall rule."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import agent_word, turn_end  # noqa: E402
from shepherdr_task.protocol_gen import AgentState  # noqa: E402

with open(os.path.join(ROOT, "test", "turn-end-cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)["cases"]


class Table(unittest.TestCase):
    def test_every_case(self):
        for c in CASES:
            with self.subTest(c["why"]):
                e = turn_end.turn_end(c["rows"])
                self.assertEqual(e.how, c["how"])
                self.assertEqual(e.result, c.get("result"))
                if "cause" in c:
                    self.assertEqual(e.cause, c["cause"])

    def test_from_a_file_and_a_missing_one(self):
        c = CASES[0]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(d) for d in c["rows"]) + "\nnot json\n")
        try:
            self.assertEqual(turn_end.turn_end_of(f.name).result, c["result"])
        finally:
            os.remove(f.name)
        self.assertEqual(turn_end.turn_end_of(f.name), ("not ended", None, "its log can't be read"))


def word(state, since=1_000, progress=None):
    return agent_word.Word(state, since, None, None, progress)


class Stall(unittest.TestCase):
    """A stall is no signal, no running child and no log growth for longer than its limit; the worker's stated wait
    is shown instead while it lasts; and it says since when and its cause, or "cause unknown"."""

    LIMIT = 10 * 60_000

    def test_quiet_past_its_limit_is_a_stall_with_since_and_cause(self):
        s = agent_word.stall(word(AgentState.WORKING, progress=1_000), now=1_000 + self.LIMIT + 1, limit_ms=self.LIMIT)
        self.assertEqual(s, agent_word.Stall(1_000, "cause unknown: no signal, no running command and no log growth"))

    def test_within_its_limit_is_no_stall(self):
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING, progress=1_000), now=1_000 + self.LIMIT, limit_ms=self.LIMIT))

    def test_a_running_child_is_work(self):
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING), now=10**9, limit_ms=self.LIMIT, child=True))

    def test_log_growth_is_a_signal(self):
        now = 1_000 + self.LIMIT + 5
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING), now=now, limit_ms=self.LIMIT, log_ms=now - 60_000))
        self.assertEqual(agent_word.stall(word(AgentState.WORKING), now=now + self.LIMIT, limit_ms=self.LIMIT, log_ms=now - 60_000).since,
                         now - 60_000)

    def test_its_stated_wait_is_shown_until_it_runs_out(self):
        now = 1_000 + 3 * self.LIMIT
        waits = ("waiting for CI, about 20 minutes", 2_000, now + 60_000)
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING), now=now, limit_ms=self.LIMIT, waits=waits))
        s = agent_word.stall(word(AgentState.WORKING), now=now + 120_000, limit_ms=self.LIMIT, waits=waits)
        self.assertEqual(s, agent_word.Stall(now + 60_000, "its stated wait ran out: waiting for CI, about 20 minutes"))

    def test_fresh_progress_after_its_stated_wait_ran_out_is_no_stall(self):
        """Layer 6c's review: an expired stated wait outranked fresh progress, so an agent at work again read stalled."""
        now = 1_000 + 3 * self.LIMIT
        waits = ("waiting for CI, about 20 minutes", 2_000, now - 120_000)
        for fresh in (dict(progress=now - 30_000), dict(log_ms=now - 30_000)):
            w = word(AgentState.WORKING, progress=fresh.get("progress"))
            self.assertIsNone(agent_word.stall(w, now=now, limit_ms=self.LIMIT, log_ms=fresh.get("log_ms"), waits=waits), fresh)
        # progress from before it ran out is no sign now
        s = agent_word.stall(word(AgentState.WORKING, progress=1_500), now=now, limit_ms=self.LIMIT, waits=waits)
        self.assertEqual(s, agent_word.Stall(now - 120_000, "its stated wait ran out: waiting for CI, about 20 minutes"))

    def test_a_stated_wait_with_no_end_is_one_signal(self):
        waits = ("waiting on the person", 5_000, None)
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING), now=5_000 + self.LIMIT, limit_ms=self.LIMIT, waits=waits))
        self.assertEqual(agent_word.stall(word(AgentState.WORKING), now=5_001 + self.LIMIT, limit_ms=self.LIMIT, waits=waits).since, 5_000)

    def test_only_a_turn_in_progress_or_a_start_can_stall(self):
        for st in (AgentState.ASKING, AgentState.RESTING, AgentState.GONE):
            self.assertIsNone(agent_word.stall(word(st), now=10**9, limit_ms=self.LIMIT), st)
        s = agent_word.stall(word(AgentState.STARTING), now=10**9, limit_ms=self.LIMIT)
        self.assertEqual(s.cause, "cause unknown: it hasn't started, no signal and no log growth")

    def test_no_time_to_go_by_is_no_stall(self):
        self.assertIsNone(agent_word.stall(word(AgentState.WORKING, since=None), now=10**9, limit_ms=self.LIMIT))


if __name__ == "__main__":
    unittest.main()
