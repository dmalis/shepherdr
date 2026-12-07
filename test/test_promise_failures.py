"""8i (#834; #438, #595): each VISION promise's failure state, checked after layer 10's modules (Needs' may_settle, the
authority boundary, settle, the fan-out send, reconciliation). One test per promise these modules can break: what goes
wrong is said, never silent. The promises no module of this layer touches are named in the design note's 8i table
(docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10d"). Through each module's interface, on a real store
and settings file; the expected values are written by hand."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))
from shepherdr_task import authority, fan_send, outbox, reconcile, settlement  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

import test_settlement as st  # noqa: E402  (its fixture borrowed, never its tests rerun)

AGENTS = [{"address": "assistant:shop", "space": "shop", "terminal": "t1"},
          {"address": "worker:SHOP-7", "space": "shop", "task": "SHOP-7", "terminal": "t2"}]


def setting(value, seq):
    return {"kind": "setting", "from": "shepherdr", "scope": {"space": "shop"}, "concerns": ["assistant"],
            "payload": {"key": "review", "value": value, "seq": seq, "changed_by": "developer"}}


class Promises(st.Base):
    def send(self, value, seq, frm="shepherdr"):
        return fan_send.send(dict(setting(value, seq), **{"from": frm}), AGENTS, id=f"setting:shop:review:{seq}",
                             storage=self.store)

    def seen(self, mid, to):
        rec = outbox.state(mid, self.store)
        return outbox.seen_of(rec["marks"][to]["state"]), rec["marks"][to]["since"]

    def test_1_an_owed_send_shows_as_waiting_with_since_when(self):
        """Work never stalls unseen: a setting its Assistant hasn't taken shows Not yet confirmed, since when."""
        self.send("off", 3)
        seen, since = self.seen("setting:shop:review:3", "assistant:shop")
        self.assertEqual(seen, "not-yet-confirmed")
        self.assertIsInstance(since, int)

    def test_2_a_replaced_message_shows_withdrawn_never_vanishes(self):
        """No message is lost unseen: a superseded setting reads withdrawn, the newer one owed; nothing is dropped."""
        self.send("off", 3)
        self.send("on", 4)
        self.assertEqual(self.seen("setting:shop:review:3", "assistant:shop")[0], "withdrawn")
        self.assertEqual(self.seen("setting:shop:review:4", "assistant:shop")[0], "not-yet-confirmed")

    def test_3_a_setting_save_not_confirmed_is_flagged_and_holds_settles(self):
        """Saved work is never lost: a save whose copy didn't commit is NotConfirmed, and settles wait, said."""
        with open(self.path) as f:
            base = json.load(f)
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "assistant"
        self.store.commit_fault = True
        with self.assertRaises(authority.NotConfirmed):
            authority.save(nxt, base, path=self.path, storage=self.store)
        self.store.commit_fault = False
        # dmalis/shepherdr#1174: the settle waits a moment while its copy is caught up, then reads the saved value
        # (it failed, "Not settled yet", and the Assistant ran it again by hand); one that stays behind still says so
        with mock.patch.object(settlement, "CATCH_UP_S", 0), \
                mock.patch.object(authority, "catch_up", lambda *a, **k: None):
            with self.assertRaises(Fail) as e:
                self.answer(st.task())
        self.assertEqual(str(e.exception), authority.BEING_APPLIED)
        with mock.patch.object(settlement, "CATCH_UP_S", 0):
            self.assertEqual(self.answer(st.task())["state"], "closed")

    def test_5_staff_never_fans_out_and_never_settles(self):
        """The developer talks only to the Assistant: a worker's fan-out and its settle are refused, said."""
        self.assertEqual(self.send("off", 3, frm="worker:SHOP-7")["refused"], "wrong-sender")
        with self.assertRaises(Fail) as e:
            self.answer(st.task(), labels=st.WORKER)
        self.assertIn("never a task's own agents", str(e.exception))

    def test_6_a_moved_tasks_answer_still_reaches_its_asker(self):
        """Nothing that needs the developer gets lost: carried to the new space, the answer reaches its worker."""
        self.settings({"decides": "assistant"})
        t = st.task()
        settlement.record_wait("SHOP-7", t, "w1", "shop", self.store)
        t["space"] = "cart"
        reconcile.task("SHOP-7", t, storage=self.store)
        c = self.answer(t, labels={"shepherdr.role": "coordinator", "shepherdr.space": "cart"})
        self.assertEqual(c["messages"][-1]["marks"]["worker:SHOP-7"]["seen"], "not-yet-confirmed")

    def test_8_an_older_setting_never_overrides_a_newer_one(self):
        """The developer's switches are law: a replayed older value is refused (stale), the newer one stands."""
        self.send("on", 4)
        self.assertEqual(self.send("off", 3)["refused"], "stale")
        self.assertIsNone(outbox.state("setting:shop:review:3", self.store))


if __name__ == "__main__":
    unittest.main()
