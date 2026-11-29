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
    """Ready adds the lines and reads them back, else fails (issue_link.Unlinked); Herdr's own merge reads them first."""

    def queue(self, entry=None, ok=True):
        took = []
        return took, (mock.patch("herdr_task.github.queue_entry", lambda task: entry),
                      mock.patch("herdr_task.github.unqueue", lambda q: (took.append(q["id"]), (ok, None if ok else "HTTP 502"))[1]))

    def test_a_person_s_description_gets_the_missing_line_once_and_is_read_back(self):
        gh = FakeGh("Written by hand.")
        t = {"prompt": BRIEF, "pr": {"number": 7, "repo": REPO}}
        self.assertTrue(issue_link.ensure(t, REPO, gh))
        self.assertEqual(gh.body, "Part of #298\nPart of #347\n\nWritten by hand.")
        self.assertIn("edited", t["pr"])  # the merge guard knows a check on `edited` starts again
        self.assertFalse(issue_link.ensure(t, REPO, gh))
        self.assertEqual([c[:2] for c in gh.calls], [("pr", "view"), ("pr", "edit"), ("pr", "view"), ("pr", "view")])

    def test_nothing_read_without_issues(self):
        gh = FakeGh()
        issue_link.ensure({"prompt": "Fix it.", "pr": {"number": 7}}, REPO, gh)
        self.assertIsNone(issue_link.merge_hold({"prompt": "Fix it.", "pr": {"number": 7, "repo": REPO}}, gh))
        self.assertEqual(gh.calls, [])

    def test_a_failed_read_edit_or_read_back_fails_ready(self):
        """The Assistant's rule (after round 4): no recovery. Each failure is ready's, said plainly; ready runs again."""
        t = {"prompt": BRIEF, "pr": {"number": 7, "repo": REPO}}
        took, patches = self.queue({"in": False, "auto": False, "id": "PR_7"})
        with patches[0], patches[1]:
            with self.assertRaisesRegex(issue_link.Unlinked, r"Couldn't add Part of #298, Part of #347 to pull request #7"
                                        r"'s description \(HTTP 502\), so it isn't Ready"):
                issue_link.ensure(t, REPO, FakeGh("x", edit_ok=False))
            with self.assertRaisesRegex(issue_link.Unlinked, r"API rate limit exceeded.*Run ready again"):
                issue_link.ensure(t, REPO, lambda *a: (False, "", "API rate limit exceeded"))
            never = mock.Mock(side_effect=lambda *a: (True, "x", "") if a[1] == "view" else (True, "", ""))
            with self.assertRaisesRegex(issue_link.Unlinked, "still lacks them after the edit"):
                issue_link.ensure(t, REPO, never)
        self.assertEqual(took, [])  # in no queue: nothing taken out
        self.assertTrue(issubclass(issue_link.Unlinked, Fail) and issue_link.Unlinked.save_store)
        self.assertNotIn("link_missing", t)  # nothing carried on

    def test_a_failed_ready_takes_it_out_of_github_s_queue_and_records_nothing(self):
        """Round 2's case, the simple way: queued (by Herdr or by hand), then the edit failed at the same commit: out of
        GitHub's queue, which would merge it without Herdr, and nothing set that would queue or merge it again."""
        t = {"prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}, "merge_queued": 1}
        took, patches = self.queue({"in": True, "auto": False, "id": "PR_3"})
        with patches[0], patches[1], self.assertRaises(issue_link.Unlinked) as e:
            issue_link.ensure(t, REPO, FakeGh("No link.", edit_ok=False))
        self.assertEqual(took, ["PR_3"])
        self.assertNotIn("merge queue", str(e.exception))
        self.assertEqual({k for k in ("auto_merge", "dequeued") if k in t}, set())
        took, patches = self.queue({"in": False, "auto": True, "id": "PR_3"}, ok=False)
        with patches[0], patches[1], self.assertRaises(issue_link.Unlinked) as e:
            issue_link.ensure(t, REPO, FakeGh("No link.", edit_ok=False))
        self.assertIn("may still be in GitHub's merge queue (taking it out failed: HTTP 502): Herdr takes it out once GitHub "
                      "answers", str(e.exception))
        self.assertTrue(t.pop("dequeue_owed"))  # round 5: owed, never forgotten
        with mock.patch("herdr_task.github.queue_entry", lambda task: None), self.assertRaises(issue_link.Unlinked) as e:
            issue_link.ensure(t, REPO, FakeGh("No link.", edit_ok=False))
        self.assertIn("couldn't say whether it is in its merge queue: Herdr takes it out once GitHub answers", str(e.exception))
        self.assertTrue(t["dequeue_owed"])
        self.assertEqual({k for k in ("auto_merge", "dequeued") if k in t}, set())  # owed a dequeue, never a merge
        issue_link.ensure(t, REPO, FakeGh("Part of #7"))
        self.assertNotIn("dequeue_owed", t)  # linked after all: ready queues or merges it as asked

    def test_the_tick_takes_out_an_owed_dequeue_once_github_answers(self):
        """Round 5: ready under GitHub's request limit couldn't even ask the queue. The tick asks on each pass until
        GitHub answers, takes it out when it is in, and then owes nothing; it never queues or merges."""
        report, s = {}, S()
        t = {"pr": {"number": 3, "repo": REPO}, "dequeue_owed": True, "state": "running"}
        with mock.patch("herdr_task.github.queue_entry", lambda task: None):
            issue_link.owed_dequeue(s, t, report)
        self.assertTrue(t["dequeue_owed"])
        took, patches = self.queue({"in": True, "auto": False, "id": "PR_3", "state": "OPEN"}, ok=False)
        with patches[0], patches[1]:
            issue_link.owed_dequeue(s, t, report)
        self.assertTrue(t["dequeue_owed"] and report["github_error"])
        took, patches = self.queue({"in": True, "auto": False, "id": "PR_3", "state": "OPEN"})
        with patches[0], patches[1]:
            issue_link.owed_dequeue(s, t, report)
        self.assertEqual((took, report["unqueued"], "dequeue_owed" in t), (["PR_3"], ["SD-1"], False))
        t["dequeue_owed"] = True
        took, patches = self.queue({"in": False, "auto": False, "id": "PR_3", "state": "OPEN"})
        with patches[0], patches[1]:
            issue_link.owed_dequeue(s, t, report)
        self.assertEqual((took, "dequeue_owed" in t), ([], False))

    def test_a_ready_that_succeeds_owes_no_dequeue(self):
        """Final check: after an owed dequeue, ready --issue "" (no lines needed) went Ready and queued it; the next tick
        took it out of the queue. A successful ready clears it, and the tick owes nothing to a task that is Ready again
        or queued by Herdr."""
        t = {"prompt": "Fix it.", "issues": [], "pr": {"number": 3, "repo": REPO}, "dequeue_owed": True}
        issue_link.ensure(t, REPO, FakeGh())
        self.assertNotIn("dequeue_owed", t)
        # round 6: a ready that failed after all (left "ready" with attention) or a pull request queued again by hand
        # (merge_queued from the tick) still owes it: GitHub is asked and it comes out
        for t in ({"state": "ready", "attention": "x", "dequeue_owed": True, "pr": {"number": 3, "repo": REPO}},
                  {"state": "running", "merge_queued": 5, "dequeue_owed": True, "pr": {"number": 3, "repo": REPO}}):
            took, patches = self.queue({"in": True, "auto": False, "id": "PR_3", "state": "OPEN"})
            with patches[0], patches[1]:
                issue_link.owed_dequeue(S(), t, {})
            self.assertEqual((took, "dequeue_owed" in t), (["PR_3"], False))
        # Herdr's own merge, through the guard that read its lines just now, ends it
        from herdr_task import merge_guard
        t = {"prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}, "dequeue_owed": True}
        gh = mock.Mock(side_effect=lambda *a: (True, "Part of #7", "") if a[1] == "view" else (True, "", ""))
        with mock.patch.object(merge_guard, "hold", lambda t, head, v: None):
            self.assertTrue(merge_guard.pr_merge(t, "abc", v={"state": "OPEN"}, call=gh)[0])
        self.assertNotIn("dequeue_owed", t)

    def test_a_ready_stopped_by_its_review_note_still_checks_the_link(self):
        """Final check: GitHub refused the description edit that says a must-fix moved to a follow-up (Unsaid), before
        the issue lines were read back, so a pull request queued before stayed queued unlinked. Now the link is read
        then too: lines GitHub won't show fail ready as Unlinked (out of the queue), and the task goes back to Working."""
        import tempfile
        from herdr_task import commands
        t = {"mode": "worktree", "worktree": tempfile.mkdtemp(), "prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}}
        back = []
        refused = mock.Mock(side_effect=github.Unsaid("GitHub refused the edit."))
        with mock.patch.object(commands, "github", lambda s: REPO), mock.patch.object(commands, "pr_open", refused), \
                mock.patch.object(commands, "link_failed", lambda s, t: back.append(t["pr"]["number"])), \
                mock.patch.object(issue_link, "out_if_unlinked", lambda *a: "It may still be in GitHub's merge queue."):
            with self.assertRaisesRegex(github.Unsaid, r"refused the edit\. It may still be in GitHub's merge queue\."):
                commands.finalize(S(), t)
        self.assertEqual(back, [3])
        with mock.patch.object(commands, "github", lambda s: REPO), mock.patch.object(commands, "pr_open", refused), \
                mock.patch.object(commands, "link_failed", lambda s, t: back.append(t["pr"]["number"])), \
                mock.patch.object(issue_link, "out_if_unlinked", lambda *a: None):
            with self.assertRaisesRegex(github.Unsaid, r"^GitHub refused the edit\.$"):
                commands.finalize(S(), t)  # linked: its own refusal stands
        self.assertEqual(back, [3])
        # round 6: read only, never a partial description: out of the queue when GitHub doesn't show the lines
        took, patches = self.queue({"in": True, "auto": False, "id": "PR_3"})
        gh = FakeGh("No link.")
        with patches[0], patches[1]:
            self.assertEqual(issue_link.out_if_unlinked(t, REPO, gh), "")
            self.assertIsNone(issue_link.out_if_unlinked(t, REPO, FakeGh("Part of #7\n\nx")))
        self.assertEqual((took, [c[:2] for c in gh.calls]), (["PR_3"], [("pr", "view")]))

    def test_a_worktree_whose_head_only_it_holds_is_kept(self):
        """Final check (#326): a rebase paused at `edit` committed on a detached HEAD; Accept removed the clean worktree
        and the commit with it. head_only_here() keeps it mid rebase, or while a commit only its HEAD holds."""
        import subprocess
        import tempfile
        from herdr_task.keep_work import head_only_here
        wt = tempfile.mkdtemp()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_SEQUENCE_EDITOR": "sed -i 1s/^pick/edit/"}
        run = lambda *a: subprocess.run(["git", *a], cwd=wt, env=env, check=True, capture_output=True)  # noqa: E731
        run("init", "-q", "-b", "task")
        run("commit", "-q", "--allow-empty", "-m", "one")
        run("commit", "-q", "--allow-empty", "-m", "two")
        self.assertFalse(head_only_here(wt))
        run("rebase", "-q", "-i", "HEAD~1")
        self.assertTrue(head_only_here(wt))  # paused at edit
        run("commit", "-q", "--allow-empty", "-m", "new work")
        run("rebase", "--quit")
        run("checkout", "-q", "--detach")
        self.assertTrue(head_only_here(wt))  # the new commit: only HEAD holds it
        run("update-ref", "refs/remotes/origin/gone", "HEAD")
        self.assertTrue(head_only_here(wt))  # round 6: a remote-tracking ref may be stale: it saves nothing
        run("checkout", "-q", "task")
        self.assertFalse(head_only_here(wt))

    def test_a_required_repo_s_merge_waits_while_github_names_no_issue(self):
        """Round 5: ready passed under tasks.issue_required on a line someone wrote on GitHub, then took out: Herdr's
        merge reads the live description and waits while it names none."""
        t = {"prompt": "Fix it.", "pr": {"number": 7, "repo": REPO}, "issue_required": True}
        held = issue_link.merge_hold(t, FakeGh("No link."))
        self.assertEqual(held, "Pull request #7 names no issue on GitHub (Settings: tasks.issue_required): it merges once "
                               "its description has a Part of #n line.")
        self.assertTrue(issue_link.waits(held))
        self.assertTrue(issue_link.waits(issue_link.merge_hold(t, lambda *a: (False, "", "HTTP 502"))))
        self.assertIsNone(issue_link.merge_hold(t, FakeGh("Part of #12\n\nBy hand.")))
        with mock.patch.object(issue_link, "required", lambda s, t: False):
            issue_link.note_required(S(), t, REPO)
        self.assertNotIn("issue_required", t)
        with mock.patch.object(issue_link, "required", lambda s, t: True):
            issue_link.note_required(S(), t, REPO)
        self.assertTrue(t["issue_required"])
        # round 6: a queue retry (github.queue_merge passes the store) reads the setting in the guard itself
        from herdr_task import merge_guard
        t = {"prompt": "Fix it.", "pr": {"number": 7, "repo": REPO}}
        gh = FakeGh("No link.")
        with mock.patch.object(merge_guard, "hold", lambda t, head, v: None), \
                mock.patch.object(issue_link, "required", lambda s, t: True):
            ok, err, held = merge_guard.pr_merge(t, "abc", v={"state": "OPEN"}, s=S(), call=gh)
        self.assertEqual((ok, held, issue_link.waits(err)), (False, True, True))
        self.assertNotIn(("pr", "merge"), [c[:2] for c in gh.calls])

    def test_herdr_s_own_merge_reads_the_lines_and_waits_without_them(self):
        """Every merge of Herdr's goes through merge_guard.pr_merge: after the risk verdict and the checks, it reads the
        description; a line missing (or a read that fails) holds it as a wait, and nothing is edited there."""
        from herdr_task import merge_guard
        t = {"prompt": "Issues: #298", "pr": {"number": 7, "repo": REPO}}
        gh = FakeGh("No link.")
        with mock.patch.object(merge_guard, "hold", lambda t, head, v: None):
            ok, err, held = merge_guard.pr_merge(t, "abc", v={"state": "OPEN"}, call=gh)
        self.assertEqual((ok, held), (False, True))
        self.assertEqual(err, "Pull request #7 doesn't name Part of #298 on GitHub: it merges once its description does "
                              "(ready adds them).")
        self.assertTrue(issue_link.waits(err))
        self.assertEqual([c[:2] for c in gh.calls], [("pr", "view")])  # read only
        self.assertEqual(gh.body, "No link.")
        down = issue_link.merge_hold(t, lambda *a: (False, "", "API rate limit exceeded"))
        self.assertTrue(issue_link.waits(down) and down.startswith("Couldn't reach"), down)
        self.assertIsNone(issue_link.merge_hold(t, FakeGh("Part of #298\n\nBy hand.")))
        self.assertFalse(issue_link.waits("Checks are still running."))
        with mock.patch("herdr_task.review_risk.merge_hold", lambda t, head, accept: "Risky: waits for the person."):
            self.assertEqual(merge_guard.pr_merge(t, "abc", call=gh)[1], "Risky: waits for the person.")  # the risk first
        self.assertEqual(len(gh.calls), 1)

    def test_an_agent_s_own_body_links_count(self):
        """Final check: --pr-body said Part of #298 for a task naming none: those are the task's lines too."""
        t = {"prompt": "Fix it.", "pr_body": "Part of #298\n\nProse.", "pr": {"number": 7, "repo": REPO}}
        self.assertEqual(issue_link.issues_of(t, REPO), [298])
        self.assertTrue(issue_link.waits(issue_link.merge_hold(t, FakeGh("Old prose, no link."))))

    def test_a_refused_ready_puts_its_issues_back(self):
        t = {"issues": [7]}
        issue_link.take(t, [""])()
        self.assertEqual(t["issues"], [7])
        t = {}
        issue_link.take(t, ["12"])()
        self.assertNotIn("issues", t)
        self.assertIsNone(issue_link.take(t, None))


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
