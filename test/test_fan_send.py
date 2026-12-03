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

    def test_a_worker_is_named_by_its_task_s_key_with_its_space(self):
        """Part 3's follow-up: a worker's terminal as launch labels it (its list's own key, shop#4, and its space in
        shepherdr.task.space) is the agent its task's conversation names, worker:<task key>, in its space."""
        import json
        from unittest import mock
        from shepherdr_task import base
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        with open(os.path.join(d, "shop.json"), "w") as f:
            json.dump({"prefix": "SHOP", "folder": "/w/shop", "tasks": [{"id": 4}]}, f)
        with mock.patch.object(base, "STORE", d):
            got = fan_send.agents_of([{"address": "t-w4", "state": "live", "labels": {
                "shepherdr.task": "shop#4", "shepherdr.task.space": "sp1", "shepherdr.agent": "claude"}}])
        self.assertEqual(got, [{"address": "worker:SHOP-4", "space": "sp1", "task": "SHOP-4", "terminal": "t-w4"}])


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

    def test_an_unrelated_save_after_a_claim_never_types_the_same_words_again(self):
        """Part 2's review (10d part 3): the record was keyed by the whole file's revision, so another save after a
        claim made a new record and the same words went again. Now it is keyed by the setting's own change: the
        revision its value became what it is."""
        self.changed()

        class Died(BaseException):
            pass

        def dies(addr, text, claim):
            self.assertTrue(claim())
            self.sent.append((addr, text))
            raise Died()
        with self.assertRaises(Died):
            self.pass_with(dies)
        self.save(3, 6)   # an unrelated save: the file's revision moves, this setting's value doesn't
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1, "the same change, the same record: never typed twice")
        self.assertIsNone(outbox.state("setting:sp1:review:6", self.store))

    def test_an_unrelated_save_after_it_was_typed_is_nothing_new(self):
        self.save(2, 4)
        self.assistant()
        self.aset.session_note("t5")
        labels = self.terminals["t5"]["labels"]
        old = labels["shepherdr.settings"]   # what it showed before the pass
        self.save(3, 5)
        self.aset.settings_pass({}, {})
        labels["shepherdr.settings"] = old   # the pass died after the typed mark, before its label was saved
        self.save(3, 7)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)

    def test_a_value_learned_through_its_session_hook_makes_the_return_a_new_change(self):
        """The review's third blocker: told 3 rounds, the setting moved to 4 and the Assistant read 4 through its
        session hook (a /clear: no record of it), then back to 3: the Assistant knows 4, so 3 is news again."""
        self.told()   # 3 rounds, typed at revision 5
        self.save(4, 6)
        self.aset.session_note("t5")   # its hook told it 4: its label says so, no record does
        self.save(3, 7)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 2)
        self.assertIn("at most 3 rounds", self.sent[1][1])

    def test_a_value_that_comes_back_is_a_new_change(self):
        self.told()   # 3 rounds, at revision 5
        self.save(4, 6)
        self.aset.settings_pass({}, {})
        self.save(3, 7)
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 3, "3, then 4, then 3 again: each one a change of its own")
        self.assertIn("at most 3 rounds", self.sent[2][1])
        self.assertEqual(outbox.state("setting:sp1:review:7", self.store)["marks"]["assistant:sp1"]["state"], "typed")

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


import test_task_delivery as delivery_tests  # noqa: E402  (its fixture borrowed, never its tests rerun)


class HeadsUps(unittest.TestCase):
    """A worker's heads-up (its base moved and now conflicts, heads_up.py) through the fan-out send, behind
    `settlement` (8j): one record per collision, naming its task's conversation (recorded first if it wasn't), typed
    once through a claimed try; a newer collision before the try supersedes the older. A real throwaway origin, clone
    and worktrees (ParallelCollisions'); the typing and its agent's rest are faked, the store is in memory."""
    P = delivery_tests.ParallelCollisions
    setUp_world, patch, git, write, commit, task, merge_first, move_main = (
        P.setUp, P.patch, P.git, P.write, P.commit, P.task, P.merge_first, P.move_main)

    def setUp(self):
        from unittest import mock
        from shepherdr_task import settlement
        self.setUp_world()
        self.store_c = MemoryConversations()
        self.patch(outbox, "DbFile", lambda folder=None: self.store_c)
        self.on = mock.patch.object(settlement, "on", return_value=True)
        self.on.start()
        self.addCleanup(self.on.stop)
        import shepherdr_task.heads_up as hu
        import shepherdr_task.news as news
        self.hu, self.news, self.sent = hu, news, []
        a, self.b = self.task(1, "A"), self.task(2, "B")
        self.b["space"] = "sp1"
        self.merge_first(a)
        self.patch(hu, "resting", lambda s, t: {"address": "t2"})
        self.typing(lambda addr, text, claim: (claim is None or claim()) and (self.sent.append((addr, text)) or True))

    def typing(self, send):
        self.patch(self.news, "news_send", lambda addr, text, **k: send(addr, text, k.get("claim")))

    def pass_(self):
        self.b["base_moved"] = 1
        self.report = {}
        self.hu.heads_up(self.store, self.b, self.report)

    def records(self):
        return [(mid, env, marks) for mid, env, marks in outbox.of_kind("heads-up", self.store_c)]

    def test_one_record_naming_its_task_typed_once(self):
        self.pass_()
        self.assertEqual(len(self.sent), 1)
        [(mid, env, marks)] = self.records()
        self.assertTrue(mid.startswith("heads-up:SHEP-2:base-moved:"), mid)
        self.assertEqual((env["from"], env["to"], env["re"]), ("shepherdr", ["worker:SHEP-2"], "task:SHEP-2"))
        self.assertEqual((env["payload"]["fact"], env["payload"]["files"]), ("base-moved", ["app.txt"]))
        self.assertEqual(marks, {"worker:SHEP-2": "typed"})
        task = outbox.state("task:SHEP-2", self.store_c)
        self.assertEqual(task["envelope"]["from"], "assistant:sp1", "its conversation recorded first: a task from before")
        self.pass_()
        self.assertEqual(len(self.sent), 1)

    def test_an_early_word_is_a_base_moved_record_typed_once(self):
        """Part 6's review, its third blocker: with settlement on, a clean base move that changed the branch's files is
        recorded as the contract's `base-moved` (its own id) and typed once, never refused as invalid."""
        b = self.b
        self.write(b["worktree"], "app.txt", "title\nA\nend\n")   # B takes main's line: no collision left
        self.commit(b["worktree"], "task 2 takes main's line")
        self.write(self.other, "list.txt", "one\ntwo\nthree\n")
        self.commit(self.other, "Seed the list (#700)")
        self.git(self.other, "push", "-q", "origin", "main")
        self.git(self.main, "fetch", "-q", "origin")
        self.git(b["worktree"], "merge", "-q", "-X", "theirs", "-m", "take main", "origin/main")
        self.write(self.other, "list.txt", "zero\none\ntwo\nthree\n")
        self.commit(self.other, "List starts at zero (#701)")
        self.git(self.other, "push", "-q", "origin", "main")
        self.write(b["worktree"], "list.txt", "one\ntwo\nthree\nfour\n")
        self.commit(b["worktree"], "task 2 adds four")
        self.pass_()
        self.pass_()
        self.assertNotIn("heads_up_error", self.report)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("It still merges cleanly", self.sent[0][1])
        [(mid, env, marks)] = self.records()
        self.assertTrue(mid.startswith("heads-up:SHEP-2:base-overlaps:"), mid)
        self.assertEqual((env["payload"]["fact"], env["payload"]["files"], marks),
                         ("base-moved", ["list.txt"], {"worker:SHEP-2": "typed"}))

    def test_a_pass_that_dies_after_the_paste_never_types_it_again(self):
        class Died(BaseException):
            pass

        def dies(addr, text, claim):
            self.assertTrue(claim())
            self.sent.append((addr, text))
            raise Died()
        self.typing(dies)
        with self.assertRaises(Died):
            self.pass_()
        self.typing(lambda addr, text, claim: (claim is None or claim()) and (self.sent.append((addr, text)) or True))
        self.move_main("Another unrelated one (#524)")   # the same collision, the base moved on
        self.pass_()
        self.assertEqual(len(self.sent), 1, "its claimed try is never typed again on its own")
        [(_, _, marks)] = self.records()
        self.assertEqual(marks, {"worker:SHEP-2": "unknown"})

    def test_a_paste_that_did_not_go_stays_owed(self):
        self.typing(lambda addr, text, claim: claim() and False)
        self.pass_()
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "failed"})
        self.assertTrue(self.b.get("heads_up"), "kept on the task for the next try")
        self.typing(lambda addr, text, claim: claim() and (self.sent.append((addr, text)) or True))
        self.pass_()
        self.assertEqual((len(self.sent), self.records()[0][2]), (1, {"worker:SHEP-2": "typed"}))

    def test_a_newer_collision_before_the_try_supersedes_the_older(self):
        self.typing(lambda addr, text, claim: False)   # the person is typing to it: not now, nothing claimed
        self.pass_()
        self.write(self.b["worktree"], "other.txt", "mine\n")
        self.commit(self.b["worktree"], "task 2 more")
        self.move_main("Touches other.txt again (#525)")
        self.typing(lambda addr, text, claim: claim() and (self.sent.append((addr, text)) or True))
        self.pass_()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("other.txt", self.sent[0][1])
        (old, _, old_marks), (new, env, new_marks) = self.records()
        self.assertEqual((old_marks, new_marks, env["supersedes"]),
                         ({"worker:SHEP-2": "withdrawn"}, {"worker:SHEP-2": "typed"}, old))

    def test_a_collision_that_comes_back_after_it_was_withdrawn_is_told(self):
        """The review's second blocker: a collision queued, superseded by a wider one before any try (withdrawn), then
        back as it was (the worker undid the other file): its old record is withdrawn, never a try, so it is told
        anew, not taken as told."""
        self.typing(lambda addr, text, claim: False)
        self.pass_()
        self.write(self.b["worktree"], "other.txt", "mine\n")
        self.commit(self.b["worktree"], "task 2 more")
        self.move_main("Touches other.txt again (#525)")
        self.pass_()
        self.write(self.b["worktree"], "other.txt", "Touches other.txt again (#525)\n")
        self.commit(self.b["worktree"], "task 2 takes main's other.txt")
        self.typing(lambda addr, text, claim: claim() and (self.sent.append((addr, text)) or True))
        self.pass_()
        self.assertEqual(len(self.sent), 1, "told once, of the collision as it is now")
        self.assertIn("collide with origin/main: app.txt.", self.sent[0][1])
        marks = [m for _, _, m in self.records()]
        self.assertEqual(marks, [{"worker:SHEP-2": "withdrawn"}, {"worker:SHEP-2": "withdrawn"}, {"worker:SHEP-2": "typed"}])

    def test_a_store_read_failing_after_a_claim_never_types_it_again(self):
        """Part 3's review: a pass that died after its claimed paste, then a pass whose store read fails, never falls
        back to typing it the old way: kept on the task until Delivery can read its claim, and then never typed."""
        class Died(BaseException):
            pass

        def dies(addr, text, claim):
            self.assertTrue(claim())
            self.sent.append((addr, text))
            raise Died()
        self.typing(dies)
        with self.assertRaises(Died):
            self.pass_()
        self.typing(lambda addr, text, claim: (claim is None or claim()) and (self.sent.append((addr, text)) or True))
        from unittest import mock
        from shepherdr_task import durable
        with mock.patch.object(outbox, "state", side_effect=durable.SaveError("the store is locked")):
            self.pass_()
        self.assertEqual(len(self.sent), 1, "never typed again while its claim can't be read")
        self.assertTrue(self.b.get("heads_up"), "kept on the task for the next pass")
        self.assertIn("heads_up_error", self.report)
        self.pass_()
        self.assertEqual(len(self.sent), 1, "read again: its claimed try stands")

    def test_a_recorded_hold_holds_the_heads_up_until_its_resume(self):
        """Part 3's review: the contract's held reach governs the send. While a hold on its task's conversation is
        live, the heads-up is recorded and owed, never typed; once resumed, the next pass types it once."""
        from shepherdr_task import task_conversation
        task_conversation.ensure("SHEP-2", self.b, "sp1", storage=self.store_c)
        outbox.deliver("hold:SHEP-2:1", "hold", ["worker:SHEP-2"], re="task:SHEP-2", sender="assistant:sp1",
                       payload={"kind": "landing", "cause": "other", "reason": "Waits for the other task"},
                       storage=self.store_c)
        self.pass_()
        self.assertEqual(self.sent, [], "held: nothing typed")
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "pending"})
        self.assertTrue(self.b.get("heads_up"), "kept on the task for the hold's end")
        outbox.deliver("resume:SHEP-2:1", "resume", ["worker:SHEP-2"], re="task:SHEP-2", sender="shepherdr",
                       payload={"hold": "hold:SHEP-2:1", "reason": "The other task merged"}, storage=self.store_c)
        self.pass_()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "typed"})

    def hold(self):
        from shepherdr_task import task_conversation
        task_conversation.ensure("SHEP-2", self.b, "sp1", storage=self.store_c)
        outbox.deliver("hold:SHEP-2:1", "hold", ["worker:SHEP-2"], re="task:SHEP-2", sender="assistant:sp1",
                       payload={"kind": "landing", "cause": "other", "reason": "Waits for the other task"},
                       storage=self.store_c)

    def test_a_held_heads_up_whose_collision_clears_is_withdrawn(self):
        """Part 4's review: held by a hold, then the worker took main's side (no collision left): its record is
        withdrawn, so the resume after never types a collision that is gone."""
        self.hold()
        self.pass_()
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "pending"})
        self.write(self.b["worktree"], "app.txt", "title\nA\nend\n")
        self.commit(self.b["worktree"], "task 2 takes main's app.txt")
        self.hu.heads_up(self.store, self.b, {})
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "withdrawn"})
        self.assertFalse(self.b.get("heads_up"), "nothing left to tell")
        outbox.deliver("resume:SHEP-2:1", "resume", ["worker:SHEP-2"], re="task:SHEP-2", sender="shepherdr",
                       payload={"hold": "hold:SHEP-2:1", "reason": "The other task merged"}, storage=self.store_c)
        self.hu.heads_up(self.store, self.b, {})
        self.assertEqual(self.sent, [])

    def test_a_git_read_that_fails_never_withdraws_a_held_heads_up(self):
        """The review's blocker: collision() reads a failed git check as no collision. Held, then a pass whose check
        fails while the branch still conflicts: kept owed on its task; once git reads again and the hold ends, typed."""
        self.hold()
        self.pass_()
        real = self.hu.collision
        self.patch(self.hu, "collision", lambda s, t, fetch=False: None)   # merge-tree failed: no answer
        self.hu.heads_up(self.store, self.b, {})
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "pending"}, "never withdrawn on a failed read")
        self.assertTrue(self.b.get("heads_up"), "kept on the task for the next pass")
        self.patch(self.hu, "collision", real)
        outbox.deliver("resume:SHEP-2:1", "resume", ["worker:SHEP-2"], re="task:SHEP-2", sender="shepherdr",
                       payload={"hold": "hold:SHEP-2:1", "reason": "The other task merged"}, storage=self.store_c)
        self.hu.heads_up(self.store, self.b, {})
        self.assertEqual((len(self.sent), self.records()[0][2]), (1, {"worker:SHEP-2": "typed"}))

    def test_a_heads_up_owed_when_its_task_leaves_working_is_withdrawn(self):
        self.typing(lambda addr, text, claim: claim() and False)   # its paste failed: owed
        self.pass_()
        self.b["state"] = "ready"
        self.hu.heads_up(self.store, self.b, {})
        self.assertEqual(self.records()[0][2], {"worker:SHEP-2": "withdrawn"})

    def test_switched_off_records_nothing_and_types_as_before(self):
        self.on.stop()
        from unittest import mock
        from shepherdr_task import settlement
        with mock.patch.object(settlement, "on", return_value=False):
            self.pass_()
        self.on.start()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.records(), [])
        self.assertIsNone(outbox.state("task:SHEP-2", self.store_c))


if __name__ == "__main__":
    unittest.main()
