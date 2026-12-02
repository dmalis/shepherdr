"""Merges use a no-reply author email (dmalis/shepherdr#889).

GitHub's squash merge, given no author, sets the merge commit's author to the account's primary email: on a public repo
that is the developer's personal address on every merge. merge_guard.pr_merge (the one merge path) names the author:
the repo's own `git config user.email` when it is a GitHub no-reply address, else the account's, read through `gh api
user`; with neither, it holds the merge and says why. Every test merges through pr_merge against FakeGitHub (an
x and reads the merge it was asked for."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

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
from memory_ports import MemoryForge  # noqa: E402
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
    """gh as the merge guard calls it besides the merge: `pr view` (the description's issue line) and `api user`."""

    def __init__(self, user=ACCOUNT):
        self.user, self.calls = user, []

    def __call__(self, *args, **kw):
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            return True, "Part of #889", ""
        if args[:2] == ("api", "user"):
            return (True, f"{self.user['id']}+{self.user['login']}@users.noreply.github.com", "") if self.user else (False, "", "HTTP 401: Bad credentials")
        return True, "", ""


class MergeAuthor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        self.task = {"prompt": "Fix it.", "worktree": self.repo, "pr": {"number": 7, "repo": "o/r"}}
        self.forge = MemoryForge(prs=[{"repo": "o/r", "number": 7, "state": "OPEN", "headRefOid": "abc"}])

    def email(self, value):
        subprocess.run(["git", "-C", self.repo, "config", "user.email", value], check=True)

    def merge(self, gh):
        with mock.patch.object(merge_guard, "hold", lambda t, head, v: None), \
                mock.patch("shepherdr_task.issue_link.required", lambda s, t: False):
            return merge_guard.pr_merge(self.task, "abc", v={"headRefOid": "abc", "statusCheckRollup": []}, call=gh, forge=self.forge)

    def test_the_repo_s_no_reply_email_is_the_author_and_the_account_is_not_asked(self):
        self.email(REPO_NO_REPLY)
        gh = FakeGitHub()
        ok, err, held = self.merge(gh)
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(self.forge.merges, [("o/r", 7, "abc", "--squash", REPO_NO_REPLY)])
        self.assertNotIn(("api", "user"), [c[:2] for c in gh.calls])

    def test_a_personal_repo_email_is_never_the_author_the_account_s_no_reply_is(self):
        self.email("someone@example.com")
        ok, err, held = self.merge(FakeGitHub())
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(self.forge.merges[0][4], ACCOUNT_NO_REPLY)

    def test_a_repo_with_no_email_takes_the_account_s_no_reply(self):
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}):
            ok, err, held = self.merge(FakeGitHub())
        self.assertEqual((ok, held), (True, False), err)
        self.assertEqual(self.forge.merges[0][4], ACCOUNT_NO_REPLY)

    def test_the_real_adapter_asks_gh_to_name_the_author_and_keeps_the_head_and_method(self):
        from shepherdr_task.github_port import GhCli
        calls = []
        ok, err = GhCli(lambda *a: calls.append(a) or (True, "", "")).merge("o/r", 7, "abc", REPO_NO_REPLY)
        self.assertEqual(calls, [("pr", "merge", "7", "--repo", "o/r", "--squash", "--match-head-commit", "abc",
                                  "--author-email", REPO_NO_REPLY)])

    def test_with_no_no_reply_address_to_name_the_merge_waits_and_says_why(self):
        """A leak is worse than a wait: GitHub is never asked to merge, and the person sees the cause."""
        self.email("someone@example.com")
        ok, err, held = self.merge(FakeGitHub(user=None))
        self.assertEqual((ok, held), (False, True))
        self.assertEqual(self.forge.merges, [])
        self.assertIn("no-reply", err)
        self.assertIn("HTTP 401", err)
        from shepherdr_task import merge_gate
        self.assertTrue(merge_gate.merge_waits(err), "a wait, never its agent's merge failure")

    def test_every_merge_it_asks_for_names_a_no_reply_author_email(self):
        """The rule itself: whatever the repo's email is, each merge GitHub is asked for names a no-reply address."""
        for value in (None, REPO_NO_REPLY, "someone@example.com", "x@users.noreply.github.com.evil.example", ""):
            with self.subTest(email=value):
                self.forge.pull[("o/r", 7)]["state"] = "OPEN"
                self.forge.merges.clear()
                if value is not None:
                    self.email(value)
                with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}):
                    self.merge(FakeGitHub())
                self.assertEqual(len(self.forge.merges), 1)
                self.assertRegex(self.forge.merges[0][4] or "", NO_REPLY)


if __name__ == "__main__":
    unittest.main()
