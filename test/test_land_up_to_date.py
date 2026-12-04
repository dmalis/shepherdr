"""What lands is what was checked (layer 8, dmalis/shepherdr#832; docs/specs/layers/8-the-review-ledger.md, "What lands
is what was checked"). Two pull requests that each passed alone merged one after the other and main went over its code
budget: GitHub's merge pins only the head, and its baseRefOid lagged three merges behind main (#1005). With Land only
up to date on (the default), the Merge gate lets a task land only when its head has its base's newest commit, read from
the branch itself, in its history: its checks at head then ran on exactly what lands. One task per repo waits in line.
The pre-ready checks measure against that same commit, on or off.

#1062: at its turn Herdr brings it up to date itself, no agent: its branch rebased onto the base's newest in its own
worktree and pushed, its checks run again, and it lands. Only a real conflict goes to its worker.

Every test of the line goes through the Merge gate's one decision (merge_gate.decide) and GitHub's port in memory
(MemoryForge): a task lands when decide says go, by the port's merge, which moves the base on. Its worktree is
Worktrees, in memory too; RebaseHere runs the real rebase and push on real git."""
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
from shepherdr_task import github, land_line, merge_gate, pre_ready, stack  # noqa: E402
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


class Worktrees:
    """The tasks' worktrees, in memory: Herdr's own rebase there (stack.rebase_branch) makes a new head on the base's
    newest commit and pushes it to the forge, unless the task's files conflict; an agent mid-turn there (busy)."""

    def __init__(self, forge):
        self.forge, self.conflicts, self.busy, self.push_fails, self.rebased = forge, set(), set(), set(), []

    def rebase_branch(self, s, t, ref, fork=None):
        if t["id"] in self.conflicts:
            return {"conflict": ["web/src/login.ts"]}
        pull = self.forge.pull[("o/r", t["pr"]["number"])]
        new = pull["headRefOid"] + "r"
        self.forge.parents[new] = [self.forge.tips[("o/r", "main")]]
        self.rebased.append(t["id"])
        if t["id"] in self.push_fails:
            return {"rebased": new, "pr_error": "HTTP 502"}
        t["moved_heads"] = [{"from": pull["headRefOid"], "to": new}]
        pull["headRefOid"], t["pushed"] = new, {"sha": new}
        return {"rebased": new}


class Line(unittest.TestCase):
    """Three tasks of one list branched from main's t0, each with its checks green at its head."""

    def setUp(self):
        self.forge = MemoryForge(prs=[{"repo": "o/r", "number": n, "state": "OPEN", "baseRefName": "main", "headRefOid": h}
                                      for n, h in ((1, "a1"), (2, "b1"), (3, "c1"))],
                                 tips={("o/r", "main"): "t0"}, parents={"t0": [], "a1": ["t0"], "b1": ["t0"], "c1": ["t0"]})
        self.a, self.b, self.c = task(1, "Fix login"), task(2, "Add search"), task(3, "Tidy menus")
        self.s = S([self.a, self.b, self.c])
        self.setting = None   # Land only up to date as the settings file has it: None, the default
        self.trees = Worktrees(self.forge)
        for target, attr, fake in ((stack, "rebase_branch", self.trees.rebase_branch),
                                   (github, "base_tip_ref", lambda s, t, fetch=False: "refs/remotes/origin/main"),
                                   (github, "mid_turn", lambda s, t: t["id"] in self.trees.busy)):
            patch = mock.patch.object(target, attr, fake)
            patch.start()
            self.addCleanup(patch.stop)
        for t in (self.a, self.b, self.c):
            t["worktree"] = "/nowhere/" + t["id"]   # a folder of its own (in memory: Worktrees)

    def settings(self, path=None):
        return E.Read({"everywhere": {"tasks": {"land_up_to_date": self.setting}}} if self.setting is not None else {}, "ok")

    def land(self, t, head=None, **view):
        """The one merge call: the gate decides at the head GitHub shows, and only a go merges. -> the hold, or None."""
        head = head or self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"]
        v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "baseRefOid": "t0", "statusCheckRollup": GREEN, **view}
        with mock.patch.object(E, "read", self.settings):
            held, _ = merge_gate.decide(self.s, t, head, v, forge=self.forge)
        if held:
            return held
        self.assertEqual(self.forge.merge("o/r", t["pr"]["number"], head, "a@users.noreply.github.com"), (True, ""))
        t["state"] = "done"
        return None

    def rebase(self, t, head):
        """Its own worker brought it up to date: a new head on the base's newest commit, its checks green, handed in."""
        self.forge.parents[head] = [self.forge.tips[("o/r", "main")]]
        self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"] = head
        t["state"] = "ready"

    def landed(self):
        return [(number, head) for _, number, head, _, _ in self.forge.merges]

    def brought_up(self, held):
        """Herdr brought it up to date itself: a wait (never its worker's), its row saying so."""
        self.assertEqual((held.reason, held.owner), ("up-to-date", "shepherdr"), held.words)
        self.assertTrue(held.words.startswith(land_line.UPDATED), held.words)
        self.assertTrue(merge_gate.merge_waits(held.words))


class LandOnlyUpToDate(Line):
    def test_a_task_only_behind_main_lands_without_its_agent(self):
        """#1062: the developer never rebases by hand, nor waits for an agent that can't start: Herdr rebases it in its
        own worktree, its checks run on the rebased commit, and it lands there."""
        self.assertIsNone(self.land(self.a), "up to date with main: its checks ran on what lands")
        held = self.land(self.b)
        self.brought_up(held)
        self.assertIn("main (merge-1)", held.words)
        self.assertEqual(self.b["pr"]["wait"], held.words, "its row says it was brought up to date")
        self.assertEqual((self.landed(), self.b["state"]), ([(1, "a1")], "ready"), "never on checks of the old base")
        self.assertIsNone(self.land(self.b))   # its checks passed on the rebased commit (a merge waits while they run)
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b1r")], "it lands at the rebased commit, main's newest in it")
        self.assertNotIn(land_line.KEY, self.b)

    def test_only_a_real_conflict_goes_to_its_worker(self):
        self.land(self.a)
        self.trees.conflicts.add(self.b["id"])
        held = self.land(self.b)
        self.assertEqual((held.reason, held.owner), ("up-to-date", "worker"))
        self.assertIn("conflicts with main's newest commit (merge-1) in web/src/login.ts", held.words)
        self.assertFalse(merge_gate.merge_waits(held.words), "a merge failure: its worker resolves it")
        self.assertNotIn("wait", self.b["pr"])
        self.assertTrue(self.b[land_line.KEY].get("turn"), "it keeps its turn while its worker resolves it")
        self.rebase(self.b, "b2")
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b2")])

    def test_its_agent_mid_turn_in_its_folder_waits_for_that_turn_to_end(self):
        self.land(self.a)
        self.trees.busy.add(self.b["id"])
        held = self.land(self.b)
        self.assertEqual((held.words, held.owner), (land_line.AT_WORK, "shepherdr"))
        self.assertEqual(self.trees.rebased, [], "never a rebase under a working agent")
        self.trees.busy.clear()
        self.brought_up(self.land(self.b))

    def test_a_push_that_did_not_go_out_waits_and_is_tried_again(self):
        self.land(self.a)
        self.trees.push_fails.add(self.b["id"])
        held = self.land(self.b)
        self.assertTrue(held.words.startswith(land_line.PUSH_WAIT), held.words)
        self.assertTrue(merge_gate.merge_waits(held.words))
        self.assertEqual(self.landed(), [(1, "a1")])

    def test_a_folder_at_another_commit_than_the_one_that_lands_goes_to_its_worker(self):
        """Commits its worker made after its hand-in are never pushed and landed unseen by a rebase of Herdr's."""
        import tempfile
        import subprocess
        self.land(self.a)
        wt = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, wt, True)
        subprocess.run(["git", "-C", wt, "init", "-q"], check=True)
        subprocess.run(["git", "-C", wt, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                       check=True)
        self.b["worktree"] = wt
        held = self.land(self.b)
        self.assertEqual(held.owner, "worker")
        self.assertIn("not at b1, the commit that lands", held.words)
        self.assertEqual(self.trees.rebased, [])

    def test_the_person_s_accept_carries_to_the_rebased_commit(self):
        """Herdr's own clean rebase is the same work on a new base: the Accept the person gave it still lands it."""
        self.land(self.a)
        self.b["landing_accepted"] = {"head": "b1", "base": "main", "seen": True}
        self.brought_up(self.land(self.b))
        self.assertEqual(self.b["landing_accepted"], {"head": "b1r", "base": "main"})

    def test_a_base_that_moves_after_the_gate_said_go_holds_the_merge_call(self):
        """Review round 1: A lands while B writes its landing record (between decide and GitHub's merge): the one
        merge call reads the base again and holds B, never merging it on the old base's checks."""
        from shepherdr_task import landing, merge_guard
        a_lands = lambda *a, **k: self.land(self.a)   # noqa: E731
        v = {"state": "OPEN", "headRefOid": "b1", "baseRefName": "main", "statusCheckRollup": GREEN}
        with mock.patch.object(E, "read", self.settings), mock.patch.object(landing, "write", a_lands), \
                mock.patch.object(landing, "saved_first", lambda s, t: None), \
                mock.patch.object(merge_guard, "author_email", lambda t, s, call: ("a@users.noreply.github.com", None)):
            ok, err, held = merge_guard.pr_merge(self.b, "b1", v=v, s=self.s, forge=self.forge)
        self.assertEqual((ok, held), (False, True))
        self.assertTrue(err.startswith(land_line.UPDATED + "main (merge-1)"), err)
        self.assertEqual(self.landed(), [(1, "a1")])

    def test_one_task_per_repo_waits_in_line_with_its_place_on_its_row(self):
        self.land(self.a)
        self.brought_up(self.land(self.b))
        held = self.land(self.c)
        self.assertEqual((held.reason, held.words), ("up-to-date", "Waits its turn to land: 2nd in line, after Add search"))
        self.assertTrue(merge_gate.merge_waits(held.words))
        self.assertEqual(self.c["pr"]["wait"], held.words, "its row shows its place in line")
        self.assertIsNone(self.land(self.b))
        self.brought_up(self.land(self.c))   # its turn came after the one before it landed
        self.assertIsNone(self.land(self.c))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b1r"), (3, "c1r")])
        self.assertEqual(self.trees.rebased, ["SD-2", "SD-3"], "one at a time: never every task at each base move")

    def test_an_up_to_date_task_waits_behind_the_one_whose_turn_it_is(self):
        self.land(self.a)
        self.land(self.b)   # its turn
        self.rebase(self.c, "c2")   # its own worker rebased meanwhile: up to date, but second in line
        self.assertTrue(self.land(self.c).words.startswith(land_line.IN_LINE))
        self.assertEqual(self.landed(), [(1, "a1")])

    def test_a_task_held_by_an_earlier_hold_leaves_the_line_and_a_turn_stays(self):
        self.land(self.a)
        self.land(self.b)   # its turn: brought up to date
        self.land(self.c)   # in line behind it
        red = [{**GREEN[0], "conclusion": "FAILURE"}]
        for t, head in ((self.b, "b1r"), (self.c, "c1")):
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
        self.brought_up(self.land(self.c))   # its turn now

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
        self.assertEqual(self.trees.rebased, [])

    def test_off_both_land_as_before(self):
        """The old behaviour, pinned: with Land only up to date off, a task behind its base lands on its own checks."""
        self.setting = False
        self.assertIsNone(self.land(self.a))
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b1")])
        self.assertNotIn(land_line.KEY, self.b)

    def test_off_and_github_s_up_to_date_rule_brings_it_up_to_date_too(self):
        """#1062: GitHub's own rule ("Require branches to be up to date", mergeStateStatus BEHIND) refuses the merge
        anyway: Herdr brings it up to date as it does with the setting on, never its worker."""
        self.setting = False
        self.land(self.a)
        self.brought_up(self.land(self.b, mergeStateStatus="BEHIND"))
        self.assertIsNone(self.land(self.b))
        self.assertEqual(self.landed(), [(1, "a1"), (2, "b1r")])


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


class RebaseHere(unittest.TestCase):
    """Herdr's own rebase in a task's worktree and its push (stack.rebase_branch, what bring_up asks), on real git: a
    remote, the project's folder and the task's worktree, all in this test's temp folder."""

    def setUp(self):
        import tempfile
        self.root = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.root, True)
        self.remote, self.main = os.path.join(self.root, "remote.git"), os.path.join(self.root, "proj")
        self.wt = os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "--bare", "-b", "main", self.remote)
        self.git(self.root, "clone", "-q", self.remote, self.main)
        self.write(self.main, "app.txt", "one\ntwo\nthree\n")
        self.git(self.main, "add", ".")
        self.git(self.main, "commit", "-q", "-m", "start")
        self.git(self.main, "push", "-q", "origin", "HEAD:main")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/b", self.wt)
        self.write(self.wt, "search.txt", "search\n")
        self.git(self.wt, "add", ".")
        self.git(self.wt, "commit", "-q", "-m", "Add search")
        self.git(self.wt, "push", "-q", "origin", "task/b")
        self.head = self.git(self.wt, "rev-parse", "HEAD")
        self.t = {"id": "SD-2", "title": "Add search", "state": "ready", "mode": "worktree", "worktree": self.wt,
                  "branch": "task/b", "base": "main", "head": self.head, "pushed": {"sha": self.head},
                  "pr": {"number": 2, "repo": "o/r"}}
        self.s = S([self.t])
        self.s.loc["folder"] = self.main

    def git(self, cwd, *args):
        import subprocess
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        return subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

    def write(self, folder, name, text):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def main_moves(self, text):
        """Another task landed on main: a commit there that changes app.txt."""
        self.write(self.main, "app.txt", text)
        self.git(self.main, "commit", "-qam", "Fix login")
        self.git(self.main, "push", "-q", "origin", "HEAD:main")
        return self.git(self.main, "rev-parse", "HEAD")

    def test_a_clean_rebase_goes_out_with_its_review_carried(self):
        tip = self.main_moves("one\nTWO\nthree\n")
        res = stack.rebase_branch(self.s, self.t, github.base_tip_ref(self.s, self.t, fetch=True))
        new = res.get("rebased")
        self.assertEqual(set(res), {"rebased"}, res)
        self.assertEqual(self.git(self.remote, "rev-parse", "task/b"), new, "pushed: GitHub's checks run on it")
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD~1"), tip, "on main's newest, its own commit on top")
        self.assertEqual((self.t["pushed"]["sha"], self.t["head"]), (new, new), "the merge is pinned to it")
        self.assertEqual(self.t["moved_heads"][-1]["from"], self.head, "its review round carries over")

    def test_a_conflict_is_left_as_it_was_for_its_worker(self):
        self.write(self.wt, "app.txt", "one\nmine\nthree\n")
        self.git(self.wt, "commit", "-qam", "Change two")
        self.git(self.wt, "push", "-q", "origin", "task/b")
        before = self.git(self.wt, "rev-parse", "HEAD")
        self.main_moves("one\ntheirs\nthree\n")
        res = stack.rebase_branch(self.s, self.t, github.base_tip_ref(self.s, self.t, fetch=True))
        self.assertEqual(res, {"conflict": ["app.txt"]})
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD"), before, "nothing changed in its folder")
        self.assertEqual(self.git(self.wt, "status", "--porcelain"), "", "no rebase left under way")
        self.assertEqual(self.git(self.remote, "rev-parse", "task/b"), before, "nothing pushed")


if __name__ == "__main__":
    unittest.main()
