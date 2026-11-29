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

    def test_the_brief_says_it_only_where_it_is_required(self):
        with mock.patch.object(issue_link, "required", lambda s, t: True):
            self.assertIn("ready refuses a pull request that names none", issue_link.brief_words(S(), {"mode": "worktree"}))
            self.assertEqual(issue_link.brief_words(S(), {"mode": "here"}), "")
        with mock.patch.object(issue_link, "required", lambda s, t: False):
            self.assertEqual(issue_link.brief_words(S(), {"mode": "worktree"}), "")


if __name__ == "__main__":
    unittest.main()
