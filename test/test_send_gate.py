"""The send gate (layer 9, part 9c: docs/specs/layers/9-safe-delivery-and-settlement.md): a send to an agent that is
starting or asking is held, never typed into its prompt, behind the switch `safe-delivery` (off). The rule over
test/send-gate-cases.json (the service's twin plays the same file: service/send-gate.test.ts), then the engine's send
paths, send_or_hold and held_pass, with the switch off (today's behaviour, pinned) and on.

Fake records, a fake screen and a fake hc send that records what went. No real core."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import machines, news, overdue, send_gate, store  # noqa: E402
from shepherdr_task.protocol_gen import AgentState  # noqa: E402

with open(os.path.join(ROOT, "test", "send-gate-cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)["cases"]

RULE = "─" * 40 + "\n"
IDLE = "● Done.\n\n" + RULE + "❯ \n" + RULE
LABELS = {"shepherdr.role": "coordinator", "shepherdr.agent": "codex", "shepherdr.coordinator.space": "shop"}
# a Codex Assistant just launched: no status yet at turn 0 (its trust screen may be up, which herdr-core can't see)
STARTING = {"address": "t3", "state": "live", "turn": 0, "status": None, "foreground": {"name": "codex", "argv": ["codex"]},
            "labels": LABELS}
# Codex comes up idle at turn 0 before it took its first message
IDLE_AT_START = dict(STARTING, status={"state": "idle", "app": "codex"}, first_message={"sent": True, "started": False})
ASKING = dict(STARTING, turn=3, status={"state": "blocked", "kind": "permission", "app": "codex"})
RESTING = dict(STARTING, turn=1, status={"state": "idle", "app": "codex"})


class Table(unittest.TestCase):
    """Every case of the shared table: what the gate holds, and only that (the stream's cases are the service's)."""

    def test_every_case(self):
        for c in CASES:
            if c.get("known") is False:
                continue  # the engine reads hc get now: it has no stream to lose
            with self.subTest(c["why"]):
                h = send_gate.hold(c["record"])
                self.assertEqual(None if h is None else str(h.state), c["holds"])

    def test_a_hold_says_why_in_words(self):
        self.assertIn("still starting", send_gate.hold(STARTING).why)
        self.assertIn("permission", send_gate.hold(ASKING).why)
        self.assertIs(send_gate.hold(IDLE_AT_START).state, AgentState.STARTING)


class Switch(unittest.TestCase):
    """safe-delivery is an opt-in switch: off until it is in Everywhere's plugins_on, and off again in plugins_off."""

    def on(self, everywhere):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "settings.json")
        with open(path, "w") as f:
            json.dump({"everywhere": everywhere}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}):
            return send_gate.on(), send_gate.held(STARTING)

    def test_off_by_default_and_off_holds_nothing(self):
        self.assertEqual(self.on({}), (False, None))
        self.assertEqual(self.on({"plugins_on": ["safe-delivery"], "plugins_off": ["safe-delivery"]}), (False, None))

    def test_on_holds(self):
        on, h = self.on({"plugins_on": ["safe-delivery"]})
        self.assertTrue(on)
        self.assertIs(h.state, AgentState.STARTING)


class SendPaths(unittest.TestCase):
    """send_or_hold (an agent's or Shepherdr's message) and held_pass (what was held), on a fake hc."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.k, self.sent, self.gate = dict(STARTING), [], False

        def run(argv, **kw):
            if argv[:2] == ["hc", "send"]:
                self.sent.append(argv[3])
            return types.SimpleNamespace(returncode=0, stdout="{}", stderr="")
        overdue._saw.clear()
        for obj, name, value in ((news, "screen_raw", lambda address, there=None: IDLE),
                                 (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "NEWS", os.path.join(self.tmp, "news.json")),
                                 (news, "hc_json", lambda *a: self.k), (machines, "hc_json", lambda *a: self.k),
                                 (news, "run", run), (news, "guard", lambda *a: None),
                                 (news, "subprocess", types.SimpleNamespace(run=lambda argv, **kw: run(argv), PIPE=None)),
                                 (news, "asking", lambda *a, **k: False),
                                 (send_gate, "on", lambda: self.gate),
                                 (store, "store_files", lambda: []), (overdue, "_off", [False])):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def held_list(self):
        try:
            with open(news.HELD) as f:
                return [x["text"] for x in json.load(f).get("t3", [])]
        except OSError:
            return []

    # ---- off: today's behaviour, pinned before the gate

    def test_off_a_message_to_a_starting_agent_is_typed_as_before(self):
        self.assertEqual(news.send_or_hold("t3", "a task's note"), "sent")
        self.assertEqual(self.sent, ["a task's note"])

    def test_off_a_held_message_goes_to_a_starting_agent_as_before(self):
        news.hold("t3", "held note")
        news.held_pass({})
        self.assertEqual(self.sent, ["held note"])

    # ---- on: held, never typed, then once

    def test_on_a_message_to_a_starting_agent_is_held_then_goes_once_it_has_begun(self):
        self.gate = True
        self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.held_list(), ["a task's note"])
        # the held line's pass while it still starts: nothing typed, and the overdue row names why
        news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertEqual(overdue._saw["t3"]["why"], "starting")
        self.assertIn("hasn't begun", overdue.HELD_WHY["starting"])
        self.k = dict(RESTING)
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, ["a task's note"])
        self.assertEqual(self.held_list(), [])

    def test_on_idle_at_turn_0_with_its_first_message_not_taken_is_still_starting(self):
        self.gate, self.k = True, dict(IDLE_AT_START)
        self.assertEqual(news.send_or_hold("t3", "note"), "held")
        self.assertEqual(self.sent, [])

    def test_a_message_to_an_asking_agent_is_held_never_typed_into_its_prompt_switch_on_or_off(self):
        # the engine held a blocked agent's sends before the gate (news.typing's "asking", #12): on keeps that
        for gate in (False, True):
            with self.subTest(gate=gate):
                self.gate, self.k, self.sent[:] = gate, dict(ASKING), []
                self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
                news.held_pass({})
                self.assertEqual(self.sent, [])
                self.k = dict(RESTING)
                news.held_pass({})
                self.assertEqual(self.sent, ["a task's note"])

    def test_on_a_message_held_for_a_start_is_never_dropped_by_its_age(self):
        # review round 1's blocker: past NEWS_KEEP_MS while it still starts, the held pass dropped it unseen
        self.gate = True
        t0 = 1_000_000
        with mock.patch.object(news, "now", lambda: t0):
            self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
        with mock.patch.object(news, "now", lambda: t0 + news.NEWS_KEEP_MS + 60_000):
            news.held_pass({})
            self.assertEqual(self.held_list(), ["a task's note"])
            self.assertEqual(overdue._saw["t3"]["why"], "starting")
            self.k = dict(RESTING)
            news.held_pass({})
        self.assertEqual(self.sent, ["a task's note"])

    def test_on_the_persons_reply_to_a_starting_agent_is_held(self):
        # review round 1: shepherdr-task reply (person_send) reached a starting agent with the switch on
        self.gate = True
        self.assertEqual(news.person_send("t3", "and the next step"), "held")
        self.assertEqual(self.sent, [])
        self.k = dict(RESTING)
        news.held_pass({})
        self.assertEqual(self.sent, ["and the next step"])

    def test_on_a_resting_agent_takes_it_at_once(self):
        self.gate, self.k = True, dict(RESTING)
        self.assertEqual(news.send_or_hold("t3", "note"), "sent")
        self.assertEqual(self.sent, ["note"])

    # ---- layer 9d: what the switch needs before it goes on

    def reads(self, *records):
        """hc get answers these in turn, the last one from then on: the agent's word changing between two reads."""
        seq = [dict(r) for r in records]
        got = lambda *a: seq.pop(0) if len(seq) > 1 else seq[0]  # noqa: E731
        for obj in (news, machines):
            p = mock.patch.object(obj, "hc_json", got)
            p.start()
            self.addCleanup(p.stop)

    def test_off_the_last_dispatch_types_as_before_though_a_prompt_opened(self):
        self.reads(RESTING, ASKING)
        self.assertEqual(news.send_or_hold("t3", "note"), "sent")
        self.assertEqual(self.sent, ["note"])

    def test_on_the_last_dispatch_reads_the_agent_again_right_before_it_types(self):
        """9c's follow-up: the gate was asked before the last read, not on it. A prompt that opened between the two is
        never typed into: held, and it goes once that's answered."""
        self.gate = True
        self.reads(RESTING, ASKING)
        self.assertEqual(news.send_or_hold("t3", "note"), "held")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.held_list(), ["note"])
        # the held line's own last read too: the word changed after its first look
        self.reads(RESTING, STARTING)
        news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertEqual(self.held_list(), ["note"])
        self.reads(RESTING)
        news.held_pass({})
        self.assertEqual(self.sent, ["note"])
        self.assertEqual(self.held_list(), [])

    def test_on_a_startup_hold_past_its_limit_shows_stalled_with_since_when(self):
        """It stays held (never dropped), and the overdue list shows it late, since it was held, with why."""
        self.gate = True
        t0 = 1_000_000
        with mock.patch.object(news, "now", lambda: t0):
            self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
        later = t0 + overdue.LIMITS["held"] * 60_000 + 1
        with mock.patch.object(news, "now", lambda: later):
            news.held_pass({})
        rows = overdue.of_held({})
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["since"], rows[0]["cause"]), (t0, overdue.HELD_WHY["starting"]))
        self.assertTrue(overdue.late(rows[0], later))
        self.assertEqual(self.held_list(), ["a task's note"])

    def test_off_an_unreadable_record_drops_what_waits_as_before(self):
        news.hold("t3", "a task's note")
        self.k = None
        news.held_pass({})
        self.assertEqual(self.held_list(), [])

    def test_on_one_unreadable_record_never_drops_a_startup_hold(self):
        """Review round 1's blocker: one hc get that failed read as gone, and the held pass dropped the note."""
        self.gate = True
        t0 = 1_000_000
        with mock.patch.object(news, "now", lambda: t0):
            self.assertEqual(news.send_or_hold("t3", "a task's note"), "held")
        news.held_pass({})
        self.k = None
        news.held_pass({})
        self.assertEqual(self.held_list(), ["a task's note"])
        self.assertEqual(overdue.of_held({})[0]["since"], t0)
        self.k = dict(RESTING)
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, ["a task's note"])


if __name__ == "__main__":
    unittest.main()
