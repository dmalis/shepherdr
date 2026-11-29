"""A task's issues carried into its pull request (dmalis/shepherdr#298, #347; herdr_task/issue_link.py), and a repo
that requires one refusing a pull request that names none (feedback a76d11cd87). gh is faked; nothing real runs."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "fork"))

from herdr_task import github, issue_link  # noqa: E402
from herdr_task.base import Fail  # noqa: E402
from sync import issues as install  # noqa: E402  (the install's own reader, fork/sync/issues.py)

REPO = "dmalis/shepherdr"
BRIEF = ("Issues: #298 #347.\n\nCarry the task's issue into the PR (#298 #347). The C0 split PR (#514) named no issue; "
         "see https://github.com/dmalis/shepherdr/pull/514.")


class S:
    """The store, as pr_body and refusal read it."""
    loc = {"folder": "/repo"}

    def ref(self, t):
        return "SD-1"


class FakeGh:
    """gh pr view/edit on one pull request's body."""

    def __init__(self, body="", edit_ok=True):
        self.body, self.edit_ok, self.calls = body, edit_ok, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            return True, self.body, ""
        if args[:2] == ("pr", "edit"):
            if not self.edit_ok:
                return False, "", "HTTP 502"
            self.body = args[args.index("--body") + 1]
            return True, "", ""
        return False, "", "unexpected"


class Issues(unittest.TestCase):
    def test_only_the_brief_s_issues_line(self):
        self.assertEqual(issue_link.issues_of({"prompt": BRIEF}, REPO), [298, 347])
        for line in ("- **Issues:** #12, dmalis/shepherdr#13", "Issue: https://github.com/dmalis/shepherdr/issues/14"):
            self.assertTrue(issue_link.issues_of({"prompt": "Fix it.\n" + line}, REPO))
        self.assertEqual(issue_link.issues_of({"prompt": "Like #200 did, fix the login."}, REPO), [])
        self.assertEqual(issue_link.issues_of({"prompt": "Issues: other/repo#5"}, REPO), [])

    def test_ready_s_issue_replaces_the_brief_s(self):
        t = {"prompt": BRIEF}
        issue_link.take(t, ["#298", "12,13"])
        self.assertEqual(issue_link.issues_of(t, REPO), [12, 13, 298])
        issue_link.take(t, [""])
        self.assertEqual(issue_link.issues_of(t, REPO), [])
        issue_link.take(t, None)  # not given: kept
        self.assertEqual(t["issues"], [])
        with self.assertRaisesRegex(Fail, "issue's number"):
            issue_link.take(t, ["login"])

    def test_the_triage_fix_s_issue_counts(self):
        t = {"prompt": "Fix it.", "triage_fix": {"repo": REPO, "issue": 41}}  # triage_fix.LINK
        self.assertEqual(issue_link.issues_of(t, REPO), [41])


class Body(unittest.TestCase):
    def body(self, t, summary="The login works"):
        return github.pr_body(S(), {"title": "Fix", **t}, summary, REPO)

    def test_shepherdr_s_own_description_names_them_on_top_and_the_install_reads_them(self):
        body = self.body({"prompt": BRIEF})
        self.assertTrue(body.startswith(github.MARK_START + "\nPart of #298\nPart of #347\n\n## Summary"), body)
        self.assertEqual(install.body_part_of(body), {298, 347})
        self.assertEqual(issue_link.named_in(body), {298, 347})

    def test_no_issue_no_change(self):
        self.assertEqual(self.body({"prompt": "Fix it."}), github.MARK_START + "\n## Summary\n\nThe login works\n" + github.MARK_END)

    def test_an_agent_s_own_description_gets_only_the_lines_it_lacks(self):
        t = {"prompt": BRIEF, "pr_body": "Part of #298\n\nThe login works."}
        self.assertEqual(self.body(t), "Part of #347\n\nPart of #298\n\nThe login works.")
        # one inside a code block is no link: added on top, outside any block, where every reader agrees
        t["pr_body"] = "````\n```\nPart of #347\n````"
        body = self.body(t)
        self.assertEqual(install.body_part_of(body), {298, 347})
        self.assertEqual(issue_link.named_in(body), {298, 347})


class OpenPullRequest(unittest.TestCase):
    def test_a_person_s_description_gets_the_missing_line_once(self):
        gh = FakeGh("Written by hand.")
        t = {"prompt": BRIEF, "pr": {"number": 7, "repo": REPO}}
        issue_link.ensure(t, REPO, gh)
        self.assertEqual(gh.body, "Part of #298\nPart of #347\n\nWritten by hand.")
        self.assertIn("edited", t["pr"])  # the merge guard knows a check on `edited` starts again
        issue_link.ensure(t, REPO, gh)
        self.assertEqual([c[:2] for c in gh.calls], [("pr", "view"), ("pr", "edit"), ("pr", "view")])

    def test_nothing_read_without_issues(self):
        gh = FakeGh()
        issue_link.ensure({"prompt": "Fix it.", "pr": {"number": 7}}, REPO, gh)
        self.assertEqual(gh.calls, [])

    def test_a_failed_edit_is_said(self):
        with self.assertRaisesRegex(Fail, r"Couldn't add Part of #298, Part of #347 to pull request #7"):
            issue_link.ensure({"prompt": BRIEF, "pr": {"number": 7}}, REPO, FakeGh("x", edit_ok=False))

    def test_a_link_it_couldn_t_add_holds_every_merge_until_it_is_there(self):
        """A4 review: the edit failed, ready said so, and Accept merged it unlinked. merge_guard.pr_merge (every merge)
        asks merge_hold first: it tries again, waits while GitHub refuses, and lets it merge once the line is there."""
        from herdr_task import merge_guard
        t = {"prompt": "Issues: #298", "pr": {"number": 7, "repo": REPO}}
        down = FakeGh("x", edit_ok=False)
        with self.assertRaises(Fail):
            issue_link.ensure(t, REPO, down)
        self.assertEqual(t["link_missing"], ["Part of #298"])
        ok, err, held = merge_guard.pr_merge(t, "abc", call=down)
        self.assertEqual((ok, held), (False, True))
        self.assertTrue(issue_link.waits(err) and err.startswith("Couldn't reach"), err)  # a wait on every merge path
        self.assertEqual([c[:2] for c in down.calls][-2:], [("pr", "view"), ("pr", "edit")])  # tried again
        up = FakeGh("x")
        self.assertEqual(issue_link.merge_hold(t, up), (None, True))  # it edited: the merge reads GitHub fresh
        self.assertNotIn("link_missing", t)
        self.assertTrue(up.body.startswith("Part of #298\n"))
        self.assertEqual(issue_link.merge_hold(t, up), (None, False))  # nothing missing: nothing read
        self.assertFalse(issue_link.waits("Checks are still running."))

    def test_unconfirmed_until_github_shows_it(self):
        """Final check: a request limit on ready's first read of its open pull request kept ensure() from running, so
        nothing was missing and it merged unlinked. Ready marks the lines missing before it pushes; only GitHub showing
        them (or ready opening the pull request with them) clears it."""
        t = {"prompt": "Issues: #298", "pr": {"number": 7, "repo": REPO}}
        issue_link.pending(t, REPO)
        self.assertEqual(t["link_missing"], ["Part of #298"])
        held, _ = issue_link.merge_hold(t, lambda *a: (False, "", "API rate limit exceeded"))
        self.assertTrue(issue_link.waits(held), held)
        there = FakeGh("Part of #298\n\nBy hand.")
        self.assertEqual(issue_link.merge_hold(t, there), (None, False))  # already there: no edit
        self.assertEqual([c[:2] for c in there.calls], [("pr", "view")])
        t2 = {"prompt": "Issues: #298"}
        issue_link.pending(t2, REPO)
        issue_link.opened(t2)
        self.assertNotIn("link_missing", t2)
        t3 = {"prompt": "Fix it."}
        issue_link.pending(t3, REPO)
        self.assertNotIn("link_missing", t3)

    def test_an_agent_s_own_body_links_count_and_must_reach_github(self):
        """Final check: --pr-body said Part of #298 for a task naming none, its edit failed, and it merged unlinked: the
        lines an agent's own description names are the task's too, so the guard confirms them on GitHub."""
        t = {"prompt": "Fix it.", "pr_body": "Part of #298\n\nProse.", "pr": {"number": 7, "repo": REPO}}
        self.assertEqual(issue_link.issues_of(t, REPO), [298])
        issue_link.pending(t, REPO)
        held, _ = issue_link.merge_hold(t, FakeGh("Old prose, no link.", edit_ok=False))
        self.assertTrue(issue_link.waits(held), held)

    def test_lines_still_owed_outlast_a_narrower_task(self):
        """Round 2: #7 pending, then the task named none (a refused ready's --issue ""): the guard dropped #7 without
        reading and merged it unlinked. What the last ready asked for holds until GitHub shows it."""
        t = {"prompt": "Fix it.", "issues": [7], "pr": {"number": 3, "repo": REPO}}
        issue_link.pending(t, REPO)
        t["issues"] = []
        held, _ = issue_link.merge_hold(t, FakeGh("No link.", edit_ok=False))
        self.assertTrue(issue_link.waits(held), held)
        self.assertEqual(t["link_missing"], ["Part of #7"])
        there = FakeGh("No link.")
        self.assertEqual(issue_link.merge_hold(t, there), (None, True))
        self.assertNotIn("link_missing", t)
        issue_link.pending(t, REPO)  # a ready that went through, naming none: nothing owed any more
        self.assertNotIn("link_missing", t)

    def test_a_refused_ready_puts_its_issues_back(self):
        t = {"issues": [7]}
        issue_link.take(t, [""])()
        self.assertEqual(t["issues"], [7])
        t = {}
        issue_link.take(t, ["12"])()
        self.assertNotIn("issues", t)
        self.assertIsNone(issue_link.take(t, None))

    def test_a_failed_edit_takes_it_out_of_the_merge_queue(self):
        """Round 2: queued, then the edit failed at the same commit: GitHub's queue would merge it without the guard."""
        t = {"issues": [7], "pr": {"number": 3, "repo": REPO}, "merge_queued": 1}
        entry = {"in": True, "auto": False, "id": "PR_3"}
        with mock.patch("herdr_task.github.queue_entry", lambda task: entry), \
                mock.patch("herdr_task.github.unqueue", lambda q: (True, None)):
            with self.assertRaises(issue_link.Fail) as e:
                issue_link.ensure(t, REPO, FakeGh("No link.", edit_ok=False))
        self.assertNotIn("merge_queued", t)
        self.assertNotIn("merge queue", str(e.exception))
        t["merge_queued"] = 1
        with mock.patch("herdr_task.github.queue_entry", lambda task: None):
            with self.assertRaises(issue_link.Fail) as e:
                issue_link.ensure(t, REPO, FakeGh("No link.", edit_ok=False))
        self.assertIn("still be in GitHub's merge queue", str(e.exception))
        self.assertEqual(t["merge_queued"], 1)
        with mock.patch("herdr_task.github.queue_entry", lambda task: entry), \
                mock.patch("herdr_task.github.unqueue", lambda q: (True, None)):
            self.assertTrue(issue_link.link_pass(t, FakeGh("No link.", edit_ok=False)))
        self.assertNotIn("merge_queued", t)
        t["merge_queued"] = 1
        self.assertFalse(issue_link.link_pass(t, FakeGh("No link.")))  # added now: it stays queued
        self.assertEqual(t["merge_queued"], 1)

    def test_a_queue_herdr_wasn_t_told_of_is_asked_too(self):
        """Round 3: queued on GitHub by hand (no merge_queued here): GitHub is asked anyway and it leaves the queue.
        Round 4: a merge from outside Herdr is never made Herdr's own (it could pass Ask or a risk hold); Herdr's own
        (merge_queued) comes back as a push's dequeue does, never past a risk hold."""
        t = {"issues": [7], "pr": {"number": 3, "repo": REPO}, "link_missing": ["Part of #7"]}
        took = []
        with mock.patch("herdr_task.github.queue_entry", lambda task: {"in": False, "auto": True, "id": "PR_3"}), \
                mock.patch("herdr_task.github.unqueue", lambda q: (took.append(q["id"]), (True, None))[1]):
            self.assertTrue(issue_link.link_pass(t, FakeGh("No link.", edit_ok=False)))
        self.assertEqual((took, t.get("auto_merge"), t.get("dequeued")), (["PR_3"], None, None))
        with mock.patch("herdr_task.github.queue_entry", lambda task: {"in": True, "auto": False, "id": "PR_3"}), \
                mock.patch("herdr_task.github.unqueue", lambda q: (True, None)):
            issue_link.out_of_queue(dict(t, merge_queued=1, risk_held=True))
            mine = dict(t, merge_queued=1)
            issue_link.out_of_queue(mine)
            t["auto_merge"], t["merge_queued"] = "auto", 1
            issue_link.out_of_queue(t)
        self.assertEqual((mine["auto_merge"], bool(mine["dequeued"])), ("checks", True))
        held = dict(t, merge_queued=1, risk_held=True)
        held.pop("auto_merge")
        with mock.patch("herdr_task.github.queue_entry", lambda task: {"in": True, "auto": False, "id": "PR_3"}), \
                mock.patch("herdr_task.github.unqueue", lambda q: (True, None)):
            issue_link.out_of_queue(held)
        self.assertNotIn("auto_merge", held)  # a risk the person hasn't seen: never merged by itself
        self.assertEqual(t["auto_merge"], "auto")  # Merge on its own stays as it was

    def test_a_link_github_won_t_take_never_fails_ready(self):
        """Round 4: ready stopped at a failed edit before its merge policy and risk hold; now it goes through, the line
        owed (the merge guard holds every merge), and says so."""
        t = {"issues": [7], "pr": {"number": 3, "repo": REPO}, "link_missing": ["Part of #7"]}
        with mock.patch("herdr_task.github.queue_entry", lambda task: {"in": False, "auto": False, "id": "PR_3"}):
            self.assertFalse(issue_link.try_ensure(t, REPO, FakeGh("No link.", edit_ok=False)))
        self.assertEqual(t["link_missing"], ["Part of #7"])
        self.assertIn("GitHub doesn't show Part of #7 on its pull request yet", issue_link.ready_words(t))
        self.assertTrue(issue_link.try_ensure(t, REPO, FakeGh("No link.")))
        self.assertEqual(issue_link.ready_words(t), "")
        with mock.patch("herdr_task.github.queue_entry", lambda task: {"in": False, "auto": False, "id": "PR_3"}):
            self.assertEqual(issue_link.out_of_queue({"pr": {"number": 3, "repo": REPO}}), (True, None))

    def test_the_failed_ready_s_attention_goes_once_the_link_is_there(self):
        """Round 3: a failed ready's "Couldn't add" attention kept the tick from merging an accepted pull request."""
        t = {"issues": [7], "pr": {"number": 3, "repo": REPO}, "link_missing": ["Part of #7"],
             "attention": "Couldn't add Part of #7 to pull request #3's description (HTTP 503)", "attention_at": 1}
        self.assertFalse(issue_link.link_pass(t, FakeGh("No link.")))
        self.assertEqual({k for k in ("attention", "attention_at", "link_missing") if k in t}, set())
        t = {"issues": [7], "pr": {"number": 3, "repo": REPO}, "link_missing": ["Part of #7"], "attention": "A check failed."}
        issue_link.link_pass(t, FakeGh("No link."))
        self.assertEqual(t["attention"], "A check failed.")  # anything else stays


class Required(unittest.TestCase):
    def refusal(self, t, on=True, gh=None):
        with mock.patch.object(issue_link, "required", lambda s, t: on):
            return issue_link.refusal(S(), t, REPO, "/repo", gh or FakeGh())

    def test_off_by_default_nothing_changes(self):
        self.assertIsNone(self.refusal({"prompt": "Fix it."}, on=False))
        with mock.patch("herdr_task.settings.settings_for", lambda s, space=None: {"tasks": {}}):
            self.assertFalse(issue_link.required(S(), {}))
        with mock.patch("herdr_task.settings.settings_for", lambda s, space=None: {"tasks": {"issue_required": True}}):
            self.assertTrue(issue_link.required(S(), {}))

    def test_a_task_naming_none_is_refused_with_how(self):
        said = self.refusal({"prompt": "Fix it."})
        self.assertIn("ready again with --issue <its number>", said)
        self.assertIn("herdr-task triage gate --folder /repo", said)
        self.assertIn("Nothing was pushed.", said)

    def test_any_named_issue_passes(self):
        self.assertIsNone(self.refusal({"prompt": BRIEF}))
        self.assertIsNone(self.refusal({"prompt": "Fix it.", "issues": [5]}))
        self.assertIsNone(self.refusal({"prompt": "Fix it.", "pr_body": "Part of #5"}))
        self.assertIsNone(self.refusal({"prompt": "Fix it.", "pr": {"number": 7}}, gh=FakeGh("Part of #9")))
        self.assertTrue(self.refusal({"prompt": "Fix it.", "pr": {"number": 7}}, gh=FakeGh("No link")))

    def test_what_ready_will_write_decides_not_the_old_description(self):
        """A4 review: an open pull request said Part of #9, the agent's --pr-body replaced it with prose, and the check
        had read the old one. Now the description ready leaves is checked: its --pr-body, else the open one with
        Shepherdr's own marked part written again."""
        pr = {"number": 7, "repo": REPO}
        self.assertTrue(self.refusal({"prompt": "Fix it.", "pr": pr, "pr_body": "Prose only."}, gh=FakeGh("Part of #9")))
        ours = f"{github.MARK_START}\nPart of #9\n\n## Summary\n\nOld\n{github.MARK_END}"
        self.assertTrue(self.refusal({"prompt": "Fix it.", "pr": pr}, gh=FakeGh(ours)))
        self.assertIsNone(self.refusal({"prompt": "Fix it.", "pr": pr}, gh=FakeGh("Part of #9\n\n" + ours)))

    def test_on_for_a_repo_in_the_settings_file(self):
        """The fork turns it on for its own repo only: settings.json's repos.<folder>.tasks.issue_required (the
        hierarchy every task setting uses), read as ready reads it; another repo stays off."""
        import json
        import tempfile
        from herdr_task import settings
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.json")
            with open(path, "w") as f:
                json.dump({"repos": {"/repo": {"tasks": {"issue_required": True}}}}, f)
            with mock.patch.object(settings, "SETTINGS", path):
                self.assertTrue(issue_link.required(S(), {}))
                other = S()
                other.loc = {"folder": "/other"}
                self.assertFalse(issue_link.required(other, {}))

    def test_the_brief_says_it_only_where_it_is_required(self):
        with mock.patch.object(issue_link, "required", lambda s, t: True):
            self.assertIn("ready refuses a pull request that names none", issue_link.brief_words(S(), {"mode": "worktree"}))
            self.assertEqual(issue_link.brief_words(S(), {"mode": "here"}), "")
        with mock.patch.object(issue_link, "required", lambda s, t: False):
            self.assertEqual(issue_link.brief_words(S(), {"mode": "worktree"}), "")


if __name__ == "__main__":
    unittest.main()
