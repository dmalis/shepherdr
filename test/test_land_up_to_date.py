"""What lands is what was checked (layer 8, dmalis/shepherdr#832; docs/specs/layers/8-the-review-ledger.md, "What lands
is what was checked"). Two pull requests that each passed alone merged one after the other and main went over its code
budget: GitHub's merge pins only the head, and its baseRefOid lagged three merges behind main (#1005). With Land only
up to date on (the default), the Merge gate lets a task land only when its head has its base's newest commit, read from
the branch itself, in its history: its checks at head then ran on exactly what lands. One task per repo waits in line;
at its turn its worker brings it up to date. The pre-ready checks measure against that same commit, on or off.

Every test goes through the Merge gate's one decision (merge_gate.decide) and GitHub's port in memory (MemoryForge):
a task lands when decide says go, by the port's merge, which moves the base on."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import no_base_ci  # noqa: E402
from memory_ports import MemoryForge  # noqa: E402
from shepherdr_task import effective_settings as E  # noqa: E402
from shepherdr_task import land_line, merge_gate, pre_ready  # noqa: E402
from shepherdr_task.github_port import GhCli  # noqa: E402


def setUpModule():
    no_base_ci.base_without_ci()   # When main breaks is another hold's: a base with no CI here


def tearDownModule():
    no_base_ci.restore()


GREEN = [{"name": "check", "workflowName": "Check", "conclusion": "SUCCESS", "status": "COMPLETED"}]


class S:
    """One task list in one folder: what the gate reads of it."""

    def __init__(self, tasks):
        self.loc, self.data, self.dirty = {"folder": "/nowhere", "kind": "folder"}, {"tasks": tasks}, False

    def name(self, t):
        return t["title"]

    def ref(self, t):
        return t["id"]


def task(n, title):
    return {"id": f"SD-{n}", "title": title, "state": "ready", "base": "main", "auto_merge": "checks",
            "pr": {"number": n, "repo": "o/r"}}


class Line(unittest.TestCase):
    """Three tasks of one list branched from main's t0, each with its checks green at its head."""

    def setUp(self):
        self.forge = MemoryForge(prs=[{"repo": "o/r", "number": n, "state": "OPEN", "baseRefName": "main", "headRefOid": h}
                                      for n, h in ((1, "a1"), (2, "b1"), (3, "c1"))],
                                 tips={("o/r", "main"): "t0"}, parents={"t0": [], "a1": ["t0"], "b1": ["t0"], "c1": ["t0"]})
        self.a, self.b, self.c = task(1, "Fix login"), task(2, "Add search"), task(3, "Tidy menus")
        self.s = S([self.a, self.b, self.c])
        self.setting = None   # Land only up to date as the settings file has it: None, the default

    def settings(self, path=None):
        return E.Read({"everywhere": {"tasks": {"land_up_to_date": self.setting}}} if self.setting is not None else {}, "ok")

    def land(self, t, head=None):
        """The one merge call: the gate decides at the head GitHub shows, and only a go merges. -> the hold, or None."""
        head = head or self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"]
        v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "baseRefOid": "t0", "statusCheckRollup": GREEN}
        with mock.patch.object(E, "read", self.settings):
            held, _ = merge_gate.decide(self.s, t, head, v, forge=self.forge)
        if held:
            return held
        self.assertEqual(self.forge.merge("o/r", t["pr"]["number"], head, "a@users.noreply.github.com"), (True, ""))
        t["state"] = "done"
        return None

    def rebase(self, t, head):
        """Its worker brought it up to date: a new head on the base's newest commit, its checks green, handed in."""
        self.forge.parents[head] = [self.forge.tips[("o/r", "main")]]
        self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"] = head
        t["state"] = "ready"

    def landed(self):
        return [(number, head) for _, number, head, _, _ in self.forge.merges]


class LandOnlyUpToDate(Line):
    def test_two_tasks_ready_at_once_never_both_land_on_checks_of_an_old_base(self):
        self.assertIsNone(self.land(self.a), "up to date with main: its checks ran on what lands")
        held = self.land(self.b)
        self.assertEqual((held.reason, held.owner), ("up-to-date", "worker"), "behind main now: its worker's, at its turn")
        self.assertIn("main's newest commit (merge-1)", held.words)
        self.assertFalse(merge_gate.merge_waits(held.words), "its worker rebases: no wait that lasts forever")
        self.assertEqual(self.landed(), [(1, "a1")], "never both on checks of the old base")
        self.rebase(self.b, "b2")
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b2")], "it lands at the commit that has main's newest in it")

    def test_a_base_that_moves_after_the_gate_said_go_holds_the_merge_call(self):
        """Review round 1: A lands while B writes its landing record (between decide and GitHub's merge): the one
        merge call reads the base again and holds B for its worker, never merging it on the old base's checks."""
        from shepherdr_task import landing, merge_guard
        a_lands = lambda *a, **k: self.land(self.a)   # noqa: E731
        v = {"state": "OPEN", "headRefOid": "b1", "baseRefName": "main", "statusCheckRollup": GREEN}
        with mock.patch.object(E, "read", self.settings), mock.patch.object(landing, "write", a_lands), \
                mock.patch.object(landing, "saved_first", lambda s, t: None), \
                mock.patch.object(merge_guard, "author_email", lambda t, s, call: ("a@users.noreply.github.com", None)):
            ok, err, held = merge_guard.pr_merge(self.b, "b1", v=v, s=self.s, forge=self.forge)
        self.assertEqual((ok, held), (False, True))
        self.assertIn("main's newest commit (merge-1)", err)
        self.assertEqual(self.landed(), [(1, "a1")])

    def test_one_task_per_repo_waits_in_line_with_its_place_on_its_row(self):
        self.land(self.a)
        self.assertEqual(self.land(self.b).owner, "worker")
        self.b["state"] = "running"   # its worker rebases: it keeps its turn
        held = self.land(self.c)
        self.assertEqual((held.reason, held.words), ("up-to-date", "Waits its turn to land: 2nd in line, after Add search"))
        self.assertTrue(merge_gate.merge_waits(held.words))
        self.assertEqual(self.c["pr"]["wait"], held.words, "its row shows its place in line")
        self.rebase(self.b, "b2")
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.land(self.c).owner, "worker", "its turn came after the one before it landed")
        self.assertNotIn("wait", self.c["pr"])
        self.rebase(self.c, "c2")
        self.assertIsNone(self.land(self.c))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b2"), (3, "c2")])

    def test_an_up_to_date_task_waits_behind_the_one_whose_turn_it_is(self):
        self.land(self.a)
        self.land(self.b)   # its turn
        self.rebase(self.c, "c2")   # its own worker rebased meanwhile: up to date, but second in line
        self.assertTrue(self.land(self.c).words.startswith(land_line.IN_LINE))
        self.assertEqual(self.landed(), [(1, "a1")])

    def test_a_task_held_by_an_earlier_hold_leaves_the_line_and_a_turn_stays(self):
        self.land(self.a)
        self.land(self.b)   # its turn
        self.land(self.c)   # in line behind it
        self.rebase(self.b, "b2")
        red = [{**GREEN[0], "conclusion": "FAILURE"}]
        for t, head in ((self.b, "b2"), (self.c, "c1")):
            v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": red}
            with mock.patch.object(E, "read", self.settings):
                held, _ = merge_gate.decide(self.s, t, head, v, forge=self.forge)
            self.assertEqual(held.reason, "checks")
        self.assertTrue(self.b[land_line.KEY].get("turn"), "a check failed after its rebase: its turn stays while its worker fixes it")
        self.assertNotIn(land_line.KEY, self.c, "out of line until nothing before this hold holds it")

    def test_a_ready_task_whose_merge_was_withdrawn_holds_no_line(self):
        self.land(self.a)
        self.land(self.b)   # its turn
        self.land(self.c)   # behind it
        from shepherdr_task import landing
        landing.withdraw(self.b)   # the person's Stop: its merge is no longer on its way
        self.assertEqual(self.land(self.c).owner, "worker", "its turn now")

    def test_a_base_github_cannot_show_holds_the_merge_and_says_so(self):
        del self.forge.tips[("o/r", "main")]
        held = self.land(self.a)
        self.assertEqual(held.words, land_line.UNREAD)
        self.assertTrue(merge_gate.merge_waits(held.words))
        self.assertEqual(self.a["pr"]["wait"], land_line.UNREAD)
        self.assertEqual(self.landed(), [])

    def test_a_base_with_github_s_merge_queue_lands_through_it_as_before(self):
        """GitHub's queue checks each entry on the base's newest commit itself: a task behind goes to it, no rebase."""
        self.forge.queues.add(("o/r", "main"))
        self.assertIsNone(self.land(self.a))
        self.assertIsNone(self.land(self.b))
        self.assertNotIn(land_line.KEY, self.b)

    def test_off_both_land_as_before(self):
        """The old behaviour, pinned: with Land only up to date off, a task behind its base lands on its own checks."""
        self.setting = False
        self.assertIsNone(self.land(self.a))
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b1")])
        self.assertNotIn(land_line.KEY, self.b)


class PreReadyOnTheRealTip(Line):
    """B's part, on or off: the pre-ready checks' last run counts only on the base's newest commit read from the branch,
    never on a pull request's baseRefOid, which GitHub refreshes only later (#1005 merged on one three merges old)."""

    def test_a_run_on_a_base_github_s_view_still_shows_waits_for_one_on_the_newest(self):
        for setting in (None, False):
            with self.subTest(setting=setting):
                self.setUp()
                self.setting = setting
                self.land(self.a)
                self.rebase(self.b, "b2")   # up to date: only the pre-ready hold is left
                self.b[pre_ready.KEY] = {"head": "b2", "base": "t0"}   # its run, on main before a's merge
                held = self.land(self.b)   # its view still says baseRefOid t0
                self.assertEqual((held.reason, held.words), ("pre-ready", pre_ready.AGAIN))
                self.assertEqual(self.b[pre_ready.OWED], {"head": "b2", "base": "merge-1"})
                self.b[pre_ready.KEY] = {"head": "b2", "base": "merge-1"}
                self.assertIsNone(self.land(self.b))

    def test_a_kept_run_with_a_base_github_cannot_show_waits(self):
        self.a[pre_ready.KEY] = {"head": "a1", "base": "t0"}
        self.setting = False
        del self.forge.tips[("o/r", "main")]
        held = self.land(self.a)
        self.assertEqual((held.reason, held.words), ("pre-ready", land_line.UNREAD))


class TheRealAdapter(unittest.TestCase):
    """GhCli reads the base's newest commit from the branch (the refs API) and whether a head has it from the compare
    API; anything GitHub doesn't answer is None, never a yes."""

    def test_it_asks_the_branch_and_the_compare(self):
        calls = []
        answers = {"repos/o/r/git/ref/heads/release/2": "t9", "repos/o/r/compare/t9...h1": "ahead",
                   "repos/o/r/compare/t9...h2": "diverged", "repos/o/r/compare/t9...t9": "identical"}

        def gh(*a):
            calls.append(a)
            return (True, answers[a[1]], "") if a[1] in answers else (False, "", "HTTP 502")
        g = GhCli(gh)
        self.assertEqual(g.tip("o/r", "release/2"), "t9")
        self.assertEqual(calls[0], ("api", "repos/o/r/git/ref/heads/release/2", "--jq", ".object.sha"))
        self.assertEqual([g.contains("o/r", h, "t9") for h in ("h1", "h2", "t9", "h3")], [True, False, True, None])
        self.assertIsNone(g.tip("o/r", "gone"))
        queue = {"MQ_1": True, "null": False, "": False}
        for out, want in queue.items():
            g = GhCli(lambda *a, out=out: calls.append(a) or (True, out, ""))
            self.assertEqual(g.has_queue("o/r", "main"), want, out)
        self.assertIn("branch=main", calls[-1])
        self.assertIsNone(GhCli(lambda *a: (False, "", "HTTP 502")).has_queue("o/r", "main"))


if __name__ == "__main__":
    unittest.main()
