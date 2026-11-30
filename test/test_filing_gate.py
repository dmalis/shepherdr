"""The filing gate (dmalis/shepherdr#235, shepherdr_task/filing_gate.py, fork/specs/issue-loop.md "The gate"): before a new
issue, every path checks, in order, being fixed now (a task not done that lists it or says it), already open, already
fixed, and only then posts. Doubt never posts. Triage's throwaway checkout and fake gh (test_triage.Triaged), the friction
loop's throwaway store (test_feedback_found.World) and made-up names only; nothing reaches GitHub or the live install."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from test_feedback_found import World, fb  # noqa: E402  (World has no tests of its own: none run twice)
from test_triage import LINE, OTHER, REPO, Triaged, tpub, tri  # noqa: E402  (Triaged has no tests of its own)
import shepherdr_task.filing_gate as gate  # noqa: E402
import shepherdr_task.store as store  # noqa: E402

COPIES = [
    LINE,
    "The reply bubble never shows which message it is answering",
    "A reply bubble shows no sign of the message it answers",
    "Reply bubbles don't show which message they answer",
    "The reply bubble hides which message it answers",
    "In a chat, the reply bubble doesn't show the message it answers",
    "Reply bubble: which message it answers isn't shown",
    "The reply bubble should show which message it answers",
    "Replies: the bubble doesn't show the answered message",
    "The reply bubble shows nothing of the message it answers",
]


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


class Decide(unittest.TestCase):
    """The verdict alone, on facts made here."""

    def facts(self, opened=(), closed=(), tasks=()):
        return gate.Facts(REPO, list(opened), list(closed), list(tasks))

    def task(self, key="AC-1", title="Fix the reply bubble's quote", state="running", issues=(), prompt=""):
        return {"key": key, "title": title, "prompt": prompt, "state": state, "done_at": None, "issues": set(issues)}

    def issue(self, n, title, **more):
        return {"number": n, "title": title, "body": "", "html_url": f"https://github.com/{REPO}/issues/{n}", **more}

    def test_a_new_problem_posts(self):
        v = gate.decide({"line": LINE, "at": gate.now()}, self.facts([self.issue(3, "Settings page forgets the chosen theme")]))
        self.assertEqual(v["go"], "post")

    def test_an_issue_named_by_many_tasks_is_an_umbrella_never_a_link(self):
        tasks = [self.task(f"AC-{i}", f"Unrelated piece {i}", issues=[235]) for i in range(5)]
        p = {"line": LINE, "details": "Part of #235.", "at": gate.now()}
        v = gate.decide(p, self.facts([self.issue(235, "The reply bubble and everything else")], tasks=tasks))
        self.assertNotEqual(v["go"], "attach")

    def test_a_task_done_since_it_covered_the_report_holds_it_as_fixed(self):
        at = gate.now() - 3600000
        done = {**self.task(state="done"), "done_at": gate.now() - 60000}
        p = {"line": LINE, "at": at, "reports": [{"at": at}], "gate": {"go": "attach", "task": {"key": "AC-1"}}}
        self.assertEqual(gate.decide(p, self.facts(tasks=[done]))["go"], "held")
        # reported again after the fix's install: it came back, and is decided afresh
        later = {**p, "reports": [{"at": gate.now() + gate.FRESH_MS + 60000}]}
        self.assertEqual(gate.decide(later, self.facts(tasks=[done]))["go"], "post")

    def test_a_judgement_counts_only_for_the_words_it_was_given(self):
        p = {"line": "The reply bubble misses its quote in chat", "at": gate.now()}
        f = self.facts([self.issue(9, "The reply bubble misses which message it quotes")])
        self.assertEqual(gate.decide(p, f)["go"], "maybe")
        new = {"same_as": None, "why": "a different part", "sig": gate.sig(p), "cands": ["#9"]}
        self.assertEqual(gate.decide(p, f, judged=new)["go"], "post")
        self.assertEqual(gate.decide(p, f, judged={**new, "cands": []})["go"], "maybe")  # not shown #9: asks again
        f.open[12] = self.issue(12, "Reply bubble misses on phones")  # a new candidate since: asks again
        self.assertEqual(gate.decide(p, f, judged=new)["go"], "maybe")
        del f.open[12]
        self.assertEqual(gate.decide(p, f, judged={**new, "same_as": 9})["go"], "comment")
        self.assertEqual(gate.decide({**p, "details": "new words"}, f, judged=new)["go"], "maybe")  # changed: asks again

    def test_an_issue_named_in_passing_is_a_candidate_not_a_link(self):
        t = self.task(title="Fix the settings page theme", issues=[40])
        p = {"line": LINE, "details": "First seen while testing #40.", "at": gate.now()}
        v = gate.decide(p, self.facts([self.issue(40, "Settings page forgets the chosen theme")], tasks=[t]))
        self.assertEqual(v["go"], "maybe")
        self.assertIn("in passing", v["why"])

    def test_a_short_task_title_said_again_is_that_task(self):
        v = gate.decide({"line": "Dictation cuts out", "at": gate.now()}, self.facts(tasks=[self.task(title="Dictation cuts out")]))
        self.assertEqual(v["go"], "attach")

    def test_the_same_story_under_another_title_is_held_as_maybe(self):
        story = ("Open Settings, pick the dark theme, close the window and reload Shepherdr: the light theme is back. "
                 "Happens on the phone and the desktop, after every restart of the browser, with nothing in the console.")
        x = self.issue(8, "The app forgets my theme", body=f"## What happened\n\n{story}")
        v = gate.decide({"line": "Dark mode won't stay", "details": story, "at": gate.now()}, self.facts([x]))
        self.assertEqual(v["go"], "maybe", v)


class Publisher(Triaged):
    """Triage's publisher with the gate: a task list, open and closed issues on the fake gh."""

    def setUp(self):
        super().setUp()
        self.told = []
        p = mock.patch.object(tri, "tell", lambda space, text: self.told.append((space, text)) or True)
        p.start()
        self.addCleanup(p.stop)

    def tasks(self, *tasks):
        with open(os.path.join(store.STORE, "acme.json"), "w") as f:
            json.dump({"folder": self.folder, "prefix": "AC", "tasks": list(tasks)}, f)

    def closed(self, title, ago_ms, reason="completed"):
        n = self.hub.add(title, state="closed")
        self.hub.issues[n].update({"closed_at": iso(gate.now() - ago_ms), "state_reason": reason})
        return n

    def comments(self, n):
        return self.hub.comments.get(n, [])

    def row(self, key):
        return fb.problems_read()[key]

    def test_a_report_a_running_task_lists_the_issue_of_is_attached_to_that_issue_not_posted(self):
        n = self.hub.add(LINE)
        self.tasks({"id": 4, "title": "Fix the reply bubble", "prompt": f"Fix #{n}: the quote is missing.", "state": "running"})
        key = self.report()
        tpub.publish()
        self.assertEqual(self.hub.creates(), [])
        self.assertEqual(len(self.comments(n)), 1)
        self.assertIn("a task is already on it", self.comments(n)[0])
        v = self.row(key)["gate"]
        self.assertEqual((v["go"], v["task"]["key"], v["issue"]["number"]), ("attach", "AC-4", n))
        tpub.publish()
        self.assertEqual(len(self.hub.writes()), 1)  # posted once

    def test_a_report_a_queued_task_says_without_an_issue_tells_the_assistant_once(self):
        self.tasks({"id": 5, "title": LINE, "prompt": "Show the quote above a reply.", "state": "queued"})
        key = self.report()
        tpub.publish()
        tpub.publish()
        self.assertEqual(self.hub.writes(), [])
        self.assertEqual(len(self.told), 1)
        self.assertIn("already fixing", self.told[0][1])
        self.assertEqual(self.row(key)["gate"]["go"], "attach")
        self.assertEqual(tpub.waiting_rows(), [])  # no card asks about it

    def test_a_report_matching_an_open_issue_becomes_a_comment_with_its_date(self):
        n = self.hub.add("The reply bubble never shows which message it answers")
        key = self.report(details="Seen again on a phone.")
        out = tpub.publish()
        self.assertEqual(self.hub.creates(), [], out)
        (body,) = self.comments(n)
        self.assertIn("## Reported again", body)
        self.assertIn("Reported 20", body)  # the report's date
        self.assertIn("Seen again on a phone.", body)
        self.assertIn("<!-- shepherdr-feedback", body)  # the marker: a lost answer is reconciled, never posted twice
        self.assertEqual(self.row(key)["state"], "filed")
        self.assertEqual(self.row(key)["gate"]["go"], "comment")
        tpub.publish()
        self.assertEqual(len(self.hub.writes()), 1)

    def test_a_report_a_closed_fix_covers_is_held_and_one_after_its_install_posts(self):
        self.closed(LINE, 3600000)
        key = self.report()
        out = tpub.publish()
        self.assertEqual(self.hub.writes(), [], out)
        v = self.row(key)["gate"]
        self.assertEqual(v["go"], "held")
        self.assertIn("fixed before", v["why"])
        self.assertEqual(tpub.waiting_rows(), [])
        # the same problem, a fix that closed long before the report: it came back, and is filed
        self.hub.issues[max(self.hub.issues)]["closed_at"] = iso(gate.now() - gate.FRESH_MS - 3600000)
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)

    def test_a_new_report_posts_once(self):
        self.hub.add("Settings page forgets the chosen theme")
        key = self.report()
        tpub.publish()
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)
        self.assertEqual(self.row(key)["gate"]["go"], "post")

    def test_ten_copies_of_one_report_make_one_issue(self):
        keys = {self.report(line=c) for c in COPIES}
        self.assertGreater(len(keys), 5)  # different words: different rows
        out = tpub.publish()
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1, out)
        self.assertLessEqual(len(self.hub.writes()), 2)  # the issue, and at most one comment a day on it
        goes = [self.row(k)["gate"]["go"] for k in keys]
        self.assertEqual(goes.count("post"), 1, goes)

    def test_maybe_a_duplicate_is_held_for_one_judgement_and_never_posted_on_doubt(self):
        n = self.hub.add("The reply bubble misses which message it quotes")
        key = self.report(line="The reply bubble misses its quote in chat")
        tpub.publish()
        self.assertEqual(self.hub.writes(), [])
        self.assertEqual(self.row(key)["gate"]["go"], "maybe")
        self.assertEqual(tpub.waiting_rows(), [])
        code, out = self.triage("maybe", "--json")
        (row,) = json.loads(out)
        self.assertEqual([c["ref"] for c in row["candidates"]], [f"#{n}"])
        # the judge's answer is checked against its candidates
        bad = os.path.join(self.dir, "bad.json")
        with open(bad, "w") as f:
            json.dump([{"key": key, "same_as": "#999", "why": "made up"}], f)
        code, out = self.triage("judge", bad, "--json")
        self.assertEqual(json.loads(out)["applied"], [])
        good = os.path.join(self.dir, "good.json")
        with open(good, "w") as f:
            json.dump([{"key": key, "same_as": None, "why": "a different part: the quote, not the link"}], f)
        code, out = self.triage("judge", good, "--json")
        self.assertEqual(json.loads(out)["applied"], [key])
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)

    def test_the_judge_naming_the_issue_makes_it_a_comment(self):
        n = self.hub.add("The reply bubble misses which message it quotes")
        key = self.report(line="The reply bubble misses its quote in chat")
        tpub.publish()
        good = os.path.join(self.dir, "good.json")
        with open(good, "w") as f:
            json.dump([{"key": key, "same_as": f"#{n}", "why": "the same missing quote"}], f)
        self.triage("judge", good)
        tpub.publish()
        self.assertEqual(self.hub.creates(), [])
        self.assertEqual(len(self.comments(n)), 1)

    def test_the_persons_own_yes_posts_a_held_report_and_the_batch_yes_never_does(self):
        self.closed(LINE, 3600000)
        key = self.report(caller=OTHER)  # another space: waits for a yes either way
        tpub.publish()
        p = self.row(key)
        dr = p["draft"]
        h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
        row = {"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "hash": h, "at": tri.now() + 1, "by": "app"}
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{**row, "from": "batch", "batch": "b" * 64}]}, f)
        tpub.publish()
        self.assertEqual(self.hub.writes(), [])
        self.app_yes(key)  # Post it on the Feedback page: the person's own
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)
        self.assertEqual(self.row(key)["gate"]["how"], "person")

    def test_a_lost_answer_holds_the_same_problem_in_other_words_until_it_is_found(self):
        a, b = self.report(), self.report(line=COPIES[3])
        self.assertNotEqual(a, b)
        self.hub.mode = "lose"
        out = tpub.publish()
        self.assertEqual((out["unsure"], len(self.hub.creates())), (1, 1), out)
        self.assertEqual({self.row(k)["gate"]["go"] for k in (a, b)}, {"post", "maybe"})
        self.hub.mode = "ok"
        tpub.publish()
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)

    def test_the_assistant_is_told_only_once_the_news_is_sent(self):
        self.tasks({"id": 5, "title": LINE, "prompt": "Show the quote above a reply.", "state": "queued"})
        key = self.report()
        with mock.patch.object(tri, "tell", lambda space, text: False):  # no Assistant there now
            tpub.publish()
        self.assertNotIn("told", self.row(key)["gate"])
        tpub.publish()
        tpub.publish()
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.row(key)["gate"]["told"], "AC-5")

    def test_nothing_new_posts_when_github_cant_be_read_for_the_check(self):
        self.report()
        with mock.patch.object(gate, "read_issues", side_effect=OSError("down")):
            out = tpub.publish()
        self.assertEqual(self.hub.writes(), [])
        self.assertIn("duplicates", out["why"])

    def test_triage_gate_says_where_a_by_hand_filing_belongs(self):
        n = self.hub.add(LINE)
        code, out = self.triage("gate", "--title", "The reply bubble never shows which message it answers", "--json")
        v = json.loads(out)
        self.assertEqual((v["go"], v["issue"]["number"]), ("comment", n))
        self.assertEqual(self.hub.writes(), [])  # read only


class FileGate(World):
    """`feedback --file` (an Assistant drafting before Triage is on): the gate before the draft."""

    def setUp(self):
        super().setUp()
        from test_feedback_post import GitHub
        self.github = GitHub()
        for p in (mock.patch.object(fb, "run", self.github),):
            p.start()
            self.addCleanup(p.stop)
        from test_feedback_post import FORK
        self.repo = FORK  # the gate runs only for a destination of the person's own (never upstream's)
        self.settings({"here": "vm-test", "everywhere": {"agents": {"feedback_repo": FORK}}})
        self.checkout = os.path.realpath(tempfile.mkdtemp(prefix="gate-repo-"))
        self.addCleanup(shutil.rmtree, self.checkout, True)
        subprocess.run(["git", "-C", self.checkout, "init", "-q"], check=True)
        subprocess.run(["git", "-C", self.checkout, "remote", "add", "origin", f"https://github.com/{self.repo}.git"], check=True)
        tasks = os.path.join(self.dir, "tasks")
        os.makedirs(tasks, exist_ok=True)
        p = mock.patch.object(store, "STORE", tasks)
        p.start()
        self.addCleanup(p.stop)

    def open_issue(self, title):
        n = 7 + len(self.github.made)
        self.github.made.append({"repo": self.repo, "number": n, "title": title, "body": "",
                                 "html_url": f"https://github.com/{self.repo}/issues/{n}"})
        return n

    def file_it(self, key, *more):
        from test_feedback_post import ASSISTANT
        self.caller = ASSISTANT
        code, out = self.say("--key", key, "--file", "--happened", "It shows no quote.", *more, "--json")
        return json.loads(out)

    def report(self, line=LINE):
        from test_feedback_found import TASK
        self.caller = TASK
        code, out = self.say(line, "--details", "Seen in the chat.", "--json")
        return json.loads(out)["key"]

    def test_an_open_issue_makes_the_draft_a_comment(self):
        n = self.open_issue("The reply bubble never shows which message it answers")
        out = self.file_it(self.report())
        self.assertEqual(out["draft"]["target"], {"repo": self.repo, "action": "comment", "issue": n})
        self.assertEqual(self.github.posts(), [])

    def test_a_task_on_it_means_nothing_is_drafted(self):
        with open(os.path.join(store.STORE, "up.json"), "w") as f:
            json.dump({"folder": self.checkout, "prefix": "UP", "tasks": [{"id": 1, "title": LINE, "state": "running"}]}, f)
        out = self.file_it(self.report())
        self.assertEqual((out["kept"], out["why"], out["gate"]["go"]), (False, "gate", "attach"))

    def test_maybe_a_duplicate_asks_and_new_drafts_anyway(self):
        self.open_issue("The reply bubble misses which message it quotes")
        key = self.report(line="The reply bubble misses its quote in chat")
        out = self.file_it(key)
        self.assertEqual((out["kept"], out["gate"]["go"]), (False, "maybe"))
        out = self.file_it(key, "--new")
        self.assertEqual(out["draft"]["target"]["action"], "create")


if __name__ == "__main__":
    unittest.main()

    def test_nothing_is_drafted_when_github_cant_be_read(self):
        key = self.report()
        with mock.patch.object(gate, "read_issues", side_effect=OSError("down")):
            out = self.file_it(key)
        self.assertEqual((out["kept"], out["why"]), (False, "gate-unread"))
        self.assertNotIn("draft", fb.problems_read()[key])

    def test_upstreams_repo_gets_no_gate_so_nothing_is_ever_drafted_onto_its_issues(self):
        self.settings({"here": "vm-test", "everywhere": {"agents": {}}})
        self.repo = fb.REPO
        self.open_issue("The reply bubble never shows which message it answers")
        out = self.file_it(self.report())
        self.assertEqual(out["draft"]["target"]["action"], "create")  # upstream's own feature, as before
