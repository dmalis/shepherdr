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

REBASE_BRANCH = stack.rebase_branch   # Herdr's real rebase, before Line's in-memory Worktrees stands in for it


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

    def order(self, s=None):
        """The one order of main's line, head first, as land_line keeps it."""
        return [x["title"] for x in land_line.line(s or self.s, "o/r", "main")]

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
        self.assertEqual(self.order(), [], "landed: out of the line")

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
        merge call reads the base again and holds B, never merging it on the old base's checks. (A is merged on GitHub
        by hand: in the line, only its head lands.)"""
        from shepherdr_task import landing, merge_guard
        a_lands = lambda *a, **k: self.forge.merge("o/r", 1, "a1", "a@users.noreply.github.com") and None   # noqa: E731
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

    def test_a_task_held_by_an_earlier_hold_leaves_the_line_and_a_head_whose_check_failed_steps_aside(self):
        """The landing queue that circled: a head that can't land never holds the rest. Its checks running after its
        rebase keep its turn; a check failed there sends it back to its worker, and the next goes."""
        self.land(self.a)
        self.land(self.b)   # its turn: brought up to date
        self.land(self.c)   # in line behind it
        running = [{**GREEN[0], "conclusion": "", "status": "IN_PROGRESS"}]
        v = {"state": "OPEN", "headRefOid": "b1r", "baseRefName": "main", "statusCheckRollup": running}
        with mock.patch.object(E, "read", self.settings):
            merge_gate.decide(self.s, self.b, "b1r", v, forge=self.forge)
        self.assertEqual(self.order(), ["Add search", "Tidy menus"], "its checks run on the rebased commit: still the head")
        red = [{**GREEN[0], "conclusion": "FAILURE"}]
        for t, head in ((self.b, "b1r"), (self.c, "c1")):
            v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": red}
            with mock.patch.object(E, "read", self.settings):
                held, _ = merge_gate.decide(self.s, t, head, v, forge=self.forge)
            self.assertEqual(held.reason, "checks")
        self.assertEqual(self.order(), [], "out of line until nothing before this hold holds it, a head too")
        self.c["state"] = "ready"
        self.brought_up(self.land(self.c))   # the next goes: never behind one its worker fixes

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
        self.assertEqual(self.order(), [])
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


class NeverCircles(Line):
    """The landing queue that circled (2026-12-05): three green, mergeable tasks of one repo each waited "3rd in line,
    after" the next, five of another did the same, and nothing landed for hours until the Assistant merged them on
    GitHub by hand. A scheduler's tick asks each Ready task's one merge call (merge_guard.pr_merge: the gate's decide,
    then the line asked again right before GitHub's merge) in the list's order; green work lands one after another."""

    def more(self, *names):
        """Further tasks of the same list, branched from main's t0, green at their heads."""
        for i, name in enumerate(names, start=len(self.s.data["tasks"]) + 1):
            self.forge.pull[("o/r", i)] = {"repo": "o/r", "number": i, "state": "OPEN", "baseRefName": "main",
                                           "headRefOid": f"h{i}"}
            self.forge.parents[f"h{i}"] = ["t0"]
            self.s.data["tasks"].append({**task(i, name), "worktree": f"/nowhere/SD-{i}"})

    def tick(self, s=None, backwards=False):
        """One scheduler pass: each Ready task with its merge on its way asks the one merge call. A failure goes back to
        its worker (Working, as merge_gate.merge_failed does)."""
        from shepherdr_task import landing, merge_guard
        s = s or self.s
        for t in (reversed if backwards else iter)(list(s.data["tasks"])):
            if t["state"] != "ready" or t.get("attention") or t["id"] in getattr(self, "silent", ()):
                continue
            head = self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"]
            v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": GREEN}
            with mock.patch.object(E, "read", self.settings), mock.patch.object(landing, "write", lambda *a, **k: None), \
                    mock.patch.object(landing, "saved_first", lambda s, t: None), \
                    mock.patch.object(merge_guard, "author_email", lambda t, s, call: ("a@users.noreply.github.com", None)):
                ok, err, _ = merge_guard.pr_merge(t, head, v=v, s=s, forge=self.forge)
            if ok:
                t["state"], t["merged"] = "done", True
            elif not merge_gate.merge_waits(err):
                t["state"], t["back"] = "running", err
        self.consistent(s)   # what the pass saves, as the person sees it

    def consistent(self, s):
        """Every row's place names a task really ahead of it, in one order: "Nth in line, after X" is at place N, and X
        right before it. A circle can't pass."""
        order = self.order(s)
        for t in s.data["tasks"]:
            wait = (t.get("pr") or {}).get("wait") or ""
            if t["state"] == "ready" and wait.startswith(land_line.IN_LINE):
                n = int("".join(ch for ch in wait[len(land_line.IN_LINE):].split(" ")[0] if ch.isdigit()))
                after = wait.split(" in line, after ", 1)[1].split(".")[0]
                self.assertEqual((order.index(t["title"]) + 1, order[n - 2]), (n, after), (t["title"], wait, order))

    def until_landed(self, ticks=20, **kw):
        for _ in range(ticks):
            if all(t["state"] != "ready" for t in self.s.data["tasks"]):
                break
            self.tick(**kw)
        return [n for n, _ in self.landed()]

    def test_three_ready_tasks_land_one_after_another(self):
        self.assertEqual(self.until_landed(), [1, 2, 3], "each in turn, with nobody touching them")
        self.assertEqual(self.trees.rebased, ["SD-2", "SD-3"])
        self.assertEqual(self.order(), [])

    def test_five_ready_tasks_land_in_one_order(self):
        self.more("Add filters", "Fix footer")
        self.tick()
        self.assertEqual(self.order(), ["Add search", "Tidy menus", "Add filters", "Fix footer"])
        self.assertEqual(self.s.data["tasks"][4]["pr"]["wait"], "Waits its turn to land: 4th in line, after Add filters")
        self.assertEqual(self.until_landed(), [1, 2, 3, 4, 5])

    def test_a_head_cleared_to_land_keeps_its_place_at_the_merge_call(self):
        """The cause: cleared by the gate, the head left the line, and the merge call's second ask put it at the end."""
        self.land(self.a)
        self.tick()   # Add search brought up to date (its turn), Tidy menus behind it
        self.tick()
        self.assertEqual([n for n, _ in self.landed()], [1, 2], "the head lands at the merge call, never sent back")

    def test_a_head_that_fails_steps_aside_and_the_rest_go_on(self):
        self.trees.conflicts.add(self.b["id"])
        self.tick()
        self.assertEqual(self.b["state"], "running", "its conflict goes to its worker, with its reason")
        self.assertIn("conflicts with main's newest commit", self.b["back"])
        self.assertEqual(self.until_landed(), [1, 3])
        self.trees.conflicts.clear()
        self.rebase(self.b, "b2")   # its worker resolved it and handed it in again: back in line, at the end
        self.assertEqual(self.until_landed(), [1, 3, 2])

    def test_a_stale_turn_of_a_task_that_went_away_is_taken_over(self):
        self.land(self.a)
        self.tick()   # Add search has the turn
        self.assertTrue(self.b[land_line.KEY].get("turn"))
        self.b["state"] = "stopped"   # it went away holding the turn: nobody waits on it
        self.tick()
        self.assertEqual(self.c[land_line.KEY].get("turn"), "merge-1", "Tidy menus takes the turn over")
        self.assertNotIn(land_line.KEY, self.b)

    def test_a_head_that_holds_the_line_past_its_limit_steps_aside_with_its_cause(self):
        """VISION promise 1: a line that hasn't moved for longer than its limit says so, and heals itself."""
        self.land(self.a)
        clock = [land_line.now()]
        with mock.patch.object(land_line, "now", lambda: clock[0]):
            self.trees.busy.add(self.b["id"])   # its agent stays at work in its folder: it can't be brought up to date
            self.tick()
            self.assertEqual(self.b["pr"]["wait"], land_line.AT_WORK)
            self.assertEqual(self.c["pr"]["wait"], "Waits its turn to land: 2nd in line, after Add search")
            clock[0] += land_line.STALL + 1
            self.tick()
        self.assertEqual(self.order(), ["Tidy menus", "Add search"])
        self.assertEqual(self.b["pr"]["wait"], "Waits its turn to land: 2nd in line, after Tidy menus. It held the head "
                         f"for {land_line.STALL // 60000} minutes without landing and stepped aside: {land_line.AT_WORK}")
        self.trees.busy.clear()
        self.assertEqual(self.until_landed(), [1, 3, 2])

    def test_a_head_whose_merge_is_never_asked_again_steps_aside_too(self):
        """A head whose own merge call stops coming (its checks never finish, so the tick never reaches the gate) holds
        no line past the limit: the limit runs from when it became the head."""
        self.land(self.a)
        clock = [land_line.now()]
        with mock.patch.object(land_line, "now", lambda: clock[0]):
            self.tick()   # Add search is the head, Tidy menus behind it
            self.silent = {self.b["id"]}
            self.b["pr"]["wait"] = "Checks are still running."
            clock[0] += land_line.STALL + 1
            self.tick()
        self.assertEqual(self.order(), ["Tidy menus", "Add search"])
        self.assertTrue(self.b["pr"]["wait"].endswith("stepped aside: Checks are still running."), self.b["pr"]["wait"])
        self.silent = set()
        self.assertEqual(self.until_landed(), [1, 3, 2])

    def test_two_schedulers_ticking_in_turn_agree_on_one_order(self):
        """Two schedulers on one list: each takes the list's lock, reads it, ticks and saves (store.Store), in any
        task order; the line is read from the list, so both see the same one."""
        import json
        import tempfile
        self.more("Add filters", "Fix footer")
        path = os.path.join(tempfile.mkdtemp(), "tasks.json")
        self.addCleanup(__import__("shutil").rmtree, os.path.dirname(path), True)
        with open(path, "w") as f:
            json.dump(self.s.data, f)
        for n in range(12):
            with open(path) as f:
                s = S(json.load(f)["tasks"])
            self.tick(s, backwards=bool(n % 2))
            with open(path, "w") as f:
                json.dump(s.data, f)
        self.assertEqual(sorted(n for n, _ in self.landed()), [1, 2, 3, 4, 5], "all landed, none twice")
        self.assertEqual(self.landed()[0][0], 1)


class Saved(S):
    """A task list that lets its lock go around slow git work and reads itself again after, as store.Store.released()
    does: each task stays the same dict, its fields (its pull request's record too) new objects from the file."""

    @__import__("contextlib").contextmanager
    def released(self):
        import copy
        fresh = copy.deepcopy(self.data["tasks"])
        yield
        for old, new in zip(self.data["tasks"], fresh):
            old.clear()
            old.update(new)


class MainMovesUnderEach(Line):
    """dmalis/shepherdr#1136, the livelock on a busy main: "Bell shows open work first" was refused five times as behind
    main. Herdr rebased it at its turn and never pushed it (the list read again during the rebase made its pull request
    record a new object, and the push was skipped), so it went back to its worker; the worker pushed by hand, it joined
    the end of the line, its ~11-minute checks ran again, and main moved before they ended.

    Here Herdr's real rebase (stack.rebase_branch) runs with the list let go and read again (Saved), on worktrees whose
    git is in memory; a pushed commit's checks run for CHECKS ticks; and while each head's checks run, main moves under
    it once (a merge from outside the line: the Assistant's, the person's on GitHub)."""

    CHECKS = 2
    more, consistent = NeverCircles.more, NeverCircles.consistent   # borrowed, not inherited: its tests run once

    def setUp(self):
        super().setUp()
        import tempfile
        self.s = Saved(self.s.data["tasks"])
        self.root = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.root, True)
        self.at, self.runs, self.outside, self.moved_under = {}, {}, 0, set()
        from shepherdr_task import base
        for target, attr, fake in ((stack, "rebase_branch", REBASE_BRANCH), (stack, "git", self.git),
                                   (base, "git", self.git), (stack, "pr_push", self.push)):
            p = mock.patch.object(target, attr, fake)
            p.start()
            self.addCleanup(p.stop)

    def tree(self, t):
        """Its worktree: a real folder, its HEAD in memory (its pull request's head until Herdr rebases it)."""
        wt = os.path.join(self.root, t["id"])
        os.makedirs(wt, exist_ok=True)
        t["worktree"] = wt
        self.at.setdefault(wt, self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"])
        return wt

    def git(self, wt, *args):
        """The git calls Herdr's rebase makes in a worktree, in memory: a rebase puts its one own commit on main's newest."""
        if args[:2] == ("rev-parse", "HEAD"):
            return True, self.at[wt], ""
        if args[:2] == ("rev-parse", "--git-path"):
            return True, os.path.join(wt, ".no-" + args[2]), ""
        if args[0] == "rebase":
            tip, was = self.forge.tips[("o/r", "main")], self.at[wt]
            if tip not in self.forge.parents.get(was, []):
                new = f"{was.rstrip('r0123456789')}{len(self.forge.parents)}r"
                self.forge.parents[new], self.at[wt] = [tip], new
            return True, "", ""
        if args[0] == "merge-base":
            return True, self.forge.tips[("o/r", "main")], ""
        return True, "", ""   # status: nothing uncommitted

    def push(self, s, t, repo):
        """Herdr's push of its branch: GitHub's pull request moves to it and its checks start there."""
        sha = self.at[t["worktree"]]
        self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"] = sha
        t["pushed"] = {"sha": sha}
        self.runs[sha] = 0

    def tick(self, s=None, backwards=False):
        """One scheduler pass, with checks that take time: GitHub shows a pushed head's checks running for CHECKS
        passes, and main moves under the first head whose checks run, once each."""
        from shepherdr_task import landing, merge_guard
        s = s or self.s
        for t in s.data["tasks"]:
            self.tree(t)
        running = [t for t in s.data["tasks"] if t["state"] == "ready"
                   and self.runs.get(self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"], self.CHECKS) < self.CHECKS]
        if running and running[0]["id"] not in self.moved_under:
            self.moved_under.add(running[0]["id"])
            self.outside += 1
            old = self.forge.tips[("o/r", "main")]
            self.forge.parents[f"o{self.outside}"], self.forge.tips[("o/r", "main")] = [old], f"o{self.outside}"
        for t in list(s.data["tasks"]):
            if t["state"] != "ready" or t.get("attention"):
                continue
            head = self.forge.pull[("o/r", t["pr"]["number"])]["headRefOid"]
            done = self.runs.get(head, self.CHECKS) >= self.CHECKS
            rollup = GREEN if done else [{"name": "check", "workflowName": "Check", "conclusion": "", "status": "IN_PROGRESS"}]
            v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": rollup}
            with mock.patch.object(E, "read", self.settings), mock.patch.object(landing, "write", lambda *a, **k: None), \
                    mock.patch.object(landing, "saved_first", lambda s, t: None), \
                    mock.patch.object(merge_guard, "author_email", lambda t, s, call: ("a@users.noreply.github.com", None)):
                ok, err, _ = merge_guard.pr_merge(t, head, v=v, s=s, forge=self.forge)
            if ok:
                t["state"], t["merged"] = "done", True
            elif not merge_gate.merge_waits(err):
                t["state"], t["back"] = "running", err
        for sha in self.runs:
            self.runs[sha] += 1
        self.consistent(s)

    def test_five_tasks_land_in_order_with_main_moving_under_each(self):
        self.more("Add filters", "Fix footer")
        heads = []
        for _ in range(60):
            if all(t["state"] != "ready" for t in self.s.data["tasks"]):
                break
            order = self.order()
            if order:
                heads.append(order[0])
            self.tick()
        self.assertEqual([t.get("back") for t in self.s.data["tasks"]], [None] * 5, "none went back to its worker")
        self.assertEqual([n for n, _ in self.landed()], [1, 2, 3, 4, 5], "in order, with nobody handing in again")
        self.assertEqual(self.moved_under, {"SD-2", "SD-3", "SD-4", "SD-5"}, "main moved under each one's checks")
        self.assertEqual(list(dict.fromkeys(heads)), ["Add search", "Tidy menus", "Add filters", "Fix footer"],
                         "the head kept its place while main moved under it")
        for number, head in self.landed()[1:]:
            self.assertTrue(self.forge.contains("o/r", head, f"o{number - 1}"), "each landed on the main it was checked on")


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

    def on_disk(self):
        """The task list on disk (store.Store): the rebase runs with its lock let go (released()), and the list is read
        again after it, as on a live machine. The in-memory S above never lets go."""
        from shepherdr_task import store
        for p in (mock.patch.object(store, "STORE", os.path.join(self.root, "tasks")),
                  mock.patch.object(github, "mid_turn", lambda s, t: False)):   # nobody at work in its folder
            p.start()
            self.addCleanup(p.stop)
        loc = {"folder": self.main, "kind": "repo", "name": "proj", "common": os.path.join(self.main, ".git")}
        with store.Store(loc) as s:
            s.data["tasks"] = [dict(self.t, id=2)]
            s.dirty = True
        return store, loc

    def test_a_clean_rebase_goes_out_from_the_list_on_disk(self):
        """dmalis/shepherdr#1136: "Bell shows open work first" was refused five times as behind main with "its pushed
        branch is not the one rebased": Herdr's rebase ran with the list let go, the list was read again, the task's
        pull request record came back a new object, and the push was skipped without a word. Its worker pushed by
        hand each time, its checks ran again, and main moved before they ended."""
        store, loc = self.on_disk()
        tip = self.main_moves("one\nTWO\nthree\n")
        with store.Store(loc) as s:
            t = s.find("2")
            held = land_line.bring_up(s, t, self.head, "main", tip)
            new = self.git(self.wt, "rev-parse", "HEAD")
            self.assertTrue(held.startswith(land_line.UPDATED), held)
            self.assertEqual(self.git(self.remote, "rev-parse", "task/b"), new, "pushed: GitHub's checks run on it")
            self.assertEqual(t["pushed"]["sha"], new)
        with store.Store(loc, write=False) as s:
            self.assertEqual(s.find("2")["pushed"]["sha"], new, "the merge is pinned to it, saved")

    def refuse_pushes(self, refused=True):
        """The remote refuses each push of the task's branch (its own pre-receive hook), or takes them again."""
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        if not refused:
            return os.remove(hook)
        self.write(os.path.dirname(hook), "pre-receive", "#!/bin/sh\n! grep -q refs/heads/task/b\n")
        os.chmod(hook, 0o755)

    def merge_call(self, store, loc):
        """One scheduler's merge call on the list on disk, GitHub as the remote has it, its checks green there.
        -> (the gate's hold, GitHub's head after)."""
        remote = self.git

        class Remote(MemoryForge):
            def tip(_, repo, branch):
                return remote(self.remote, "rev-parse", branch)

            def contains(_, repo, head, sha):
                return remote(self.remote, "merge-base", sha, head) == sha

        head = self.git(self.remote, "rev-parse", "task/b")
        v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "statusCheckRollup": GREEN}
        with mock.patch.object(E, "read", lambda *a: E.Read({}, "ok")), \
                mock.patch.object(github, "queue_entry", lambda t: None), store.Store(loc) as s:
            held, _ = merge_gate.decide(s, s.find("2"), head, v, forge=Remote())
        return held, self.git(self.remote, "rev-parse", "task/b")

    def waits_to_push(self, held):
        self.assertEqual((held.reason, held.owner), ("up-to-date", "shepherdr"), held.words)
        self.assertTrue(held.words.startswith(land_line.PUSH_WAIT), held.words)

    def test_a_push_that_failed_is_tried_again_until_it_goes_out(self):
        """dmalis/shepherdr#1145: its folder held Herdr's own rebase, GitHub the commit before it, and the next try
        read that as its worker's unpushed work and handed the task back."""
        store, loc = self.on_disk()
        tip = self.main_moves("one\nTWO\nthree\n")
        self.refuse_pushes()
        for _ in range(2):
            held, there = self.merge_call(store, loc)
            self.waits_to_push(held)
            self.assertEqual(there, self.head)
        self.refuse_pushes(False)
        held, there = self.merge_call(store, loc)
        self.assertTrue(held.words.startswith(land_line.UPDATED), held.words)
        self.assertEqual(there, self.git(self.wt, "rev-parse", "HEAD"), "pushed: GitHub's checks run on it")
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD~1"), tip, "on main's newest, its own commit on top")
        self.assertEqual(self.merge_call(store, loc)[0], None, "and then it lands there")

    def test_main_moving_while_the_push_is_still_failing_rebases_again_and_pushes_that(self):
        store, loc = self.on_disk()
        self.main_moves("one\nTWO\nthree\n")
        self.refuse_pushes()
        self.waits_to_push(self.merge_call(store, loc)[0])
        tip = self.main_moves("one\nTWO\nTHREE\n")
        self.waits_to_push(self.merge_call(store, loc)[0])
        self.waits_to_push(self.merge_call(store, loc)[0])   # two rebases of Herdr's now stand between it and GitHub's
        self.refuse_pushes(False)
        held, there = self.merge_call(store, loc)
        self.assertTrue(held.words.startswith(land_line.UPDATED), held.words)
        self.assertEqual(there, self.git(self.wt, "rev-parse", "HEAD"))
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD~1"), tip, "on main's newest, its own commit on top")

    def test_its_agent_s_commit_after_a_failed_push_is_never_pushed_by_herdr(self):
        store, loc = self.on_disk()
        self.main_moves("one\nTWO\nthree\n")
        self.refuse_pushes()
        self.waits_to_push(self.merge_call(store, loc)[0])
        self.write(self.wt, "more.txt", "more\n")
        self.git(self.wt, "add", ".")
        self.git(self.wt, "commit", "-q", "-m", "More")
        self.refuse_pushes(False)
        held, there = self.merge_call(store, loc)
        self.assertEqual(held.owner, "worker", held.words)
        self.assertIn("the commit that lands", held.words)
        self.assertEqual(there, self.head, "nothing pushed")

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
