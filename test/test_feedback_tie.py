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

    def test_a_merged_pull_request_names_the_task_that_opened_it(self):
        # Feedback 70f62a5fba: a fix already on main was found by its pull request; its task's key only by hand
        self.task_list([{"id": 12, "title": "Show the quoted message", "state": "done",
                         "pr": {"number": 514, "repo": "acme/shep", "url": "https://github.com/acme/shep/pull/514"}}])
        for value in ("#514", "acme/shep#514", "https://github.com/acme/shep/pull/514"):
            with self.subTest(value):
                self.tie("k1", "none")
                code, out = self.tie("k1", value)
                self.assertEqual((code, out["changed"]), (0, True), out)
                f = self.kept()["fixed_by"]
                self.assertEqual(f["task"]["key"], "SHOP-12")
                self.assertNotIn("issue", f, "a pull request's number is never read as an issue's")
                self.assertEqual(self.row()["fixed_by"]["state"], "done")
        # another repo's #514 is no pull request of this task's: read as that repo's issue, as before
        self.tie("k1", "none")
        self.tie("k1", "other/repo#514")
        self.assertEqual(self.kept()["fixed_by"]["issue"]["repo"], "other/repo")
        # a pull request URL no task here opened is refused, never kept as an issue
        code, out = self.tie("k1", "https://github.com/acme/shep/pull/999")
        self.assertNotEqual(code, 0)
        self.assertIn("No task here opened pull request #999", out)

    def test_a_task_set_aside_in_the_archive_is_found_by_its_pull_request(self):
        with open(os.path.join(self.tasks, "shop.json"), "w") as f:
            json.dump({"folder": "/scratch/shop", "prefix": "SHOP", "tasks": [], "archive": True}, f)
        aside = [{"id": 3, "title": "Old fix", "state": "done", "pr": {"number": 77, "repo": "acme/shep"}}]
        with mock.patch.object(store, "set_aside_tasks", lambda path, d: aside):
            code, out = self.tie("k1", "#77")
        self.assertEqual((code, out["changed"]), (0, True), out)
        self.assertEqual(self.kept()["fixed_by"]["task"]["key"], "SHOP-3")

    def test_an_agents_undo_on_a_tied_row_names_the_untie(self):
        # Feedback 88267144bd: a task that tied the wrong row tried --undo (the person's) and found no way back
        self.caller = TASK
        self.tie("k1", "SHOP-12")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t9"}):
            code, out = self.say("--key", "k1", "--undo")
        self.assertNotEqual(code, 0)
        self.assertIn("--key k1 --fixed-by none", out)
        self.assertIn("fixed_by", self.kept(), "nothing changed")
        code, out = self.tie("k1", "none")
        self.assertEqual((code, out["changed"]), (0, True))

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

    def test_ready_reads_an_adopted_pull_requests_issue(self):
        # review round 1: a pull request ready adopted names its issue in its description only: read on GitHub
        with fb.problems() as ps:
            ps["045ddfb0a3"] = {**ps.pop("k1"), "id": "045ddfb0a3"}

        class S:
            loc = {"folder": "/scratch/shop"}

            def ref(self, t):
                return "SHOP-12"

        asked = []

        def gh(*a):
            asked.append(a)
            return True, "Fixes the bubble.\n\nPart of #388\n", ""

        t = {"id": 12, "title": "Show the quoted message", "prompt": "Feedback key 045ddfb0a3",
             "pr": {"number": 41, "repo": "acme/shep"}}
        self.assertEqual(tie.at_ready(S(), t, "acme/shep", gh), ["045ddfb0a3"])
        self.assertEqual(fb.problems_read()["045ddfb0a3"]["fixed_by"]["issue"]["url"], "https://github.com/acme/shep/issues/388")
        self.assertEqual(asked[0][:3], ("pr", "view", "41"))
        # the task names its own issue: GitHub isn't asked
        asked.clear()
        tie.at_ready(S(), {**t, "prompt": "Issues: #370\nFeedback key 045ddfb0a3"}, "acme/shep", gh)
        self.assertEqual(asked, [])

    def test_ready_ties_only_once_its_hand_in_went_through(self):
        # review round 1: after finalize() and its refusals (a pull request naming no issue, a gone worktree), and
        # never when its push or pull request failed; never in ready's way (#370)
        import inspect
        from cmdspace import commands
        src = inspect.getsource(commands.cmd_ready)
        # review round 2: three hand-ins that went through: already merged, nothing to merge and closed alone, a pull request
        # review round 3: each only once the task list saved the hand-in (AfterSave's steps)
        calls = [i for i in range(len(src)) if src.startswith("saved.then.append(lambda: feedback_tie_at_ready(s, t", i)]
        self.assertEqual(len(calls), 3)
        self.assertEqual(src.count("feedback_tie_at_ready("), 3)
        self.assertLess(src.index("raise Fail(refused)"), src.index("saved = AfterSave(open_store(args))"))
        self.assertLess(src.index("with saved as s:"), calls[0])
        self.assertIn("merged=pr_merged", src[calls[0]:calls[0] + 80])  # the final check: a confirmed merged pull request only
        self.assertIn("bool(gone) and", src[calls[0] - 200:calls[0]])
        merged, alone, pr = calls
        self.assertIn('t["merged"] = True', src[src.rindex("if gone is not None", 0, merged):merged])
        self.assertIn('t["closed_alone"] = now(), policy', src[src.rindex("if closes_alone", 0, alone):alone])
        for before in ("msg = finalize(s, t)", "worktree {wt} is gone", 't.pop("ready_base", None)   # dmalis/shepherdr#635: this hand-in went through'):
            self.assertLess(src.index(before), pr, before)
        self.assertIn("READY_BUT", src[pr - 120:pr])
        self.assertIn("except Exception", inspect.getsource(commands.feedback_tie_at_ready))

    def test_after_save_runs_its_steps_only_once_a_real_task_list_saved(self):
        # review round 3: a real task list on disk; its save failing (a full disk) runs no step, nor does an error
        from cmdspace import commands
        from shepherdr_task import durable
        folder = os.path.join(self.dir, "shop")
        os.makedirs(folder)
        loc = store.locate(folder)
        path = store.store_path(loc["folder"])[1]
        with open(path, "w") as f:
            json.dump({"folder": loc["folder"], "prefix": "SHOP", "tasks": [{"id": 12, "title": "Show it", "state": "running"}]}, f)

        def title():
            with open(path) as f:
                return json.load(f)["tasks"][0]["title"]

        def full(st):
            raise durable.NotSaved("Not saved: no space left on the device")
        ran = []
        a = commands.AfterSave(store.Store(loc))
        with self.assertRaises(durable.SaveError):
            with mock.patch.object(store.Store, "save", full):
                with a as s:
                    s.find("12")["title"] = "Renamed"
                    s.dirty = True
                    a.then.append(lambda: ran.append("tie"))
        self.assertEqual((ran, title()), ([], "Show it"))
        b = commands.AfterSave(store.Store(loc))
        with self.assertRaises(KeyError):
            with b as s:
                b.then.append(lambda: ran.append("tie"))
                raise KeyError("refused")
        self.assertEqual(ran, [])
        c = commands.AfterSave(store.Store(loc))
        with c as s:
            s.find("12")["title"] = "Renamed"
            s.dirty = True
            c.then.append(lambda: ran.append("tie"))
        self.assertEqual((ran, title()), (["tie"], "Renamed"))

    def test_a_merged_pull_requests_own_issue_wins_and_a_read_error_stays_with_its_issue(self):
        # review round 3: a merged pull request ready never confirmed: its description's issue, not the brief's
        with fb.problems() as ps:
            ps["045ddfb0a3"] = {**ps.pop("k1"), "id": "045ddfb0a3"}

        class S:
            loc = {"folder": "/scratch/shop"}

            def ref(self, t):
                return "SHOP-12"

        t = {"id": 12, "title": "Show the quoted message", "prompt": "Issues: #389\nFeedback key 045ddfb0a3", "pr": {"number": 12, "repo": "acme/shep"}}
        tie.at_ready(S(), t, "acme/shep", lambda *a: (True, "Part of #388", ""), merged=True)
        self.assertEqual(fb.problems_read()["045ddfb0a3"]["fixed_by"]["issue"]["number"], 388)
        # #388's first read failed; tied to #389 next: the error was #388's, and doesn't follow
        with fb.problems() as ps:
            ps["045ddfb0a3"]["track_error"] = "HTTP 403"
        tie.at_ready(S(), t, "acme/shep", lambda *a: (True, "Part of #388", ""))  # not merged: the task's own #389
        p = fb.problems_read()["045ddfb0a3"]
        self.assertEqual(p["fixed_by"]["issue"]["number"], 389)
        self.assertNotIn("track_error", p)
        # and untied: none comes back
        self.tie("045ddfb0a3", "none")
        self.assertNotIn("track_error", fb.problems_read()["045ddfb0a3"])

    def test_listed_ties_say_whether_their_task_is_done(self):
        # review round 3: an issue may close before its task is done: the page says both
        self.tie("k1", "SHOP-12")
        self.assertFalse(self.row()["fixed_by"]["task"]["done"])
        self.task_list([{"id": 12, "title": "Show the quoted message", "state": "done"}])
        self.assertTrue(self.row()["fixed_by"]["task"]["done"])

    def test_a_failed_github_read_keeps_the_issue_an_earlier_read_confirmed(self):
        # review round 2: an adopted pull request's issue, read once; GitHub refusing the next read changes nothing
        with fb.problems() as ps:
            ps["045ddfb0a3"] = {**ps.pop("k1"), "id": "045ddfb0a3"}

        class S:
            loc = {"folder": "/scratch/shop"}

            def ref(self, t):
                return "SHOP-12"

        t = {"id": 12, "title": "Show the quoted message", "prompt": "Feedback key 045ddfb0a3", "pr": {"number": 41, "repo": "acme/shep"}}
        tie.at_ready(S(), t, "acme/shep", lambda *a: (True, "Part of #388", ""))
        self.assertEqual(tie.at_ready(S(), t, "acme/shep", lambda *a: (False, "", "API rate limit exceeded")), [])
        self.assertEqual(fb.problems_read()["045ddfb0a3"]["fixed_by"]["issue"]["number"], 388)
        # a read that went through and names none: tied to the task alone
        tie.at_ready(S(), t, "acme/shep", lambda *a: (True, "No issue here", ""))
        self.assertNotIn("issue", fb.problems_read()["045ddfb0a3"]["fixed_by"])

    # ---- came back: Still broken, and Triage's copies --------------------------------------------------

    def test_still_broken_ends_the_tie(self):
        # review round 1: Still broken (feedback_ship.back) brings it back under Found untied, for Triage again
        import shepherdr_task.feedback_ship as ship
        p = {"id": "k1", "line": LINE, "state": "found", "at": 1,
             "fixed_by": {"issue": {"repo": "acme/shep", "number": 9, "url": "https://github.com/acme/shep/issues/9"}, "at": 1, "by": "chat"},
             "outcome": {"url": "https://github.com/acme/shep/issues/9", "state": "closed", "reason": "completed"}}
        out = ship.back(p, "broken", "b1")
        self.assertNotIn("fixed_by", out)
        self.assertEqual(out["tied_before"][-1]["ended"], "broken")
        self.assertEqual((out["state"], out["back"]["why"]), ("found", "broken"))
        self.assertFalse(tie.holds(out))
        self.assertTrue(tp.eligible(out))

    def test_a_copy_untied_on_its_machine_is_found_again_on_the_hub(self):
        # review round 1: another machine's row tied there, then untied: the hub's copy follows it, its own record kept
        import shepherdr_task.triage as tri
        p = mock.patch.object(tri, "RECORD", os.path.join(self.dir, ".triage.json"))
        p.start()
        self.addCleanup(p.stop)
        there = os.path.join(self.dir, "there.json")
        row = {"id": "r1", "line": "Remote problem", "state": "found", "space": "sp", "at": 1}

        def sync(r):
            with open(there, "w") as f:
                json.dump({"mini": [r]}, f)
            tp.copy_in(there)
            with tp.Copies() as cs:
                return dict(cs["mini:r1"])

        self.assertNotIn("there_done", sync(row))
        with tp.Copies() as cs:
            cs["mini:r1"]["draft"] = {"rev": 1}  # the hub's own record
        self.assertTrue(sync({**row, "fixed_by": {"task": {"key": "X-1"}, "state": "fixing"}}).get("there_done"))
        c = sync(row)
        self.assertNotIn("there_done", c)
        self.assertEqual(c["draft"], {"rev": 1})
        self.assertTrue(tp.eligible(c))
        # filed there stays done on the hub
        self.assertTrue(sync({**row, "state": "filed"}).get("there_done"))


if __name__ == "__main__":
    unittest.main()
