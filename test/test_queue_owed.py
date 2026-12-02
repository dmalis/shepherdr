"""A failed ready's merge queue entry, owed out (dmalis/shepherdr#576; shepherdr_task/queue_owed.py): settled only on GitHub's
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

from shepherdr_task import github, issue_link, merge_guard, queue_owed  # noqa: E402
from shepherdr_task.github import Unsaid  # noqa: E402
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)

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

    def test_the_guard_asks_it_before_the_merge(self):
        """merge_guard.pr_merge: past its other holds, an owed dequeue GitHub can't settle holds the merge request."""
        t = {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)
        calls = []
        with mock.patch("shepherdr_task.triage_fix.queue_hold", lambda *a: None), \
                mock.patch("shepherdr_task.review_risk.merge_hold", lambda *a: None), \
                mock.patch.object(merge_guard, "hold", lambda *a: None), \
                mock.patch("shepherdr_task.issue_link.merge_hold", lambda *a: None), \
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
        self.assertEqual(report["github_error"], [f"SD-1: {queue_owed.UNSURE_WORDS}"])
        self.assertEqual((list(t), list(t[queue_owed.NOTICE])), ([queue_owed.NOTICE], ["at"]))  # its notice, not attention


class AfterUnsaid(unittest.TestCase):
    """Ready's follow-up line refused (github.Unsaid): its Part of #n lines are made sure of as a failed link's are."""

    def test_no_issue_lines_leaves_the_refusal_as_it_is(self):
        refused = Unsaid("Couldn't add the follow-up line")
        out, failed = issue_link.after_unsaid({"prompt": "Fix it.", "pr": {"number": 3, "repo": REPO}}, REPO,
                                              lambda *a: (True, "", ""), refused)
        self.assertEqual((out, failed), (refused, False))

    def test_a_missing_or_unread_line_takes_it_out_of_the_queue_or_owes_it_and_keeps_the_list(self):
        """Read only: GitHub would take an edit now, but the failed hand-in never edits on its own (it would stay queued
        with its line, its follow-up line missing): out of the queue, or owed when GitHub won't take it out."""
        for view, refuse, owed in (((True, "No link.", ""), (), False), ((False, "", "HTTP 502"), (), False),
                                   ((True, "No link.", ""), {"dequeue"}, True)):
            calls = []

            def gh(*a):
                calls.append(a[:2])
                return view if a[:2] == ("pr", "view") else (True, "", "")
            t = {"prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}}
            q = Queue({3: {"in": True, "auto": False}}, refuse=refuse)
            with mock.patch.object(github, "gh", q):
                out, failed = issue_link.after_unsaid(t, REPO, gh, Unsaid("Couldn't add the follow-up line"))
            self.assertTrue(failed and isinstance(out, Unsaid) and out.save_store)
            self.assertTrue(str(out).startswith("Couldn't add the follow-up line\nCouldn't add Part of #7"), str(out))
            self.assertEqual(("dequeue_owed" in t, "may still be active" in str(out)), (owed, owed))
            self.assertEqual((calls, ("dequeue", 3) in q.calls), ([("pr", "view")], True))  # no edit of its own

    def test_a_line_github_shows_leaves_the_refusal_as_it_is(self):
        refused = Unsaid("Couldn't add the follow-up line")
        q = Queue({3: {"in": True, "auto": False}})
        with mock.patch.object(github, "gh", q):
            out, failed = issue_link.after_unsaid({"prompt": "Issues: #7", "pr": {"number": 3, "repo": REPO}}, REPO,
                                                  lambda *a: (True, "Part of #7\n\nFix.", ""), refused)
        self.assertEqual((out, failed, q.calls), (refused, False, []))


class Identity(unittest.TestCase):
    """What is owed stays on its own pull request, whatever a task's `pr` says later: an older `true` names none (said,
    never acted on), and the merge guard takes over what another task of the store still owes for the pull request it
    is about to queue or merge, however that task came by it (--pr, --pr "" then found again by its branch)."""

    class Store:
        def __init__(self, *tasks):
            self.data, self.dirty = {"tasks": list(tasks)}, False

        def ref(self, t):
            return "SD-1"

    def test_an_older_true_is_a_notice_of_its_own_and_never_acted_on(self):
        """Its task's `pr` may have changed since it was written (#3 detached, #5 found again): no mutation on either.
        It becomes the task's own notice (never its attention line, which other problems replace and clear), kept until
        someone says they checked GitHub. news.py's pass tells it (QueueEntryNews)."""
        for pr in ({"number": 5, "repo": REPO}, {"number": 5, "repo": REPO, "taken": True}, None):
            t = {"pr": pr, "dequeue_owed": True, "space": "web", "attention": "Checks failing"}
            gh, report = Queue({3: {"in": True, "auto": False}, 5: {"in": True, "auto": False}}), {}
            with mock.patch.object(github, "gh", gh):
                self.assertIsNone(queue_owed.hold(t))
                queue_owed.owed_pass(S(), t, report)
                t.pop("attention")  # the other problem clears: nothing of the notice's goes with it
                for _ in range(3):
                    queue_owed.owed_pass(S(), t, report)
                self.assertIsNone(queue_owed.hold(t))
            self.assertEqual((gh.calls, gh.prs[5]["in"], len(report["github_error"])), ([], True, 1), pr)
            self.assertEqual(("dequeue_owed" in t, "attention" in t, list(t[queue_owed.NOTICE])),
                             (False, False, ["at"]), pr)  # kept, untold till news.py's pass, never acted on
            self.assertTrue(queue_owed.untold(t))

    def test_this_change_s_earlier_saved_record_becomes_the_notice(self):
        """A task saved by this change's earlier build: "?" (with "?shown" or "?said") beside the owed pull requests, and
        its words on the attention line. The first pass moves it to the notice and clears those words (not another
        problem's); what is owed for a named pull request stays."""
        for extra, line in (({"?shown": 2}, queue_owed.UNSURE_WORDS), ({"?said": 2}, "Checks failing"), ({}, None)):
            t = {"pr": {"number": 5, "repo": REPO}, "dequeue_owed": {"?": 1, **extra, f"{REPO}#7": 1},
                 **({"attention": line, "attention_at": 1} if line else {})}
            gh, report = Queue({}), {}  # #7: GitHub's request limit, so it stays owed
            with mock.patch.object(github, "gh", gh):
                queue_owed.owed_pass(S(), t, report)
            self.assertEqual(t["dequeue_owed"], {f"{REPO}#7": 1}, extra)
            self.assertEqual(list(t[queue_owed.NOTICE]), ["at"], extra)
            self.assertEqual(t.get("attention"), None if line == queue_owed.UNSURE_WORDS else line, extra)
            self.assertEqual(gh.calls, [("read", 7)], extra)  # the "?" is never asked about
        t = {"dequeue_owed": {"?": 1, "?shown": 2}, "attention": queue_owed.UNSURE_WORDS, "attention_at": 1}
        self.assertTrue(queue_owed.migrate(t))
        self.assertEqual(list(t), [queue_owed.NOTICE])
        self.assertFalse(queue_owed.migrate(t))

    def test_an_older_true_beside_a_new_one(self):
        t = {"pr": {"number": 5, "repo": REPO}, "dequeue_owed": True}
        queue_owed.owe(t, 5, REPO)
        self.assertEqual((list(t["dequeue_owed"]), list(t[queue_owed.NOTICE])), ([f"{REPO}#5"], ["at"]))
        gh, report = Queue({5: {"in": False, "auto": False}}), {}
        with mock.patch.object(github, "gh", gh):
            queue_owed.owed_pass(S(), t, report)
        self.assertEqual(("dequeue_owed" in t, list(t[queue_owed.NOTICE])), (False, ["at"]))  # #5 settled

    def test_queue_checked_clears_only_the_notice(self):
        from shepherdr_task import store
        import argparse
        t = {"id": 1, "title": "Login", "state": "ready", "attention": "Checks failing", queue_owed.NOTICE: {"at": 1}}

        class Store(self.Store):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def find(self, id):
                return t

            def name(self, t):
                return "Login"
        said = []
        with mock.patch.object(store, "open_store", lambda args: Store(t)), \
                mock.patch("shepherdr_task.output.view", lambda s, t: dict(t)), \
                mock.patch("shepherdr_task.output.say", lambda args, v, text: said.append(text)):
            for _ in range(2):
                queue_owed.cmd_queue_checked(argparse.Namespace(id="SD-1", json=False))
        self.assertEqual((queue_owed.NOTICE in t, t["attention"]), (False, "Checks failing"))
        self.assertEqual(said, ["Login: noted, the earlier merge queue entry was checked.",
                                "Login has no earlier merge queue entry to check."])
        # an earlier saved record no pass has moved yet counts too: its words on the attention line go with it
        t.update({"dequeue_owed": {"?": 1, "?shown": 2}, "attention": queue_owed.UNSURE_WORDS})
        with mock.patch.object(store, "open_store", lambda args: Store(t)), \
                mock.patch("shepherdr_task.output.view", lambda s, t: dict(t)), \
                mock.patch("shepherdr_task.output.say", lambda args, v, text: said.append(text)):
            queue_owed.cmd_queue_checked(argparse.Namespace(id="SD-1", json=False))
        self.assertEqual((said[-1], [k for k in ("dequeue_owed", "attention", queue_owed.NOTICE) if k in t]),
                         ("Login: noted, the earlier merge queue entry was checked.", []))
        self.assertIn("queue-checked", __import__("shepherdr_task.link", fromlist=["ACTIONS"]).ACTIONS)

    def test_the_guard_takes_over_what_another_task_owes_for_its_pull_request(self):
        """A owed #3's old entry out, then moved to #5; B found #3 again by its branch (no take_pr): B's merge of #3
        waits for that entry (held while GitHub can't answer), and A's tick no longer touches #3."""
        a = {"pr": {"number": 5, "repo": REPO}}
        queue_owed.owe(a, 3, REPO)
        b = {"pr": {"number": 3, "repo": REPO}}
        s = self.Store(a, b)
        calls = []
        with mock.patch("shepherdr_task.triage_fix.queue_hold", lambda *x: None), \
                mock.patch("shepherdr_task.review_risk.merge_hold", lambda *x: None), \
                mock.patch("shepherdr_task.landing.proof_missing", lambda *x: None), \
                mock.patch.object(merge_guard, "hold", lambda *x: None), \
                mock.patch("shepherdr_task.issue_link.merge_hold", lambda *x: None), \
                mock.patch("shepherdr_task.issue_link.required", lambda *x: False), \
                mock.patch.object(github, "gh", Queue({})):
            ok, err, held = merge_guard.pr_merge(b, "abc", v={}, s=s, call=lambda *x: calls.append(x) or (True, "", ""))
        self.assertEqual((ok, held, calls), (False, True, []))
        self.assertIn("Pull request #3's earlier entry", err)
        self.assertEqual(("dequeue_owed" in a, queue_owed.owed(b), s.dirty), (False, [(3, REPO)], True))
        gh = Queue({3: {"in": True, "auto": False}, 5: {"in": False, "auto": False}})
        with mock.patch.object(github, "gh", gh):
            queue_owed.owed_pass(s, a, {})  # A's tick: nothing of #3's is A's any more
            self.assertIsNone(queue_owed.hold(b, s))  # B's next merge: #3's old entry out first, then on
        self.assertEqual([c for c in gh.calls if c[0] != "read"], [("dequeue", 3)])
        self.assertNotIn("dequeue_owed", b)


class QueueEntryNews(unittest.TestCase):
    """The notice is told to its space's Assistant once, as a line of its own, by news.py's usual route: a task in this
    computer's own ~ space is told to Everything's Assistant beside it, the only one running there. A throwaway news
    file; hc is never run."""

    def setUp(self):
        import shutil
        import tempfile
        from shepherdr_task import assistant_settings, launch, news, reactions
        self.news = news
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.task = {"id": 1, "title": "Login", "state": "done", "space": "tilde", queue_owed.NOTICE: {"at": 1}}

        class Store:
            loc, slug, write, dirty = {"folder": self.tmp}, "f", True, False
            data = {"tasks": [self.task]}

            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def ref(self, t):
                return "SD-1"

            def name(self, t):
                return '"Login"'

            def key(self, t):
                return "f#1"
        self.sent = []
        spaces = [{"id": "home", "folder": launch.HOME}, {"id": "tilde", "folder": launch.HOME}]
        for name, value in (("NEWS", os.path.join(self.tmp, "news.json")), ("HELD", os.path.join(self.tmp, "held.json")),
                            ("NEWS_SETTLE_MS", -1), ("store_files", lambda folder=None: ["/f.json"]),
                            ("read_list", lambda p: {"folder": self.tmp, "tasks": [self.task]}),
                            ("locate", lambda f: Store.loc), ("Store", Store), ("core_spaces", lambda: spaces),
                            ("coordinator_in", lambda space: "everything" if space == "home" else None),
                            ("hc_json", lambda *a: {}), ("news_send", lambda to, text, **k: self.sent.append((to, text)) or True)):
            p = mock.patch.object(news, name, value)
            p.start()
            self.addCleanup(p.stop)
        for mod, name in ((assistant_settings, "settings_pass"), (reactions, "reactions_pass")):
            p = mock.patch.object(mod, name, lambda *a: None)
            p.start()
            self.addCleanup(p.stop)

    def test_a_tilde_task_s_notice_reaches_everything_once(self):
        for _ in range(3):
            self.news.news_pass({})  # its first look too: the notice is never old news
        self.assertEqual([to for to, _ in self.sent], ["everything"])
        line = self.sent[0][1]
        self.assertIn('event="queue-entry"', line)
        self.assertIn("may have an earlier merge queue entry still active", line)
        self.assertIn("shepherdr-task queue-checked SD-1", line)
        self.assertIn("told", self.task[queue_owed.NOTICE])


class LimitWait(unittest.TestCase):
    """commands.merge_now: GitHub's request limit holds the merge; an old entry still owed out is said beside it."""

    def test_the_wait_keeps_the_old_entry_s_words(self):
        from shepherdr_task import ghbudget
        from cmdspace import commands
        t = {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(t, 3, REPO)

        class Store:
            dirty = False
        held = queue_owed.HOLD.format(n=3, err="HTTP 429: API rate limit exceeded")
        with mock.patch.object(commands, "_merge_now", lambda *a, **k: held), \
                mock.patch.object(ghbudget, "held", lambda *a: None):
            err = commands.merge_now(Store(), t)
        self.assertTrue(ghbudget.limited(err), err)
        self.assertIn("Pull request #3's earlier entry in GitHub's merge queue may still be active", err)
        self.assertEqual(t["pr"]["wait"], err)
        t2 = {"pr": {"number": 3, "repo": REPO}}
        with mock.patch.object(commands, "_merge_now", lambda *a, **k: "HTTP 429: API rate limit exceeded"), \
                mock.patch.object(ghbudget, "held", lambda *a: None):
            self.assertNotIn("earlier entry", commands.merge_now(Store(), t2))

    def test_the_wait_says_what_another_task_owes_for_it(self):
        """The budget's preflight stops before the guard takes it over: the wait reads the whole store."""
        from shepherdr_task import ghbudget
        from cmdspace import commands
        a, b = {"pr": {"number": 5, "repo": REPO}}, {"pr": {"number": 3, "repo": REPO}}
        queue_owed.owe(a, 3, REPO)

        class Store:
            dirty = False
            data = {"tasks": [a, b]}
        with mock.patch.object(commands, "_merge_now", lambda *x, **k: ghbudget.wait_words(1)), \
                mock.patch.object(ghbudget, "held", lambda *x: None):
            err = commands.merge_now(Store(), b)
        self.assertIn("Pull request #3's earlier entry in GitHub's merge queue may still be active", err)
        self.assertEqual(b["pr"]["wait"], err)


class Seam(unittest.TestCase):
    """#576's seams in upstream's code: the queue query's fields and the mutations it sends."""

    def test_the_query_and_mutations(self):
        for field in ("isInMergeQueue", "autoMergeRequest", "state", "id"):
            self.assertIn(field, github.QUEUE_QUERY)
        self.assertIn("dequeuePullRequest", github.DEQUEUE)
        self.assertIn("disablePullRequestAutoMerge", github.NO_AUTO)

    def test_settings_shows_the_rule(self):
        """Built in, never a setting: Settings › Tasks › Merge says it, beside upstream's own help line."""
        with open(os.path.join(ROOT, "web", "src", "settings.tsx")) as f:
            src = f.read()
        self.assertIn("export const QUEUE_OUT_WORDS = \"If a failed hand-in couldn't take its pull request out of GitHub's merge queue", src)
        self.assertIn(" {nothingWords(lv.merge)} {QUEUE_OUT_WORDS}</small>", src)   # after Merge's own hint (#730)


import test_task_agent_state  # noqa: E402
import task_kit  # noqa: E402


class QueueEntryOverview(unittest.TestCase):
    """The home Assistant's overview (home.py): a queue-entry line, told to its project's own Assistant, never removes
    a wait still queued for Everything about the same task. Only a newer line about its wait does (test_wait_record
    OverviewWaits)."""
    setUp, round, overview = test_task_agent_state.HomeLead.setUp, test_task_agent_state.HomeLead.round, test_task_agent_state.HomeLead.overview
    CFG = test_task_agent_state.HomeLead.CFG

    def test_a_queue_entry_line_keeps_everything_s_queued_wait(self):
        world, t = {"mini": dict(task_kit.home_world()["mini"], links=[], linked_by=0)}, 10 ** 12
        with open(os.path.join(self.store, ".home-mini.json"), "w") as f:
            json.dump({"at": 0, "outbox": [{"to": "home:local", "line": '<shepherdr-overview task="SHOP-7" event="waiting" wait="w1">~/shop: Which colour?</shepherdr-overview>',
                                            "at": t - 60000, "wait": "w1", "of": ["", "SHOP-7"]}]}, f)
        world["mini"]["news"] = [{"to": "t9", "space": "sp-shop", "folder": "~/shop", "lines": [
            '<shepherdr-news task="SHOP-7" event="queue-entry">"Login" may have an earlier merge queue entry still active: '
            'Look on GitHub.</shepherdr-news>']}]
        lines = [l for _, l in self.overview(self.round(world, "mini", at=t))]
        self.assertEqual([l.split(">", 1)[1].split("<")[0] for l in lines], ["~/shop: Which colour?"])


if __name__ == "__main__":
    unittest.main()
