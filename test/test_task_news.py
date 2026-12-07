"""Messages reach the right Assistant (dmalis/shepherdr#1172), through news.py's one delivery path (send_or_hold and
held_pass): what was held for an Assistant whose terminal ended goes to its space's Assistant now, never "unread" for
days; an agent still starting holds a message instead of refusing it; the same request twice is one delivery.

Fake terminal records, a fake screen and a fake hc send that records what went. No real core."""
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

from shepherdr_task import held_marks, machines, news, old_addresses, overdue, send_gate, store  # noqa: E402

RULE = "─" * 40 + "\n"
IDLE = "● Done.\n\n" + RULE + "❯ \n" + RULE


def assistant(address, space="sp1", **more):
    return {"address": address, "state": "live", "turn": 4, "status": {"state": "idle", "app": "claude"},
            "foreground": {"name": "claude", "argv": ["claude"]},
            "labels": {"shepherdr.role": "coordinator", "shepherdr.agent": "claude", "shepherdr.coordinator.space": space},
            **more}


def request(text, rid="0123456789abcdef"):
    return f'<shepherdr-assistant from="t3" machine="box" space="shop" can-reply="yes" id="{rid}">{text}</shepherdr-assistant>'


class Delivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # terminals by address (None: hc can't read it), the ones herdr-core forgot, and each space's Assistant now
        self.ks, self.forgot, self.now_in = {}, set(), {}
        self.sent, self.refuse = [], {}

        def run(argv, **kw):
            if argv[:2] == ["hc", "send"]:
                why = self.refuse.get(argv[2])
                if why:
                    return types.SimpleNamespace(returncode=1, stdout="", stderr=why)
                self.sent.append((argv[2], argv[3]))
            return types.SimpleNamespace(returncode=0, stdout="{}", stderr="")
        overdue._saw.clear()
        for obj, name, value in ((news, "screen_raw", lambda address, there=None: IDLE),
                                 (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "NEWS", os.path.join(self.tmp, "news.json")),
                                 (held_marks, "SENT", os.path.join(self.tmp, "sent.json")),
                                 (held_marks, "GOING", os.path.join(self.tmp, "going.json")),
                                 (old_addresses, "FILE", os.path.join(self.tmp, "old.json")),
                                 (news, "hc_json", lambda *a: self.ks.get(a[1]) if a[:1] == ("get",) else None),
                                 (machines, "hc_json", lambda *a: self.ks.get(a[1]) if a[:1] == ("get",) else None),
                                 (news, "hc_forgot", lambda a: a in self.forgot),
                                 (news, "coordinator_in", lambda space: self.now_in.get(space)),
                                 (news, "run", run), (news, "guard", lambda *a: None),
                                 (news, "subprocess", types.SimpleNamespace(run=lambda argv, **kw: run(argv), PIPE=None)),
                                 (news, "asking", lambda *a, **k: False),
                                 (send_gate, "on", lambda: True),
                                 (store, "store_files", lambda: []), (overdue, "_off", [False])):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def held(self):
        try:
            with open(news.HELD) as f:
                return {a: [x["text"] for x in items] for a, items in json.load(f).items()}
        except OSError:
            return {}

    def held_items(self, address):
        with open(news.HELD) as f:
            return json.load(f).get(address) or []

    # ---- item 1: a held message for an Assistant that ended

    def test_held_for_a_replaced_assistant_goes_to_the_spaces_assistant_now(self):
        """The reported case: held for t14 while it worked, then the space's Assistant was replaced (t14 removed, t20
        started): herdr-core answers not_found for t14. Before, the message stayed held as "unread" for days."""
        self.ks["t14"] = assistant("t14", status={"state": "working", "app": "claude"})
        self.assertEqual(news.send_or_hold("t14", "The person said yes", how="news"), "held")
        news.held_pass({})          # still working: held, known by its space
        self.assertEqual(self.sent, [])
        self.ks.pop("t14")
        self.forgot.add("t14")
        self.ks["t20"] = assistant("t20")
        self.now_in["sp1"] = "t20"
        report = {}
        news.held_pass(report)
        self.assertEqual(report["moved"], [{"from": "t14", "to": "t20", "messages": 1}])
        news.held_pass({})
        self.assertEqual(self.sent, [("t20", "The person said yes")])
        self.assertEqual(self.held(), {})
        self.assertEqual(overdue.of_held({}), [])

    def test_replaced_before_any_held_pass_and_held_for_days(self):
        """The review's case: held for t14 while it worked, t14 replaced by t20 before the next held pass, and a
        message held two days before: both reach t20 (each held with its space; moved before any age drops it)."""
        self.ks["t14"] = assistant("t14", status={"state": "working", "app": "claude"})
        t = news.now()
        with mock.patch.object(news, "now", lambda: t - 2 * 86400000):
            news.send_or_hold("t14", "Two days old", how="news")
        news.send_or_hold("t14", "Just now", how="news")
        self.ks.pop("t14")
        self.forgot.add("t14")
        self.ks["t20"] = assistant("t20")
        self.now_in["sp1"] = "t20"
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, [("t20", "Two days old\n\nJust now")])
        self.assertEqual(self.held(), {})

    def test_waiting_for_the_next_assistant_is_kept_for_days_not_forever(self):
        self.ks["t14"] = assistant("t14", status={"state": "working", "app": "claude"})
        news.send_or_hold("t14", "A note", how="news")
        self.ks.pop("t14")
        self.forgot.add("t14")
        t = news.now()
        with mock.patch.object(news, "now", lambda: t + news.NEWS_KEEP_MS + 1):
            news.held_pass({})
        self.assertEqual(self.held(), {"t14": ["A note"]})   # past the 6 hours a held message keeps: still waiting
        with mock.patch.object(news, "now", lambda: t + news.ENDED_KEEP_MS + 1):
            news.held_pass({})
        self.assertEqual(self.held(), {})

    def test_an_assistant_address_known_only_from_the_reach_map_still_finds_its_space(self):
        """Held before held_pass ever read the terminal (it was gone already): its space comes from the addresses the
        reach map saw (old_addresses)."""
        old_addresses.note_graph({"core": {"id": "c1", "name": "box"},
                                  "assistants": [{"address": "t14", "space": "sp1"}]})
        news.hold("t14", "A message for the old one", how="news")
        self.forgot.add("t14")
        self.ks["t20"] = assistant("t20")
        self.now_in["sp1"] = "t20"
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, [("t20", "A message for the old one")])

    def test_with_no_assistant_running_it_waits_and_never_promises_the_gone_terminal(self):
        self.ks["t14"] = assistant("t14", status={"state": "working", "app": "claude"})
        news.send_or_hold("t14", "A note", how="news")
        news.hold("t14", "The person answered your question", how="news", mark="person-ask:abc:1:0")
        news.held_pass({})
        self.ks["t14"] = dict(self.ks["t14"], state="finished")   # ended, still known to herdr-core
        news.held_pass({})
        # the answer goes back to its card (person_ask.deliver holds it again for the space's next Assistant)
        self.assertEqual(self.held(), {"t14": ["A note"]})
        self.assertEqual(held_marks.state(["person-ask:abc:1:0"]), {"person-ask:abc:1:0": "lost"})
        [row] = overdue.of_held({})
        self.assertEqual(row["cause"], overdue.HELD_WHY["ended"])
        self.assertNotIn("unread", json.dumps(self.held_items("t14")))
        # one starts there: it gets the note
        self.ks["t21"] = assistant("t21")
        self.now_in["sp1"] = "t21"
        news.held_pass({})
        news.held_pass({})
        self.assertEqual(self.sent, [("t21", "A note")])

    def test_a_task_agents_ended_terminal_is_untouched(self):
        """Only an Assistant's held messages move: a task's agent's are kept for its task's next agent as before."""
        self.ks["t30"] = {**assistant("t30"), "labels": {"shepherdr.task": "shop#4", "shepherdr.role": "worker"},
                          "status": {"state": "working", "app": "claude"}}
        news.send_or_hold("t30", "Your answer", how="news")
        news.held_pass({})
        self.ks.pop("t30")
        self.forgot.add("t30")
        self.now_in["sp1"] = "t20"
        news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertEqual(self.held(), {})   # not an Assistant's, not a task's kept one: dropped as gone, as before

    def test_an_unreadable_record_is_not_forgotten(self):
        """hc that couldn't be read says nothing of the terminal: what waits stays, still "unread"."""
        self.ks["t14"] = assistant("t14", status={"state": "working", "app": "claude"})
        news.send_or_hold("t14", "A note", how="news")
        self.ks["t14"] = None
        self.now_in["sp1"] = "t20"
        news.held_pass({})
        self.assertEqual(self.held(), {"t14": ["A note"]})
        self.assertEqual(self.held_items("t14")[0]["held_why"], "unread")

    # ---- item 8: an agent still starting

    def test_a_message_to_an_agent_still_starting_is_held_never_refused(self):
        """hc refuses a send while the agent's program starts ("still starting: its output has not settled"): the sender
        looped on retries. It is held, and goes once the start settles."""
        self.ks["t40"] = assistant("t40")
        self.refuse["t40"] = "t40 is still starting: its output has not settled"
        self.assertEqual(news.send_or_hold("t40", "Your brief's answer", how="news"), "held")
        self.assertEqual(news.send_or_hold("t40", "An agent's note", how="send"), "held")
        self.assertEqual(news.person_send("t40", "The person's words"), "held")
        self.assertEqual(self.sent, [])
        self.refuse.clear()
        news.held_pass({})
        # one message per kind, as held_pass sends what waited
        self.assertEqual(sorted(t for _, t in self.sent), ["An agent's note\n\nThe person's words", "Your brief's answer"])
        # another refusal is still a failure
        self.refuse["t40"] = "no such terminal"
        self.assertIsNone(news.send_or_hold("t40", "x", how="news"))

    # ---- item 4: one delivery per message

    def test_the_same_request_twice_is_delivered_once(self):
        self.ks["t20"] = assistant("t20")
        msg = request("The sandbox is fixed on this machine.")
        self.assertEqual(news.send_or_hold("t20", msg, how="news"), "sent")
        self.assertEqual(news.send_or_hold("t20", msg, how="news"), "sent")
        self.assertEqual(len(self.sent), 1)
        # held the second time, while it works: not held again either
        self.ks["t20"] = assistant("t20", status={"state": "working", "app": "claude"})
        self.assertEqual(news.send_or_hold("t20", msg, how="news"), "sent")
        self.assertEqual(self.held(), {})
        # another request (other words) is another message
        self.ks["t20"] = assistant("t20")
        self.assertEqual(news.send_or_hold("t20", request("Another thing.", "fedcba9876543210"), how="news"), "sent")
        self.assertEqual(len(self.sent), 2)
        # after an hour the same words are a new message
        t = news.now()
        with mock.patch.object(news, "now", lambda: t + news.ONCE_MS + 1):
            self.assertEqual(news.send_or_hold("t20", msg, how="news"), "sent")
        self.assertEqual(len(self.sent), 3)

    def test_a_held_request_that_went_is_not_typed_again(self):
        self.ks["t20"] = assistant("t20", status={"state": "working", "app": "claude"})
        msg = request("Quota is back for this space.")
        self.assertEqual(news.send_or_hold("t20", msg, how="news"), "held")
        self.ks["t20"] = assistant("t20")
        news.held_pass({})
        self.assertEqual(news.send_or_hold("t20", msg, how="news"), "sent")
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()
