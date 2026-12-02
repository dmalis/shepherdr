"""dmalis/shepherdr "Needs you 6b: hand-up": Shepherdr hands a task's wait up to the person (shepherdr_task/hand_up.py,
`shepherdr-task alert --task`). Plain dicts and a faked task list; hc is never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import json
import sys
import unittest
from unittest import mock

import task_kit  # noqa: E402

sys.path.insert(0, task_kit.BIN)

from shepherdr_task import hand_up  # noqa: E402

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
        self.data = {"tasks": list(tasks)}

    def find(self, ref):
        if ref.split("-")[-1] not in self.tasks:
            raise Fail(f"No task {ref}.")
        return self.tasks[ref.split("-")[-1]]

    def ref(self, t):
        return f"SD-{t['id']}"


class AlertCommand(unittest.TestCase):
    def setUp(self):
        self.tasks = {"1": task(1, "w1"), "2": task(2, "w2")}
        self.stores, self.labels = [], []

        @contextlib.contextmanager
        def open_store(args, write=True, wait=None):
            s = FakeStore([t for k, t in self.tasks.items() if k == args.id.split("-")[-1]])
            self.stores.append(s)
            yield s

        self.said = []
        for name, value in (("open_store", open_store), ("caller_labels", lambda: {"shepherdr.role": "coordinator"}),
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
        self.assertEqual(self.said[-1][0], {"settled": ["SD-1"]})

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
        self.assertEqual(self.said[-1][0], {"settled": ["SD-1", "SD-2"]})

    def test_settled_by_its_question_takes_it_back_in_every_task_list_that_holds_it(self):
        """#883's follow-up: alert without --folder hands one question up over tasks of two lists (each by its prefix);
        taking it back by the task that asked finds the other list's task by its own record, in that list's lock"""
        self.alert("Pick one database for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        lists = {"/a": FakeStore([self.tasks["1"]]), "/b": FakeStore([self.tasks["2"]])}

        @contextlib.contextmanager
        def by_folder(args, write=True, wait=None):
            s = lists[args.folder or "/a"]
            self.stores.append(s)
            yield s

        with mock.patch.object(commands, "open_store", by_folder), \
                mock.patch.object(commands, "store_files", lambda: ["a.json", "b.json"]), \
                mock.patch.object(commands, "read_list", lambda p: {"folder": "/" + p[0], "tasks": lists["/" + p[0]].data["tasks"]}):
            self.alert(task=["SD-1"], wait=["w1"], settled=True)
        self.assertIn("settled", self.tasks["2"]["wait"]["up"], "the other list's task")
        self.assertTrue(lists["/b"].dirty, "written in its own list")
        self.assertEqual(self.said[-1][0], {"settled": ["SD-2", "SD-1"]}, "the question's lead last")

    def test_a_busy_list_on_the_way_leaves_the_question_up_on_its_lead(self):
        """#883's follow-up, review round 2: the other task's list is busy. Its lead (the task that asked) is taken back
        last, so it stays up, its card and Retry with it, never taken back only behind the other task's prompt"""
        self.alert("Pick one database for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        lists = {"/a": FakeStore([self.tasks["1"]]), "/b": FakeStore([self.tasks["2"]])}

        @contextlib.contextmanager
        def busy_b(args, write=True, wait=None):
            if args.folder == "/b":
                raise Busy("busy")
            yield lists[args.folder or "/a"]

        with mock.patch.object(commands, "open_store", busy_b), \
                mock.patch.object(commands, "store_files", lambda: ["a.json", "b.json"]), \
                mock.patch.object(commands, "read_list", lambda p: {"folder": "/" + p[0], "tasks": lists["/" + p[0]].data["tasks"]}), \
                self.assertRaises(Fail) as no:
            self.alert(task=["SD-1"], wait=["w1"], settled=True)
        self.assertIn("busy", str(no.exception))
        self.assertNotIn("settled", self.tasks["1"]["wait"]["up"], "its lead stays up: the card keeps its Retry")
        self.assertNotIn("settled", self.tasks["2"]["wait"]["up"])

    def test_a_list_busy_after_its_part_was_saved_is_not_opened_again(self):
        """#883's follow-up, review round 3: the other task's list is taken back, then gets busy (another writer). The
        lead is taken back after it, and the list done already is never locked again: a success, never its question still up"""
        self.alert("Pick one database for both", task=["SD-1", "SD-2"], wait=["w1", "w2"])
        lists, opened = {"/a": FakeStore([self.tasks["1"]]), "/b": FakeStore([self.tasks["2"]])}, []

        @contextlib.contextmanager
        def busy_later(args, write=True, wait=None):
            opened.append(args.folder or "/a")
            if opened.count("/b") > 1:
                raise Busy("busy")
            yield lists[args.folder or "/a"]

        with mock.patch.object(commands, "open_store", busy_later), \
                mock.patch.object(commands, "store_files", lambda: ["a.json", "b.json"]), \
                mock.patch.object(commands, "read_list", lambda p: {"folder": "/" + p[0], "tasks": lists["/" + p[0]].data["tasks"]}):
            self.alert(task=["SD-1"], wait=["w1"], settled=True)
        self.assertIn("settled", self.tasks["1"]["wait"]["up"])
        self.assertIn("settled", self.tasks["2"]["wait"]["up"])
        self.assertEqual(self.said[-1][0], {"settled": ["SD-2", "SD-1"]})
        self.assertEqual(opened.count("/b"), 1, "the list done already isn't opened again")

    def test_wait_choice_or_settled_need_a_task(self):
        for kw in ({"wait": ["w1"]}, {"choice": ["a"]}, {"settled": True}):
            with self.assertRaises(Fail):
                self.alert("Choose", **kw)

    def test_an_assistants_bare_alert_says_it_stays_in_the_bell(self):
        self.alert("Disk nearly full", body="92% used")
        self.assertNotIn("about", self.label())
        self.assertIn("Kept in the bell", self.said[-1][1])


if __name__ == "__main__":
    unittest.main()
