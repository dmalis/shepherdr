"""Merges use a no-reply author email (dmalis/shepherdr#889).

GitHub's squash merge, given no author, sets the merge commit's author to the account's primary email: on a public repo
that is the developer's personal address on every merge. merge_guard.pr_merge (the one merge path) names the author:
the repo's own `git config user.email` when it is a GitHub no-reply address, else the account's, read through `gh api
user`; with neither, it holds the merge and says why. Every test merges through pr_merge against FakeGitHub (an
in-memory stand-in for the gh call: nothing is merged for real) and reads the merge it was asked for."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import merge_guard  # noqa: E402
import no_base_ci  # noqa: E402  (When main breaks: a base with no CI here; the author itself is under test)


def setUpModule():
    no_base_ci.base_without_ci()


def tearDownModule():
    no_base_ci.restore()

NO_REPLY = re.compile(r"^[^@\s]+@users\.noreply\.github\.com$")
REPO_NO_REPLY = "274254+dev@users.noreply.github.com"
ACCOUNT = {"id": 4242, "login": "octo-dev"}
ACCOUNT_NO_REPLY = "4242+octo-dev@users.noreply.github.com"


class FakeGitHub:
    """gh as the merge guard calls it: `pr view` (the description's issue line), `pr merge` and `api user`."""

    def __init__(self, user=ACCOUNT):
        self.user, self.calls = user, []

    def __call__(self, *args, **kw):
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            return True, "Part of #889", ""
        if args[:2] == ("api", "user"):
            return (True, f"{self.user['id']}+{self.user['login']}@users.noreply.github.com", "") if self.user else (False, "", "HTTP 401: Bad credentials")
        return True, "", ""

    def merges(self):
        return [c for c in self.calls if c[:2] == ("pr", "merge")]


def author_of(merge):
    """The email a `gh pr merge` call names as the merge commit's author (None: it names none)."""
    for i, a in enumerate(merge):
        if a in ("-A", "--author-email"):
            return merge[i + 1]
        if a.startswith("--author-email="):
            return a.split("=", 1)[1]
    return None


class MergeAuthor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        self.task = {"prompt": "Fix it.", "worktree": self.repo, "pr": {"number": 7, "repo": "o/r"}}

    def email(self, value):
        subprocess.run(["git", "-C", self.repo, "config", "user.email", value], check=True)

    def merge(self, gh):
        with mock.patch.object(merge_guard, "hold", lambda t, head, v: None), \
                mock.patch("shepherdr_task.issue_link.required", lambda s, t: False):
            return merge_guard.pr_merge(self.task, "abc", v={"headRefOid": "abc", "statusCheckRollup": []}, call=gh)

    def test_the_repo_s_no_reply_email_is_the_author_and_the_account_is_not_asked(self):
        self.email(REPO_NO_REPLY)
        gh = FakeGitHub()
        ok, err, held = self.merge(gh)
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(author_of(gh.merges()[0]), REPO_NO_REPLY)
        self.assertNotIn(("api", "user"), [c[:2] for c in gh.calls])

    def test_a_personal_repo_email_is_never_the_author_the_account_s_no_reply_is(self):
        self.email("someone@example.com")
        gh = FakeGitHub()
        ok, err, held = self.merge(gh)
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(author_of(gh.merges()[0]), ACCOUNT_NO_REPLY)

    def test_a_repo_with_no_email_takes_the_account_s_no_reply(self):
        gh = FakeGitHub()
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}):
            ok, err, held = self.merge(gh)
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(author_of(gh.merges()[0]), ACCOUNT_NO_REPLY)

    def test_the_merge_head_and_method_are_unchanged(self):
        self.email(REPO_NO_REPLY)
        gh = FakeGitHub()
        self.merge(gh)
        merge = gh.merges()[0]
        self.assertEqual(merge[:6], ("pr", "merge", "7", "--repo", "o/r", "--squash"))
        self.assertEqual(merge[merge.index("--match-head-commit") + 1], "abc")

    def test_with_no_no_reply_address_to_name_the_merge_waits_and_says_why(self):
        """A leak is worse than a wait: GitHub is never asked to merge, and the person sees the cause."""
        self.email("someone@example.com")
        gh = FakeGitHub(user=None)
        ok, err, held = self.merge(gh)
        self.assertEqual((ok, held), (False, True))
        self.assertEqual(gh.merges(), [])
        self.assertIn("no-reply", err)
        self.assertIn("HTTP 401", err)
        from shepherdr_task import commands
        self.assertTrue(commands.merge_waits(err), "a wait, never its agent's merge failure")

    def test_every_merge_it_asks_for_names_a_no_reply_author_email(self):
        """The rule itself: whatever the repo's email is, each merge GitHub is asked for names a no-reply address."""
        for value in (None, REPO_NO_REPLY, "someone@example.com", "x@users.noreply.github.com.evil.example", ""):
            with self.subTest(email=value):
                if value is not None:
                    self.email(value)
                gh = FakeGitHub()
                with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}):
                    self.merge(gh)
                self.assertEqual(len(gh.merges()), 1)
                self.assertRegex(author_of(gh.merges()[0]) or "", NO_REPLY)


if __name__ == "__main__":
    unittest.main()
