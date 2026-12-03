"""Delivery's live fan-out (layer 10, part 10d; docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10d"):
fan_send.send(event, agents, id=…) asks fan_out who one event reaches, records it once in the conversation store with a
pending mark per recipient, supersedes the record of the same cause it replaces (its untaken marks withdrawn), and says
who it still owes. Played on the in-memory store (test/memory_ports.py) and on the real file; the expected values are
written by hand here, never read from the code."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import fan_send, outbox  # noqa: E402
from memory_ports import MemoryConversations  # noqa: E402

# sp1 and sp2 share one folder: still two spaces (8g)
AGENTS = [{"address": "assistant:sp1", "space": "sp1", "terminal": "t-a1"},
          {"address": "worker:SHOP-1", "space": "sp1", "task": "SHOP-1", "terminal": "t-w1"},
          {"address": "assistant:sp2", "space": "sp2", "terminal": "t-a2"}]


def setting(value, seq, key="review", space="sp1"):
    return {"kind": "setting", "from": "shepherdr", "scope": {"space": space}, "concerns": ["assistant"],
            "payload": {"key": key, "value": value, "seq": seq, "changed_by": "developer"}}


class Send(unittest.TestCase):
    def setUp(self):
        self.store = MemoryConversations()

    def send(self, event, agents=AGENTS):
        p = event["payload"]
        return fan_send.send(event, agents, id=f"setting:{event['scope']['space']}:{p['key']}:{p['seq']}",
                             storage=self.store)

    def test_one_record_to_who_it_concerns_in_its_own_space_only(self):
        got = self.send(setting("off", 3))
        self.assertEqual(got["owes"], ["assistant:sp1"], "not the worker (concerns), not sp2 sharing the folder")
        rec = outbox.state("setting:sp1:review:3", self.store)
        self.assertEqual(rec["envelope"]["to"], ["assistant:sp1"])
        self.assertEqual(rec["envelope"]["payload"]["scope"], "project:sp1")
        self.assertEqual(rec["marks"]["assistant:sp1"]["state"], "pending")

    def test_the_same_again_is_the_same_record_and_still_owed_until_typed(self):
        self.send(setting("off", 3))
        again = self.send(setting("off", 3))
        self.assertEqual((again["same"], again["owes"]), ("setting:sp1:review:3", ["assistant:sp1"]),
                         "a pass that died before typing types it next time, from the same record")
        fan_send.typed(again["record"]["id"], "assistant:sp1", storage=self.store)
        third = self.send(setting("off", 3))
        self.assertEqual((third["same"], third["owes"]), ("setting:sp1:review:3", []), "typed once: never again")

    def test_a_newer_value_supersedes_and_withdraws_what_was_never_typed(self):
        self.send(setting("off", 3))
        got = self.send(setting("on", 4))
        self.assertEqual((got["supersedes"], got["owes"]), ("setting:sp1:review:3", ["assistant:sp1"]))
        old = outbox.state("setting:sp1:review:3", self.store)
        self.assertEqual(old["marks"]["assistant:sp1"]["state"], "withdrawn", "the older is never typed after the newer")
        self.assertEqual(outbox.state("setting:sp1:review:4", self.store)["envelope"]["supersedes"], "setting:sp1:review:3")

    def test_an_older_replay_never_supersedes_and_records_nothing(self):
        self.send(setting("on", 4))
        got = self.send(setting("off", 3))
        self.assertEqual((got["refused"], got["owes"], got["record"]), ("stale", [], None))
        self.assertIsNone(outbox.state("setting:sp1:review:3", self.store))
        self.assertEqual(outbox.state("setting:sp1:review:4", self.store)["marks"]["assistant:sp1"]["state"], "pending")

    def test_a_superseded_record_is_no_longer_open(self):
        self.send(setting("off", 3))
        self.send(setting("on", 4))
        self.assertEqual([o["id"] for o in fan_send.open_of("setting", self.store)], ["setting:sp1:review:4"])

    def test_nobody_in_scope_records_nothing(self):
        got = self.send(setting("off", 3, space="sp9"))
        self.assertEqual((got["owes"], got["record"]), ([], None))

    def test_staff_never_fans_out(self):
        ev = dict(setting("off", 3), **{"from": "worker:SHOP-1"})
        self.assertEqual(self.send(ev)["refused"], "wrong-sender")

    def test_the_terminal_each_owed_recipient_is_typed_into(self):
        got = self.send(setting("off", 3))
        self.assertEqual(fan_send.terminals(got, AGENTS), {"assistant:sp1": "t-a1"})


class RealFile(Send):
    """The same, on the SQLite file in a scratch store."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        self.store = outbox.DbFile(d)


class Agents(unittest.TestCase):
    def test_agents_from_terminals_labels(self):
        """Each live terminal as fan_out's agent: its address from its labels (caller.role_of), its space by id."""
        got = fan_send.agents_of([
            {"address": "t-a1", "state": "live", "labels": {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1"}},
            {"address": "t-w1", "state": "live", "labels": {"shepherdr.task": "SHOP-1", "shepherdr.space": "sp1"}},
            {"address": "t-r1", "state": "live", "labels": {"shepherdr.task": "SHOP-1", "shepherdr.role": "reviewer", "shepherdr.space": "sp1"}},
            {"address": "t-x", "state": "live", "labels": {}},
            {"address": "t-gone", "state": "exited", "labels": {"shepherdr.task": "SHOP-2", "shepherdr.space": "sp1"}}])
        self.assertEqual(got, [{"address": "assistant:sp1", "space": "sp1", "terminal": "t-a1"},
                               {"address": "worker:SHOP-1", "space": "sp1", "task": "SHOP-1", "terminal": "t-w1"},
                               {"address": "reviewer:SHOP-1", "space": "sp1", "task": "SHOP-1", "terminal": "t-r1"}])


if __name__ == "__main__":
    unittest.main()
