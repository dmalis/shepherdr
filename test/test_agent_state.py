"""Agent state (docs/specs/layers/6-agent-state.md): one word per agent from herdr-core's record, through agent_state(),
over the table both languages read (test/agent-state-cases.json); and the old predicates' answers, pinned before they
became one-word compares on it."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import agent_word, agents, base, news, review_records, tick  # noqa: E402
from shepherdr_task.protocol_gen import AgentState  # noqa: E402

with open(os.path.join(ROOT, "test", "agent-state-cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)["cases"]


def rec(status=None, turn=1, fg="claude", argv=None, labels=None, state="live", **more):
    """A live terminal's record as hc get gives it."""
    return {"address": "t1", "state": state, "status": status, "status_ms": 100, "turn": turn,
            "foreground": {"name": fg, "argv": argv or [fg]} if fg else None, "labels": labels or {}, **more}


class Table(unittest.TestCase):
    """Every case's word, as the table says (the TypeScript twin reads the same file: service/agent-state.test.ts)."""

    def test_every_case(self):
        for c in CASES:
            with self.subTest(c["why"]):
                w = agent_word.agent_state(c["record"], c.get("screen"))
                self.assertIs(w.state, AgentState(c["state"]))
                for field in ("cause", "since", "progress"):
                    if field in c:
                        self.assertEqual(getattr(w, field), c[field], field)
                if "asks" in c:
                    self.assertEqual(None if w.asks is None else str(w.asks), c["asks"])

    def test_a_screen_never_takes_asking_away(self):
        """A screen read can only add an ask (G9): blocked stays asking whatever the screen shows."""
        w = agent_word.agent_state(rec({"state": "blocked", "kind": "permission"}), "❯ ")
        self.assertIs(w.state, AgentState.ASKING)

    def test_the_word_is_a_closed_set(self):
        self.assertEqual({str(s) for s in agent_word.MID_TURN}, {"working", "asking"})


class Harnesses(unittest.TestCase):
    """Layer 6b's harness port (docs/specs/layers/6-agent-state.md, "The harness port"): each coding agent's recorded
    reports, and what only its screen shows; a harness not recorded yet is named and held."""

    TRUST_WORDS = "Quick safety check: Is this a project you created or one you trust?\n\n ❯ 1. Yes, I trust this folder\n   2. No, exit\n\n Enter to confirm · Esc to cancel"

    def test_four_named_two_proven(self):
        from shepherdr_task import harness
        self.assertEqual(sorted(harness.HARNESSES), ["claude", "codex", "opencode", "pi"])
        self.assertEqual(sorted(c for c, h in harness.HARNESSES.items() if h.proven), ["claude", "codex"])

    def test_a_held_harness_is_read_by_its_status_alone(self):
        """pi before its signals are recorded: a trust-like screen at turn 0 is no ask of its own, it is starting."""
        k = rec(None, turn=0, fg="pi", labels={"shepherdr.agent": "pi"})
        self.assertIs(agent_word.agent_state(k, self.TRUST_WORDS).state, AgentState.STARTING)
        self.assertIs(agent_word.agent_state(dict(k, labels={"shepherdr.agent": "claude"}), self.TRUST_WORDS).state,
                      AgentState.ASKING)
        # herdr-core's own kinds still speak for it
        w = agent_word.agent_state(rec({"state": "blocked", "kind": "permission"}, fg="pi", labels={"shepherdr.agent": "pi"}))
        self.assertEqual((w.state, str(w.asks)), (AgentState.ASKING, "permission"))

    def test_the_usage_limit_menu_says_when_it_resets(self):
        from shepherdr_task.agent_menu import menu_of
        with open(os.path.join(ROOT, "test", "agent-menu-screens.json"), encoding="utf-8") as f:
            shot = next(s for s in json.load(f)["screens"] if s["menu"] == "usage-limit")
        self.assertEqual(menu_of("\n".join(shot["text"])), {"id": "usage-limit", "cli": "Claude Code", "what": "its usage-limit menu",
                                                            "reset": "4pm (Europe/Ljubljana)"})


class Predicates(unittest.TestCase):
    """The old predicates' answers on the same records, written before each became a compare on agent_state(): the
    rebuild keeps every one (deep-modules.md, candidate 2: "the ten predicates become one-word comparisons")."""

    WORKING = rec({"state": "working"})
    BLOCKED = rec({"state": "blocked", "kind": "question"})
    IDLE = rec({"state": "idle"}, turn=2)
    DONE = rec({"state": "done"}, turn=2)
    UNSTARTED = rec(None, turn=0)
    DEAD = rec({"state": "working"}, fg="zsh", argv=["-zsh"])
    BG = base.rest_record(rec({"state": "working", "msg": "2 shells still running"}))  # as hc_json gives it
    CODEX = rec({"state": "working"}, fg="codex", labels={"shepherdr.agent": "codex"})
    ERROR = rec({"state": "error"})

    def test_mid_turn_agents(self):
        """Working or asking, its agent still in front (#1022): a dead agent's shell is no turn."""
        records = [self.WORKING, self.BLOCKED, self.IDLE, self.DONE, self.UNSTARTED, self.DEAD, self.BG]
        got = agents.mid_turn_agents([dict(k, address=f"t{i}") for i, k in enumerate(records)], lambda k: k)
        self.assertEqual([k["address"] for k in got], ["t0", "t1"])

    def test_mid_turn_reads_a_record_without_its_foreground_in_full(self):
        """hc ls has no foreground: a record that says mid-turn is read in full for what is in front."""
        ls = {"address": "t1", "state": "live", "status": "working", "turn": 1}
        self.assertEqual(agents.mid_turn_agents([ls], lambda k: self.DEAD), [])
        self.assertEqual(len(agents.mid_turn_agents([ls], lambda k: self.WORKING)), 1)

    def test_an_ls_row_naming_fish_is_read_in_full_before_it_is_judged(self):
        """Review round 1's blocker: hc ls names fish for a worker fish runs (#780); only its full record tells that
        from a plain shell. Dropped unread, its task's folder was cleaned up mid-turn, losing its saved files."""
        ls = {"address": "t1", "state": "live", "status": "working", "turn": 1, "agent": "fish"}
        fish = dict(ls, foreground={"name": "fish", "argv": ["fish", "-ic", "claude go; exec fish -i"]})
        plain = dict(ls, foreground={"name": "fish", "argv": ["fish"]})
        self.assertEqual(agents.mid_turn_agents([ls], lambda k: fish), [fish])
        self.assertEqual(agents.mid_turn_agents([ls], lambda k: plain), [])
        self.assertEqual(agents.mid_turn_agents([ls], lambda k: k), [ls], "a failed full read: its status alone, as before")

    def test_merge_cleanup_keeps_the_folder_of_a_worker_fish_runs(self):
        """The same through github.mid_turn, which merge cleanup (github.finish) asks before removing a folder."""
        from shepherdr_task import github
        ls = {"address": "t1", "state": "live", "status": "working", "turn": 1, "agent": "fish"}
        fish = dict(ls, foreground={"name": "fish", "argv": ["fish", "-ic", "claude go; exec fish -i"]})
        store = types.SimpleNamespace(key=lambda t: "shop#7")
        with mock.patch.object(github, "live_agents", lambda key: [ls]), mock.patch.object(github, "live_helpers", lambda key: []), \
                mock.patch.object(github, "detail", lambda k: fish):
            self.assertTrue(github.mid_turn(store, {"id": 7}))

    def test_busy_and_codex_busy(self):
        for k, busy, codex in ((self.WORKING, True, False), (self.CODEX, True, True), (self.BLOCKED, False, False),
                               (self.IDLE, False, False), (self.BG, False, False), (None, False, False)):
            with self.subTest(k=k):
                self.assertEqual(news.busy(k), busy)
                self.assertEqual(news.codex_busy(k), codex)

    def test_waits_for_news(self):
        """Turning, at a prompt, or before its first status report: news waits."""
        for k, waits in ((self.WORKING, True), (self.BLOCKED, True), (self.UNSTARTED, True), (self.IDLE, False),
                         (self.DONE, False), (self.BG, False), (None, False)):
            with self.subTest(k=k):
                self.assertEqual(news.waits_for_news(k), waits)

    def test_a_reviewer_at_rest(self):
        """Live, idle or done: safe to end (review_records.at_rest); never mid-turn, on a prompt, or not yet begun."""
        for k, rest in ((self.IDLE, True), (self.DONE, True), (self.WORKING, False), (self.BLOCKED, False),
                        (self.UNSTARTED, False), (dict(self.IDLE, state="finished"), False), (None, False)):
            with self.subTest(k=k):
                self.assertEqual(review_records.at_rest(k), rest)

    def test_at_rest_reviewer(self):
        """Idle or done; an error only once its refusal is recorded (#544)."""
        refused = {"review_launches": [{"refused": True, "address": "t1"}]}
        for t, k, rest in (({}, self.IDLE, True), ({}, self.DONE, True), ({}, self.WORKING, False),
                           ({}, self.BLOCKED, False), ({}, self.UNSTARTED, False), ({}, self.ERROR, False),
                           (refused, self.ERROR, True)):
            with self.subTest(k=k, t=t):
                self.assertEqual(tick.at_rest_reviewer(t, k), rest)


if __name__ == "__main__":
    unittest.main()
