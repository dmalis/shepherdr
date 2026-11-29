"""A failed ready's merge queue entry, owed out (dmalis/shepherdr#576; herdr_task/queue_owed.py): settled only on GitHub's
word, on the pull request it is owed for, before any merge or queue request of Herdr's for it. gh is faked; nothing real
runs. The whole path: test/test_flow.py QueueAfterAFailure."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from herdr_task import github, issue_link, merge_guard, queue_owed  # noqa: E402
from herdr_task.github import Unsaid  # noqa: E402

REPO = "dmalis/shepherdr"


class S:
    def ref(self, t):
        return "SD-1"


class Queue:
    """GitHub's merge queue as gh's GraphQL answers it, per pull request number: {"in", "auto", "state"}; a number
    missing reads as the request limit. fields: which of GitHub's fields it gives (all by default). refuse: the
    mutations it refuses. calls: what was asked, in order."""

    def __init__(self, prs, fields=None, refuse=()):
        self.prs, self.fields, self.refuse, self.calls = prs, fields, set(refuse), []

    def __call__(self, *a):
        query = next((x for x in a if x.startswith("query=")), "")
        if "isInMergeQueue" in query:
            n = int(next(x for x in a if x.startswith("n="))[2:])
            self.calls.append(("read", n))
            q = self.prs.get(n)
            if q is None:
                return False, "", "HTTP 429: API rate limit exceeded"
            p = {"id": f"PR_{n}", "state": q.get("state", "OPEN"), "isInMergeQueue": q["in"],
                 "autoMergeRequest": {"enabledAt": "x"} if q["auto"] else None}
            p = {k: v for k, v in p.items() if self.fields is None or k in self.fields}
            return True, json.dumps({"data": {"repository": {"pullRequest": p}}}), ""
        n = int(next(x for x in a if x.startswith("id=PR_"))[6:])
        what = "dequeue" if "dequeuePullRequest" in query else "no-auto"
        self.calls.append((what, n))
        if what in self.refuse:
            return False, "", "HTTP 502"
        self.prs[n]["in" if what == "dequeue" else "auto"] = False
        return True, "{}", ""


class Settle(unittest.TestCase):
    def test_both_flags_set_comes_out_of_the_queue_and_off_merging_by_itself(self):
        """GitHub keeps auto-merge on a pull request it takes out of its queue: settled only once both are off."""
        gh = Queue({3: {"in": True, "auto": True}})
        t = {"pr": {"number": 3, "repo": REPO}, "merge_queued": 1}
        queue_owed.owe(t, 3, REPO)
        with mock.patch.object(github, "gh", gh):
            self.assertEqual(queue_owed.settle(t, 3, REPO), (None, True))
        self.assertEqual([c for c in gh.calls if c[0] != "read"], [("dequeue", 3), ("no-auto", 3)])
        self.assertNotIn("dequeue_owed", t)
        self.assertNotIn("merge_queued", t)  # the entry it marked is out: GitHub and the task agree

    def test_a_field_github_left_out_is_no_answer(self):
        """A missing isInMergeQueue or autoMergeRequest never reads as "not in the queue": still owed."""
        for fields in (("id", "state", "autoMergeRequest"), ("id", "state", "isInMergeQueue")):
            gh = Queue({3: {"in": False, "auto": False}}, fields=fields)
            t = {"pr": {"number": 3, "repo": REPO}}
            queue_owed.owe(t, 3, REPO)
            with mock.patch.object(github, "gh", gh):
                err, took = queue_owed.settle(t, 3, REPO)
            self.assertTrue(err and not took and t["dequeue_owed"], fields)

    def test_a_refused_dequeue_stays_owed_and_says_so(self):
        gh = Queue({3: {"in": True, "auto": False}}, refuse={"dequeue"})
        t = {"pr": {"number": 3, "repo": REPO}}
        with mock.patch.object(github, "gh", gh):
            words = queue_owed.out_of_queue(t, 3, REPO)
        self.assertIn("may still be active (HTTP 502): Herdr takes it out once GitHub answers", words)
        self.assertEqual(list(t["dequeue_owed"]), [f"{REPO}#3"])


class Hold(unittest.TestCase):
    """The merge guard's hold (merge_guard.pr_merge): what is owed for this pull request is settled first."""

    def test_settled_first_then_on(self):
        gh = Queue({3: {"in": True, "auto": False}})
        t = {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)
        with mock.patch.object(github, "gh", gh):
            self.assertIsNone(queue_owed.hold(t))
        self.assertEqual(([c for c in gh.calls if c[0] != "read"], "dequeue_owed" in t), ([("dequeue", 3)], False))

    def test_held_while_github_can_t_answer_as_a_wait(self):
        t = {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)
        with mock.patch.object(github, "gh", Queue({})):
            why = queue_owed.hold(t)
        self.assertIn("Pull request #3's earlier entry in GitHub's merge queue may still be active", why)
        self.assertTrue(issue_link.waits(why) and queue_owed.waits(why))  # a wait: never a failure for its agent
        self.assertTrue(t["dequeue_owed"])

    def test_one_owed_for_another_pull_request_holds_nothing_here(self):
        """The task's pull request is now #5; the dequeue was owed for #3: #5's merge goes on, #3 stays owed."""
        gh = Queue({3: {"in": True, "auto": False}, 5: {"in": False, "auto": False}})
        t = {"pr": {"number": 5, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)
        with mock.patch.object(github, "gh", gh):
            self.assertIsNone(queue_owed.hold(t))
        self.assertEqual((gh.calls, list(t["dequeue_owed"])), ([], [f"{REPO}#3"]))

    def test_an_older_true_is_its_own_pull_request(self):
        gh = Queue({3: {"in": True, "auto": False}})
        t = {"pr": {"number": 3, "repo": REPO}, "dequeue_owed": True}
        with mock.patch.object(github, "gh", gh):
            self.assertIsNone(queue_owed.hold(t))
        self.assertEqual(([c for c in gh.calls if c[0] != "read"], "dequeue_owed" in t), ([("dequeue", 3)], False))

    def test_the_guard_asks_it_before_the_merge(self):
        """merge_guard.pr_merge: past its other holds, an owed dequeue GitHub can't settle holds the merge request."""
        t = {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)
        calls = []
        with mock.patch("herdr_task.triage_fix.queue_hold", lambda *a: None), \
                mock.patch("herdr_task.review_risk.merge_hold", lambda *a: None), \
                mock.patch.object(merge_guard, "hold", lambda *a: None), \
                mock.patch("herdr_task.issue_link.merge_hold", lambda *a: None), \
                mock.patch.object(github, "gh", Queue({})):
            ok, err, held = merge_guard.pr_merge(t, "abc", v={}, call=lambda *a: calls.append(a) or (True, "", ""))
        self.assertEqual((ok, held, calls), (False, True, []))
        self.assertIn("may still be active", err)


class Tick(unittest.TestCase):
    def test_the_tick_settles_the_pull_request_it_is_owed_for(self):
        gh = Queue({3: {"in": True, "auto": False}, 5: {"in": True, "auto": False}})
        t = {"pr": {"number": 5, "repo": REPO}, "merge_queued": 1}
        queue_owed.owe(t, 3, REPO)
        report, s = {}, S()
        with mock.patch.object(github, "gh", gh):
            queue_owed.owed_pass(s, t, report)
        self.assertEqual([c for c in gh.calls if c[0] != "read"], [("dequeue", 3)])  # never the task's other one
        self.assertEqual((gh.prs[5]["in"], t.get("merge_queued"), "dequeue_owed" in t, report),
                         (True, 1, False, {"unqueued": ["SD-1"]}))

    def test_an_older_true_with_no_pull_request_is_said_never_acted_on(self):
        gh = Queue({})
        t = {"dequeue_owed": True}
        report, s = {}, S()
        with mock.patch.object(github, "gh", gh):
            queue_owed.owed_pass(s, t, report)
        self.assertEqual(gh.calls, [])
        self.assertIn("can't tell which pull request", report["github_error"][0])


class AfterUnsaid(unittest.TestCase):
    """Ready's follow-up line refused (github.Unsaid): its Part of #n lines are made sure of as a failed link's are."""

    def test_no_issue_lines_leaves_the_refusal_as_it_is(self):
        refused = Unsaid("Couldn't add the follow-up line")
        out, failed = issue_link.after_unsaid({"prompt": "Fix it.", "pr": {"number": 3, "repo": REPO}}, REPO,
                                              lambda *a: (True, "", ""), refused)
        self.assertEqual((out, failed), (refused, False))

    def test_a_missing_line_takes_it_out_of_the_queue_or_owes_it_and_keeps_the_list(self):
        def gh(*a):
            return (True, "No link.", "") if a[:2] == ("pr", "view") else (False, "", "HTTP 503")
        for refuse, owed in (((), False), ({"dequeue"}, True)):
            t = {"prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}}
            q = Queue({3: {"in": True, "auto": False}}, refuse=refuse)
            with mock.patch.object(github, "gh", q):
                out, failed = issue_link.after_unsaid(t, REPO, gh, Unsaid("Couldn't add the follow-up line"))
            self.assertTrue(failed and isinstance(out, Unsaid) and out.save_store)
            self.assertTrue(str(out).startswith("Couldn't add the follow-up line\nCouldn't add Part of #7"), str(out))
            self.assertEqual(("dequeue_owed" in t, "may still be active" in str(out)), (owed, owed))


class Seam(unittest.TestCase):
    """#576's seams in upstream's code: the queue query's fields and the mutations it sends."""

    def test_the_query_and_mutations(self):
        for field in ("isInMergeQueue", "autoMergeRequest", "state", "id"):
            self.assertIn(field, github.QUEUE_QUERY)
        self.assertIn("dequeuePullRequest", github.DEQUEUE)
        self.assertIn("disablePullRequestAutoMerge", github.NO_AUTO)


if __name__ == "__main__":
    unittest.main()
