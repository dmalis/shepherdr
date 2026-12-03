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


import test_task_needs as needs_tests  # noqa: E402  (its fixture borrowed, never its tests rerun)

ON = {"everywhere": {"plugins_on": ["settlement"]}}


class SettingNews(unittest.TestCase):
    """The Assistants' setting news (assistant_settings.settings_pass) through the fan-out send, behind `settlement`:
    each changed line is one record to the space's Assistant under the settings file's revision, typed once. hc and
    the typing are the fixture's fakes; the store is in memory."""
    A = needs_tests.AssistantSettings
    setUp_settings, write, assistant = A.setUp, A.write, A.assistant

    def setUp(self):
        from unittest import mock
        self.setUp_settings()
        self.store = MemoryConversations()
        p = mock.patch.object(outbox, "DbFile", lambda folder=None: self.store)
        p.start()
        self.addCleanup(p.stop)

    def save(self, rounds, revision, on=True):
        self.write({**(ON if on else {}), "revision": revision, "everywhere": {
            **(ON["everywhere"] if on else {}), "tasks": {"review_rounds": rounds}}})

    def told(self):
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5)
        self.aset.settings_pass({}, {})

    def test_a_change_is_one_record_to_its_spaces_assistant_typed_once(self):
        self.told()
        self.assertEqual(len(self.sent), 1)
        self.assertIn('name="review"', self.sent[0][1])
        rec = outbox.state("setting:sp1:review:5", self.store)
        self.assertEqual(rec["envelope"]["to"], ["assistant:sp1"])
        self.assertEqual((rec["envelope"]["payload"]["seq"], rec["marks"]["assistant:sp1"]["state"]), (5, "typed"))

    def test_typed_once_even_when_its_label_was_lost(self):
        self.told()
        before = self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"])
        before["review"] = "000000"   # the pass died after typing, before its label was saved
        self.terminals["t5"]["labels"]["shepherdr.settings"] = ",".join(f"{k}:{v}" for k, v in before.items())
        self.save(3, 5)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1, "its record says it was typed: never again")

    def test_busy_stays_owed_and_goes_next_time_from_the_same_record(self):
        from unittest import mock
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5)
        with mock.patch.object(self.news, "news_send", lambda addr, text, **k: False):
            self.aset.settings_pass({}, {})
        self.assertEqual(outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]["state"], "pending")
        self.save(3, 5)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]["state"], "typed")

    def test_a_notice_that_could_not_be_typed_stays_owed_never_in_the_held_queue(self):
        """The review's third blocker: a shell in front and the Assistant's restart failed. Its recorded lines are
        never handed to the held queue (which can drop them while the record says typed): the record stays owed, and
        the next pass types it."""
        from unittest import mock
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5)
        got = []
        with mock.patch.object(self.news, "news_send", lambda addr, text, **k: got.append(k.get("unheld")) or "held"):
            self.aset.settings_pass({}, {})
        self.assertTrue(got and any('name="review"' in x for x in got[0]), "its lines are not the held queue's")
        self.assertEqual(outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]["state"], "pending")
        self.save(3, 5)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]["state"], "typed")

    def test_a_newer_change_before_the_try_withdraws_the_older(self):
        from unittest import mock
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5)
        with mock.patch.object(self.news, "news_send", lambda addr, text, **k: False):
            self.aset.settings_pass({}, {})
        self.save(4, 6)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertIn("at most 4 rounds", self.sent[0][1])
        self.assertEqual(outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]["state"], "withdrawn")

    def pass_with(self, send):
        """One settings pass whose typing is `send(addr, text, claim)`, as news_send's own (claim: right before the
        paste)."""
        from unittest import mock
        with mock.patch.object(self.news, "news_send", lambda addr, text, **k: send(addr, text, k.get("claim"))):
            self.aset.settings_pass({}, {})

    def changed(self):
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5)

    def mark_of(self):
        return outbox.state("setting:sp1:review:5", self.store)["marks"]["assistant:sp1"]

    def test_a_pass_that_dies_between_the_paste_and_its_mark_never_types_it_again(self):
        """Part 1's review: the pass pasted the notice and died before its typed mark. The try was claimed on its mark
        right before the paste (unknown: a try made, its result lost), so the next pass never types it again on its own;
        the sender sees Not yet confirmed (communication.md G3: Send again is someone's deliberate act)."""
        self.changed()

        class Died(BaseException):
            pass

        def dies(addr, text, claim):
            self.assertTrue(claim(), "the try is claimed before the paste")
            self.sent.append((addr, text))
            raise Died()
        with self.assertRaises(Died):
            self.pass_with(dies)
        self.assertEqual(self.mark_of()["state"], "unknown")
        self.save(3, 5)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1, "typed once: its claimed try is never typed again on its own")
        self.assertEqual(self.mark_of()["state"], "unknown")
        self.assertEqual(outbox.seen_of(self.mark_of()["state"]), "not-yet-confirmed")

    def test_a_paste_that_failed_after_its_claim_stays_owed_and_goes_next_time(self):
        self.changed()
        self.pass_with(lambda addr, text, claim: claim() and False)   # hc send failed after the claim
        self.assertEqual(self.mark_of()["state"], "failed")
        self.save(3, 5)
        self.pass_with(lambda addr, text, claim: claim() and (self.sent.append((addr, text)) or True))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.mark_of()["state"], "typed")

    def test_an_assistant_started_again_with_it_is_its_claimed_try(self):
        """The review's second blocker: its Assistant had exited and was started again with the notice; that handoff
        was claimed first, so it reads typed, and a pass that died after it would leave it unknown, never handed twice."""
        self.changed()
        self.pass_with(lambda addr, text, claim: claim() and "restarted")
        self.assertEqual(self.mark_of()["state"], "typed")
        self.assertIn("trying", self.mark_of()["evidence"])

    def test_a_claim_that_could_not_be_saved_types_nothing_and_stays_owed(self):
        from unittest import mock
        self.changed()
        report = {}

        def send(addr, text, claim):
            if claim():
                self.sent.append((addr, text))
                return True
            return False
        with mock.patch.object(outbox, "mark", mock.Mock(side_effect=outbox.NotSaved("disk full"))), \
                mock.patch.object(self.news, "news_send", lambda addr, text, **k: send(addr, text, k.get("claim"))):
            self.aset.settings_pass(report, {})
        self.assertEqual(self.sent, [], "no paste without its claim kept")
        self.assertIn("disk full", report.get("settings_error", ""))
        self.assertEqual(self.mark_of()["state"], "pending")
        self.save(3, 5)
        self.pass_with(send)
        self.assertEqual((len(self.sent), self.mark_of()["state"]), (1, "typed"))

    def test_switched_off_records_nothing(self):
        self.save(2, 4, on=False)
        self.assistant()
        self.aset.session_note("t5")
        self.save(3, 5, on=False)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(outbox.state("setting:sp1:review:5", self.store))

    def test_a_file_with_no_revision_yet_goes_as_before(self):
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        self.write({**ON, "everywhere": {**ON["everywhere"], "tasks": {"review_rounds": 3}}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(fan_send.open_of("setting", self.store), [])


if __name__ == "__main__":
    unittest.main()
