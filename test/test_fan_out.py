"""One event to its scope, once: Delivery's fan_out(event, agents, open) (shepherdr_task/fan_out.py), through its
interface. Every case in protocol/cases/fan-out.json gives the answer it names, with the file's agents.

The expected answers are the cases' own, written by hand; nothing here derives them from the code. Layer 10 (#834),
part 10a: the rule only; the sends call it in part 10d (docs/specs/layers/10-authority-fan-out-and-wakeups.md)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import fan_out, protocol  # noqa: E402

CASES = os.path.join(ROOT, "protocol", "cases", "fan-out.json")


def book():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)


class Cases(unittest.TestCase):
    def test_every_case_gives_its_answer(self):
        b = book()
        for i, case in enumerate(b["cases"]):
            self.assertEqual(fan_out.fan_out(case["event"], b["agents"], case.get("open", ())), case["expect"],
                             f"case {i + 1}: {case['note']}")

    def test_every_refusal_is_played(self):
        self.assertEqual(sorted({c["expect"]["refused"] for c in book()["cases"] if c["expect"]["refused"]}),
                         ["stale", "wrong-scope", "wrong-sender"])

    def test_each_hold_the_cases_send_is_one_the_contract_takes(self):
        """A project hold is one hold message per task in scope, all of one group: each is a hold the contract accepts,
        its wider scope and group in its payload (direct.schema.json)."""
        b = book()
        c = protocol.Conversations(protocol.Contract.load())
        first = b["cases"][0]
        to = fan_out.fan_out(first["event"], b["agents"])["to"]
        self.assertEqual(to, ["worker:SHOP-1", "worker:SHOP-2"])
        for one in to:
            task = one.split(":", 1)[1]
            got = c.take({"v": 1, "id": f"task:{task}", "act": "request", "kind": "task", "from": "assistant:shop", "to": [one],
                          "made": "2026-12-03T10:00:00Z",
                          "payload": {"title": "Prices", "brief": {"id": f"brief:{task}", "rev": "11aa11aa", "title": "Prices: brief"}}},
                         "assistant:shop")
            self.assertEqual(got.as_dict()["expect"], "accepted", got.as_dict())
            got = c.take({"v": 1, "id": f"hold:{task}:g1", "act": "direct", "kind": "hold", "from": "developer", "to": [one],
                          "re": f"task:{task}", "made": "2026-12-03T10:01:00Z", "payload": first["event"]["payload"]}, "developer")
            self.assertEqual(got.as_dict()["expect"], "accepted", got.as_dict())
            got = c.take({"v": 1, "id": f"heads-up:{task}:before", "act": "request", "kind": "heads-up", "from": "shepherdr", "to": [one],
                          "re": f"task:{task}", "made": "2026-12-03T10:01:30Z", "payload": {"fact": "base-moved", "base": "bbb2222", "files": []}},
                         "shepherdr")
            self.assertEqual(got.as_dict()["reaches"], {one: "held"}, "the pause holds it")
        # the release, from the holds just taken: each task's own hold ends, once, and nothing holds them after
        open_holds = [{"id": f"hold:{one.split(':', 1)[1]}:g1", "kind": "hold", "scope": {"task": one.split(":", 1)[1]},
                       "payload": first["event"]["payload"], "to": [one]} for one in to]
        release = fan_out.fan_out({"kind": "resume", "from": "developer", "scope": {"space": "sp1"},
                                   "payload": {"hold": first["event"]["payload"]["group"]}}, b["agents"], open_holds)
        self.assertEqual(release["to"], ["worker:SHOP-1", "worker:SHOP-2"])
        for one, hold in release["ends"].items():
            task = one.split(":", 1)[1]
            got = c.take({"v": 1, "id": f"resume:{task}:g1", "act": "direct", "kind": "resume", "from": "developer", "to": [one],
                          "re": f"task:{task}", "made": "2026-12-03T10:03:00Z", "payload": {"reason": "Go on", "hold": hold}}, "developer")
            self.assertEqual(got.as_dict()["expect"], "accepted", got.as_dict())
            got = c.take({"v": 1, "id": f"heads-up:{task}:after", "act": "request", "kind": "heads-up", "from": "shepherdr", "to": [one],
                          "re": f"task:{task}", "made": "2026-12-03T10:04:00Z", "payload": {"fact": "base-moved", "base": "ccc3333", "files": []}},
                         "shepherdr")
            self.assertEqual(got.as_dict()["reaches"], {one: "wake"}, "released: nothing holds it any more")
        bad = dict(first["event"]["payload"], scope="space")  # only project or everything: its one task needs none
        got = c.take({"v": 1, "id": "hold:SHOP-1:g2", "act": "direct", "kind": "hold", "from": "developer", "to": ["worker:SHOP-1"],
                      "re": "task:SHOP-1", "made": "2026-12-03T10:02:00Z", "payload": bad}, "developer")
        self.assertEqual(got.as_dict()["expect"], "invalid")


if __name__ == "__main__":
    unittest.main()
