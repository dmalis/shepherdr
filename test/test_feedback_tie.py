"""A Feedback row a task fixes leaves Found by itself (dmalis/shepherdr#370). `shepherdr-task feedback --key K --fixed-by
<#n | owner/name#n | issue URL | task key | none>` ties a kept problem to the work that fixes it: refused for a key that
isn't kept, a task that isn't here, or a row filed or said no to; the same tie again changes nothing. A tied row leaves
the Assistant's offers and Triage's posts, its --list --all row says how far its fix is (fixing, open, done; a task
deleted holds nothing), its issue is followed on GitHub as a filed one's is, and a new report once its fix is done
unties it and brings it back under Found for Triage (the fix didn't hold). Ready ties the keys its brief names.
Slice 1's throwaway store and settings (test_feedback_found.World), a throwaway task list. Made-up names only."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import unittest
from unittest import mock

from test_feedback_found import TASK, World, fb  # noqa: E402  (World has no tests of its own: none run twice)
import shepherdr_task.feedback_tie as tie  # noqa: E402
import shepherdr_task.feedback_track as ft  # noqa: E402
import shepherdr_task.store as store  # noqa: E402
import shepherdr_task.triage_publish as tp  # noqa: E402

ASSISTANT = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": "claude"}, "name": "assistant"}
LINE = "The reply bubble doesn't show which message it answers"


class Tied(World):
    def setUp(self):
        super().setUp()
        self.tasks = os.path.join(self.dir, "tasks")
        os.makedirs(self.tasks)
        p = mock.patch.object(store, "STORE", self.tasks)
        p.start()
        self.addCleanup(p.stop)
        self.task_list([{"id": 12, "title": "Show the quoted message", "state": "running"}])
        self.settings({"here": "vm-test", "everywhere": {"agents": {"feedback_repo": "acme/shep"}}})
        self.seed({"k1": {"id": "k1", "line": LINE, "state": "found", "space": "sp1", "at": 1,
                          "reports": [{"at": 1, "space": "sp1", "line": LINE}]},
                   "k2": {"id": "k2", "line": "Filed already", "state": "filed", "space": "sp1", "at": 1,
                          "url": "https://github.com/acme/shep/issues/9"}})
        self.caller = ASSISTANT

    def task_list(self, tasks):
        with open(os.path.join(self.tasks, "shop.json"), "w") as f:
            json.dump({"folder": "/scratch/shop", "prefix": "SHOP", "tasks": tasks}, f)

    def tie(self, key, value):
        code, out = self.say("--key", key, "--fixed-by", value, "--json")
        return code, (json.loads(out) if code == 0 else out)

    def row(self, key="k1"):
        return next(r for r in self.listed() if r["id"] == key)

    def kept(self, key="k1"):
        return fb.problems_read()[key]

    # ---- the command ------------------------------------------------------------------------------

    def test_refused_for_a_key_not_kept_a_task_not_here_or_words(self):
        code, out = self.tie("nope", "SHOP-12")
        self.assertNotEqual(code, 0)
        self.assertIn("No problem nope", out)
        code, out = self.tie("k1", "SHOP-99")
        self.assertNotEqual(code, 0)
        self.assertIn("No task SHOP-99", out)
        code, out = self.tie("k1", "the login task")
        self.assertNotEqual(code, 0)
        self.assertNotIn("fixed_by", self.kept())

    def test_a_filed_row_is_refused(self):
        code, out = self.tie("k2", "SHOP-12")
        self.assertEqual(code, 0)
        self.assertEqual((out["changed"], out["why"]), (False, "filed"))
        self.assertNotIn("fixed_by", self.kept("k2"))

    def test_tied_to_a_task_once_then_the_same_again_changes_nothing(self):
        code, out = self.tie("k1", "shop-12")
        self.assertEqual((code, out["changed"]), (0, True))
        f = self.kept()["fixed_by"]
        self.assertEqual(f["task"], {"key": "SHOP-12", "title": "Show the quoted message", "folder": "/scratch/shop"})
        self.assertEqual(f["by"], "chat")
        before = self.raw()
        code, out = self.tie("k1", "SHOP-12")
        self.assertEqual((code, out["changed"], out["why"]), (0, False, "same"))
        self.assertEqual(self.raw(), before)

    def test_a_tied_row_leaves_the_offers_and_triage_and_says_how_far_it_is(self):
        self.assertTrue(tp.eligible(self.kept()))
        self.tie("k1", "SHOP-12")
        self.assertEqual(self.row()["fixed_by"]["state"], "fixing")
        code, out = self.say("--list", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual([r["key"] for r in json.loads(out)], [])
        self.assertFalse(tp.eligible(self.kept()))
        self.task_list([{"id": 12, "title": "Show the quoted message (renamed)", "state": "done"}])
        r = self.row()
        self.assertEqual(r["fixed_by"]["state"], "done")
        self.assertEqual(r["fixed_by"]["task"]["title"], "Show the quoted message (renamed)")
        self.assertFalse(tp.eligible(self.kept()))

    def test_a_task_deleted_or_archived_unfinished_holds_nothing(self):
        self.tie("k1", "SHOP-12")
        self.task_list([{"id": 12, "title": "Show the quoted message", "state": "running", "archived": True}])
        self.assertEqual(self.row()["fixed_by"]["state"], "gone")
        self.assertTrue(tp.eligible(self.kept()))
        self.task_list([])
        self.assertEqual(self.row()["fixed_by"]["state"], "gone")
        self.assertTrue(tp.eligible(self.kept()))

    def test_none_unties_it(self):
        self.tie("k1", "SHOP-12")
        code, out = self.tie("k1", "none")
        self.assertEqual((code, out["changed"]), (0, True))
        self.assertNotIn("fixed_by", self.kept())
        self.assertTrue(tp.eligible(self.kept()))
        self.assertEqual(self.tie("k1", "none")[1]["changed"], False)

    def test_tied_to_an_issue_it_is_followed_on_github(self):
        for value in ("#370", "370", "acme/shep#370", "https://github.com/acme/shep/issues/370"):
            self.tie("k1", "none")
            code, out = self.tie("k1", value)
            self.assertEqual((code, out["changed"]), (0, True), value)
            self.assertEqual(self.kept()["fixed_by"]["issue"], {"repo": "acme/shep", "number": 370, "url": "https://github.com/acme/shep/issues/370"})
        p = self.kept()
        self.assertEqual(ft.issue_of(p), ("acme/shep", 370, "https://github.com/acme/shep/issues/370"))
        self.assertTrue(ft.followed(p))
        self.assertEqual(self.row()["fixed_by"]["state"], "open")
        # GitHub says it closed: done, and the row still waits for nothing
        with fb.problems() as ps:
            ps["k1"]["outcome"] = {"url": "https://github.com/acme/shep/issues/370", "issue": "acme/shep#370", "state": "closed",
                                   "reason": "completed", "checked_at": 5}
        self.assertEqual(self.row()["fixed_by"]["state"], "done")
        self.assertFalse(tp.eligible(self.kept()))

    def test_an_earlier_rounds_issue_read_is_set_aside_and_comes_back_untied(self):
        old = {"url": "https://github.com/acme/shep/issues/5", "issue": "acme/shep#5", "state": "closed", "reason": "completed", "checked_at": 2}
        with fb.problems() as ps:
            ps["k1"]["outcome"] = old
        self.tie("k1", "#370")
        self.assertNotIn("outcome", self.kept())
        self.tie("k1", "none")
        self.assertEqual(self.kept()["outcome"], old)

    # ---- the Assistant's condition: a report after its fix goes to Triage as usual -----------------

    def report(self):
        self.caller = TASK
        code, out = self.say(LINE, "--details", "it happened again", "--json")
        self.assertEqual(code, 0, out)

    def test_a_report_while_its_task_still_works_on_it_stays_tied(self):
        self.tie("k1", "SHOP-12")
        self.report()
        p = self.kept()
        self.assertEqual(p["fixed_by"]["task"]["key"], "SHOP-12")
        self.assertEqual(p["count"], 2)  # kept, and nothing sent to its Assistant
        self.assertEqual(self.held, [])
        self.assertFalse(tp.eligible(p))

    def test_a_report_after_its_task_is_done_brings_it_back_for_triage(self):
        self.tie("k1", "SHOP-12")
        self.task_list([{"id": 12, "title": "Show the quoted message", "state": "done"}])
        self.report()
        p = self.kept()
        self.assertNotIn("fixed_by", p)
        self.assertEqual(p["state"], "telling")  # under Found, and its Assistant hears of it as of any new report
        self.assertEqual(self.held[-1][0], "t5")
        self.assertEqual(p["back"]["why"], "reported")
        self.assertEqual(p["tied_before"][0]["task"]["key"], "SHOP-12")
        self.assertEqual(p["tied_before"][0]["ended"], "reported")
        self.assertTrue(tp.eligible(p))
        self.assertNotIn("fixed_by", self.row())

    def test_a_report_after_its_issue_closed_brings_it_back_with_that_issue(self):
        self.tie("k1", "#370")
        with fb.problems() as ps:
            ps["k1"]["outcome"] = {"url": "https://github.com/acme/shep/issues/370", "issue": "acme/shep#370", "state": "closed",
                                   "reason": "completed", "checked_at": 5}
        self.report()
        p = self.kept()
        self.assertNotIn("fixed_by", p)
        self.assertEqual(p["back"], {**p["back"], "why": "reported", "issue": "https://github.com/acme/shep/issues/370"})
        self.assertTrue(tp.eligible(p))

    # ---- ready -------------------------------------------------------------------------------------

    def test_ready_ties_the_keys_its_brief_names(self):
        self.assertEqual(tie.brief_keys("Fix it.\nFeedback keys: 045ddfb0a3, 023607e147\nrun shepherdr-task feedback --key aaaaaaaaaa --fixed-by x\n"
                                        "a commit 1234567890abcdef and 0123456789 elsewhere"),
                         ["045ddfb0a3", "023607e147", "aaaaaaaaaa"])
        with fb.problems() as ps:
            ps["045ddfb0a3"] = {**ps.pop("k1"), "id": "045ddfb0a3"}
            ps["023607e147"] = {"id": "023607e147", "line": "Tied to other work", "state": "found", "at": 1,
                                "fixed_by": {"task": {"key": "SHOP-1", "title": "Other", "folder": "/scratch/shop"}, "at": 1, "by": "chat"}}

        class S:
            loc = {"folder": "/scratch/shop"}

            def ref(self, t):
                return "SHOP-12"

        t = {"id": 12, "title": "Show the quoted message", "prompt": "Issues: #370\nFeedback key 045ddfb0a3, 023607e147 and ffffffffff"}
        self.assertEqual(tie.at_ready(S(), t, "acme/shep"), ["045ddfb0a3"])
        f = fb.problems_read()["045ddfb0a3"]["fixed_by"]
        self.assertEqual((f["task"]["key"], f["issue"]["number"], f["by"]), ("SHOP-12", 370, "ready"))
        self.assertEqual(fb.problems_read()["023607e147"]["fixed_by"]["task"]["key"], "SHOP-1")  # the Assistant's call stands
        self.assertEqual(tie.at_ready(S(), t, "acme/shep"), [])  # again: nothing changes
        # two issues: tied to the task alone
        t2 = {**t, "prompt": "Issues: #370 #371\nFeedback key 045ddfb0a3"}
        tie.at_ready(S(), {**t2}, "acme/shep")
        self.assertNotIn("issue", fb.problems_read()["045ddfb0a3"]["fixed_by"])

    def test_ready_calls_it_once_refusals_are_past(self):
        # the seam: ready's hand-in ties the brief's keys after its refusals, never in their way (#370)
        import inspect
        import shepherdr_task.commands as commands
        src = inspect.getsource(commands.cmd_ready)
        at = src.index("at_ready(s, t, github(s))")
        self.assertLess(src.index("raise Fail(refused)"), at)
        self.assertIn("except Exception", src[at:at + 300])


if __name__ == "__main__":
    unittest.main()
