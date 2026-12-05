"""dmalis/shepherdr "Needs you 6b: hand-up": Shepherdr hands a task's wait up to the person (shepherdr_task/hand_up.py,
`shepherdr-task alert --task`). Plain dicts and a faked task list; hc is never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import fcntl
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import task_kit  # noqa: E402

sys.path.insert(0, task_kit.BIN)

from shepherdr_task import hand_up, store  # noqa: E402

from cmdspace import commands  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from shepherdr_task.store import Busy  # noqa: E402


def task(n, wait_id=None, **wait):
    t = {"id": n, "title": f"Task {n}", "state": "running"}
    if wait_id:
        t["wait"] = {"id": wait_id, "gen": 1, "kind": "reply", "why": "Which plan?", "mark": "m", "first": 1000, "deadline": 301000, **wait}
    return t


class Mark(unittest.TestCase):
    def test_hands_up_the_open_wait_with_its_ask_and_choices(self):
        t = task(1, "w1")
        got = hand_up.mark([t], "a1", "Choose a migration plan", "Two plans, both tested", ["In place", "Copy then swap", "In place"], at=5000)
        self.assertEqual(got, (["w1"], ["w1"]))
        self.assertEqual(t["wait"]["up"], {"at": 5000, "what": "Choose a migration plan", "why": "Two plans, both tested",
                                           "choices": ["In place", "Copy then swap"], "lead": "w1", "alert": "a1"})

    def test_choices_are_short_and_at_most_four(self):
        self.assertEqual(hand_up.choices_of(["a", " ", "b", "c", "d", "d"]), ["a", "b", "c", "d"])
        self.assertEqual(hand_up.choices_of(["x" * hand_up.CHOICE_MAX]), ["x" * hand_up.CHOICE_MAX])
        # dmalis/shepherdr#598: a longer one, or a fifth, is refused (a picked chip is the answer its agent gets), never
        # cut or dropped
        with self.assertRaisesRegex(Fail, "at most 40 characters.*has 200.*Nothing was asked"):
            hand_up.choices_of(["x" * 200])
        with self.assertRaisesRegex(Fail, "at most 4 choices, and this one has 5.*Nothing was asked"):
            hand_up.choices_of(["a", "b", "c", "d", "e"])

    def test_a_late_hand_up_writes_nothing(self):
        over = task(1, "w1", outcome={"how": "moved-on", "at": 2})
        self.assertEqual(hand_up.mark([over], "a1", "Choose"), ([], []))
        self.assertNotIn("up", over["wait"])
        # a new question replaced the one it answers
        t = task(2, "w2")
        self.assertEqual(hand_up.mark([t], "a1", "Choose", wait="w-old"), ([], []))
        self.assertNotIn("up", t["wait"])
        self.assertEqual(hand_up.mark([task(3)], "a1", "Choose"), ([], []), "no wait at all")

    def test_one_question_over_several_tasks_shares_one_lead(self):
        a, b = task(1, "wa"), task(2, "wb")
        self.assertEqual(hand_up.mark([b, a], "a1", "Pick one database for both", wait=["wa", "wb"]), (["wb", "wa"], ["wb", "wa"]))
        self.assertEqual({a["wait"]["up"]["lead"], b["wait"]["up"]["lead"]}, {"wa"}, "the same lead whatever the order")

    def test_a_second_hand_up_of_the_same_wait_keeps_its_lead_and_time(self):
        t = task(1, "w1")
        hand_up.mark([t], "a1", "Choose", at=5000)
        self.assertEqual(hand_up.mark([t], "a2", "Choose now", at=9000, lead="other"), (["w1"], []), "nothing new")
        up = t["wait"]["up"]
        self.assertEqual((up["lead"], up["at"], up["what"], up["alert"]), ("w1", 5000, "Choose now", "a1"))

    def test_settle_takes_it_back_once(self):
        t = task(1, "w1")
        hand_up.mark([t], "a1", "Choose", at=5000)
        self.assertEqual(hand_up.settle([t], at=7000), ["w1"])
        self.assertEqual(t["wait"]["up"]["settled"], 7000)
        self.assertEqual(hand_up.settle([t], at=8000), [], "already taken back")
        # a retry after the answer is late: the answered wait never opens again
        self.assertEqual(hand_up.mark([t], "a3", "Choose again", wait="w1", at=9000), ([], []))
        self.assertEqual((t["wait"]["up"]["at"], t["wait"]["up"]["settled"]), (5000, 7000))

    def test_settle_names_its_question(self):
        # an old card's answer, after a new question replaced the one it answered, leaves the new one handed up
        t = task(1, "w2")
        hand_up.mark([t], "a1", "The new question", at=5000)
        self.assertEqual(hand_up.settle([t], wait="w1"), [])
        self.assertNotIn("settled", t["wait"]["up"])
        # a held task is named by its question's lead
        b = task(2, "wb")
        hand_up.mark([t, b], "a2", "One for both", at=6000)
        self.assertEqual(hand_up.settle([b], wait=t["wait"]["up"]["lead"]), ["wb"])


class FakeStore:
    def __init__(self, tasks):
        self.tasks, self.dirty = {str(t["id"]): t for t in tasks}, False
        self.data, self.loc = {"tasks": list(tasks)}, {"folder": "/f"}

    def find(self, ref):
        if ref.split("-")[-1] not in self.tasks:
            raise Fail(f"No task {ref}.")
        return self.tasks[ref.split("-")[-1]]

    def ref(self, t):
        return f"SD-{t['id']}"

    def save(self):
        pass


class AlertCommand(unittest.TestCase):
    def setUp(self):
        self.tasks = {"1": task(1, "w1"), "2": task(2, "w2")}
        self.stores, self.labels = [], []

        @contextlib.contextmanager
        def open_store(args, write=True, wait=None):
            s = FakeStore(list(self.tasks.values()))   # one folder, one list, as a real one is
            self.stores.append(s)
            yield s

        def lead_home(q):
            """the one fake list's task that keeps q taken back, or whose own wait is q"""
            return next(((f"SD-{t['id']}", "/f") for t in self.tasks.values()
                         if q in (t.get("taken_back") or ()) or (t.get("wait") or {}).get("id") == q), None)

        self.said = []
        for name, value in (("open_store", open_store), ("lead_home", lead_home), ("caller_labels", lambda: {"shepherdr.role": "coordinator"}),
                            ("run", lambda argv, **k: self.labels.append(argv) or mock.Mock(returncode=0, stdout="", stderr="")),
                            ("say", lambda args, data, text: self.said.append((data, text)))):
            p = mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict("os.environ", {"HC_TERMINAL_ID": "t-asst"})
        p.start()
        self.addCleanup(p.stop)

    def alert(self, title="", task=None, wait=None, choice=None, settled=False, body=None):
        commands.cmd_alert(argparse.Namespace(title=title, body=body, task=task, wait=wait, choice=choice, settled=settled, folder=None, json=False))

    def label(self):
        return json.loads(self.labels[-1][-1].split("=", 1)[1])

    def test_a_hand_up_marks_the_wait_and_its_label_names_it(self):
        self.alert("Choose a migration plan", task=["SD-1"], wait=["w1"], choice=["In place", "Copy then swap"])
        up = self.tasks["1"]["wait"]["up"]
        self.assertEqual((up["what"], up["choices"]), ("Choose a migration plan", ["In place", "Copy then swap"]))
        self.assertEqual([s.dirty for s in self.stores], [False, True], "read first, then written in its lock")
        lab = self.label()
        self.assertEqual((lab["task"], lab["about"], lab["waits"]), ("SD-1", True, ["w1"]))
        self.assertEqual(up["alert"], lab["id"])
        self.assertIn("Handed up", self.said[-1][1])

    def test_a_hand_up_that_tells_an_unpassed_review_as_passed_is_never_sent(self):
        """dmalis/shepherdr#775: its reviewer ended with no words, so neither "no findings" nor a landing on its review."""
        self.tasks["1"].update(started=1, review_reviewer={"agent": "claude"}, review_launches=[
            {"id": "rv-1", "agent": "claude", "state": "failed", "why": "no answer", "at": 5000}])
        with self.assertRaises(Fail) as e:
            self.alert("Claude Code's review ended with no findings: merge it?", task=["SD-1"], wait=["w1"],
                       choice=["Land on Claude's review", "Hold it"])
        self.assertIn("SD-1: it says Claude Code passed or found nothing, and the choice “Land on Claude's review” "
                      "names a review that didn't pass, but Shepherdr recorded: Claude Code ended without a verdict",
                      str(e.exception))
        self.assertNotIn("up", self.tasks["1"]["wait"], "nothing handed up")
        self.assertEqual(self.labels, [])
        # told as recorded, it goes
        self.alert("Claude Code ended without a verdict, so it wasn't reviewed: merge it unreviewed?", task=["SD-1"],
                   wait=["w1"], choice=["Merge unreviewed", "Hold it"])
        self.assertIn("up", self.tasks["1"]["wait"])

    def test_a_landing_decision_its_settings_leave_to_the_assistant_is_never_handed_up(self):
        """"Fix the uninstall call flood" waited 1 h 39 min on a landing that was its Assistant's to decide: its
        Assistant must not turn the decision into a question to the developer. The person's own card (When review
        isn't fully green: Ask me) is no landing request, and still goes up."""
        from shepherdr_task import landing
        self.tasks["1"]["ask"] = {"id": "w1", "q": "Decide its landing", "review": "landing", "landing": "a" * 40}
        for wait in (["w1"], None):
            with self.assertRaises(Fail) as e:
                self.alert("Can I merge it?", task=["SD-1"], wait=wait, choice=["Merge it", "Hold it"])
            self.assertIn("is its landing decision, and its settings leave that to you", str(e.exception))
            self.assertIn("the developer's Accept is not needed", str(e.exception))
            self.assertIn("shepherdr-task answer SD-1 --wait w1 --land", str(e.exception))
        self.assertNotIn("up", self.tasks["1"]["wait"], "nothing handed up")
        self.assertEqual(self.labels, [], "nothing buzzes")
        # answered, it is no longer open: no refusal (a hand-up is late as any answered wait's is)
        self.assertIsNone(landing.alert_refused({**self.tasks["1"], "ask": {**self.tasks["1"]["ask"],
                                                                             "outcome": {"how": "answered"}}}, "SD-1"))
        # the person's own card, opened by Shepherdr for them: no landing key, so it goes up
        self.tasks["1"]["ask"] = {"id": "w1", "q": "Merge anyway?", "review": "landing"}
        self.alert("Merge anyway?", task=["SD-1"], wait=["w1"])
        self.assertIn("up", self.tasks["1"]["wait"])

    def test_one_question_two_tasks_one_lead(self):
        self.alert("Pick one database for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        self.assertEqual(self.tasks["2"]["wait"]["up"]["lead"], "w1")
        self.assertEqual(self.label()["tasks"], ["SD-1", "SD-2"])

    def test_late_sends_nothing(self):
        self.alert("Choose", task=["SD-1"], wait=["w-gone"])
        self.assertEqual(self.labels, [], "no label: nothing buzzes")
        self.assertNotIn("up", self.tasks["1"]["wait"])
        self.assertEqual(self.said[-1][0], {"sent": False, "late": True, "task": "SD-1"})

    def test_a_name_that_fits_nothing_writes_nothing(self):
        with self.assertRaises(Fail):
            self.alert("Pick one for both", task=["SD-1", "SD-9"])
        self.assertNotIn("up", self.tasks["1"]["wait"], "nothing half written")
        self.assertEqual(self.labels, [])

    def test_a_retry_sends_nothing_new(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.alert("Choose, please", task=["SD-1"], wait=["w1"])
        self.assertEqual(len(self.labels), 1, "one label: no second event")
        self.assertEqual(self.tasks["1"]["wait"]["up"]["what"], "Choose, please")
        self.assertTrue(self.said[-1][0]["again"])
        # after the answer: late, and the wait stays answered
        self.alert(task=["SD-1"], settled=True)
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.assertTrue(self.said[-1][0]["late"])
        self.assertIn("settled", self.tasks["1"]["wait"]["up"])

    def test_settled_takes_it_back(self):
        self.alert("Choose", task=["SD-1"])
        self.alert(task=["SD-1"], settled=True)
        self.assertIn("settled", self.tasks["1"]["wait"]["up"])
        self.assertEqual(self.said[-1][0]["settled"], ["SD-1"])

    def test_settled_by_its_question_takes_it_back_on_every_task_its_records_hold(self):
        """#883's follow-up: the person's landing answer takes its hand-up back by naming the task that asked and the
        question (--wait <its lead>). Every task in that list whose own record holds the question is taken back with
        it, also one the caller never named: a sibling under Needs you for its own permission prompt is left out of
        the question's row there, yet still holds it. A newer question on another task stays up."""
        self.tasks["3"] = task(3, "w3")
        self.alert("Pick one database for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        self.alert("Something else", task=["SD-3"], wait=["w3"])
        # the sibling's own permission prompt pauses its wait (wait_record: outcome person); it comes back with its hand-up
        self.tasks["2"]["wait"]["outcome"] = paused = {"how": "person", "at": 2000}
        whole = FakeStore(list(self.tasks.values()))

        @contextlib.contextmanager
        def one_list(args, write=True, wait=None):
            self.stores.append(whole)
            yield whole

        with mock.patch.object(commands, "open_store", one_list):
            self.alert(task=["SD-1"], wait=["w1"], settled=True)
        self.assertIn("settled", self.tasks["1"]["wait"]["up"])
        self.assertIn("settled", self.tasks["2"]["wait"]["up"], "the sibling the caller didn't name")
        self.assertEqual(self.tasks["2"]["wait"]["outcome"], paused, "its prompt stays the person's")
        self.assertNotIn("settled", self.tasks["3"]["wait"]["up"], "another question stays up")
        self.assertEqual(self.said[-1][0]["settled"], ["SD-2", "SD-1"], "its lead last")

    def test_wait_choice_or_settled_need_a_task(self):
        for kw in ({"wait": ["w1"]}, {"choice": ["a"]}, {"settled": True}):
            with self.assertRaises(Fail):
                self.alert("Choose", **kw)

    def test_an_assistants_bare_alert_says_it_stays_in_the_bell(self):
        self.alert("Disk nearly full", body="92% used")
        self.assertNotIn("about", self.label())
        self.assertIn("Kept in the bell", self.said[-1][1])


class HandUpRecord(unittest.TestCase):
    """Layer 10d part 4: with `settlement` on, a hand-up's card is recorded with the sends, `hand-up:<its lead>` from
    the Assistant that handed it up to the developer, and `alert --settled` closes it through the store: the
    Assistant's own take-back is its withdrawal (the contract checks it is that conversation's Assistant), the
    developer's card a take-back on its sender's behalf. Through `shepherdr-task alert` on AlertCommand's fakes; the
    store is in memory. Off, nothing is recorded."""
    setUp_alert, alert = AlertCommand.setUp, AlertCommand.alert

    def setUp(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from memory_ports import MemoryConversations
        from shepherdr_task import outbox, settlement
        self.setUp_alert()
        self.outbox, self.store = outbox, MemoryConversations()
        self.me = {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "shop"}
        from shepherdr_task import caller
        for p in (mock.patch.object(outbox, "DbFile", lambda folder=None: self.store),
                  mock.patch.object(caller, "caller", lambda **k: caller.UNPLACED),   # an agent's, unless a test says
                  mock.patch.object(settlement, "on", lambda path=None: self.switch),
                  mock.patch.object(commands, "caller_labels", lambda: self.me)):
            p.start()
            self.addCleanup(p.stop)
        self.switch = True

    def conv(self, mid="hand-up:w1"):
        got = self.outbox.messages_of(None, only=[mid], storage=self.store)["conversations"]
        return got[0] if got else None

    def test_a_hand_up_with_choices_is_one_record_to_the_developer(self):
        self.alert("Choose a migration plan", task=["SD-1"], wait=["w1"], choice=["In place", "Copy then swap"],
                   body="Two plans, both tested")
        rec = self.outbox.state("hand-up:w1", self.store)
        env = rec["envelope"]
        self.assertEqual((env["kind"], env["from"], env["to"], env["body"]),
                         ("hand-up", "assistant:shop", ["developer"], "Two plans, both tested"))
        self.assertEqual([o["label"] for o in env["payload"]["options"]], ["In place", "Copy then swap"])
        self.assertEqual(env["payload"]["title"], "Choose a migration plan")
        self.assertNotIn("recommended", env["payload"], "today's choices carry no recommendation")
        self.assertEqual(self.conv()["state"], "open")

    def test_a_hand_up_with_no_choices_is_recorded_too(self):
        self.alert("Which billing address?", task=["SD-1"], wait=["w1"])
        self.assertNotIn("options", self.outbox.state("hand-up:w1", self.store)["envelope"]["payload"])

    def test_asked_again_in_the_same_words_is_the_same_record_and_in_new_words_supersedes_it(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.assertIsNone(self.outbox.state("hand-up:w1.2", self.store), "the same words: the same record")
        self.alert("Choose, please", task=["SD-1"], wait=["w1"])
        self.assertEqual(self.outbox.state("hand-up:w1.2", self.store)["envelope"]["supersedes"], "hand-up:w1")
        self.assertEqual(self.conv()["state"], "superseded")

    def test_its_assistant_takes_it_back_through_settle(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.alert(task=["SD-1"], settled=True)
        c = self.conv()
        self.assertEqual((c["state"], c["closed"]["by"]), ("withdrawn", "assistant:shop"))
        self.alert(task=["SD-1"], settled=True)   # again: nothing new, no error
        self.assertEqual(self.conv()["state"], "withdrawn")

    def test_the_developers_card_takes_it_back_on_its_senders_behalf(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"], choice=["A", "B"])
        self.me = {}
        from shepherdr_task import caller
        with mock.patch.object(caller, "caller", lambda **k: caller.DEVELOPER):   # the service, no terminal
            self.alert(task=["SD-1"], settled=True)
        c = self.conv()
        self.assertEqual((c["state"], c["closed"]["by"]), ("withdrawn", "assistant:shop"))
        self.assertEqual((c["closed"]["with"], c["closed"]["how"]), ("taken-back:hand-up:w1", "taken-back"))

    def test_another_spaces_assistant_never_closes_it_nor_hides_its_card(self):
        """The review's first blocker: refused in the store, and the card stays up (nothing settled on the task)."""
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.me = {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "cart"}
        with self.assertRaises(Fail):
            self.alert(task=["SD-1"], settled=True)
        self.assertEqual(self.conv()["state"], "open", "the contract refuses it: not that conversation's Assistant")
        self.assertNotIn("settled", self.tasks["1"]["wait"]["up"], "its card still shows")

    def test_another_spaces_assistant_never_rewrites_its_card(self):
        """The review's first blocker: asked again from another space, refused before the card's words change."""
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.me = {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "cart"}
        with self.assertRaises(Fail):
            self.alert("Pick B now", task=["SD-1"], wait=["w1"])
        self.assertEqual(self.tasks["1"]["wait"]["up"]["what"], "Choose", "the card's words stand")
        self.assertIsNone(self.outbox.state("hand-up:w1.2", self.store))

    def test_a_take_back_the_store_cant_save_changes_nothing_and_goes_again(self):
        """The review's second blocker: the store's withdrawal is saved before the card is taken back, so a failed
        write leaves both as they were, and the same command again closes both."""
        from shepherdr_task import durable
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        with mock.patch.object(self.outbox, "take_back", side_effect=durable.SaveError("locked")):
            with self.assertRaises(Fail):
                self.alert(task=["SD-1"], settled=True)
        self.assertNotIn("settled", self.tasks["1"]["wait"]["up"], "its card still shows")
        self.assertEqual(self.conv()["state"], "open")
        self.alert(task=["SD-1"], settled=True)
        self.assertIn("settled", self.tasks["1"]["wait"]["up"])
        self.assertEqual(self.conv()["state"], "withdrawn")

    def test_a_store_that_fails_never_stops_the_hand_up(self):
        from shepherdr_task import durable
        with mock.patch.object(self.outbox, "deliver", side_effect=durable.SaveError("locked")):
            self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.assertIn("up", self.tasks["1"]["wait"], "handed up as before")
        self.assertIn("Handed up", self.said[-1][1])

    def test_switched_off_records_nothing(self):
        self.switch = False
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.alert(task=["SD-1"], settled=True)
        self.assertIsNone(self.outbox.state("hand-up:w1", self.store))

    # ---- 10d part 5: part 4's review items, and its covers ----------------------------------------------------------
    def options(self):
        return [o["label"] for o in self.outbox.state("hand-up:w1", self.store)["envelope"]["payload"].get("options", [])]

    def test_its_options_are_the_cards_own_cleaned_choices(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"], choice=["  In   place ", "In place", "", "Copy then swap"])
        self.assertEqual(self.tasks["1"]["wait"]["up"]["choices"], ["In place", "Copy then swap"], "the card's chips")
        self.assertEqual(self.options(), ["In place", "Copy then swap"], "the record's options: the same, never more")

    def test_a_card_with_one_choice_records_it(self):
        self.alert("Move it tonight?", task=["SD-1"], wait=["w1"], choice=["Move it tonight"])
        self.assertEqual(self.options(), ["Move it tonight"])

    def test_it_covers_the_question_of_each_task_it_holds(self):
        self.alert("Pick one plan for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        lead = self.tasks["1"]["wait"]["up"]["lead"]
        env = self.outbox.state(f"hand-up:{lead}", self.store)["envelope"]
        self.assertEqual(env["payload"]["covers"], ["question:SD-1:w1", "question:SD-2:w2"])
        for q in env["payload"]["covers"]:
            self.assertEqual(self.conv(q)["state"], "open", "each task's question recorded first, open")

    def test_the_developers_answer_on_each_task_closes_its_question_and_then_the_hand_up(self):
        """Its covered questions closed with its answer: each task's wait answered by the developer settles its question
        (the card's choice Herdr does on each task's wait); the last one leaves the hand-up nothing open, so it is
        taken back in that same write, and the card's take-back after finds it closed."""
        self.alert("Pick one plan for both", task=["SD-1", "SD-2"], wait=["w1", "w2"], choice=["In place", "Copy"])
        hid = f"hand-up:{self.tasks['1']['wait']['up']['lead']}"
        self.outbox.settle("question:SD-1:w1", self.outbox.How.ANSWERED, "In place", by="developer", storage=self.store)
        self.assertEqual(self.conv(hid)["state"], "open", "one question still open")
        self.outbox.settle("question:SD-2:w2", self.outbox.How.ANSWERED, "In place", by="developer", storage=self.store)
        self.assertEqual((self.conv(hid)["state"], self.conv(hid)["closed"]["how"]), ("withdrawn", "taken-back"))
        self.me = {}
        from shepherdr_task import caller
        with mock.patch.object(caller, "caller", lambda **k: caller.DEVELOPER):
            self.alert(task=["SD-1"], settled=True)   # the card's take-back after: nothing more, no error
        self.assertEqual(self.conv("question:SD-1:w1")["closed"]["by"], "developer")

    def test_a_take_back_gives_its_questions_back_to_the_assistant(self):
        """Today's --settled gives each wait back to the Assistant to answer: its record is withdrawn and the questions
        it covers stay open, so the Assistant's own answer after is never refused as settled already."""
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.alert(task=["SD-1"], settled=True)
        self.assertEqual(self.conv()["state"], "withdrawn")
        self.assertEqual(self.conv("question:SD-1:w1")["state"], "open", "given back, not answered")
        self.outbox.settle("question:SD-1:w1", self.outbox.How.ANSWERED, "In place", by="assistant:none", storage=self.store)
        self.assertEqual(self.conv("question:SD-1:w1")["state"], "closed")

    def test_the_cards_take_back_gives_its_questions_back_too(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"], choice=["A", "B"])
        self.me = {}
        from shepherdr_task import caller
        with mock.patch.object(caller, "caller", lambda **k: caller.DEVELOPER):
            self.alert(task=["SD-1"], settled=True)
        self.assertEqual(self.conv()["closed"]["how"], "taken-back")
        self.assertEqual(self.conv("question:SD-1:w1")["state"], "open", "its pick went to the Assistant as words")

    def test_a_question_settled_already_is_never_covered(self):
        from shepherdr_task import settlement
        settlement.record_wait("SD-1", self.tasks["1"], "w1", None, self.store)
        self.outbox.settle("question:SD-1:w1", self.outbox.How.ANSWERED, "Done", by="assistant:none", storage=self.store)
        self.alert("Choose", task=["SD-1"], wait=["w1"])
        self.assertNotIn("covers", self.outbox.state("hand-up:w1", self.store)["envelope"]["payload"])


class RealLists(unittest.TestCase):
    """#883's follow-up: one question handed up over a task in each of two real task lists (a scratch store), taken
    back by the task that asked (SHOP-1) and its question, as the landing answer does, with real file locks: every task
    its hand-up recorded first, each in its own list's lock, the asker's own wait last, and nothing read again after."""

    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        self.shop, self.blog, self.cafe = os.path.join(tmp, "shop"), os.path.join(tmp, "blog"), os.path.join(tmp, "cafe")
        self.said = []
        for owner, name, value in ((store, "STORE", os.path.join(tmp, "tasks")), (commands, "STATUS_WAIT", 0.5),
                                   (commands, "caller_labels", lambda: {"shepherdr.role": "coordinator"}),
                                   (commands, "run", lambda argv, **k: mock.Mock(returncode=0, stdout="", stderr="")),
                                   (commands, "say", lambda args, data, text: self.said.append(data)),
                                   (os, "environ", {**os.environ, "HC_TERMINAL_ID": "t-asst"})):
            p = mock.patch.object(owner, name, value)
            p.start()
            self.addCleanup(p.stop)
        for folder, prefix, n, w in ((self.shop, "SHOP", 1, "w1"), (self.blog, "BLOG", 1, "w2"), (self.cafe, "CAFE", 1, "w3")):
            os.makedirs(folder)
            with store.Store(store.locate(folder)) as s:
                s.data["prefix"] = prefix
                s.data["tasks"].append(task(n, w))
                s.dirty = True
        self.alert("Pick one database for both", task=["SHOP-1", "BLOG-1"], wait=["w1", "w2"])
        self.assertEqual(self.wait(self.shop)["up"]["tasks"], {"SHOP-1": self.shop, "BLOG-1": self.blog}, "the hand-up records its tasks")

    def alert(self, title="", task=None, wait=None, settled=False, folder=None):
        commands.cmd_alert(argparse.Namespace(title=title, body=None, task=task, wait=wait, choice=None, settled=settled, folder=folder, json=False))

    def back(self):
        """the landing answer's take-back: the task that asked, in its own folder, and its question"""
        self.alert(task=["SHOP-1"], wait="w1", settled=True, folder=self.shop)

    def path(self, folder):
        return store.store_path(store.locate(folder)["folder"])[1]

    def task_of(self, folder, n=1):
        return next(t for t in store.read_list(self.path(folder))["tasks"] if t["id"] == n)

    def wait(self, folder, n=1):
        return self.task_of(folder, n)["wait"]

    def lead_save_failed(self):
        """BLOG-1 saved the question, its lead SHOP-1's save failed: SHOP-1's wait holds no hand-up"""
        d = store.read_list(self.path(self.shop))
        del d["tasks"][0]["wait"]["up"]
        store.write_list(self.path(self.shop), d)

    def refused_busy(self, **how):
        with self.assertRaises(Fail) as no:
            self.alert(**how)
        self.assertTrue(str(no.exception).startswith("Not saved: busy"), no.exception)

    def still_up(self, lead="w1"):
        """every task, in any of the lists, whose saved record holds the question `lead` unsettled"""
        return [f"{d['prefix']}-{t['id']}" for d in (store.read_list(self.path(f)) for f in (self.shop, self.blog, self.cafe))
                for t in d["tasks"] if (t.get("wait") or {}).get("up", {}).get("lead") == lead and "settled" not in t["wait"]["up"]]

    @contextlib.contextmanager
    def locked(self, folder):
        """another writer holding the list's lock (its own open file: flock refuses this process's Store too)"""
        with open(store.lock_path(self.path(folder)), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield
            fcntl.flock(f, fcntl.LOCK_UN)

    def test_taken_back_on_both_the_other_list_first(self):
        self.back()
        self.assertIn("settled", self.wait(self.blog)["up"])
        self.assertIn("settled", self.wait(self.shop)["up"])
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "SHOP-1"], "the asker's own wait last")

    def test_a_sibling_list_locked_keeps_the_question_up_on_its_lead(self):
        """busy before the lead is touched: refused, so the card keeps the saved pick and its Retry"""
        with self.locked(self.blog), self.assertRaises(Fail) as no:
            self.back()
        self.assertIn("BLOG-1's task list is busy", str(no.exception))
        self.assertNotIn("settled", self.wait(self.shop)["up"], "its lead stays up")
        self.assertNotIn("settled", self.wait(self.blog)["up"])
        self.back()   # its Retry, once the list is free
        self.assertIn("settled", self.wait(self.shop)["up"])
        self.assertIn("settled", self.wait(self.blog)["up"])

    def test_a_sibling_handed_up_after_the_lead_was_saved_doesnt_turn_it_into_a_failure(self):
        """the lead saved, then a concurrent hand-up adds a task holding the question to a list it locks: nothing is read
        again after the lead, so it is a success"""
        real, hold = commands.open_store, contextlib.ExitStack()
        self.addCleanup(hold.close)

        @contextlib.contextmanager
        def then_a_new_sibling(args, write=True, wait=None):
            with real(args, write, wait) as s:
                yield s
            if "settled" in (next(t for t in s.data["tasks"] if t["id"] == 1)["wait"]["up"]) and s.loc["folder"] == self.shop:
                with store.Store(store.locate(self.blog)) as b:
                    b.data["tasks"].append(task(2, "w9", up={"at": 1, "what": "Pick one database for both", "lead": "w1"}))
                    b.dirty = True
                hold.enter_context(self.locked(self.blog))

        with mock.patch.object(commands, "open_store", then_a_new_sibling):
            self.back()
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "SHOP-1"])

    def test_a_sibling_write_in_progress_isnt_missed(self):
        """the hand-up's write on BLOG-1 is in progress (its list locked, the record not on disk yet): the take-back
        waits for that list's lock and reads it there, so BLOG-1 is taken back too"""
        path = self.path(self.blog)
        d = store.read_list(path)
        up = d["tasks"][0]["wait"].pop("up")
        store.write_list(path, d)
        taken = threading.Event()

        def writer():
            with self.locked(self.blog):
                taken.set()
                time.sleep(0.2)
                d["tasks"][0]["wait"]["up"] = up
                store.write_list(path, d)

        th = threading.Thread(target=writer)
        th.start()
        taken.wait(5)
        self.back()
        th.join()
        self.assertIn("settled", self.wait(self.blog)["up"], "the sibling whose write was in progress")
        self.assertIn("settled", self.wait(self.shop)["up"])

    def test_a_member_added_while_it_is_taken_back_never_holds_it_open(self):
        """the group's list is read under its lead's lock: a hand-up that adds CAFE-1 to the question while the take-back
        is under way either lands before that read (CAFE-1 is taken back with it) or after the lead is settled (a new
        question of its own), never in between, where the take-back would say done with CAFE-1 still holding it"""
        real, added, outcome = commands.open_store, [], []

        def add():
            try:
                self.alert("Pick one database for all", task=["SHOP-1", "CAFE-1"], wait=["w1", "w3"])
                outcome.append("saved")
            except Fail as e:
                outcome.append(str(e))

        @contextlib.contextmanager
        def and_a_new_member(args, write=True, wait=None):
            with real(args, write, wait) as s:
                if write and s.loc["folder"] == self.blog and not added:
                    added.append(threading.Thread(target=add))
                    added[0].start()
                    added[0].join(0.2)
                yield s

        with mock.patch.object(commands, "open_store", and_a_new_member):
            self.back()
        added[0].join(5)
        self.assertFalse(added[0].is_alive(), "the hand-up finished")
        self.assertTrue(outcome == ["saved"] or outcome[0].startswith("Not saved: busy"), outcome)
        self.assertEqual(self.still_up(), [], "no task holds the question its take-back said was settled")

    def extended_after_its_take_back(self, then=lambda: None, tasks=("BLOG-1", "CAFE-1"), waits=("w2", "w3")):
        """CAFE-1 handed up with a task of the question, read while the question is open; then it is taken back (and
        `then`) before the hand-up goes on: refused as busy, never CAFE-1 holding the settled question"""
        real, once = hand_up.lead_of, []

        def taken_back_first(*a):
            if not once:
                once.append(1)
                self.back()
                then()
            return real(*a)

        with mock.patch.object(hand_up, "lead_of", taken_back_first):
            self.refused_busy(title="Pick one database for all", task=list(tasks), wait=list(waits))
        self.assertNotIn("up", self.wait(self.cafe))
        self.assertEqual(self.still_up(), [])

    def next_wait(self):
        """the lead's task moves on: it waits on something new"""
        with store.Store(store.locate(self.shop)) as s:
            s.data["tasks"][0]["wait"] = task(1, "w9")["wait"]
            s.dirty = True

    def test_an_extension_read_before_its_question_was_taken_back_never_reopens_it(self):
        self.extended_after_its_take_back()

    def test_an_extension_after_its_lead_moved_on_never_reopens_it(self):
        self.extended_after_its_take_back(self.next_wait)

    def test_an_extension_naming_its_lead_after_the_lead_moved_on_never_reopens_it(self):
        """SHOP-1 was read still waiting on w1, the question's lead; by the hand-up's lock it waits on w9"""
        self.extended_after_its_take_back(self.next_wait, tasks=("SHOP-1", "CAFE-1"), waits=("w1", "w3"))
        self.assertEqual(self.task_of(self.shop)["taken_back"], ["w1"], "kept taken back on its lead's task, whatever it waits on")

    def test_an_older_group_extended_keeps_every_task_on_its_leads_list(self):
        for folder in (self.shop, self.blog):
            d = store.read_list(self.path(folder))
            del d["tasks"][0]["wait"]["up"]["tasks"]
            store.write_list(self.path(folder), d)
        self.alert("Pick one database for all", task=["SHOP-1", "CAFE-1"], wait=["w1", "w3"])
        self.assertEqual(self.wait(self.shop)["up"]["tasks"], {"SHOP-1": self.shop, "BLOG-1": self.blog, "CAFE-1": self.cafe})

    def taken_back_by_a_lead_whose_save_failed(self, **how):
        """taken back by SHOP-1 while BLOG-1's list is busy, then asked again, and again: the question is kept taken
        back on SHOP-1 before any task is, the retry finishes BLOG-1, a third says the question with nothing left, and
        the hand-up asked again is refused"""
        self.lead_save_failed()
        take_back = dict(task=["SHOP-1"], settled=True, folder=self.shop, **how)
        with self.locked(self.blog), self.assertRaises(Fail):
            self.alert(**take_back)
        self.assertEqual(self.task_of(self.shop)["taken_back"], ["w1"], "saved first, kept though a task was busy")
        self.assertEqual(self.still_up(), ["BLOG-1"])
        self.alert(**take_back)
        self.assertEqual(self.said[-1], {"settled": ["BLOG-1"], "questions": {"w1": ["BLOG-1"]}})
        self.assertEqual(self.still_up(), [])
        self.assertNotIn("up", self.wait(self.shop), "its lead's wait, never saved as handed up, isn't marked")
        self.alert(**take_back)
        self.assertEqual(self.said[-1], {"settled": [], "questions": {"w1": []}}, "nothing left open, said per question")
        self.refused_busy(title="Pick one database for both", task=["SHOP-1", "BLOG-1"], wait=["w1", "w2"])
        self.assertEqual(self.still_up(), [], "a question taken back isn't handed up again")

    def test_a_lead_whose_own_save_failed_takes_its_question_back_by_its_wait(self):
        self.taken_back_by_a_lead_whose_save_failed(wait="w1")

    def test_a_lead_whose_own_save_failed_takes_its_question_back_without_naming_it(self):
        self.taken_back_by_a_lead_whose_save_failed()

    def test_an_extension_after_a_lead_whose_own_save_failed_was_answered_never_reopens_it(self):
        self.lead_save_failed()
        self.extended_after_its_take_back()

    def test_a_take_back_over_several_tasks_leaves_a_wait_never_handed_up_alone(self):
        """SHOP-1's question taken back with CAFE-1, whose wait was never handed up: CAFE-1 is left as it was, and can
        still be handed up"""
        self.alert(task=["SHOP-1", "CAFE-1"], wait=["w1", "w3"], settled=True)
        self.assertEqual(self.said[-1], {"settled": ["BLOG-1", "SHOP-1"], "questions": {"w1": ["BLOG-1", "SHOP-1"]}})
        self.alert(task=["SHOP-1", "CAFE-1"], settled=True)
        self.assertEqual(self.said[-1], {"settled": [], "questions": {"w1": []}})
        self.assertNotIn("taken_back", self.task_of(self.cafe))
        self.assertNotIn("up", self.wait(self.cafe))
        self.alert("Which cache?", task=["CAFE-1"], wait="w3")
        self.assertEqual(self.still_up("w3"), ["CAFE-1"])

    def test_a_busy_retry_keeps_its_tasks(self):
        """the hand-up asked again while BLOG-1's list is busy: BLOG-1 still holds the question, so it is taken back too"""
        with self.locked(self.blog):
            self.alert("Pick one database for both", task=["SHOP-1", "BLOG-1"], wait=["w1", "w2"])
        self.back()
        self.assertEqual(self.still_up(), [])
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "SHOP-1"])

    def test_a_task_its_leads_list_misses_is_taken_back_too(self):
        """CAFE-1's record holds the question but its lead's list doesn't name it (the lead's save failed after CAFE-1's,
        or an older group was extended): its own record decides"""
        with store.Store(store.locate(self.cafe)) as s:
            s.data["tasks"][0]["wait"]["up"] = {"at": 1, "what": "Pick one database for all", "lead": "w1", "tasks": {"CAFE-1": self.cafe}}
            s.dirty = True
        self.back()
        self.assertEqual(self.still_up(), [])

    def test_taken_back_without_naming_its_wait_on_every_task(self):
        self.alert(task=["SHOP-1"], settled=True, folder=self.shop)
        self.assertEqual(self.still_up(), [])

    def test_a_task_that_never_joined_never_holds_it_back(self):
        """BLOG-1's copy of the list names CAFE-1, which never took the question (its list was busy), and CAFE-1's list is
        busy now: the take-back doesn't wait on it"""
        with store.Store(store.locate(self.blog)) as s:
            s.data["tasks"][0]["wait"]["up"]["tasks"]["CAFE-1"] = self.cafe
            s.dirty = True
        with self.locked(self.cafe):
            self.alert(task=["BLOG-1"], wait="w2", settled=True, folder=self.blog)
        self.assertEqual(self.still_up(), [])

    def test_a_busy_task_keeps_the_named_wait_up_too(self):
        """taken back through BLOG-1 with CAFE-1's list busy: refused before BLOG-1's own wait, so its card keeps its Retry"""
        self.alert("Pick one database for all", task=["BLOG-1", "CAFE-1"], wait=["w2", "w3"])
        with self.locked(self.cafe), self.assertRaises(Fail):
            self.alert(task=["BLOG-1"], wait="w2", settled=True, folder=self.blog)
        self.assertEqual(self.still_up(), ["SHOP-1", "BLOG-1", "CAFE-1"])

    def test_a_group_extended_through_a_member_is_taken_back_whole(self):
        """SHOP-1 and BLOG-1 handed up, then BLOG-1 and CAFE-1: one question, and its lead's list holds CAFE-1 too"""
        self.alert("Pick one database for all", task=["BLOG-1", "CAFE-1"], wait=["w2", "w3"])
        self.assertEqual(self.wait(self.cafe)["up"]["lead"], "w1", "the same question")
        self.back()
        self.assertEqual(self.still_up(), [])
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "CAFE-1", "SHOP-1"], "its lead last")

    def test_taken_back_through_a_member_by_its_own_wait(self):
        """the landing answer names the task that asked and its own wait, which need not be the question's lead"""
        self.alert(task=["BLOG-1"], wait="w2", settled=True, folder=self.blog)
        self.assertEqual(self.still_up(), [])
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "SHOP-1"], "its lead last")

    def test_a_record_from_before_its_list_is_taken_back_by_its_shared_lead(self):
        """a hand-up written before records kept their "tasks": every task in any list whose record shares its lead"""
        for folder in (self.shop, self.blog):
            d = store.read_list(self.path(folder))
            del d["tasks"][0]["wait"]["up"]["tasks"]
            store.write_list(self.path(folder), d)
        self.back()
        self.assertEqual(self.still_up(), [])
        self.assertEqual(self.said[-1]["settled"], ["BLOG-1", "SHOP-1"])


if __name__ == "__main__":
    unittest.main()
