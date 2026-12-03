"""Layer 8b, the Merge gate's foundations (dmalis/shepherdr#832, docs/specs/layers/8-the-review-ledger.md, "The gate"):
`merge_gate.decide`, the holds as one ordered list, and the must-keeps this part carries (#923's three open approval
paths, #934's red-main fix, #913's missing run).

test_landing's throwaway git repo, fake hc and GitHub fake are reused (its classes' helpers as class attributes, never
subclassed, so their own tests don't run twice). gh is always a fake; nothing starts or reads a real agent."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import contextlib
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import landing  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
import test_landing  # noqa: E402  (its classes reused below, never imported by name: they would run here too)

NONE = test_landing.NONE


class _Gate(test_landing.Base):
    """OneHeadOneDestination's helpers (the real Accept, the scheduler's pass, GitHub's view) without its tests."""
    _o = test_landing.OneHeadOneDestination
    view, handed_in, accept, scheduler, pending, local, ended = _o.view, _o.handed_in, _o.accept, _o.scheduler, \
        _o.pending, _o.local, _o.ended
    DONE = _o.DONE
    del _o

    def setUp(self):
        super().setUp()
        self.rounds = 2
        self.settings({})
        from shepherdr_task import agents
        live = mock.patch.object(agents, "live_agents", lambda key: [])
        live.start()
        self.addCleanup(live.stop)

    def read(self, v):
        """The scheduler's own read of its pull request (tick.facts, not faked), GitHub showing v."""
        from shepherdr_task import ghbatch, tick
        self.task["pr"]["checked"] = 0
        with mock.patch.object(tick, "answer", lambda *x: v), mock.patch.object(ghbatch, "asked", lambda *x: True), \
                mock.patch.object(tick, "pr_view", lambda t: v), mock.patch.object(tick, "live_agents", lambda k: []):
            tick.facts(self.store, self.task, {"done": [], "attention": [], "started": []})

    def gone(self):
        """The Accept and every merge it asked for are over (OneHeadOneDestination.ended, without the state)."""
        for k in ("landing_accepted", "merge_asked", "auto_merge", "dequeued", "merge_requested", "merge_queued"):
            self.assertNotIn(k, self.task, k)


class AnAcceptBindsTheCheckedCommit(_Gate):
    """#923's three paths older than the Accept-binding change (its PR #930's landing record, Codex's check of its last
    fix). Each is a must-keep of layer 8 (#832)."""

    def test_an_older_local_accept_fast_forwards_to_exactly_the_commit_it_checked(self):
        """1. An older task's Accept here checks its branch (refs/heads) and fast-forwards to exactly that commit: a tag
        named like its branch never counts, and a commit made after the check never lands on it."""
        for raced in (False, True):
            with self.subTest(raced=raced), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v")   # an older task: no landing record of its own
                main = self.store.loc["folder"]
                # a tag named like its branch, on another's work on top of a
                other = self.git(main, "commit-tree", "-p", a, "-m", "another's", self.git(main, "rev-parse", f"{a}^{{tree}}"))
                self.git(main, "tag", self.task["branch"], other)
                from shepherdr_task import merge_gate
                read = merge_gate.branch_tip

                def tip(s, t):   # raced: its agent commits right after the Accept read its branch
                    at = read(s, t)
                    if raced and not getattr(self, "_raced", False):
                        self._raced = True
                        self.commit("raced in after the check")
                    return at
                self._raced = False
                was = self.git(main, "rev-parse", "refs/heads/main")
                stack.enter_context(mock.patch.object(merge_gate, "branch_tip", tip))
                with contextlib.suppress(Fail):
                    self.accept(None)
                landed = self.git(main, "rev-parse", "refs/heads/main")
                self.assertNotEqual(landed, other, "a tag named like its branch never lands")
                if raced:
                    self.assertEqual(landed, was, "nothing merged here past the commit it checked")
                    self.assertNotEqual(self.task["state"], "done", "its agent merges it: the commit it checked moved")
                else:
                    self.assertEqual(landed, a, "exactly the commit it checked")

    def test_a_merge_refusals_reread_of_another_head_ends_the_accept(self):
        """2. GitHub refuses the Accept's merge of a, and its reread shows b (pushed meanwhile): the Accept and the merge
        it asked for end, nothing goes to its worker as a failure, and no later pass merges b on it."""
        from shepherdr_task import github_port
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                v = self.view(a)
                b = "b" * 40
                real = github_port.GhCli.merge

                def merge(port, *x, **k):
                    out = real(port, *x, **k)
                    v["headRefOid"] = b   # GitHub at b when the merge is read again
                    return out
                with mock.patch.object(github_port.GhCli, "merge", merge):
                    self.assertFalse(self.accept(v, commit=a, into="main",
                                                 merge=(False, "", "Head branch was modified. Review and try the merge again.")) is None)
                self.gone()
                self.assertNotIn("merge_failed", self.task, "a moved head is the developer's to accept again")
                self.assertEqual(self.scheduler(self.DONE, auto=None, at=b), (False, []), "b never merges on a's Accept")

    def test_a_read_while_working_of_another_head_ends_the_accept(self):
        """2. Once GitHub has shown the accepted a, the scheduler's read of b while the task is Working (its agent took up
        work again) ends the Accept too."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True), "checks still run")
        self.assertEqual(self.task["landing_accepted"].get("seen"), True, "GitHub showed a")
        self.task["state"] = "running"
        self.read(self.pending("b" * 40))
        self.gone()

    def test_an_expired_accepts_queued_merge_expires_with_it(self):
        """3. The Accept put it in GitHub's merge queue; b is pushed, GitHub drops it from the queue: the Accept ends and
        its queue entry with it, so no retry reaches the merge call without a fresh Accept."""
        from shepherdr_task import tick
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True), "GitHub's merge: its queue")
                self.assertTrue(self.task.get("merge_queued"), "queued on the Accept")
                b = "b" * 40
                self.task["merge_queued"] = 1   # past the queue's grace
                calls = []
                with mock.patch.object(tick, "queue_entry", lambda t: {"in": False, "auto": False, "reason": "TIMED_OUT"}), \
                        mock.patch.object(tick, "queue_merge", lambda *x, **k: calls.append(x) or (True, None)):
                    self.read(self.view(b))
                self.gone()
                self.assertEqual(calls, [], "no retry of the queue's merge on an Accept that ended")


class AFixForARedMain(unittest.TestCase):
    """dmalis/shepherdr#934: main red, and the task that fixes it waits for a green main only it can bring. The
    developer's own Accept of the head being merged passes the red-main hold whatever the Merge setting.
    test_main_breaks' GitHub fake and real base read (its Base's helpers as class attributes)."""
    import test_main_breaks as _m
    _b = _m.Base
    setUp_base, main_commit, merge, patch, git, commit, settings = _b.setUp, _b.main_commit, _b.merge, _b.patch, \
        _b.git, _b.commit, _b.settings
    setUp_flow = _b.setUp_flow
    check_run = staticmethod(_m.run)
    del _m, _b

    def setUp(self):
        import no_base_ci
        from shepherdr_task import main_breaks
        self.setUp_base()
        self.patch(main_breaks, "look", no_base_ci._real_look)   # this file's module setup reads no base: this one does

    def test_the_developers_accept_passes_the_red_main_hold_whatever_merge_says(self):
        """Their Accept of the head (landing_accepted), merged later by Shepherdr's own retry (no accept flag, merge_by
        not theirs: Merge on its own's), passes; with no Accept, or one of another commit, it waits."""
        for merge in ("checks", "auto", "ask", None):
            for by in ("shepherdr", None, "agent"):
                with self.subTest(merge=merge, by=by):
                    self.setUp()
                    self.settings({"merge": merge} if merge else {})
                    self.main_commit("broken", self.check_run("check", "FAILURE", 7))
                    self.task.pop("merge_by", None)
                    self.task.update({"merge_by": by} if by else {})
                    ok, err, held = self.merge()
                    self.assertTrue(held and err.startswith("Waits: main is red since "), err)
                    self.task["landing_accepted"] = {"head": self.task["head"], "base": "main"}
                    ok, err, held = self.merge()
                    self.assertTrue(ok and not held, err)
                    self.assertEqual(self.task["red_merge"]["by"], "person", "its card: merged on your Accept")


class AMissingRunIsMissing(unittest.TestCase):
    """dmalis/shepherdr#913: main's newest commit got no run of its required check while another one ran: the wait
    said "still being checked" for half an hour. A check with no run at all is missing, never pending; a run that
    exists is running, with its link."""
    _f = AFixForARedMain
    setUp, setUp_base, setUp_flow, main_commit, merge, patch, git, commit, settings, check_run = _f.setUp, _f.setUp_base, \
        _f.setUp_flow, _f.main_commit, _f.merge, _f.patch, _f.git, _f.commit, _f.settings, staticmethod(_f.check_run)
    del _f

    def test_a_required_check_with_no_run_is_missing_while_another_runs(self):
        self.main_commit("merged", self.check_run("preview", None, 8, status="IN_PROGRESS", wf="preview.yml"))
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))
        self.assertEqual(self.task["base_wait"]["state"], "missing")

    def test_a_run_that_exists_is_running_with_its_link(self):
        from test_main_breaks import RUN
        self.main_commit("merged", self.check_run("check", None, 9, status="QUEUED"))
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit is still being checked"))
        bw = self.task["base_wait"]
        self.assertEqual((bw["state"], bw.get("check"), bw.get("url")), ("running", "check", RUN.format(9)))


if __name__ == "__main__":
    unittest.main()
