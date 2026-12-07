"""Settlement's cutover (layer 10, part 10c; docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10c"): every
answer to a task's wait goes through settle, which asks may_settle inside its transaction on the store's copy of the
authority keys; the open waits migrated into the store. Through settlement's interface on a real store and settings
file, and through `shepherdr-task answer` on test_answer_first's harness; the expected values are written by hand.

Proof items of rebuild.md's layer 10 this file holds: a settle reads the authority keys at that moment (a switch
changed while a wait is open holds from then); the cutover's migration (every open wait of a populated set of tasks
recorded once and answerable once); an answer reaches its asker with its Assistant down (the closing is the store's,
to the worker, whoever runs); no answer path writes today's record when settle refuses."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))
from shepherdr_task import authority, outbox, settlement  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

import test_answer_first  # noqa: E402  (its class reused below, never imported by name: it would run here too)

SHOP = {"shepherdr.role": "coordinator", "shepherdr.space": "shop"}
OTHER = {"shepherdr.role": "coordinator", "shepherdr.space": "cart"}
WORKER = {"shepherdr.task": "SHOP-7", "shepherdr.role": "worker"}


class Lists:
    """The task list's side settle reads: its folder (settings_for) and each task's ref."""
    loc = {"folder": "/w/shop"}

    @staticmethod
    def ref(t):
        return t["ref"]


def task(ref="SHOP-7", wait="w1", typed=True, person=False, up=False, kind="reply", choices=None):
    t = {"ref": ref, "space": "shop", "state": "running",
         "wait": {"id": wait, "kind": kind, "why": "Rename the flag or keep it?", "first": 1_000,
                  **({"typed": True} if typed else {}),
                  **({"up": {"at": 2_000, "what": "Rename it?", "lead": wait}} if up else {})}}
    if typed:
        t["ask"] = {"id": wait, "q": "Rename the flag or keep it?", "at": 1_000, **({"person": True} if person else {}),
                    **({"choices": choices} if choices else {})}
    return t


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")
        self.store = outbox.DbFile(os.path.join(self.dir, "store"))
        self.settings({"decides": "person", "review_not_green": "ask"})

    def settings(self, tasks, hand_edit=False):
        """The settings file with these Everywhere task values, saved through the boundary (its copy committed with
        it); hand_edit: written past it, so the copy is behind."""
        d = {"everywhere": {"plugins_on": ["settlement"], "tasks": dict(tasks)}}
        if hand_edit:
            with open(self.path) as f:
                rev = json.load(f).get("revision")
            with open(self.path, "w") as f:
                json.dump({**d, **({"revision": rev} if rev else {})}, f)
            return
        base = {}   # the first save: every key is this writer's own edit
        if os.path.exists(self.path):
            with open(self.path) as f:
                base = json.load(f)
        authority.save(d, base, path=self.path, storage=self.store)

    def answer(self, t, words="Keep it", labels=SHOP, by_person=False, how="answered", wait="w1"):
        return settlement.answer(Lists, t, wait, how, words, labels, by_person, storage=self.store, path=self.path)

    def conv(self, mid="question:SHOP-7:w1"):
        got = outbox.messages_of(None, only=[mid], storage=self.store)["conversations"]
        return got[0] if got else None


class WhoMaySettle(Base):
    def test_its_own_assistant_settles_a_workers_wait_and_the_answer_goes_to_the_worker(self):
        c = self.answer(task())
        self.assertEqual((c["state"], c["closed"]["how"], c["closed"]["by"]), ("closed", "answered", "assistant:shop"))
        closing = c["messages"][-1]
        self.assertEqual((closing["to"], closing["payload"]["words"]), (["worker:SHOP-7"], "Keep it"))
        # promise 6: the answer is the store's, to its asker, whether or not its Assistant still runs
        self.assertEqual(closing["marks"]["worker:SHOP-7"]["state"], "pending")

    def test_another_spaces_assistant_is_refused_and_nothing_is_written(self):
        with self.assertRaises(Fail) as e:
            self.answer(task(), labels=OTHER)
        self.assertEqual(str(e.exception), "Only the developer or this space's own Assistant may settle this, never "
                                           "another space's. Nothing was answered.")
        self.assertEqual(self.conv()["state"], "open")

    def test_a_worker_never_settles_even_its_own_question(self):
        with self.assertRaises(Fail) as e:
            self.answer(task(), labels=WORKER)
        self.assertIn("never a task's own agents", str(e.exception))
        self.assertEqual(self.conv()["state"], "open")

    def test_a_wait_held_for_the_developer_is_theirs_alone(self):
        """#730: When review isn't fully green at Ask me: the Assistant's answer is refused, the developer's goes."""
        with self.assertRaises(Fail) as e:
            self.answer(task(person=True))
        self.assertEqual(str(e.exception), "Only the developer may settle this: it is theirs alone. Nothing was answered.")
        c = self.answer(task(person=True), by_person=True)
        self.assertEqual(c["closed"]["by"], "developer")

    def test_a_review_decision_reads_who_decides_as_it_stands_now(self):
        """The review round's blocker: a review decision asked of the Assistant, then Who decides saved as the
        developer: the Assistant's answer is refused from then."""
        t = task()
        t["ask"]["review"] = "none"
        self.settings({"decides": "person", "review_not_green": "decides"})
        with self.assertRaises(Fail) as e:
            self.answer(t)
        self.assertEqual(str(e.exception), "Only the developer may settle this: Who decides leaves it to them. "
                                           "Nothing was answered.")
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        self.assertEqual(self.answer(t)["state"], "closed")

    def test_a_landing_request_is_its_assistants_whatever_who_decides_says(self):
        """10c part 2's review blocker: a landing decision request (landing.ask_fields: `review: landing`, `landing`
        its head) is no review decision: Merge decides a landing (landing.py's gates), so its own Assistant settles it
        with Who decides at the developer, and still when Who decides changes while it is open. Needs' readers show it
        as the Assistant's (needs.ts: a wait), so the two never disagree."""
        t = task()
        t["ask"].update({"by": "herdr", "review": "landing", "landing": "4c1d2e8"})
        self.settings({"decides": "person", "review_not_green": "decides"})
        self.assertEqual(settlement.need_of(t, "w1", "shop"), [{"source": "wait", "space": "shop"}])
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        self.settings({"decides": "person", "review_not_green": "decides"})
        self.assertEqual(self.answer(t)["state"], "closed")

    def test_handed_up_it_is_still_the_assistants_to_settle(self):
        self.assertEqual(self.answer(task(up=True))["state"], "closed")


class AtThatMoment(Base):
    """A settle reads the authority keys as the store's copy holds them when it runs, never as they were when the wait
    opened (edge case 3: settlement authority never outlives its switch)."""

    def test_a_hold_turned_off_while_open_lets_the_assistant_settle_from_then(self):
        t = task(person=True)
        with self.assertRaises(Fail):
            self.answer(t)
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        self.assertEqual(self.answer(t)["closed"]["by"], "assistant:shop")

    def test_a_hold_turned_on_while_open_refuses_the_assistant_from_then(self):
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        self.settings({"decides": "person", "review_not_green": "ask"})
        with self.assertRaises(Fail) as e:
            self.answer(task(person=True))
        self.assertIn("theirs alone", str(e.exception))

    def test_a_task_of_its_own_value_reads_it(self):
        t = task(person=True)
        t["set"] = {"review_not_green": "decides", "decides": "assistant"}
        self.assertEqual(self.answer(t)["state"], "closed")

    def test_a_copy_behind_the_file_is_caught_up_and_the_answer_goes(self):
        """A hand edit (or a crash between the save and its copy): the answer waits a moment while the copy is caught
        up, then goes (dmalis/shepherdr#1174: "kept failing with Not settled yet", the same command run again by hand)."""
        self.settings({"decides": "assistant", "review_not_green": "decides"}, hand_edit=True)
        with mock.patch.object(settlement, "CATCH_UP_S", 0):
            self.assertEqual(self.answer(task(person=True))["state"], "closed")

    def test_a_copy_that_stays_behind_is_refused_after_a_few_looks_and_nothing_is_written(self):
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        looks = []
        with mock.patch.object(authority, "ready", lambda *a, **k: looks.append(1) or authority.BEING_APPLIED), \
                mock.patch.object(settlement, "CATCH_UP_S", 0):
            with self.assertRaises(Fail) as e:
                self.answer(task(person=True))
        self.assertEqual(str(e.exception), authority.BEING_APPLIED)
        self.assertEqual(len(looks), settlement.CATCH_UP_TRIES)
        self.assertIsNone(self.conv(), "nothing recorded on a refusal")


    def test_a_save_whose_copy_didnt_commit_is_never_read_as_the_old_value(self):
        """The review round's blocker: the file saved Ask me, its copy's commit failed (NotConfirmed), and a settle
        that passed ready() before it must not read the older copy: refused inside its own transaction, then caught
        up, so the next answer reads Ask me."""
        self.settings({"decides": "assistant", "review_not_green": "decides"})
        self.store.commit_fault = True
        with self.assertRaises(authority.NotConfirmed):
            self.settings({"decides": "assistant", "review_not_green": "ask"})
        self.store.commit_fault = False
        with mock.patch.object(authority, "ready", lambda *a, **k: None):   # the save landed after ready() said yes
            with self.assertRaises(Fail) as e:
                self.answer(task(person=True))
        self.assertEqual(str(e.exception), authority.BEING_APPLIED)
        self.assertEqual(self.conv()["state"], "open")
        with self.assertRaises(Fail) as e:
            self.answer(task(person=True))
        self.assertIn("theirs alone", str(e.exception))


class Once(Base):
    def test_the_same_answer_again_is_the_first_result_and_another_is_told_what_won(self):
        first = self.answer(task())
        self.assertEqual(self.answer(task()), first)
        with self.assertRaises(Fail) as e:
            self.answer(task(), words="Rename it", by_person=True)
        self.assertIn("already settled by assistant:shop: Keep it", str(e.exception))

    def test_settled_needs_no_words(self):
        c = self.answer(task(), words="", how="settled")
        self.assertEqual(c["closed"]["how"], "no-answer-needed")

    def test_a_typed_ask_with_choices_takes_free_words(self):
        c = self.answer(task(choices=["Rename", "Keep"]), words="Keep it, and say why in the PR")
        self.assertEqual(c["closed"]["answer"], {"words": "Keep it, and say why in the PR"})


class Migration(Base):
    """The cutover's migration: every open wait of a populated set of tasks recorded as its question, each once, and
    each answerable once."""

    def populated(self):
        return [("SHOP-7", task()),                                    # a typed ask
                ("SHOP-8", task("SHOP-8", "w8", typed=False)),         # an inferred reply wait
                ("SHOP-9", task("SHOP-9", "w9", typed=False, kind="attention")),   # a conflict: nothing to answer
                ("SHOP-10", {**task("SHOP-10", "w10"), "wait": {"id": "w10", "kind": "reply",
                                                                "outcome": {"how": "moved-on", "at": 5}},
                             "ask": {"id": "w10", "q": "Old", "at": 1, "outcome": {"how": "answered", "at": 4}}}),
                # answered, its worker yet to move on: no question left (the review round's follow-up)
                ("SHOP-11", {**task("SHOP-11", "w11", typed=False),
                             "wait": {"id": "w11", "kind": "reply", "why": "Go?", "first": 1, "answer": {"at": 3, "how": "answered"}}})]

    def test_every_open_wait_is_recorded_once_and_answerable_once(self):
        got = settlement.migrate(self.store, self.populated())
        self.assertEqual(got, {"recorded": ["question:SHOP-7:w1", "question:SHOP-8:w8"], "had": []})
        self.assertEqual(settlement.migrate(self.store, self.populated()),
                         {"recorded": [], "had": ["question:SHOP-7:w1", "question:SHOP-8:w8"]})
        for ref, t in self.populated()[:2]:
            wait = t["wait"]["id"]
            c = settlement.answer(Lists, t, wait, "answered", "Go on", SHOP, storage=self.store, path=self.path)
            self.assertEqual((c["id"], c["state"]), (f"question:{ref}:{wait}", "closed"))
            with self.assertRaises(Fail):
                settlement.answer(Lists, t, wait, "answered", "Something else", SHOP, storage=self.store, path=self.path)
        self.assertEqual(len(outbox.messages_of(None, storage=self.store)["conversations"]), 2)

    def test_a_question_the_ask_recorded_already_is_the_same_message(self):
        from shepherdr_task.ask_outbox import question_of
        outbox.deliver(**question_of("SHOP-7", task()["ask"], "shop"), storage=self.store)
        self.assertEqual(settlement.migrate(self.store, self.populated()[:1]), {"recorded": [], "had": ["question:SHOP-7:w1"]})


class TheAnswerCommand(unittest.TestCase):
    """`shepherdr-task answer` with the switch on: settle first, today's record after; a refusal leaves both as they
    were. Through the real command on test_answer_first's harness (a real task list, a fake worker)."""
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, task, edit, open_review_wait, say, answer = _a.run_cmd, _a.add, _a.task, _a.edit, _a.open_review_wait, _a.say, _a.answer

    def setUp(self, _setup=_a.setUp):
        _setup(self)
        self.path = os.path.join(self.tmp, "settings.json")
        self.store = outbox.DbFile(os.path.join(self.tmp, "store"))
        from shepherdr_task import launch
        for p in (mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": self.path}),
                  mock.patch.object(launch, "caller_labels", lambda: self.me),   # by_person reads the caller here
                  mock.patch.object(outbox, "DbFile", lambda folder=None, _f=outbox.DbFile, _d=self.store.folder: _f(folder or _d))):
            p.start()
            self.addCleanup(p.stop)
        authority.save({"everywhere": {"plugins_on": ["settlement"], "tasks": {"decides": "assistant"}}}, {}, path=self.path)
        self.edit(space="shop")
    del _a

    def stored(self):
        got = outbox.messages_of(None, only=[f"question:{self.ref}:{test_answer_first.WAIT}"])["conversations"]
        return got[0] if got else None

    def test_its_own_assistant_answers_through_settle_and_its_worker_gets_it(self):
        self.me = {**SHOP}
        self.assertIn("sent to its agent", self.answer("Add one round, findings 1 and 2 only."))
        self.assertEqual(self.stored()["closed"]["by"], "assistant:shop")
        self.assertEqual(len(self.w.got), 1)

    def test_another_spaces_assistant_is_refused_before_todays_record(self):
        self.me = {**OTHER}
        with self.assertRaises(Fail) as e:
            self.answer("Merge it")
        self.assertIn("never another space's", str(e.exception))
        self.assertEqual(self.w.got, [])
        self.assertIsNone(self.task(self.ref)["wait"].get("answer"), "today's record is untouched")
        self.assertIsNone(self.stored(), "nothing written in the store either")

    def test_the_landing_cards_answer_goes_through_settle_with_its_choice(self):
        import test_whole_words
        test_whole_words.WordsReachTheWorkerWhole.landing_wait(self)
        self.me = {**SHOP}
        self.answer("Wait for the release notes", land="hold")
        self.assertEqual(self.stored()["closed"]["answer"]["words"], "Land: hold Wait for the release notes")
        self.me = {**OTHER}   # a stale card from another space's Assistant: what was saved stands
        with self.assertRaises(Fail):
            self.answer("Merge it", land="merge")

    def test_a_refused_decision_closes_nothing_and_a_corrected_answer_goes(self):
        """The review round's blocker: an invalid --follow-up (nothing to move) is refused by its own check, and the
        conversation stays open, so the corrected answer is settled and reaches the worker."""
        self.me = {**SHOP}
        with self.assertRaises(Fail):
            self.answer("Move it", follow_up="#12")
        self.assertIsNone(self.stored(), "nothing closed, nothing written")
        self.assertEqual(self.w.got, [])
        self.assertIn("sent to its agent", self.answer("Add one round, findings 1 and 2 only."))
        self.assertEqual(self.stored()["closed"]["answer"]["words"], "Add one round, findings 1 and 2 only.")

    def test_switched_off_nothing_goes_through_the_store(self):
        authority.save({"everywhere": {"tasks": {"decides": "assistant"}}}, path=self.path)
        self.me = {**OTHER}
        self.assertIn("sent to its agent", self.answer("Merge it"))
        self.assertIsNone(self.stored())


if __name__ == "__main__":
    unittest.main()
